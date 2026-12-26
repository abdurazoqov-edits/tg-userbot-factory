"""
Multi-Account Telegram Userbot Factory + Render Web Service (UptimeRobot ready).
Toza matnli interfeys: stiker va emojilarsiz.
"""

import asyncio
import json
import logging
import os
import platform
import re
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import telethon
from aiohttp import ClientSession, web
from telethon import Button, TelegramClient, errors, events
from telethon.sessions import StringSession
from telethon.tl.functions.account import UpdateProfileRequest, UpdateStatusRequest

from config import (
    API_HASH,
    API_ID,
    APP_VERSION,
    AUDIENCE_LBL,
    AUDIENCE_NEXT,
    BOT_TOKEN,
    COOLDOWN_LBL,
    COOLDOWN_ORDER,
    DATA_DIR,
    DEFAULT_TZ_NAME,
    DEVICE,
    FMT_LBL,
    FMT_NEXT,
    LABELS,
    MODE_LBL,
    MODE_NEXT,
    OWNER_ID,
    POPULAR_TZS,
    PORT,
    SELF_URL,
    SESSION_STRING,
    SYSTEM_VERSION,
    TOGGLE_KEYS,
    TZ,
)
import db as store
import fonts
import handlers

# Event loop (Python 3.12 mosligi)
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("userbot")

START_TIME = time.time()

# Runtime holat
clients: Dict[int, TelegramClient] = {}
meta: Dict[int, Dict] = {}          # acc -> {"premium": bool, "dead": bool, "last_err": str}
tasks: Dict[int, asyncio.Task] = {}
flood: Dict[int, float] = {}        # acc -> FloodWait tugash ts
last_sent: Dict[Tuple[int, str], str] = {}

pending: Dict = {}                  # Kutilayotgan matn kiritish
login: Dict = {}                    # Telefon orqali kirish jarayoni

DEAD_ERRORS = (
    errors.AuthKeyUnregisteredError,
    errors.UserDeactivatedError,
    errors.SessionRevokedError,
)


def new_client(session: str = "") -> TelegramClient:
    return TelegramClient(
        StringSession(session),
        API_ID,
        API_HASH,
        device_model=DEVICE,
        system_version=SYSTEM_VERSION,
        app_version=APP_VERSION,
        connection_retries=None,
        retry_delay=5,
        auto_reconnect=True,
    )


bot = TelegramClient(
    StringSession(),
    API_ID,
    API_HASH,
    connection_retries=None,
    retry_delay=5,
    auto_reconnect=True,
)


def now_str() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


