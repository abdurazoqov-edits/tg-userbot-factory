"""
Yuqori tezlikdagi SQLite qatlami (WAL rejimi, indekslar va tezkor xotira keshi).
"""

import csv
import io
import json
import os
import sqlite3
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from config import (
    COOLDOWN_SECONDS,
    DATA_DIR,
    DB_PATH,
    DEFAULTS,
    GREET_DEFAULT,
    TZ,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
    id INTEGER PRIMARY KEY,
    phone TEXT,
    name TEXT,
    session TEXT NOT NULL,
    added TEXT
);
CREATE TABLE IF NOT EXISTS acfg(
    acc INTEGER,
    k TEXT,
    v TEXT,
    PRIMARY KEY(acc, k)
);
CREATE TABLE IF NOT EXISTS msgs(
    acc INTEGER,
    id INTEGER,
    chat INTEGER,
    sender INTEGER,
    name TEXT,
    out INTEGER,
    text TEXT,
    media TEXT DEFAULT '',
    date TEXT,
    deleted INTEGER DEFAULT 0,
    is_group INTEGER DEFAULT 0,
    PRIMARY KEY(acc, id, chat)
);
CREATE TABLE IF NOT EXISTS greeted(
    acc INTEGER,
    uid INTEGER,
    ts REAL,
    PRIMARY KEY(acc, uid)
);
CREATE TABLE IF NOT EXISTS afk_log(
    acc INTEGER,
    uid INTEGER,
    ts REAL,
    PRIMARY KEY(acc, uid)
);
CREATE TABLE IF NOT EXISTS kw_rules(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    acc INTEGER,
    trigger TEXT,
    reply TEXT,
    mode TEXT DEFAULT 'contains'
);
CREATE TABLE IF NOT EXISTS kw_log(
    acc INTEGER,
    uid INTEGER,
    rule_id INTEGER,
    ts REAL,
    PRIMARY KEY(acc, uid, rule_id)
);
CREATE TABLE IF NOT EXISTS schedules(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    acc INTEGER,
    target TEXT,
    text TEXT,
    next_ts REAL,
    interval_sec INTEGER DEFAULT 0,
    enabled INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS stats(
    acc INTEGER,
    k TEXT,
    v INTEGER DEFAULT 0,
    PRIMARY KEY(acc, k)
);
CREATE TABLE IF NOT EXISTS skip(
    acc INTEGER,
    uid INTEGER,
    name TEXT,
    PRIMARY KEY(acc, uid)
);
CREATE TABLE IF NOT EXISTS gcfg(
    k TEXT PRIMARY KEY,
    v TEXT
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_msgs_acc_chat_date ON msgs(acc, chat, date);
CREATE INDEX IF NOT EXISTS idx_msgs_acc_deleted ON msgs(acc, deleted);
CREATE INDEX IF NOT EXISTS idx_msgs_acc_date ON msgs(acc, date);
CREATE INDEX IF NOT EXISTS idx_kw_acc ON kw_rules(acc);
CREATE INDEX IF NOT EXISTS idx_sched_due ON schedules(enabled, next_ts);
"""

db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL;")
db.execute("PRAGMA synchronous=NORMAL;")
db.execute("PRAGMA busy_timeout=5000;")
db.execute("PRAGMA temp_store=MEMORY;")
db.execute("PRAGMA cache_size=-16000;")  # 16MB cache
db.executescript(SCHEMA)


def _migrate():
    """Eski bazalar bilan 100% moslik: yetishmayotgan ustunlarni qo'shadi."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(msgs)").fetchall()}
    if "media" not in cols:
        db.execute("ALTER TABLE msgs ADD COLUMN media TEXT DEFAULT ''")
    if "is_group" not in cols:
        db.execute("ALTER TABLE msgs ADD COLUMN is_group INTEGER DEFAULT 0")
    db.executescript(INDEXES)
    db.commit()


_migrate()

# Tezkor xotira keshlar (O(1) o'qish!)
_acfg_cache: Dict[int, Dict[str, str]] = {}
_skip_cache: Dict[int, set] = {}
_kw_cache: Dict[int, List[Tuple[int, str, str, str]]] = {}


def load_caches():
    _acfg_cache.clear()
    _skip_cache.clear()
    _kw_cache.clear()
    for acc, k, v in db.execute("SELECT acc, k, v FROM acfg").fetchall():
        _acfg_cache.setdefault(acc, {})[k] = v
    for acc, uid in db.execute("SELECT acc, uid FROM skip").fetchall():
        _skip_cache.setdefault(acc, set()).add(uid)
    for rid, acc, trig, rep, mode in db.execute(
        "SELECT id, acc, trigger, reply, mode FROM kw_rules ORDER BY id"
    ).fetchall():
        _kw_cache.setdefault(acc, []).append((rid, trig, rep, mode))


load_caches()


# ---------- Global config ----------
def gget(k: str) -> str:
    r = db.execute("SELECT v FROM gcfg WHERE k=?", (k,)).fetchone()
    return r[0] if r else ""


def gput(k: str, v: str):
    db.execute("INSERT OR REPLACE INTO gcfg VALUES(?,?)", (k, v))
    db.commit()


# ---------- Per-account config (cached) ----------
def ag(acc: int, k: str) -> str:
    cached = _acfg_cache.get(acc)
    if cached is not None and k in cached:
        return cached[k]
    return DEFAULTS.get(k, "")


def ap(acc: int, k: str, v: str):
    v = str(v)
    db.execute("INSERT OR REPLACE INTO acfg VALUES(?,?,?)", (acc, k, v))
    db.commit()
    _acfg_cache.setdefault(acc, {})[k] = v


def adel(acc: int, keys: List[str]):
    db.executemany("DELETE FROM acfg WHERE acc=? AND k=?", [(acc, k) for k in keys])
    db.commit()
    cached = _acfg_cache.get(acc)
    if cached:
        for k in keys:
            cached.pop(k, None)


def aon(acc: int, k: str) -> bool:
    return ag(acc, k) == "1"


def gsteps(acc: int) -> List[str]:
    try:
        v = json.loads(ag(acc, "greet_steps"))
        return [str(x) for x in v] if isinstance(v, list) else list(GREET_DEFAULT)
    except Exception:
        return list(GREET_DEFAULT)


# ---------- Akkauntlar ----------
def all_accounts() -> List[Tuple[int, str, str]]:
    return db.execute("SELECT id, name, phone FROM accounts ORDER BY added").fetchall()


def all_account_sessions() -> List[Tuple[int, str]]:
    return db.execute("SELECT id, session FROM accounts").fetchall()


def acc_row(acc: int):
    return db.execute("SELECT id, phone, name FROM accounts WHERE id=?", (acc,)).fetchone()


def acc_name(acc: int) -> str:
    r = acc_row(acc)
    return (r[2] or str(acc)) if r else str(acc)


def acc_session(acc: int) -> str:
    r = db.execute("SELECT session FROM accounts WHERE id=?", (acc,)).fetchone()
    return r[0] if r else ""


def upsert_account(acc: int, phone: str, name: str, session: str, added: str):
    db.execute(
        "INSERT OR REPLACE INTO accounts VALUES(?,?,?,?,?)",
        (acc, phone, name, session, added),
    )
    db.commit()


def delete_account_data(acc: int):
    for t, col in (
        ("accounts", "id"),
        ("acfg", "acc"),
        ("msgs", "acc"),
        ("greeted", "acc"),
        ("afk_log", "acc"),
        ("kw_rules", "acc"),
        ("kw_log", "acc"),
        ("schedules", "acc"),
        ("stats", "acc"),
        ("skip", "acc"),
    ):
        db.execute(f"DELETE FROM {t} WHERE {col}=?", (acc,))
    db.commit()
    _acfg_cache.pop(acc, None)
    _skip_cache.pop(acc, None)
    _kw_cache.pop(acc, None)


def clone_config(src_acc: int, dst_acc: int) -> int:
    """Bitta akkauntning sozlamalarini (ism matnidan tashqari) boshqa akkauntga nusxalaydi."""
    rows = db.execute("SELECT k, v FROM acfg WHERE acc=?", (src_acc,)).fetchall()
    copied = 0
    skip_keys = {"name_text"}
    for k, v in rows:
        if k in skip_keys:
            continue
        db.execute("INSERT OR REPLACE INTO acfg VALUES(?,?,?)", (dst_acc, k, v))
        _acfg_cache.setdefault(dst_acc, {})[k] = v
        copied += 1
    # Kalit so'z qoidalarini ham nusxalash
    db.execute("DELETE FROM kw_rules WHERE acc=?", (dst_acc,))
    kws = db.execute(
        "SELECT trigger, reply, mode FROM kw_rules WHERE acc=?", (src_acc,)
    ).fetchall()
    for trig, rep, mode in kws:
        db.execute(
            "INSERT INTO kw_rules(acc, trigger, reply, mode) VALUES(?,?,?,?)",
            (dst_acc, trig, rep, mode),
        )
    db.commit()
    reload_kw_cache(dst_acc)
    return copied


# ---------- Skip list (cached) ----------
def is_skipped(acc: int, uid: int) -> bool:
    return uid in _skip_cache.get(acc, ())


def skip_toggle(acc: int, uid: int, name: str) -> bool:
    """Qo'shilgan bo'lsa True, olib tashlangan bo'lsa False qaytaradi."""
    if is_skipped(acc, uid):
        db.execute("DELETE FROM skip WHERE acc=? AND uid=?", (acc, uid))
        db.commit()
        s = _skip_cache.get(acc)
        if s:
            s.discard(uid)
        return False
    db.execute("INSERT OR REPLACE INTO skip VALUES(?,?,?)", (acc, uid, name))
    db.commit()
    _skip_cache.setdefault(acc, set()).add(uid)
    return True


def skip_remove(acc: int, uid: int):
    db.execute("DELETE FROM skip WHERE acc=? AND uid=?", (acc, uid))
    db.commit()
    s = _skip_cache.get(acc)
    if s:
        s.discard(uid)


def skip_clear(acc: int):
    db.execute("DELETE FROM skip WHERE acc=?", (acc,))
    db.commit()
    _skip_cache.pop(acc, None)


def skip_list(acc: int) -> List[Tuple[int, str]]:
    return db.execute("SELECT uid, name FROM skip WHERE acc=? ORDER BY name", (acc,)).fetchall()


# ---------- Greeted & cooldown ----------
def greeted_recently(acc: int, uid: int, tz=TZ) -> bool:
    mode = ag(acc, "greet_cooldown")
    if mode == "always":
        return False
    r = db.execute("SELECT ts FROM greeted WHERE acc=? AND uid=?", (acc, uid)).fetchone()
    if not r:
        return False
    ts = r[0]
    if mode == "once":
        return True
    if mode in COOLDOWN_SECONDS:
        return (time.time() - ts) < COOLDOWN_SECONDS[mode]
    # default: day
    return datetime.fromtimestamp(ts, tz).date() == datetime.now(tz).date()


def mark_greeted(acc: int, uid: int):
    db.execute("INSERT OR REPLACE INTO greeted VALUES(?,?,?)", (acc, uid, time.time()))
    db.commit()


def clear_greeted(acc: int):
    db.execute("DELETE FROM greeted WHERE acc=?", (acc,))
    db.commit()


# ---------- AFK log ----------
def afk_recently(acc: int, uid: int) -> bool:
    try:
        cd = float(ag(acc, "afk_cooldown") or "3600")
    except ValueError:
        cd = 3600.0
    if cd <= 0:
        return False
    r = db.execute("SELECT ts FROM afk_log WHERE acc=? AND uid=?", (acc, uid)).fetchone()
    return bool(r) and (time.time() - r[0]) < cd


def mark_afk(acc: int, uid: int):
    db.execute("INSERT OR REPLACE INTO afk_log VALUES(?,?,?)", (acc, uid, time.time()))
    db.commit()


def clear_afk_log(acc: int):
    db.execute("DELETE FROM afk_log WHERE acc=?", (acc,))
    db.commit()


# ---------- Kalit so'z qoidalari (cached) ----------
def reload_kw_cache(acc: int):
    rows = db.execute(
        "SELECT id, trigger, reply, mode FROM kw_rules WHERE acc=? ORDER BY id", (acc,)
    ).fetchall()
    _kw_cache[acc] = rows


def kw_list(acc: int) -> List[Tuple[int, str, str, str]]:
    return list(_kw_cache.get(acc, []))


def kw_add(acc: int, trigger: str, reply: str, mode: str = "contains") -> int:
    cur = db.execute(
        "INSERT INTO kw_rules(acc, trigger, reply, mode) VALUES(?,?,?,?)",
        (acc, trigger.strip(), reply.strip(), mode),
    )
    db.commit()
    reload_kw_cache(acc)
    return cur.lastrowid


def kw_delete(acc: int, rule_id: int):
    db.execute("DELETE FROM kw_rules WHERE acc=? AND id=?", (acc, rule_id))
    db.execute("DELETE FROM kw_log WHERE acc=? AND rule_id=?", (acc, rule_id))
    db.commit()
    reload_kw_cache(acc)


def kw_recently(acc: int, uid: int, rule_id: int) -> bool:
    try:
        cd = float(ag(acc, "kw_cooldown") or "30")
    except ValueError:
        cd = 30.0
    if cd <= 0:
        return False
    r = db.execute(
        "SELECT ts FROM kw_log WHERE acc=? AND uid=? AND rule_id=?", (acc, uid, rule_id)
    ).fetchone()
    return bool(r) and (time.time() - r[0]) < cd


def mark_kw(acc: int, uid: int, rule_id: int):
    db.execute("INSERT OR REPLACE INTO kw_log VALUES(?,?,?,?)", (acc, uid, rule_id, time.time()))
    db.commit()


# ---------- Rejali xabarlar ----------
def sched_add(acc: int, target: str, text: str, next_ts: float, interval_sec: int = 0) -> int:
    cur = db.execute(
        "INSERT INTO schedules(acc, target, text, next_ts, interval_sec, enabled) VALUES(?,?,?,?,?,1)",
        (acc, str(target).strip(), text, next_ts, interval_sec),
    )
    db.commit()
    return cur.lastrowid


def sched_list(acc: int) -> List[Tuple[int, str, str, float, int, int]]:
    return db.execute(
        "SELECT id, target, text, next_ts, interval_sec, enabled FROM schedules WHERE acc=? ORDER BY next_ts",
        (acc,),
    ).fetchall()


def sched_delete(acc: int, sid: int):
    db.execute("DELETE FROM schedules WHERE acc=? AND id=?", (acc, sid))
    db.commit()


def sched_due(now_ts: float) -> List[Tuple[int, int, str, str, float, int]]:
    return db.execute(
        "SELECT id, acc, target, text, next_ts, interval_sec FROM schedules "
        "WHERE enabled=1 AND next_ts<=?",
        (now_ts,),
    ).fetchall()


def sched_advance(sid: int, interval_sec: int, now_ts: float):
    if interval_sec > 0:
        db.execute("UPDATE schedules SET next_ts=? WHERE id=?", (now_ts + interval_sec, sid))
    else:
        db.execute("DELETE FROM schedules WHERE id=?", (sid,))
    db.commit()


# ---------- Statistika ----------
def inc_stat(acc: int, k: str, delta: int = 1):
    db.execute(
        "INSERT INTO stats(acc, k, v) VALUES(?,?,?) "
        "ON CONFLICT(acc, k) DO UPDATE SET v = v + excluded.v",
        (acc, k, delta),
    )
    db.commit()


def get_stats(acc: Optional[int] = None) -> Dict[str, int]:
    if acc is None:
        rows = db.execute("SELECT k, SUM(v) FROM stats GROUP BY k").fetchall()
    else:
        rows = db.execute("SELECT k, v FROM stats WHERE acc=?", (acc,)).fetchall()
    return {k: int(v or 0) for k, v in rows}


def archive_counts(acc: Optional[int] = None) -> Tuple[int, int]:
    if acc is None:
        total = db.execute("SELECT COUNT(*) FROM msgs").fetchone()[0]
        deleted = db.execute("SELECT COUNT(*) FROM msgs WHERE deleted=1").fetchone()[0]
    else:
        total = db.execute("SELECT COUNT(*) FROM msgs WHERE acc=?", (acc,)).fetchone()[0]
        deleted = db.execute(
            "SELECT COUNT(*) FROM msgs WHERE acc=? AND deleted=1", (acc,)
        ).fetchone()[0]
    return int(total), int(deleted)


# ---------- Arxiv saqlash, qidirish va eksport ----------
def save_msg(
    acc: int,
    mid: int,
    chat: int,
    sender: int,
    name: str,
    out: int,
    text: str,
    media: str,
    date_str: str,
    is_group: int = 0,
):
    db.execute(
        "INSERT OR REPLACE INTO msgs(acc,id,chat,sender,name,out,text,media,date,deleted,is_group) "
        "VALUES(?,?,?,?,?,?,?,?,?,0,?)",
        (acc, mid, chat, sender, name, out, text, media, date_str, is_group),
    )
    db.commit()


def search_msgs(acc: int, query: str, limit: int = 30) -> List[Tuple[str, str, int, str, int]]:
    q = f"%{query}%"
    return db.execute(
        "SELECT date, name, out, text, deleted FROM msgs "
        "WHERE acc=? AND (text LIKE ? OR name LIKE ?) ORDER BY date DESC LIMIT ?",
        (acc, q, q, limit),
    ).fetchall()


def clear_archive(acc: int) -> int:
    cur = db.execute("DELETE FROM msgs WHERE acc=?", (acc,))
    db.commit()
    return cur.rowcount


def export_archive_bytes(acc: int, fmt: str = "txt") -> Optional[io.BytesIO]:
    rows = db.execute(
        "SELECT date, chat, name, sender, out, text, media, deleted, is_group "
        "FROM msgs WHERE acc=? ORDER BY chat, date",
        (acc,),
    ).fetchall()
    if not rows:
        return None
    buf = io.BytesIO()
    if fmt == "json":
        payload = [
            {
                "date": dt,
                "chat": ch,
                "name": n,
                "sender": s,
                "out": bool(o),
                "text": t,
                "media": md,
                "deleted": bool(dl),
                "is_group": bool(ig),
            }
            for dt, ch, n, s, o, t, md, dl, ig in rows
        ]
        buf.write(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
        buf.name = f"arxiv_{acc}.json"
    elif fmt == "csv":
        sio = io.StringIO()
        w = csv.writer(sio)
        w.writerow(["date", "chat", "name", "sender", "out", "media", "deleted", "is_group", "text"])
        w.writerows(rows)
        buf.write(sio.getvalue().encode("utf-8-sig"))
        buf.name = f"arxiv_{acc}.csv"
    else:
        lines = []
        for dt, ch, n, s, o, t, md, dl, ig in rows:
            who = "MEN" if o else n
            tags = ""
            if ig:
                tags += " [GURUH]"
            if dl:
                tags += " [OCHIRILGAN]"
            if md:
                tags += f" [{md}]"
            lines.append(f"[{dt}] {who} ({s}){tags}: {t}")
        buf.write("\n".join(lines).encode("utf-8"))
        buf.name = f"arxiv_{acc}.txt"
    buf.seek(0)
    return buf


# ---------- Backup & Restore ----------
def make_backup() -> str:
    path = os.path.join(DATA_DIR, "backup.db")
    if os.path.exists(path):
        os.remove(path)
    d = sqlite3.connect(path)
    d.executescript(SCHEMA)
    for t in ("accounts", "acfg", "skip", "kw_rules", "schedules", "stats"):
        rows = db.execute(f"SELECT * FROM {t}").fetchall()
        if rows:
            d.executemany(
                f"INSERT INTO {t} VALUES({','.join('?' * len(rows[0]))})", rows
            )
    d.commit()
    d.close()
    return path


def make_json_backup() -> io.BytesIO:
    data = {}
    for t in ("accounts", "acfg", "skip", "kw_rules", "schedules", "stats"):
        cols = [r[1] for r in db.execute(f"PRAGMA table_info({t})").fetchall()]
        rows = db.execute(f"SELECT * FROM {t}").fetchall()
        data[t] = [dict(zip(cols, r)) for r in rows]
    buf = io.BytesIO(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
    buf.name = f"backup_{datetime.now(TZ).strftime('%Y%m%d_%H%M%S')}.json"
    buf.seek(0)
    return buf


def restore_from_sqlite(path: str) -> int:
    src = sqlite3.connect(path)
    tables = {
        r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    for t in ("accounts", "acfg", "skip", "kw_rules", "schedules", "stats"):
        if t not in tables:
            continue
        rows = src.execute(f"SELECT * FROM {t}").fetchall()
        if rows:
            db.executemany(
                f"INSERT OR REPLACE INTO {t} VALUES({','.join('?' * len(rows[0]))})",
                rows,
            )
    db.commit()
    count = src.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] if "accounts" in tables else 0
    src.close()
    load_caches()
    return int(count)


def restore_from_json(raw: bytes) -> int:
    data = json.loads(raw.decode("utf-8"))
    count = 0
    for t in ("accounts", "acfg", "skip", "kw_rules", "schedules", "stats"):
        items = data.get(t) or []
        if not items:
            continue
        cols = list(items[0].keys())
        sql = f"INSERT OR REPLACE INTO {t}({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
        db.executemany(sql, [[item.get(c) for c in cols] for item in items])
        if t == "accounts":
            count = len(items)
    db.commit()
    load_caches()
    return count