def format_uptime(sec: float) -> str:
    sec = int(max(0, sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}k")
    if h or d:
        parts.append(f"{h}s")
    parts.append(f"{m}d")
    parts.append(f"{s}son")
    return " ".join(parts)


def base_name(n: str) -> str:
    return re.sub(r"\s*\d{1,2}:\d{2}\s*", " ", n or "").strip()


async def notify(text: str, **kw):
    try:
        await bot.send_message(OWNER_ID, text, **kw)
    except Exception:
        log.exception("notify xato")


def acc_tag(acc: int) -> str:
    if meta.get(acc, {}).get("dead"):
        return "[ERR]"
    if store.aon(acc, "paused"):
        return "[PAUSE]"
    c = clients.get(acc)
    if c and c.is_connected():
        return "[ON]"
    return "[WAIT]"


def acc_status_text(acc: int) -> str:
    if meta.get(acc, {}).get("dead"):
        return "Sessiya bekor qilingan"
    if store.aon(acc, "paused"):
        return "Pauzada (avtomatika to'xtatilgan)"
    c = clients.get(acc)
    if c and c.is_connected():
        rem = flood.get(acc, 0) - time.time()
        if rem > 0:
            return f"Ulangan (FloodWait: {int(rem)}s)"
        return "Ulangan va ishlayapti"
    return "Ulanmoqda..."


def bio_limit(acc: int) -> int:
    return 140 if meta.get(acc, {}).get("premium") else 70


# ========== Soat (ism va bio) ==========
def render_clock_part(acc: int, part: str, dt: Optional[datetime] = None) -> str:
    """part: 'n' (name) yoki 'b' (bio)."""
    p = "name" if part == "n" else "bio"
    if dt is None:
        dt = datetime.now(fonts.get_tz(store.ag(acc, "tz")))
    clock = fonts.format_clock(
        dt,
        font_id=store.ag(acc, f"{p}_font"),
        sep_id=store.ag(acc, f"{p}_sep"),
        frame_id=store.ag(acc, f"{p}_frame"),
        fmt=store.ag(acc, f"{p}_fmt"),
        custom_digits=store.ag(acc, f"{p}_custom_digits"),
    )
    limit = 64 if part == "n" else bio_limit(acc)
    return fonts.build_profile_value(
        mode=store.ag(acc, f"{p}_mode"),
        clock=clock,
        text=store.ag(acc, f"{p}_text"),
        limit=limit,
        template=store.ag(acc, f"{p}_template"),
        dt=dt,
    )


async def tick(acc: int, now_ts: Optional[float] = None, force: bool = False):
    c = clients.get(acc)
    if not c or not c.is_connected() or meta.get(acc, {}).get("dead"):
        return
    if store.aon(acc, "paused") and not force:
        return
    if not force and time.time() < flood.get(acc, 0):
        return
    if not (store.aon(acc, "name_clock") or store.aon(acc, "bio")):
        return

    tz = fonts.get_tz(store.ag(acc, "tz"))
    dt = datetime.fromtimestamp(now_ts, tz) if now_ts else datetime.now(tz)
    kw = {}
    if store.aon(acc, "name_clock"):
        val = render_clock_part(acc, "n", dt)
        if force or last_sent.get((acc, "n")) != val:
            kw["first_name"] = val
    if store.aon(acc, "bio"):
        val = render_clock_part(acc, "b", dt)
        if force or last_sent.get((acc, "b")) != val:
            kw["about"] = val
    if not kw:
        return
    try:
        await c(UpdateProfileRequest(**kw))
        if "first_name" in kw:
            last_sent[(acc, "n")] = kw["first_name"]
        if "about" in kw:
            last_sent[(acc, "b")] = kw["about"]
    except errors.FloodWaitError as f:
        flood[acc] = time.time() + f.seconds + 1
        log.warning("FloodWait acc=%s: %ss", acc, f.seconds)
    except DEAD_ERRORS:
        meta.setdefault(acc, {})["dead"] = True
        await notify(f"[OGOHLANTIRISH] {store.acc_name(acc)}: sessiya bekor qilingan. Paneldan o'chirib qayta ulang.")
    except Exception as ex:
        log.warning("Profil yangilash xato acc=%s: %s", acc, ex)


async def apply_now(acc: int, force: bool = False):
    await tick(acc, force=force)


async def restore_profile(acc: int, what: str):
    c = clients.get(acc)
    if not c or not c.is_connected():
        return
    try:
        if what == "name":
            last_sent.pop((acc, "n"), None)
            txt = store.ag(acc, "name_text")
            if txt:
                await c(UpdateProfileRequest(first_name=txt[:64]))
        else:
            last_sent.pop((acc, "b"), None)
            txt = store.ag(acc, "bio_text")
            await c(UpdateProfileRequest(about=txt[:bio_limit(acc)]))
    except Exception as ex:
        log.warning("restore xato acc=%s: %s", acc, ex)


async def go_presence(acc: int, offline: bool):
    c = clients.get(acc)
    if c and c.is_connected():
        try:
            await c(UpdateStatusRequest(offline=offline))
        except Exception:
            pass


# ========== Fon vazifalari (Clock / Presence / Scheduler) ==========
async def clock_loop():
    while True:
        try:
            now_ts = time.time()
            active = list(clients.keys())
            if active:
                await asyncio.gather(
                    *(tick(a, now_ts) for a in active),
                    return_exceptions=True,
                )
        except Exception:
            log.exception("clock_loop xato")
        await asyncio.sleep(60 - time.time() % 60 + 0.25)


async def presence_loop():
    while True:
        await asyncio.sleep(45)
        for a, c in list(clients.items()):
            if store.aon(a, "paused") or not c.is_connected():
                continue
            if store.aon(a, "hide_online"):
                await go_presence(a, offline=True)
            elif store.aon(a, "always_online"):
                await go_presence(a, offline=False)


async def scheduler_loop():
    while True:
        await asyncio.sleep(10)
        try:
            now_ts = time.time()
            due = store.sched_due(now_ts)
            for sid, acc, target, text, next_ts, interval_sec in due:
                c = clients.get(acc)
                if not c or not c.is_connected() or store.aon(acc, "paused"):
                    continue
                peer = "me" if target.lower() in ("me", "saved") else (
                    int(target) if target.lstrip("-").isdigit() else target
                )
                try:
                    await c.send_message(peer, text)
                    store.inc_stat(acc, "sched_sent")
                    store.sched_advance(sid, interval_sec, now_ts)
                except Exception as ex:
                    log.warning("schedule xato sid=%s acc=%s: %s", sid, acc, ex)
                    store.sched_advance(sid, interval_sec, now_ts)
                    await notify(f"[REJALI XABAR XATO] {store.acc_name(acc)} -> {target}: {ex}")
        except Exception:
            log.exception("scheduler_loop xato")


# ========== Akkauntlarni boshqarish ==========
async def supervise(acc: int, c: TelegramClient):
    while clients.get(acc) is c:
        try:
            if not c.is_connected():
                await c.connect()
                log.info("Qayta ulandi: %s", acc)
        except DEAD_ERRORS:
            meta.setdefault(acc, {})["dead"] = True
            await notify(f"[OGOHLANTIRISH] {store.acc_name(acc)}: sessiya yaroqsiz bo'ldi.")
            break
        except Exception:
            log.exception("supervise xato acc=%s", acc)
        await asyncio.sleep(25)


def register_client(acc: int, c: TelegramClient, me):
    clients[acc] = c
    meta[acc] = {
        "premium": bool(getattr(me, "premium", False)),
        "dead": False,
        "username": getattr(me, "username", "") or "",
    }
    handlers.attach(acc, c)
    tasks[acc] = asyncio.create_task(supervise(acc, c))


async def bring_up(acc: int, session: str):
    retries = 0
    while acc not in clients and store.acc_row(acc):
        c = new_client(session)
        try:
            await c.connect()
            if not await c.is_user_authorized():
                await c.disconnect()
                meta[acc] = {"dead": True}
                await notify(
                    f"[OGOHLANTIRISH] {store.acc_name(acc)}: sessiya yaroqsiz. "
                    "Panelda o'chirib qayta ulang."
                )
                return
            me = await c.get_me()
            register_client(acc, c, me)
            log.info("Akkaunt ulandi: %s (%s)", me.first_name, acc)
            # Yangi ulanganda soat yoqilgan bo'lsa darhol yangilash
            if store.aon(acc, "name_clock") or store.aon(acc, "bio"):
                asyncio.create_task(apply_now(acc))
            return
        except Exception:
            retries += 1
            log.exception("bring_up xato acc=%s (urinish %d)", acc, retries)
            try:
                await c.disconnect()
            except Exception:
                pass
            await asyncio.sleep(min(60, 10 * retries))


async def deactivate(acc: int):
    c = clients.pop(acc, None)
    t = tasks.pop(acc, None)
    if t:
        t.cancel()
    if c:
        try:
            await c.disconnect()
        except Exception:
            pass
    meta.pop(acc, None)
    flood.pop(acc, None)
    for k in [k for k in last_sent if k[0] == acc]:
        last_sent.pop(k, None)


async def reconnect_acc(acc: int) -> Tuple[bool, str]:
    sess = store.acc_session(acc)
    if not sess:
        return False, "Session topilmadi."
    await deactivate(acc)
    await bring_up(acc, sess)
    if acc in clients and clients[acc].is_connected():
        return True, "Qayta ulandi."
    return False, "Ulanib bo'lmadi."


async def import_env():
    """Render env SESSION_STRING bo'lsa, birinchi akkaunt sifatida qo'shadi."""
    if not SESSION_STRING or store.gget("env_sess") == SESSION_STRING[-24:]:
        return
    c = new_client(SESSION_STRING)
    try:
        await c.connect()
        if not await c.is_user_authorized():
            log.warning("SESSION_STRING yaroqsiz")
            return
        me = await c.get_me()
        name = " ".join(filter(None, [me.first_name, me.last_name])) or str(me.id)
        phone = f"+{me.phone}" if me.phone else ""
        if not store.acc_row(me.id):
            store.upsert_account(me.id, phone, name, SESSION_STRING, now_str())
        if not store.db.execute(
            "SELECT 1 FROM acfg WHERE acc=? AND k='name_text'", (me.id,)
        ).fetchone():
            store.ap(me.id, "name_text", base_name(me.first_name))
        store.gput("env_sess", SESSION_STRING[-24:])
    except Exception:
        log.exception("SESSION_STRING import xato")
    finally:
        try:
            await c.disconnect()
        except Exception:
            pass


# Handlers module bilan bog'lash
handlers.bind(notify, clients, apply_now)


# ========== Boshqaruv boti yordamchilari ==========
def owner(e) -> bool:
    return e.sender_id == OWNER_ID


def btn(text: str, data: str):
    return Button.inline(text, data.encode("utf-8"))


async def delete_later(m, sec: int):
    await asyncio.sleep(sec)
    try:
        await m.delete()
    except Exception:
        pass


def parse_interval(s: str) -> int:
    """'10m', '2h', '1d', '30s' yoki soniya -> sekund."""
    s = s.strip().lower()
    if not s or s == "0":
        return 0
    m = re.fullmatch(r"(\d+)\s*(s|sec|m|min|h|hr|d|day)?", s)
    if not m:
        raise ValueError("Format: 30s, 10m, 2h, 1d yoki 0")
    num = int(m.group(1))
    unit = (m.group(2) or "s")[0]
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    return num * mult


def parse_delay_or_time(s: str, tz) -> float:
    """'10m', '2h', '1d', '30s' yoki 'HH:MM' -> epoch timestamp."""
    s = s.strip().lower()
    m_hm = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m_hm:
        hh, mm = int(m_hm.group(1)), int(m_hm.group(2))
        now_dt = datetime.now(tz)
        tgt = now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if tgt.timestamp() <= now_dt.timestamp():
            tgt = tgt.replace(day=tgt.day)
            return tgt.timestamp() + 86400
        return tgt.timestamp()
    sec = parse_interval(s)
    if sec <= 0:
        raise ValueError("Vaqt 0 dan katta bo'lishi kerak")
    return time.time() + sec


# ========== Ekranlar (0 emoji, toza va tezkor) ==========
def screen_main():
    rows = store.all_accounts()
    online = sum(1 for i, _, _ in rows if i in clients and clients[i].is_connected() and not meta.get(i, {}).get("dead"))
    paused = sum(1 for i, _, _ in rows if store.aon(i, "paused"))
    buttons = []
    for i, n, p in rows:
        label = f"{acc_tag(i)} {n}"
        if p:
            label += f" ({p})"
        buttons.append([btn(label, f"a:{i}")])
    buttons.append([btn("+ Telefon orqali qo'shish", "a:add"), btn("+ Session qo'shish", "a:sess")])
    buttons.append([btn("Barcha akkauntlar", "all"), btn("Statistika", "gst")])
    buttons.append([btn("Backup (DB)", "bk:db"), btn("Backup (JSON)", "bk:js")])
    text = (
        "BOSHQARUV PANELI\n"
        f"Akkauntlar: {len(rows)} | Faol: {online} | Pauza: {paused}\n"
        f"Shriftlar bazasi: {fonts.FONT_COUNT} ta\n"
        f"Uptime: {format_uptime(time.time() - START_TIME)}"
    )
    return text, buttons


def screen_all():
    rows = store.all_accounts()
    text = (
        "BARCHA AKKAUNTLAR AMALLARI\n"
        f"Jami akkauntlar: {len(rows)}\n"
        "Quyidagi amallar barcha ulangan akkauntlarga qo'llanadi."
    )
    buttons = [
        [btn("Hammasini davom ettirish", "al:resume"), btn("Hammasini pauza qilish", "al:pause")],
        [btn("Barcha soatlarni yangilash", "al:clock")],
        [btn("<< Orqaga", "m")],
    ]
    return text, buttons


def screen_global_stats():
    rows = store.all_accounts()
    online = sum(1 for i, _, _ in rows if i in clients and clients[i].is_connected() and not meta.get(i, {}).get("dead"))
    paused = sum(1 for i, _, _ in rows if store.aon(i, "paused"))
    dead = sum(1 for i, _, _ in rows if meta.get(i, {}).get("dead"))
    st = store.get_stats(None)
    total_msgs, del_msgs = store.archive_counts(None)
    text = (
        "UMUMIY STATISTIKA\n"
        f"Uptime: {format_uptime(time.time() - START_TIME)}\n"
        f"Python: {platform.python_version()} | Telethon: {telethon.__version__}\n"
        f"Bot ulangan: {'Ha' if bot.is_connected() else 'Yoq'}\n\n"
        f"Akkauntlar: {len(rows)} (Ulangan: {online}, Pauza: {paused}, Xato: {dead})\n"
        f"Arxivlangan xabarlar: {total_msgs} (o'chirilgan: {del_msgs})\n"
        f"Salomlashishlar: {st.get('greetings', 0)}\n"
        f"AFK javoblar: {st.get('afk_replies', 0)}\n"
        f"Kalit so'z javoblar: {st.get('kw_replies', 0)}\n"
        f"Tahrirlar ushlangan: {st.get('edits_caught', 0)}\n"
        f"O'chirishlar ushlangan: {st.get('deletes_caught', 0)}\n"
        f"TTL media saqlangan: {st.get('ttl_saved', 0)}\n"
        f"Rejali xabarlar: {st.get('sched_sent', 0)}\n"
        f"Soat shriftlari soni: {fonts.FONT_COUNT}"
    )
    return text, [[btn("Yangilash", "gst")], [btn("<< Orqaga", "m")]]


def screen_acc(acc: int):
    r = store.acc_row(acc)
    if not r:
        return screen_main()
    buttons = []
    # 2 ustunli qulay tugmalar paneli
    row_buf = []
    for k, lbl in TOGGLE_KEYS:
        mark = "[ON]" if store.aon(acc, k) else "[OFF]"
        row_buf.append(btn(f"{mark} {lbl}", f"t:{acc}:{k}"))
        if len(row_buf) == 2:
            buttons.append(row_buf)
            row_buf = []
    if row_buf:
        buttons.append(row_buf)

    paused_lbl = "Davom ettirish" if store.aon(acc, "paused") else "Pauza qilish"
    buttons += [
        [btn("Soat sozlamalari", f"c:{acc}"), btn("Salom matnlari", f"g:{acc}")],
        [btn("AFK sozlamalari", f"afk:{acc}"), btn("Kalit so'zlar", f"kw:{acc}")],
        [btn("Cheklov ro'yxati", f"s:{acc}"), btn("Rejali xabarlar", f"sc:{acc}")],
        [btn("Arxiv va eksport", f"ar:{acc}"), btn("Sozlamani nusxalash", f"cl:{acc}")],
        [btn(paused_lbl, f"ps:{acc}"), btn("Qayta ulash / Ping", f"rc:{acc}")],
        [btn("Session olish", f"ss:{acc}"), btn("O'chirish", f"d:{acc}")],
        [btn("<< Orqaga", "m")],
    ]
    prem = "Ha" if meta.get(acc, {}).get("premium") else "Yo'q"
    tz_name = store.ag(acc, "tz")
    dt_now = datetime.now(fonts.get_tz(tz_name)).strftime("%H:%M:%S")
    text = (
        f"AKKAUNT: {r[2]} {r[1] or ''}\n"
        f"ID: {acc} | Premium: {prem}\n"
        f"Holat: {acc_status_text(acc)}\n"
        f"Vaqt ({tz_name}): {dt_now}"
    )
    return text, buttons


def screen_clock(acc: int):
    tz_name = store.ag(acc, "tz")
    dt = datetime.now(fonts.get_tz(tz_name))
    pn = render_clock_part(acc, "n", dt)
    pb = render_clock_part(acc, "b", dt)
    text = (
        f"SOAT SOZLAMALARI — {store.acc_name(acc)}\n"
        f"Vaqt mintaqasi: {tz_name} ({dt.strftime('%H:%M')})\n"
        f"Jami shriftlar: {fonts.FONT_COUNT} ta\n\n"
        f"[ISM] Holat: {'ON' if store.aon(acc, 'name_clock') else 'OFF'}\n"
        f"  Shrift: {fonts.font_label(store.ag(acc, 'name_font'))}\n"
        f"  Rejim: {MODE_LBL[store.ag(acc, 'name_mode')]} | Format: {FMT_LBL[store.ag(acc, 'name_fmt')]}\n"
        f"  Ajratgich: {fonts.sep_label(store.ag(acc, 'name_sep'))} | Ramka: {fonts.frame_label(store.ag(acc, 'name_frame'))}\n"
        f"  Matn: {store.ag(acc, 'name_text') or '-'}\n"
        f"  Shablon: {store.ag(acc, 'name_template') or '-'}\n"
        f"  Ko'rinishi: {pn}\n\n"
        f"[BIO] Holat: {'ON' if store.aon(acc, 'bio') else 'OFF'}\n"
        f"  Shrift: {fonts.font_label(store.ag(acc, 'bio_font'))}\n"
        f"  Rejim: {MODE_LBL[store.ag(acc, 'bio_mode')]} | Format: {FMT_LBL[store.ag(acc, 'bio_fmt')]}\n"
        f"  Ajratgich: {fonts.sep_label(store.ag(acc, 'bio_sep'))} | Ramka: {fonts.frame_label(store.ag(acc, 'bio_frame'))}\n"
        f"  Matn: {store.ag(acc, 'bio_text') or '-'}\n"
        f"  Shablon: {store.ag(acc, 'bio_template') or '-'}\n"
        f"  Ko'rinishi: {pb}"
    )
    buttons = [
        [btn("Ism soatini sozlash", f"cp:{acc}:n"), btn("Bio soatini sozlash", f"cp:{acc}:b")],
        [btn("Vaqt mintaqasi", f"tz:{acc}"), btn("Hozir yangilash", f"cu:{acc}")],
        [btn("<< Orqaga", f"a:{acc}")],
    ]
    return text, buttons


def screen_clock_part(acc: int, part: str):
    p = "name" if part == "n" else "bio"
    title = "ISM SOATI" if part == "n" else "BIO SOATI"
    tz_name = store.ag(acc, "tz")
    dt = datetime.now(fonts.get_tz(tz_name))
    preview = render_clock_part(acc, part, dt)
    toggle_key = "name_clock" if part == "n" else "bio"
    is_on = store.aon(acc, toggle_key)
    on_lbl = "[ON]" if is_on else "[OFF]"
    st_lbl = "Yoqilgan" if is_on else "O'chiq"
    text = (
        f"{title} — {store.acc_name(acc)}\n"
        f"Holat: {st_lbl}\n"
        f"Shrift: {fonts.font_label(store.ag(acc, f'{p}_font'))} ({store.ag(acc, f'{p}_font')})\n"
        f"Rejim: {MODE_LBL[store.ag(acc, f'{p}_mode')]}\n"
        f"Format: {FMT_LBL[store.ag(acc, f'{p}_fmt')]}\n"
        f"Ajratgich: {fonts.sep_label(store.ag(acc, f'{p}_sep'))}\n"
        f"Ramka: {fonts.frame_label(store.ag(acc, f'{p}_frame'))}\n"
        f"Matn: {store.ag(acc, f'{p}_text') or '-'}\n"
        f"Shablon: {store.ag(acc, f'{p}_template') or '-'}\n"
        f"Maxsus raqamlar: {store.ag(acc, f'{p}_custom_digits') or '-'}\n\n"
        f"Ko'rinishi: {preview}"
    )
    buttons = [
        [btn(f"{on_lbl} Yoqish/O'chirish", f"ct:{acc}:{part}"), btn("Hozir yangilash", f"cu:{acc}")],
        [btn(f"Shrift ({fonts.FONT_COUNT} ta)", f"cf:{acc}:{part}:0"), btn("Ajratgich", f"cs:{acc}:{part}:0")],
        [btn("Ramka", f"cr:{acc}:{part}:0"), btn(f"Format: {store.ag(acc, f'{p}_fmt')}", f"cfm:{acc}:{part}")],
        [btn(f"Rejim: {MODE_LBL[store.ag(acc, f'{p}_mode')]}", f"cm:{acc}:{part}"), btn("Matnni tahrirlash", f"ce:{acc}:{p}_text")],
        [btn("Maxsus shablon", f"ce:{acc}:{p}_template"), btn("Maxsus raqamlar", f"ce:{acc}:{p}_custom_digits")],
        [btn("Shablonni tozalash", f"ccl:{acc}:{part}"), btn("<< Orqaga", f"c:{acc}")],
    ]
    return text, buttons


def screen_fonts(acc: int, part: str, page: int):
    p = "name" if part == "n" else "bio"
    per = 10
    total_pages = max(1, (fonts.FONT_COUNT + per - 1) // per)
    page = max(0, min(page, total_pages - 1))
    cur_font = store.ag(acc, f"{p}_font")
    dt = datetime.now(fonts.get_tz(store.ag(acc, "tz")))
    custom_d = store.ag(acc, f"{p}_custom_digits")
    items = fonts.FONTS[page * per : (page + 1) * per]

    buttons = []
    for fid, lbl in items:
        mark = "> " if fid == cur_font else ""
        pv = fonts.preview_font(fid, dt, custom_d)
        short_lbl = lbl if len(lbl) <= 22 else lbl[:21] + "."
        buttons.append([btn(f"{mark}{pv} | {short_lbl}", f"cfs:{acc}:{part}:{fid}")])

    nav = []
    if page > 0:
        nav.append(btn("<< Oldingi", f"cf:{acc}:{part}:{page - 1}"))
    nav.append(btn(f"{page + 1}/{total_pages}", f"cf:{acc}:{part}:{page}"))
    if page < total_pages - 1:
        nav.append(btn("Keyingi >>", f"cf:{acc}:{part}:{page + 1}"))
    buttons.append(nav)
    buttons.append([btn("ID bilan tanlash", f"ce:{acc}:{p}_font_id"), btn("<< Orqaga", f"cp:{acc}:{part}")])

    title = "ISM SHRIFTI" if part == "n" else "BIO SHRIFTI"
    text = (
        f"{title} — {store.acc_name(acc)}\n"
        f"Joriy: {fonts.font_label(cur_font)} ({cur_font})\n"
        f"Sahifa: {page + 1}/{total_pages} | Jami: {fonts.FONT_COUNT} ta shrift\n"
        "Kerakli shriftni tanlang:"
    )
    return text, buttons


def screen_seps(acc: int, part: str, page: int):
    p = "name" if part == "n" else "bio"
    per = 10
    total_pages = max(1, (len(fonts.SEPARATORS) + per - 1) // per)
    page = max(0, min(page, total_pages - 1))
    cur = store.ag(acc, f"{p}_sep")
    items = fonts.SEPARATORS[page * per : (page + 1) * per]
    buttons = []
    for sid, lbl, _ in items:
        mark = "> " if sid == cur else ""
        buttons.append([btn(f"{mark}{lbl}", f"css:{acc}:{part}:{sid}")])
    nav = []
    if page > 0:
        nav.append(btn("<< Oldingi", f"cs:{acc}:{part}:{page - 1}"))
    nav.append(btn(f"{page + 1}/{total_pages}", f"cs:{acc}:{part}:{page}"))
    if page < total_pages - 1:
        nav.append(btn("Keyingi >>", f"cs:{acc}:{part}:{page + 1}"))
    buttons.append(nav)
    buttons.append([btn("<< Orqaga", f"cp:{acc}:{part}")])
    return f"AJRATGICH TANLASH — {store.acc_name(acc)}\nJoriy: {fonts.sep_label(cur)}", buttons


def screen_frames(acc: int, part: str, page: int):
    p = "name" if part == "n" else "bio"
    per = 10
    total_pages = max(1, (len(fonts.FRAMES) + per - 1) // per)
    page = max(0, min(page, total_pages - 1))
    cur = store.ag(acc, f"{p}_frame")
    items = fonts.FRAMES[page * per : (page + 1) * per]
    buttons = []
    row = []
    for fid, lbl, _, _ in items:
        mark = "> " if fid == cur else ""
        row.append(btn(f"{mark}{lbl}", f"crs:{acc}:{part}:{fid}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    nav = []
    if page > 0:
        nav.append(btn("<< Oldingi", f"cr:{acc}:{part}:{page - 1}"))
    nav.append(btn(f"{page + 1}/{total_pages}", f"cr:{acc}:{part}:{page}"))
    if page < total_pages - 1:
        nav.append(btn("Keyingi >>", f"cr:{acc}:{part}:{page + 1}"))
    buttons.append(nav)
    buttons.append([btn("<< Orqaga", f"cp:{acc}:{part}")])
    return f"RAMKA TANLASH — {store.acc_name(acc)}\nJoriy: {fonts.frame_label(cur)}", buttons


def screen_tz(acc: int):
    cur = store.ag(acc, "tz")
    buttons = []
    row = []
    for tz_id, lbl in POPULAR_TZS:
        mark = "> " if tz_id == cur else ""
        row.append(btn(f"{mark}{lbl}", f"tzs:{acc}:{tz_id}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([btn("Boshqa IANA zona yozish", f"ce:{acc}:tz")])
    buttons.append([btn("<< Orqaga", f"c:{acc}")])
    return f"VAQT MINTAQASI — {store.acc_name(acc)}\nJoriy: {cur}", buttons


def screen_greet(acc: int):
    steps = store.gsteps(acc)
    lines = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps)) or "- bo'sh -"
    cd = store.ag(acc, "greet_cooldown")
    aud = store.ag(acc, "greet_audience")
    react = store.ag(acc, "greet_react") or "O'chiq"
    text = (
        f"SALOMLASHISH — {store.acc_name(acc)}\n"
        f"Holat: {'ON' if store.aon(acc, 'greet') else 'OFF'}\n"
        f"Kechikish: {store.ag(acc, 'greet_delay')}s | Reaksiya: {react}\n"
        f"Interval: {COOLDOWN_LBL.get(cd, cd)}\n"
        f"Kimlarga: {AUDIENCE_LBL.get(aud, aud)}\n\n"
        f"Matnlar ({len(steps)} ta):\n{lines}\n\n"
        "O'zgaruvchilar: {name}, {first_name}, {username}, {time}, {date}"
    )
    buttons = [
        [btn(f"{i + 1}. {s[:20]}", f"ge:{acc}:{i}"), btn("O'chirish", f"gd:{acc}:{i}")]
        for i, s in enumerate(steps)
    ]
    buttons += [
        [btn("+ Qator qo'shish", f"ga:{acc}"), btn(f"Kechikish: {store.ag(acc, 'greet_delay')}s", f"gt:{acc}")],
        [btn(f"Interval: {cd}", f"gc:{acc}"), btn(f"Kimlarga: {aud}", f"gud:{acc}")],
        [btn(f"Reaksiya: {react}", f"gr:{acc}"), btn("Tarixni tozalash", f"gcl:{acc}")],
        [btn("Standartga qaytarish", f"gx:{acc}"), btn("<< Orqaga", f"a:{acc}")],
    ]
    return text, buttons


def screen_afk(acc: int):
    cd = store.ag(acc, "afk_cooldown")
    text = (
        f"AFK / AVTO-JAVOB — {store.acc_name(acc)}\n"
        f"Holat: {'ON' if store.aon(acc, 'afk') else 'OFF'}\n"
        f"Takrorlanish oralig'i: {cd} soniya\n\n"
        f"Matn:\n{store.ag(acc, 'afk_text')}\n\n"
        "O'zgaruvchilar: {name}, {first_name}, {time}, {date}, {weekday}"
    )
    buttons = [
        [btn("[ON/OFF] Holatni almashtirish", f"ta:{acc}:afk")],
        [btn("Matnni o'zgartirish", f"afkt:{acc}"), btn("Oraliqni o'zgartirish", f"afkc:{acc}")],
        [btn("Yuborilganlar keshini tozalash", f"afkr:{acc}")],
        [btn("<< Orqaga", f"a:{acc}")],
    ]
    return text, buttons


def screen_kw(acc: int):
    rules = store.kw_list(acc)
    lines = []
    buttons = []
    for rid, trig, rep, mode in rules[:15]:
        m_lbl = "=" if mode == "exact" else "~"
        lines.append(f"#{rid} [{m_lbl}] '{trig}' -> '{rep[:30]}'")
        buttons.append([btn(f"O'chirish: {trig[:18]}", f"kwd:{acc}:{rid}")])
    body = "\n".join(lines) if lines else "- Hozircha qoidalar yo'q -"
    text = (
        f"KALIT SO'Z JAVOBLARI — {store.acc_name(acc)}\n"
        f"Holat: {'ON' if store.aon(acc, 'kw_reply') else 'OFF'} | Cooldown: {store.ag(acc, 'kw_cooldown')}s\n\n"
        f"{body}\n\n"
        "[~] ichida bo'lsa | [=] aynan teng bo'lsa"
    )
    buttons += [
        [btn("+ Ichida (contains)", f"kwa:{acc}:contains"), btn("+ Aynan (exact)", f"kwa:{acc}:exact")],
        [btn(f"Cooldown: {store.ag(acc, 'kw_cooldown')}s", f"kwc:{acc}"), btn("<< Orqaga", f"a:{acc}")],
    ]
    return text, buttons


def screen_skip(acc: int):
    rows = store.skip_list(acc)
    text = (
        f"CHEKLOV RO'YXATI — {store.acc_name(acc)}\n"
        f"Soni: {len(rows)} ta\n"
        + ("Olib tashlash uchun ustiga bosing:" if rows else "Ro'yxat bo'sh.")
    )
    buttons = [[btn(f"x {n} ({u})", f"su:{acc}:{u}")] for u, n in rows[:20]]
    buttons.append([btn("+ Kontakt / ID qo'shish", f"sa:{acc}"), btn("Hammasini tozalash", f"scl:{acc}")])
    buttons.append([btn("<< Orqaga", f"a:{acc}")])
    return text, buttons


def screen_sched(acc: int):
    rows = store.sched_list(acc)
    tz = fonts.get_tz(store.ag(acc, "tz"))
    lines = []
    buttons = []
    for sid, target, txt, next_ts, interval_sec, _ in rows[:15]:
        dt_s = datetime.fromtimestamp(next_ts, tz).strftime("%d.%m %H:%M")
        rep = f" (har {interval_sec}s)" if interval_sec else " (1 marta)"
        lines.append(f"#{sid} -> {target} | {dt_s}{rep}\n  {txt[:40]}")
        buttons.append([btn(f"O'chirish #{sid} ({target[:12]})", f"scd:{acc}:{sid}")])
    body = "\n".join(lines) if lines else "- Rejali xabarlar yo'q -"
    text = f"REJALI XABARLAR — {store.acc_name(acc)}\n\n{body}"
    buttons.append([btn("+ Yangi rejali xabar", f"sca:{acc}")])
    buttons.append([btn("<< Orqaga", f"a:{acc}")])
    return text, buttons


def screen_archive(acc: int):
    total, deleted = store.archive_counts(acc)
    st = store.get_stats(acc)
    text = (
        f"ARXIV — {store.acc_name(acc)}\n"
        f"Jami saqlangan xabarlar: {total}\n"
        f"O'chirilgan deb belgilangan: {deleted}\n"
        f"Tahrirlar ushlangan: {st.get('edits_caught', 0)}\n"
        f"O'chirishlar ushlangan: {st.get('deletes_caught', 0)}\n"
        f"TTL media saqlangan: {st.get('ttl_saved', 0)}"
    )
    buttons = [
        [btn("Eksport TXT", f"x:{acc}:txt"), btn("Eksport CSV", f"x:{acc}:csv"), btn("Eksport JSON", f"x:{acc}:json")],
        [btn("Arxivda qidirish", f"as:{acc}"), btn("Arxivni tozalash", f"acl:{acc}")],
        [btn("<< Orqaga", f"a:{acc}")],
    ]
    return text, buttons


def screen_clone(acc: int):
    rows = [r for r in store.all_accounts() if r[0] != acc]
    if not rows:
        return (
            f"SOZLAMANI NUSXALASH — {store.acc_name(acc)}\n\nBoshqa akkauntlar topilmadi.",
            [[btn("<< Orqaga", f"a:{acc}")]],
        )
    buttons = [[btn(f"-> {n} ga nusxalash", f"clx:{acc}:{i}")] for i, n, _ in rows]
    buttons.append([btn("<< Orqaga", f"a:{acc}")])
    return (
        f"SOZLAMANI NUSXALASH — {store.acc_name(acc)}\n\n"
        "Shrift, soat, salom, AFK, kalit so'zlar va barcha tugmalar\n"
        "tanlangan akkauntga nusxalanadi (ism matni o'zgarmaydi).",
        buttons,
    )


def render_screen(key: str):
    parts = key.split(":")
    op = parts[0]
    if op == "a":
        return screen_acc(int(parts[1]))
    if op == "c":
        return screen_clock(int(parts[1]))
    if op == "cp":
        return screen_clock_part(int(parts[1]), parts[2])
    if op == "cf":
        return screen_fonts(int(parts[1]), parts[2], int(parts[3]))
    if op == "cs":
        return screen_seps(int(parts[1]), parts[2], int(parts[3]))
    if op == "cr":
        return screen_frames(int(parts[1]), parts[2], int(parts[3]))
    if op == "tz":
        return screen_tz(int(parts[1]))
    if op == "g":
        return screen_greet(int(parts[1]))
    if op == "afk":
        return screen_afk(int(parts[1]))
    if op == "kw":
        return screen_kw(int(parts[1]))
    if op == "s":
        return screen_skip(int(parts[1]))
    if op == "sc":
        return screen_sched(int(parts[1]))
    if op == "ar":
        return screen_archive(int(parts[1]))
    if op == "cl":
        return screen_clone(int(parts[1]))
    if op == "all":
        return screen_all()
    if op == "gst":
        return screen_global_stats()
    return screen_main()


async def show(e, key: str):
    text, buttons = render_screen(key)
    try:
        await e.edit(text, buttons=buttons)
    except errors.MessageNotModifiedError:
        pass


async def show_new(e, key: str):
    text, buttons = render_screen(key)
    await e.respond(text, buttons=buttons)


async def ask(e, text: str, back: str):
    try:
        await e.edit(text, buttons=[[btn("<< Bekor qilish", back)]])
    except errors.MessageNotModifiedError:
        pass


# ========== Akkaunt qo'shish (Telefon / Keypad / 2FA / Session) ==========
def kp():
    return [
        [btn(str(n), f"k:{n}") for n in (1, 2, 3)],
        [btn(str(n), f"k:{n}") for n in (4, 5, 6)],
        [btn(str(n), f"k:{n}") for n in (7, 8, 9)],
        [btn("O'chir", "k:b"), btn("0", "k:0"), btn("OK", "k:ok")],
        [btn("Bekor qilish", "k:x")],
    ]


def kp_text() -> str:
    code = " ".join(login.get("code", "")) or "-"
    return (
        f"KIRISH: {login.get('phone')}\n"
        "Telegram yuborgan kodni tugmalar orqali yoki matn sifatida yuboring.\n"
        f"Kod: {code}"
    )


async def cancel_login():
    c = login.get("client")
    login.clear()
    if c:
        try:
            await c.disconnect()
        except Exception:
            pass


async def begin_login(phone: str, reply):
    await cancel_login()
    c = new_client()
    try:
        await c.connect()
        r = await c.send_code_request(phone)
    except Exception as ex:
        try:
            await c.disconnect()
        except Exception:
            pass
        return await reply(f"Xato: {ex}")
    login.update(
        step="code",
        client=c,
        phone=phone,
        hash=r.phone_code_hash,
        code="",
        len=getattr(r.type, "length", None),
    )
    await reply(kp_text(), buttons=kp())


async def finish_login(reply):
    c = login["client"]
    phone = login["phone"]
    me = await c.get_me()
    acc = me.id
    if acc in clients:
        await cancel_login()
        return await reply("Bu akkaunt allaqachon ulangan.")
    name = " ".join(filter(None, [me.first_name, me.last_name])) or str(acc)
    store.upsert_account(acc, phone, name, c.session.save(), now_str())
    store.ap(acc, "name_text", base_name(me.first_name))
    login.clear()
    register_client(acc, c, me)
    await reply(
        f"Ulandi: {name} (ID: {acc})\nBarcha funksiyalar o'chiq — panelda kerakligini yoqing.",
        buttons=[[btn("Akkauntni sozlash", f"a:{acc}")], [btn("Bosh menyu", "m")]],
    )


async def import_session_string(sess: str, reply):
    sess = sess.strip()
    if len(sess) < 50:
        return await reply("Session string noto'g'ri yoki juda qisqa.")
    c = new_client(sess)
    try:
        await c.connect()
        if not await c.is_user_authorized():
            await c.disconnect()
            return await reply("Bu session yaroqsiz yoki bekor qilingan.")
        me = await c.get_me()
        acc = me.id
        if acc in clients:
            await c.disconnect()
            return await reply("Bu akkaunt allaqachon ulangan.")
        name = " ".join(filter(None, [me.first_name, me.last_name])) or str(acc)
        phone = f"+{me.phone}" if me.phone else ""
        store.upsert_account(acc, phone, name, sess, now_str())
        if not store.db.execute(
            "SELECT 1 FROM acfg WHERE acc=? AND k='name_text'", (acc,)
        ).fetchone():
            store.ap(acc, "name_text", base_name(me.first_name))
        register_client(acc, c, me)
        await reply(
            f"Session orqali ulandi: {name} (ID: {acc})",
            buttons=[[btn("Akkauntni sozlash", f"a:{acc}")], [btn("Bosh menyu", "m")]],
        )
    except Exception as ex:
        try:
            await c.disconnect()
        except Exception:
            pass
        await reply(f"Session ulashda xato: {ex}")


async def try_code(code: str, reply):
    c = login.get("client")
    if not c:
        return
    try:
        await c.sign_in(login["phone"], code, phone_code_hash=login["hash"])
    except errors.SessionPasswordNeededError:
        login["step"] = "2fa"
        return await reply("Ikki bosqichli parolni (2FA) yuboring. Xabar darrov o'chiriladi:")
    except errors.PhoneCodeInvalidError:
        login["code"] = ""
        return await reply("Kod noto'g'ri. Qayta kiriting:\n\n" + kp_text(), buttons=kp())
    except (errors.PhoneCodeExpiredError, errors.PhoneCodeEmptyError):
        await cancel_login()
        return await reply("Kod eskirgan. Qaytadan boshlang: /login")
    except Exception as ex:
        await cancel_login()
        return await reply(f"Xato: {ex}\nQaytadan boshlang: /login")
    await finish_login(reply)


async def try_password(pw: str, reply):
    c = login.get("client")
    if not c:
        return
    try:
        await c.sign_in(password=pw)
    except errors.PasswordHashInvalidError:
        return await reply("Parol noto'g'ri. Qayta yuboring:")
    except Exception as ex:
        await cancel_login()
        return await reply(f"Xato: {ex}\nQaytadan boshlang: /login")
    await finish_login(reply)


async def keypad(e, x: str):
    if login.get("step") != "code":
        return await e.answer("Faol kirish jarayoni yo'q", alert=True)
    await e.answer()
    if x == "x":
        await cancel_login()
        return await show(e, "m")
    if x == "ok":
        if login["code"]:
            await try_code(login["code"], e.respond)
        return
    if x == "b":
        login["code"] = login["code"][:-1]
    elif x.isdigit() and len(login["code"]) < 8:
        login["code"] += x
    try:
        await e.edit(kp_text(), buttons=kp())
    except errors.MessageNotModifiedError:
        pass
    if login.get("len") and len(login["code"]) == login["len"]:
        await try_code(login["code"], e.respond)


# ========== Buyruqlar ==========
@bot.on(events.NewMessage(pattern=r"^/(start|panel)", func=owner))
async def cmd_start(e):
    pending.clear()
    await show_new(e, "m")


@bot.on(events.NewMessage(pattern=r"^/cancel", func=owner))
async def cmd_cancel(e):
    pending.clear()
    await cancel_login()
    await show_new(e, "m")


@bot.on(events.NewMessage(pattern=r"^/login ?(\+?\d+)?", func=owner))
async def cmd_login(e):
    phone = e.pattern_match.group(1)
    if phone:
        return await begin_login(phone if phone.startswith("+") else "+" + phone, e.respond)
    pending.clear()
    pending["kind"] = "phone"
    await e.respond("Telefon raqamini yuboring (+998...). Bekor qilish: /cancel")


@bot.on(events.NewMessage(pattern=r"^/stats", func=owner))
async def cmd_stats(e):
    await show_new(e, "gst")


@bot.on(events.NewMessage(pattern=r"^/fonts", func=owner))
async def cmd_fonts(e):
    rows = store.all_accounts()
    if not rows:
        return await e.respond(f"Jami shriftlar: {fonts.FONT_COUNT}. Avval akkaunt ulang.")
    await show_new(e, f"cf:{rows[0][0]}:n:0")


@bot.on(
    events.NewMessage(
        func=lambda e: e.sender_id == OWNER_ID
        and bool(e.message.document)
        and (e.raw_text or "").startswith("/restore")
    )
)
async def cmd_restore(e):
    try:
        fname = (e.file.name or "restore.db").lower()
        path = os.path.join(DATA_DIR, "restore_tmp" + os.path.splitext(fname)[1])
        await e.download_media(path)
        if fname.endswith(".json"):
            with open(path, "rb") as f:
                n = store.restore_from_json(f.read())
        else:
            n = store.restore_from_sqlite(path)
        if os.path.exists(path):
            os.remove(path)
        for acc, sess in store.all_account_sessions():
            if acc not in clients:
                asyncio.create_task(bring_up(acc, sess))
        await e.respond(f"Tiklandi: {n} ta akkaunt. /panel")
    except Exception as ex:
        log.exception("restore xato")
        await e.respond(f"Restore xato: {ex}")


# ========== Matn kiritish handler ==========
@bot.on(events.NewMessage(func=owner))
async def inbox(e):
    try:
        await inbox_inner(e)
    except Exception:
        log.exception("inbox xato")
        await e.respond("Xatolik yuz berdi. /panel")


async def inbox_inner(e):
    txt = (e.raw_text or "").strip()
    if txt.startswith("/"):
        return

    step = login.get("step")
    if step == "code" and re.search(r"\d", txt):
        code = re.sub(r"\D", "", txt)
        try:
            await e.delete()
        except Exception:
            pass
        return await try_code(code, e.respond)
    if step == "2fa":
        try:
            await e.delete()
        except Exception:
            pass
        return await try_password(txt, e.respond)

    kind = pending.get("kind")
    if not kind:
        return
    acc = pending.get("acc")

    if kind == "phone":
        phone = re.sub(r"[^\d+]", "", txt)
        if len(phone) < 7:
            return await e.respond("Raqam noto'g'ri. Qayta yuboring (+998...):")
        pending.clear()
        return await begin_login(phone if phone.startswith("+") else "+" + phone, e.respond)

    if kind == "session_import":
        try:
            await e.delete()
        except Exception:
            pass
        pending.clear()
        return await import_session_string(txt, e.respond)

    # Soat sozlamalari
    if kind in ("name_text", "bio_text"):
        limit = 64 if kind == "name_text" else 140
        store.ap(acc, kind, "" if txt == "-" else txt[:limit])
        pending.clear()
        last_sent.pop((acc, "n" if kind == "name_text" else "b"), None)
        await apply_now(acc, force=True)
        part = "n" if kind == "name_text" else "b"
        return await show_new(e, f"cp:{acc}:{part}")

    if kind in ("name_template", "bio_template"):
        store.ap(acc, kind, "" if txt == "-" else txt[:140])
        pending.clear()
        part = "n" if kind == "name_template" else "b"
        await apply_now(acc, force=True)
        return await show_new(e, f"cp:{acc}:{part}")

    if kind in ("name_custom_digits", "bio_custom_digits"):
        if txt == "-":
            store.ap(acc, kind, "")
        else:
            chars = list(txt.replace(" ", ""))
            if len(chars) < 10:
                return await e.respond("Kamida 10 ta belgi yuboring (0 dan 9 gacha). Bekor qilish: /cancel")
            store.ap(acc, kind, "".join(chars[:10]))
            store.ap(acc, "name_font" if kind == "name_custom_digits" else "bio_font", "custom")
        pending.clear()
        part = "n" if kind == "name_custom_digits" else "b"
        await apply_now(acc, force=True)
        return await show_new(e, f"cp:{acc}:{part}")

    if kind in ("name_font_id", "bio_font_id"):
        fid = txt.strip().lower()
        if fid not in fonts.FONT_MAP:
            return await e.respond(f"Bunday shrift ID topilmadi: {fid}. Qayta yuboring yoki /cancel")
        store.ap(acc, "name_font" if kind == "name_font_id" else "bio_font", fid)
        pending.clear()
        part = "n" if kind == "name_font_id" else "b"
        await apply_now(acc, force=True)
        return await show_new(e, f"cp:{acc}:{part}")

    if kind == "tz":
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(txt)
        except Exception:
            return await e.respond("Noto'g'ri IANA zona (masalan: Asia/Tashkent, Europe/Moscow, UTC):")
        store.ap(acc, "tz", txt)
        pending.clear()
        await apply_now(acc, force=True)
        return await show_new(e, f"c:{acc}")

    # Salomlashish
    if kind in ("g_add", "g_edit"):
        steps = store.gsteps(acc)
        if kind == "g_add":
            steps.append(txt)
        elif pending["idx"] < len(steps):
            steps[pending["idx"]] = txt
        store.ap(acc, "greet_steps", json.dumps(steps, ensure_ascii=False))
        pending.clear()
        return await show_new(e, f"g:{acc}")

    if kind == "g_delay":
        try:
            v = min(max(float(txt.replace(",", ".")), 0.3), 30.0)
        except ValueError:
            return await e.respond("Raqam yuboring (masalan 1.5):")
        store.ap(acc, "greet_delay", str(v))
        pending.clear()
        return await show_new(e, f"g:{acc}")

    if kind == "g_react":
        store.ap(acc, "greet_react", "" if txt == "-" else txt[:8])
        pending.clear()
        return await show_new(e, f"g:{acc}")

    # AFK
    if kind == "afk_text":
        store.ap(acc, "afk_text", txt[:600])
        store.clear_afk_log(acc)
        pending.clear()
        return await show_new(e, f"afk:{acc}")

    if kind == "afk_cooldown":
        try:
            sec = parse_interval(txt)
        except ValueError as ex:
            return await e.respond(f"{ex}")
        store.ap(acc, "afk_cooldown", str(sec))
        pending.clear()
        return await show_new(e, f"afk:{acc}")

    # Kalit so'zlar
    if kind == "kw_trigger":
        pending.update(kind="kw_reply_txt", trigger=txt)
        return await e.respond(f"Kalit so'z: '{txt}'\nEndi javob matnini yuboring:")

    if kind == "kw_reply_txt":
        store.kw_add(acc, pending["trigger"], txt, pending["mode"])
        pending.clear()
        return await show_new(e, f"kw:{acc}")

    if kind == "kw_cooldown":
        try:
            sec = parse_interval(txt)
        except ValueError as ex:
            return await e.respond(f"{ex}")
        store.ap(acc, "kw_cooldown", str(sec))
        pending.clear()
        return await show_new(e, f"kw:{acc}")

    # Skip ro'yxat
    if kind == "skip":
        c = e.message.contact
        if c:
            uid = c.user_id
            name = " ".join(filter(None, [c.first_name, c.last_name])) or str(uid)
        elif txt.lstrip("-").isdigit():
            uid, name = int(txt), txt
        else:
            return await e.respond("Kontakt yoki foydalanuvchi ID yuboring.")
        if not uid:
            return await e.respond("Bu kontakt Telegramda topilmadi.")
        store.skip_toggle(acc, uid, name)
        pending.clear()
        return await show_new(e, f"s:{acc}")

    # Arxiv qidirish
    if kind == "arch_search":
        rows = store.search_msgs(acc, txt, limit=25)
        pending.clear()
        if not rows:
            await e.respond(f"'{txt}' bo'yicha hech narsa topilmadi.")
        else:
            lines = [f"QIDIRUV NATIJASI ({len(rows)} ta):"]
            for dt_s, nm, o, body, dl in rows:
                who = "MEN" if o else nm
                tag = " [OCHIRILGAN]" if dl else ""
                lines.append(f"[{dt_s}] {who}{tag}: {body[:120]}")
            await e.respond("\n".join(lines)[:4000])
        return await show_new(e, f"ar:{acc}")

    # Rejali xabar (3 bosqich)
    if kind == "sched_target":
        pending.update(kind="sched_text", target=txt)
        return await e.respond("Yuboriladigan xabar matnini kiriting:")

    if kind == "sched_text":
        pending.update(kind="sched_when", text=txt)
        return await e.respond(
            "Qachon yuborilsin?\n"
            "Misollar: 10m, 2h, 1d, 30s yoki soat (masalan 18:30)"
        )

    if kind == "sched_when":
        tz = fonts.get_tz(store.ag(acc, "tz"))
        try:
            next_ts = parse_delay_or_time(txt, tz)
        except ValueError as ex:
            return await e.respond(f"Noto'g'ri vaqt: {ex}")
        pending.update(kind="sched_repeat", next_ts=next_ts)
        return await e.respond(
            "Takrorlanish oralig'i? (1 marta yuborish uchun 0)\n"
            "Misollar: 0, 1h, 6h, 1d"
        )

    if kind == "sched_repeat":
        try:
            iv = parse_interval(txt)
        except ValueError as ex:
            return await e.respond(f"Noto'g'ri format: {ex}")
        store.sched_add(acc, pending["target"], pending["text"], pending["next_ts"], iv)
        pending.clear()
        return await show_new(e, f"sc:{acc}")


# ========== Callback handler ==========
@bot.on(events.CallbackQuery(func=lambda e: e.sender_id == OWNER_ID))
async def cb(e):
    try:
        await cb_inner(e)
    except Exception:
        log.exception("callback xato")
        try:
            await e.respond("Xatolik yuz berdi. /panel")
        except Exception:
            pass


async def cb_inner(e):
    d = e.data.decode("utf-8").split(":")
    op = d[0]
    if op == "k":
        return await keypad(e, d[1])
    await e.answer()
    pending.clear()

    acc = int(d[1]) if len(d) > 1 and d[1].lstrip("-").isdigit() else None

    if op in ("m", "all", "gst"):
        return await show(e, op)

    if op == "a":
        if d[1] == "add":
            pending["kind"] = "phone"
            return await ask(e, "Telefon raqamini yuboring (+998...):", "m")
        if d[1] == "sess":
            pending["kind"] = "session_import"
            return await ask(
                e,
                "Telethon StringSession yuboring (xabar darrov o'chiriladi):",
                "m",
            )
        return await show(e, f"a:{acc}")

    if op in ("c", "g", "afk", "kw", "s", "sc", "ar", "cl"):
        return await show(e, f"{op}:{acc}")

    if op == "cp":
        return await show(e, f"cp:{acc}:{d[2]}")

    # Barcha akkauntlar amallari
    if op == "al":
        act = d[1]
        rows = store.all_accounts()
        if act == "resume":
            for i, _, _ in rows:
                store.ap(i, "paused", "0")
            await e.respond(f"Davom ettirildi: {len(rows)} ta akkaunt.")
        elif act == "pause":
            for i, _, _ in rows:
                store.ap(i, "paused", "1")
            await e.respond(f"Pauza qilindi: {len(rows)} ta akkaunt.")
        elif act == "clock":
            await asyncio.gather(*(apply_now(i, force=True) for i, _, _ in rows), return_exceptions=True)
            await e.respond("Barcha akkauntlarda soat yangilandi.")
        return await show(e, "all")

    # Toggle
    if op == "t":
        k = d[2]
        if k not in LABELS:
            return
        turn_on = not store.aon(acc, k)
        store.ap(acc, k, "1" if turn_on else "0")
        # Mutually exclusive online/offline
        if k == "hide_online" and turn_on:
            store.ap(acc, "always_online", "0")
            await go_presence(acc, offline=True)
        elif k == "always_online" and turn_on:
            store.ap(acc, "hide_online", "0")
            await go_presence(acc, offline=False)
        elif k in ("name_clock", "bio"):
            if turn_on:
                last_sent.pop((acc, "n" if k == "name_clock" else "b"), None)
                await apply_now(acc, force=True)
            else:
                await restore_profile(acc, "name" if k == "name_clock" else "bio")
        return await show(e, f"a:{acc}")

    if op == "ta":
        k = d[2]
        store.ap(acc, k, "0" if store.aon(acc, k) else "1")
        return await show(e, f"{k}:{acc}")

    # Pauza / Qayta ulash
    if op == "ps":
        new_val = "0" if store.aon(acc, "paused") else "1"
        store.ap(acc, "paused", new_val)
        return await show(e, f"a:{acc}")

    if op == "rc":
        t0 = time.perf_counter()
        ok, msg = await reconnect_acc(acc)
        ms = (time.perf_counter() - t0) * 1000
        await e.respond(f"{store.acc_name(acc)}: {msg} ({ms:.0f} ms)")
        return await show(e, f"a:{acc}")

    # Soat ichki sozlamalari
    if op == "ct":
        part = d[2]
        k = "name_clock" if part == "n" else "bio"
        turn_on = not store.aon(acc, k)
        store.ap(acc, k, "1" if turn_on else "0")
        if turn_on:
            last_sent.pop((acc, part), None)
            await apply_now(acc, force=True)
        else:
            await restore_profile(acc, "name" if part == "n" else "bio")
        return await show(e, f"cp:{acc}:{part}")

    if op == "cu":
        await apply_now(acc, force=True)
        return await show(e, f"c:{acc}")

    if op == "cf":
        return await show(e, f"cf:{acc}:{d[2]}:{d[3]}")

    if op == "cfs":
        part, fid = d[2], d[3]
        p = "name" if part == "n" else "bio"
        if fid in fonts.FONT_MAP:
            store.ap(acc, f"{p}_font", fid)
            await apply_now(acc, force=True)
        return await show(e, f"cp:{acc}:{part}")

    if op == "cs":
        return await show(e, f"cs:{acc}:{d[2]}:{d[3]}")

    if op == "css":
        part, sid = d[2], d[3]
        p = "name" if part == "n" else "bio"
        if sid in fonts.SEP_MAP:
            store.ap(acc, f"{p}_sep", sid)
            await apply_now(acc, force=True)
        return await show(e, f"cp:{acc}:{part}")

    if op == "cr":
        return await show(e, f"cr:{acc}:{d[2]}:{d[3]}")

    if op == "crs":
        part, fid = d[2], d[3]
        p = "name" if part == "n" else "bio"
        if fid in fonts.FRAME_MAP:
            store.ap(acc, f"{p}_frame", fid)
            await apply_now(acc, force=True)
        return await show(e, f"cp:{acc}:{part}")

    if op == "cfm":
        part = d[2]
        p = "name" if part == "n" else "bio"
        store.ap(acc, f"{p}_fmt", FMT_NEXT[store.ag(acc, f"{p}_fmt")])
        await apply_now(acc, force=True)
        return await show(e, f"cp:{acc}:{part}")

    if op == "cm":
        part = d[2]
        p = "name" if part == "n" else "bio"
        store.ap(acc, f"{p}_mode", MODE_NEXT[store.ag(acc, f"{p}_mode")])
        await apply_now(acc, force=True)
        return await show(e, f"cp:{acc}:{part}")

    if op == "ccl":
        part = d[2]
        p = "name" if part == "n" else "bio"
        store.ap(acc, f"{p}_template", "")
        await apply_now(acc, force=True)
        return await show(e, f"cp:{acc}:{part}")

    if op == "tz":
        return await show(e, f"tz:{acc}")

    if op == "tzs":
        tz_id = ":".join(d[2:])
        store.ap(acc, "tz", tz_id)
        await apply_now(acc, force=True)
        return await show(e, f"c:{acc}")

    if op == "ce":
        field = d[2]
        pending.update(kind=field, acc=acc)
        back = f"c:{acc}"
        if field.startswith("name_"):
            back = f"cp:{acc}:n"
        elif field.startswith("bio_"):
            back = f"cp:{acc}:b"
        prompts = {
            "name_text": "Yangi ism matnini yuboring (soatsiz, tozalash uchun -):",
            "bio_text": "Yangi bio matnini yuboring (soatsiz, tozalash uchun -):",
            "name_template": "Ism shablonini yuboring.\nO'zgaruvchilar: {time}, {text}, {date}, {day}, {weekday}, {ampm}\nTozalash uchun -:",
            "bio_template": "Bio shablonini yuboring.\nO'zgaruvchilar: {time}, {text}, {date}, {day}, {weekday}, {ampm}\nTozalash uchun -:",
            "name_custom_digits": "0 dan 9 gacha 10 ta belgi yuboring (masalan: 0123456789 o'rniga o'z belgilaringiz).\nTozalash uchun -:",
            "bio_custom_digits": "0 dan 9 gacha 10 ta belgi yuboring.\nTozalash uchun -:",
            "name_font_id": f"Shrift ID sini yuboring (jami {fonts.FONT_COUNT} ta, masalan: segmented, bold, arabic, persian, roman):",
            "bio_font_id": f"Shrift ID sini yuboring (jami {fonts.FONT_COUNT} ta, masalan: segmented, bold, arabic, persian, roman):",
            "tz": "IANA vaqt mintaqasini yuboring (masalan: Asia/Tashkent, Europe/Moscow, UTC):",
        }
        return await ask(e, prompts.get(field, "Qiymat yuboring:"), back)

    # Salomlashish
    if op == "ga":
        pending.update(kind="g_add", acc=acc)
        return await ask(e, "Yangi salom matnini yuboring:", f"g:{acc}")
    if op == "ge":
        idx = int(d[2])
        steps = store.gsteps(acc)
        cur = steps[idx] if idx < len(steps) else ""
        pending.update(kind="g_edit", acc=acc, idx=idx)
        return await ask(e, f"{idx + 1}-matn hozir:\n{cur}\n\nYangisini yuboring:", f"g:{acc}")
    if op == "gd":
        steps = store.gsteps(acc)
        idx = int(d[2])
        if idx < len(steps):
            steps.pop(idx)
            store.ap(acc, "greet_steps", json.dumps(steps, ensure_ascii=False))
        return await show(e, f"g:{acc}")
    if op == "gt":
        pending.update(kind="g_delay", acc=acc)
        return await ask(e, "Matnlar orasidagi kechikish (soniya, masalan 1.5):", f"g:{acc}")
    if op == "gr":
        pending.update(kind="g_react", acc=acc)
        return await ask(e, "Reaksiya belgisini yuboring (o'chirish uchun -):", f"g:{acc}")
    if op == "gc":
        cur = store.ag(acc, "greet_cooldown")
        idx = (COOLDOWN_ORDER.index(cur) + 1) % len(COOLDOWN_ORDER) if cur in COOLDOWN_ORDER else 0
        store.ap(acc, "greet_cooldown", COOLDOWN_ORDER[idx])
        return await show(e, f"g:{acc}")
    if op == "gud":
        store.ap(acc, "greet_audience", AUDIENCE_NEXT.get(store.ag(acc, "greet_audience"), "all"))
        return await show(e, f"g:{acc}")
    if op == "gcl":
        store.clear_greeted(acc)
        await e.respond("Salomlashish tarixi tozalandi.")
        return await show(e, f"g:{acc}")
    if op == "gx":
        store.adel(acc, ["greet_steps", "greet_delay", "greet_react", "greet_cooldown", "greet_audience"])
        return await show(e, f"g:{acc}")

    # AFK
    if op == "afkt":
        pending.update(kind="afk_text", acc=acc)
        return await ask(e, "Yangi AFK matnini yuboring:", f"afk:{acc}")
    if op == "afkc":
        pending.update(kind="afk_cooldown", acc=acc)
        return await ask(e, "AFK takrorlanish oralig'ini yuboring (masalan: 10m, 1h, 3600, 0):", f"afk:{acc}")
    if op == "afkr":
        store.clear_afk_log(acc)
        await e.respond("AFK kesh tozalandi.")
        return await show(e, f"afk:{acc}")

    # Kalit so'z javoblari
    if op == "kwa":
        mode = d[2]
        pending.update(kind="kw_trigger", acc=acc, mode=mode)
        return await ask(e, f"Yangi kalit so'zni yuboring ({mode}):", f"kw:{acc}")
    if op == "kwd":
        store.kw_delete(acc, int(d[2]))
        return await show(e, f"kw:{acc}")
    if op == "kwc":
        pending.update(kind="kw_cooldown", acc=acc)
        return await ask(e, "Kalit so'z cooldown oralig'ini yuboring (masalan: 30s, 5m, 0):", f"kw:{acc}")

    # Skip list
    if op == "sa":
        pending.update(kind="skip", acc=acc)
        return await ask(
            e,
            "Kontakt yuboring yoki foydalanuvchi ID yozing.\nRo'yxatda bor bo'lsa — olib tashlanadi.",
            f"s:{acc}",
        )
    if op == "su":
        store.skip_remove(acc, int(d[2]))
        return await show(e, f"s:{acc}")
    if op == "scl":
        store.skip_clear(acc)
        return await show(e, f"s:{acc}")

    # Rejali xabarlar
    if op == "sca":
        pending.update(kind="sched_target", acc=acc)
        return await ask(
            e,
            "Kimga yuborilsin? (me / @username / chat ID):",
            f"sc:{acc}",
        )
    if op == "scd":
        store.sched_delete(acc, int(d[2]))
        return await show(e, f"sc:{acc}")

    # Arxiv
    if op == "x":
        fmt = d[2] if len(d) > 2 else "txt"
        buf = store.export_archive_bytes(acc, fmt)
        if not buf:
            return await e.respond("Arxiv bo'sh.")
        return await bot.send_file(OWNER_ID, buf, caption=f"Arxiv ({fmt.upper()}) — {store.acc_name(acc)}")
    if op == "as":
        pending.update(kind="arch_search", acc=acc)
        return await ask(e, "Qidirish uchun so'z yoki ism yuboring:", f"ar:{acc}")
    if op == "acl":
        n = store.clear_archive(acc)
        await e.respond(f"Arxiv tozalandi: {n} ta xabar o'chirildi.")
        return await show(e, f"ar:{acc}")

    # Sozlamalarni nusxalash
    if op == "clx":
        dst = int(d[2])
        copied = store.clone_config(acc, dst)
        last_sent.pop((dst, "n"), None)
        last_sent.pop((dst, "b"), None)
        await apply_now(dst, force=True)
        await e.respond(f"Nusxalandi: {copied} ta sozlama -> {store.acc_name(dst)}")
        return await show(e, f"a:{dst}")

    # Session olish
    if op == "ss":
        c = clients.get(acc)
        sess = c.session.save() if c else store.acc_session(acc)
        m = await e.respond(
            f"SESSION — {store.acc_name(acc)} ({DEVICE})\n\n`{sess}`\n\n"
            "Diqqat: bu akkauntga to'liq kirish beradi. 60 soniyadan keyin o'chiriladi."
        )
        asyncio.create_task(delete_later(m, 60))
        return

    # O'chirish
    if op == "d":
        try:
            await e.edit(
                f"{store.acc_name(acc)} akkauntini o'chirasizmi?",
                buttons=[
                    [btn("Ha (sessiya Telegramda qoladi)", f"dy:{acc}:0")],
                    [btn("Ha + Telegramdan ham chiqarish", f"dy:{acc}:1")],
                    [btn("Yo'q, bekor qilish", f"a:{acc}")],
                ],
            )
        except errors.MessageNotModifiedError:
            pass
        return
    if op == "dy":
        if store.aon(acc, "name_clock"):
            await restore_profile(acc, "name")
        if store.aon(acc, "bio"):
            await restore_profile(acc, "bio")
        c = clients.get(acc)
        if d[2] == "1" and c:
            try:
                await c.log_out()
            except Exception as ex:
                log.warning("logout xato: %s", ex)
        await deactivate(acc)
        store.delete_account_data(acc)
        return await show(e, "m")

    # Backup
    if op == "bk":
        if d[1] == "js":
            buf = store.make_json_backup()
            return await bot.send_file(
                OWNER_ID,
                buf,
                caption="JSON Backup. Tiklash: shu faylni /restore sarlavhasi bilan yuboring.",
            )
        path = store.make_backup()
        await bot.send_file(
            OWNER_ID,
            path,
            caption="SQLite Backup. Tiklash: shu faylni /restore sarlavhasi bilan yuboring.",
        )
        if os.path.exists(path):
            os.remove(path)
        return


# ========== Render Web Server (UptimeRobot ready) ==========
async def web_server():
    async def ok_plain(request):
        return web.Response(text="ok", content_type="text/plain")

    async def ping_plain(request):
        return web.Response(text="pong", content_type="text/plain")

    async def health_json(request):
        rows = store.all_accounts()
        online = sum(
            1 for i, _, _ in rows
            if i in clients and clients[i].is_connected() and not meta.get(i, {}).get("dead")
        )
        return web.json_response(
            {
                "status": "ok",
                "uptime_sec": int(time.time() - START_TIME),
                "bot_connected": bool(bot.is_connected()),
                "accounts_total": len(rows),
                "accounts_connected": online,
                "fonts_count": fonts.FONT_COUNT,
                "time": now_str(),
            }
        )

    app = web.Application()
    app.router.add_get("/", ok_plain)
    app.router.add_get("/ping", ping_plain)
    app.router.add_get("/health", health_json)
    app.router.add_get("/status", health_json)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("Web server ishga tushdi: 0.0.0.0:%s", PORT)


async def keepalive():
    if not SELF_URL:
        return
    while True:
        await asyncio.sleep(420)
        try:
            async with ClientSession() as s:
                async with s.get(f"{SELF_URL}/health", timeout=20):
                    pass
        except Exception:
            pass


async def ensure_bot():
    first = True
    while True:
        try:
            if not bot.is_connected():
                await bot.start(bot_token=BOT_TOKEN)
                log.info("Boshqaruv boti ulandi")
                if first:
                    first = False
                    try:
                        await bot.send_message(
                            OWNER_ID,
                            f"Bot ishga tushdi. Shriftlar: {fonts.FONT_COUNT} ta. Panel: /panel",
                        )
                    except Exception:
                        log.exception("Start xabari yuborilmadi")
        except Exception:
            log.exception("Bot ulanishda xato")
            await asyncio.sleep(10)
            continue
        await asyncio.sleep(30)


async def main():
    await web_server()
    asyncio.create_task(ensure_bot())
    asyncio.create_task(keepalive())
    await import_env()
    for acc, sess in store.all_account_sessions():
        asyncio.create_task(bring_up(acc, sess))
    asyncio.create_task(clock_loop())
    asyncio.create_task(presence_loop())
    asyncio.create_task(scheduler_loop())
    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    loop.run_until_complete(main())
