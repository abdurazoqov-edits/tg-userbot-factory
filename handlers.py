"""
Har bir ulangan akkaunt uchun mustaqil ishlovchi Telethon event handlerlar.
Hamma xabarlar va dot-buyruqlar stiker va emojisiz, toza matn ko'rinishida.
"""

import ast
import asyncio
import base64
import io
import logging
import operator
import time
from datetime import datetime
from typing import Callable, Dict

from telethon import errors, events
from telethon.tl.functions.account import UpdateStatusRequest
from telethon.tl.functions.messages import SendReactionRequest
from telethon.tl.types import (
    MessageMediaContact,
    MessageMediaDocument,
    MessageMediaGeo,
    MessageMediaGeoLive,
    MessageMediaPhoto,
    MessageMediaPoll,
    ReactionEmoji,
)

from config import OWNER_ID, WEEKDAYS_UZ
import db as store
import fonts

log = logging.getLogger("userbot.handlers")

# Runtime callbacklar bot.py tomonidan bog'lanadi
_notify_fn = None
_clients_ref: Dict = {}
_apply_clock_fn = None


def bind(notify_fn: Callable, clients_ref: Dict, apply_clock_fn: Callable):
    global _notify_fn, _clients_ref, _apply_clock_fn
    _notify_fn = notify_fn
    _clients_ref = clients_ref
    _apply_clock_fn = apply_clock_fn


async def _notify(text: str, **kw):
    if _notify_fn:
        await _notify_fn(text, **kw)


def _cut(t: str, n: int = 1600) -> str:
    t = t or ""
    return t if len(t) <= n else t[:n] + "..."


def _sender_name(s) -> str:
    if not s:
        return "?"
    full = " ".join(filter(None, [getattr(s, "first_name", ""), getattr(s, "last_name", "")])).strip()
    if full:
        return full
    title = getattr(s, "title", "")
    if title:
        return title
    return str(getattr(s, "id", "?"))


def _sender_tag(s, uid) -> str:
    name = _sender_name(s)
    un = getattr(s, "username", None)
    if un:
        return f"{name} (@{un}, ID: {uid})"
    return f"{name} (ID: {uid})"


def _media_label(msg) -> str:
    m = getattr(msg, "media", None)
    if not m:
        return ""
    if isinstance(m, MessageMediaPhoto):
        ttl = getattr(m, "ttl_seconds", None)
        return f"bir martalik rasm ({ttl}s)" if ttl else "rasm"
    if isinstance(m, MessageMediaDocument):
        ttl = getattr(m, "ttl_seconds", None)
        base = "fayl"
        if getattr(msg, "voice", False):
            base = "ovozli xabar"
        elif getattr(msg, "video_note", False):
            base = "dumaloq video"
        elif getattr(msg, "gif", False):
            base = "gif"
        elif getattr(msg, "sticker", False):
            base = "stiker"
        elif getattr(msg, "video", False):
            base = "video"
        elif getattr(msg, "audio", False):
            base = "audio"
        return f"bir martalik {base} ({ttl}s)" if ttl else base
    if isinstance(m, MessageMediaContact):
        return "kontakt"
    if isinstance(m, (MessageMediaGeo, MessageMediaGeoLive)):
        return "joylashuv"
    if isinstance(m, MessageMediaPoll):
        return "so'rovnoma"
    return "media"


def _render_vars(template: str, acc: int, sender=None, uid=None) -> str:
    tz = fonts.get_tz(store.ag(acc, "tz"))
    dt = datetime.now(tz)
    first = getattr(sender, "first_name", "") if sender else ""
    full = _sender_name(sender) if sender else ""
    un = f"@{sender.username}" if (sender and getattr(sender, "username", None)) else ""
    return (
        template
        .replace("{time}", dt.strftime("%H:%M"))
        .replace("{date}", dt.strftime("%d.%m.%Y"))
        .replace("{weekday}", WEEKDAYS_UZ[dt.weekday()])
        .replace("{name}", full or "do'st")
        .replace("{first_name}", first or full or "do'st")
        .replace("{username}", un)
        .replace("{id}", str(uid or ""))
    )


def _should_track_chat(acc: int, e) -> bool:
    if e.is_private:
        return True
    if store.aon(acc, "group_track") and (e.is_group or e.is_channel):
        return bool(e.is_group)
    return False


async def _go_offline(acc: int):
    c = _clients_ref.get(acc)
    if c and store.aon(acc, "hide_online") and not store.aon(acc, "always_online"):
        try:
            await c(UpdateStatusRequest(offline=True))
        except Exception:
            pass


# ========== Xavfsiz kalkulyator (AST) ==========
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval(expr: str):
    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            if isinstance(node.op, ast.Pow):
                right = _eval(node.right)
                if abs(right) > 1000:
                    raise ValueError("daraja juda katta")
                return _OPS[type(node.op)](_eval(node.left), right)
            return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](_eval(node.operand))
        raise ValueError("ruxsat etilmagan ifoda")
    tree = ast.parse(expr, mode="eval")
    return _eval(tree)


# ========== 1. Xabarlarni arxivlash ==========
async def h_save(acc: int, e):
    if store.aon(acc, "paused"):
        return
    need = (
        store.aon(acc, "archive")
        or store.aon(acc, "edits")
        or store.aon(acc, "deletes")
        or store.aon(acc, "track_outgoing_del")
    )
    if not need or not _should_track_chat(acc, e):
        return
    if e.chat_id == acc or e.sender_id == 777000:
        return
    s = await e.get_sender()
    if not s or getattr(s, "bot", False):
        return
    tz = fonts.get_tz(store.ag(acc, "tz"))
    media_lbl = _media_label(e.message)
    text = e.raw_text or (f"[{media_lbl}]" if media_lbl else "")
    name = _sender_name(s)
    dt_str = e.date.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
    store.save_msg(
        acc, e.id, e.chat_id, e.sender_id or 0, name,
        int(bool(e.out)), text, media_lbl, dt_str, int(bool(e.is_group))
    )


# ========== 2. Bir martalik (TTL) media saqlash ==========
async def h_ttl_media(acc: int, e):
    if store.aon(acc, "paused") or not store.aon(acc, "ttl_save"):
        return
    if not e.is_private or e.out or e.chat_id == acc or e.sender_id == 777000:
        return
    m = getattr(e.message, "media", None)
    ttl = getattr(m, "ttl_seconds", None) if m else None
    if not ttl:
        return
    s = await e.get_sender()
    tag = _sender_tag(s, e.sender_id)
    media_lbl = _media_label(e.message)
    try:
        buf = io.BytesIO()
        await e.client.download_media(e.message, file=buf)
        buf.seek(0)
        ext = "jpg" if isinstance(m, MessageMediaPhoto) else "mp4"
        buf.name = f"ttl_{acc}_{e.id}.{ext}"
        cap = (
            f"[TTL MEDIA SAQLANDI]\n"
            f"Akkaunt: {store.acc_name(acc)}\n"
            f"Kimdan: {tag}\n"
            f"Tur: {media_lbl}\n"
            f"Izoh: {e.raw_text or '-'}"
        )
        await _notify(cap, file=buf)
        store.inc_stat(acc, "ttl_saved")
    except Exception as ex:
        log.warning("ttl saqlash xato (%s): %s", acc, ex)


# ========== 3. O'zim birinchi yozganimni belgilash ==========
async def h_mine(acc: int, e):
    if store.aon(acc, "paused"):
        return
    if e.is_private and e.chat_id != acc:
        store.mark_greeted(acc, e.chat_id)


# ========== 4. Avto o'qish ==========
async def h_autoread(acc: int, e):
    if store.aon(acc, "paused") or not store.aon(acc, "auto_read"):
        return
    if not e.is_private or e.chat_id == acc or e.sender_id == 777000:
        return
    uid = e.sender_id
    if not uid or store.is_skipped(acc, uid):
        return
    s = await e.get_sender()
    if not s or getattr(s, "bot", False):
        return
    try:
        delay = float(store.ag(acc, "auto_read_delay") or "0")
    except ValueError:
        delay = 0.0
    if delay > 0:
        await asyncio.sleep(min(delay, 30.0))
    try:
        await e.client.send_read_acknowledge(e.chat_id, max_id=e.id)
    except Exception:
        pass


# ========== 5. Salomlashish (animatsiyali edit zanjiri) ==========
async def h_greet(acc: int, e):
    if store.aon(acc, "paused") or not store.aon(acc, "greet"):
        return
    uid = e.sender_id
    if not uid or uid in (777000, OWNER_ID, acc) or uid in _clients_ref:
        return
    s = await e.get_sender()
    if not s or getattr(s, "bot", False):
        return
    audience = store.ag(acc, "greet_audience")
    is_contact = bool(getattr(s, "contact", False))
    if audience == "non_contacts" and is_contact:
        return
    if audience == "contacts" and not is_contact:
        return
    tz = fonts.get_tz(store.ag(acc, "tz"))
    if store.is_skipped(acc, uid) or store.greeted_recently(acc, uid, tz):
        return
    steps = store.gsteps(acc)
    if not steps:
        return
    store.mark_greeted(acc, uid)
    emo = store.ag(acc, "greet_react").strip()
    if emo:
        try:
            await e.client(
                SendReactionRequest(
                    peer=e.chat_id,
                    msg_id=e.id,
                    reaction=[ReactionEmoji(emoticon=emo)],
                )
            )
        except Exception as ex:
            log.warning("reaksiya xato (%s): %s", acc, ex)
    rendered = [_render_vars(t, acc, s, uid) for t in steps]
    m = await e.respond(rendered[0])
    try:
        delay = max(0.3, min(float(store.ag(acc, "greet_delay") or "1.5"), 30.0))
    except ValueError:
        delay = 1.5
    for t in rendered[1:]:
        await asyncio.sleep(delay)
        try:
            await m.edit(t)
        except errors.MessageNotModifiedError:
            pass
        except Exception:
            break
    store.inc_stat(acc, "greetings")
    await _go_offline(acc)


# ========== 6. AFK / Avto-javob ==========
async def h_afk(acc: int, e):
    if store.aon(acc, "paused") or not store.aon(acc, "afk"):
        return
    uid = e.sender_id
    if not uid or uid in (777000, OWNER_ID, acc) or uid in _clients_ref:
        return
    if store.is_skipped(acc, uid) or store.afk_recently(acc, uid):
        return
    s = await e.get_sender()
    if not s or getattr(s, "bot", False):
        return
    txt = store.ag(acc, "afk_text").strip()
    if not txt:
        return
    store.mark_afk(acc, uid)
    await e.reply(_render_vars(txt, acc, s, uid))
    store.inc_stat(acc, "afk_replies")
    await _go_offline(acc)


# ========== 7. Kalit so'z javoblari ==========
async def h_kw_reply(acc: int, e):
    if store.aon(acc, "paused") or not store.aon(acc, "kw_reply"):
        return
    if not e.is_private or e.out:
        return
    uid = e.sender_id
    if not uid or uid in (777000, acc) or uid in _clients_ref or store.is_skipped(acc, uid):
        return
    raw = (e.raw_text or "").strip()
    if not raw:
        return
    rules = store.kw_list(acc)
    if not rules:
        return
    low = raw.lower()
    s = await e.get_sender()
    if not s or getattr(s, "bot", False):
        return
    for rid, trig, reply_tpl, mode in rules:
        tl = trig.lower()
        matched = (low == tl) if mode == "exact" else (tl in low)
        if matched and not store.kw_recently(acc, uid, rid):
            store.mark_kw(acc, uid, rid)
            await e.reply(_render_vars(reply_tpl, acc, s, uid))
            store.inc_stat(acc, "kw_replies")
            await _go_offline(acc)
            break


# ========== 8. Tahrir kuzatuv ==========
async def h_edit(acc: int, e):
    if store.aon(acc, "paused") or not _should_track_chat(acc, e):
        return
    if e.out:
        return
    r = store.db.execute(
        "SELECT text, name, media, is_group FROM msgs WHERE acc=? AND id=? AND chat=? AND out=0",
        (acc, e.id, e.chat_id),
    ).fetchone()
    if not r:
        return
    old_text, name, old_media, is_grp = r
    media_lbl = _media_label(e.message)
    new_text = e.raw_text or (f"[{media_lbl}]" if media_lbl else "")
    if store.aon(acc, "edits") and old_text != new_text:
        scope = "Guruh" if is_grp else "Shaxsiy"
        tz = fonts.get_tz(store.ag(acc, "tz"))
        ts = datetime.now(tz).strftime("%H:%M:%S")
        await _notify(
            f"[TAHRIR | {scope}] {store.acc_name(acc)}\n"
            f"Kim: {name} (Chat ID: {e.chat_id})\n"
            f"Vaqt: {ts}\n\n"
            f"Asl matn:\n{_cut(old_text)}\n\n"
            f"Yangi matn:\n{_cut(new_text)}"
        )
        store.inc_stat(acc, "edits_caught")
    store.db.execute(
        "UPDATE msgs SET text=?, media=? WHERE acc=? AND id=? AND chat=?",
        (new_text, media_lbl or old_media, acc, e.id, e.chat_id),
    )
    store.db.commit()


# ========== 9. O'chirish kuzatuv ==========
async def h_del(acc: int, e):
    if store.aon(acc, "paused"):
        return
    track_in = store.aon(acc, "deletes")
    track_out = store.aon(acc, "track_outgoing_del")
    if not (track_in or track_out):
        return
    for mid in e.deleted_ids:
        q = (
            "SELECT text, name, chat, sender, out, date, media, is_group "
            "FROM msgs WHERE acc=? AND id=? AND deleted=0"
        )
        args = [acc, mid]
        if e.chat_id:
            q += " AND chat=?"
            args.append(e.chat_id)
        r = store.db.execute(q, args).fetchone()
        if not r:
            continue
        text, name, chat_id, sender_id, is_out, dt_str, media_lbl, is_grp = r
        should_send = (track_out if is_out else track_in)
        if should_send:
            scope = "Guruh" if is_grp else "Shaxsiy"
            who = "O'Z XABARI" if is_out else f"{name} (ID: {sender_id})"
            md_info = f"\nMedia: {media_lbl}" if media_lbl else ""
            await _notify(
                f"[O'CHIRILDI | {scope}] {store.acc_name(acc)}\n"
                f"Kim: {who}\n"
                f"Chat ID: {chat_id}\n"
                f"Yuborilgan vaqt: {dt_str}{md_info}\n\n"
                f"Matn:\n{_cut(text)}"
            )
            store.inc_stat(acc, "deletes_caught")
        store.db.execute(
            "UPDATE msgs SET deleted=1 WHERE acc=? AND id=? AND chat=?",
            (acc, mid, chat_id),
        )
    store.db.commit()


# ========== 10. Dot-buyruqlar (faqat o'z akkauntidan) ==========
async def h_dot_cmd(acc: int, e):
    if store.aon(acc, "paused") or not store.aon(acc, "dot_cmds"):
        return
    txt = (e.raw_text or "").strip()
    if not txt.startswith(".") or len(txt) < 2:
        return
    parts = txt.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == ".help":
        await e.edit(
            "USERBOT BUYRUQLARI\n"
            ".ping — tezlikni tekshirish\n"
            ".id — chat va foydalanuvchi ID\n"
            ".info — foydalanuvchi haqida\n"
            ".clock — hozirgi soat ko'rinishi\n"
            ".fonts [sahifa] — soat shriftlari ro'yxati\n"
            ".font <id> — ism soat shriftini o'zgartirish\n"
            ".biofont <id> — bio soat shriftini o'zgartirish\n"
            ".afk on|off [matn] — AFK holati\n"
            ".calc <ifoda> — kalkulyator\n"
            ".b64 <matn> — base64 kodlash\n"
            ".db64 <kod> — base64 dekodlash\n"
            ".rev <matn> — matnni teskari qilish\n"
            ".upper <matn> — KATTA HARF\n"
            ".lower <matn> — kichik harf\n"
            ".count <matn> — belgi/so'z soni\n"
            ".stats — akkaunt statistikasi\n"
            ".save — reply xabarni Saqlanganlarga yuborish\n"
            ".del — reply xabarni o'chirish"
        )
        return

    if cmd == ".ping":
        t0 = time.perf_counter()
        await e.edit("Tekshirilmoqda...")
        ms = (time.perf_counter() - t0) * 1000
        await e.edit(f"PONG: {ms:.1f} ms")
        return

    if cmd == ".id":
        rep = await e.get_reply_message()
        if rep:
            await e.edit(
                f"Chat ID: {e.chat_id}\n"
                f"User ID: {rep.sender_id}\n"
                f"Msg ID: {rep.id}"
            )
        else:
            await e.edit(f"Chat ID: {e.chat_id}\nMening ID: {acc}")
        return

    if cmd == ".info":
        rep = await e.get_reply_message()
        target = await rep.get_sender() if rep else (await e.get_chat())
        if not target:
            return await e.edit("Ma'lumot topilmadi.")
        un = f"@{target.username}" if getattr(target, "username", None) else "-"
        await e.edit(
            f"Ism: {_sender_name(target)}\n"
            f"ID: {getattr(target, 'id', '-')}\n"
            f"Username: {un}"
        )
        return

    if cmd == ".clock":
        tz = fonts.get_tz(store.ag(acc, "tz"))
        dt = datetime.now(tz)
        nc = fonts.format_clock(
            dt, store.ag(acc, "name_font"), store.ag(acc, "name_sep"),
            store.ag(acc, "name_frame"), store.ag(acc, "name_fmt"),
            store.ag(acc, "name_custom_digits"),
        )
        bc = fonts.format_clock(
            dt, store.ag(acc, "bio_font"), store.ag(acc, "bio_sep"),
            store.ag(acc, "bio_frame"), store.ag(acc, "bio_fmt"),
            store.ag(acc, "bio_custom_digits"),
        )
        await e.edit(
            f"Vaqt mintaqasi: {store.ag(acc, 'tz')}\n"
            f"Ism soati ({store.ag(acc, 'name_font')}): {nc}\n"
            f"Bio soati ({store.ag(acc, 'bio_font')}): {bc}"
        )
        return

    if cmd == ".fonts":
        try:
            page = max(1, int(arg)) if arg else 1
        except ValueError:
            page = 1
        per = 15
        total_pages = max(1, (fonts.FONT_COUNT + per - 1) // per)
        page = min(page, total_pages)
        tz = fonts.get_tz(store.ag(acc, "tz"))
        dt = datetime.now(tz)
        slice_items = fonts.FONTS[(page - 1) * per : page * per]
        lines = [f"SHRIFTLAR ({page}/{total_pages}, jami {fonts.FONT_COUNT}):"]
        for fid, lbl in slice_items:
            pv = fonts.preview_font(fid, dt, store.ag(acc, "name_custom_digits"))
            lines.append(f"{fid}: {pv} ({lbl})")
        lines.append("O'rnatish: .font <id> yoki .biofont <id>")
        await e.edit("\n".join(lines))
        return

    if cmd in (".font", ".biofont"):
        if not arg or arg not in fonts.FONT_MAP:
            return await e.edit(f"Noto'g'ri shrift ID. Ro'yxat: .fonts (jami {fonts.FONT_COUNT})")
        key = "name_font" if cmd == ".font" else "bio_font"
        store.ap(acc, key, arg)
        if _apply_clock_fn:
            await _apply_clock_fn(acc, force=True)
        tz = fonts.get_tz(store.ag(acc, "tz"))
        pv = fonts.preview_font(arg, datetime.now(tz))
        await e.edit(f"Shrift o'rnatildi ({key}): {arg} -> {pv}")
        return

    if cmd == ".afk":
        if not arg:
            state = "Yoqilgan" if store.aon(acc, "afk") else "O'chiq"
            return await e.edit(f"AFK: {state}\nMatn: {store.ag(acc, 'afk_text')}")
        sub = arg.split(maxsplit=1)
        if sub[0].lower() == "on":
            store.ap(acc, "afk", "1")
            if len(sub) > 1:
                store.ap(acc, "afk_text", sub[1][:500])
            store.clear_afk_log(acc)
            return await e.edit(f"AFK yoqildi.\nMatn: {store.ag(acc, 'afk_text')}")
        if sub[0].lower() == "off":
            store.ap(acc, "afk", "0")
            return await e.edit("AFK o'chirildi.")
        store.ap(acc, "afk", "1")
        store.ap(acc, "afk_text", arg[:500])
        store.clear_afk_log(acc)
        await e.edit(f"AFK yoqildi.\nMatn: {arg[:500]}")
        return

    if cmd == ".calc" and arg:
        try:
            res = _safe_eval(arg)
            await e.edit(f"{arg} = {res}")
        except Exception as ex:
            await e.edit(f"Xato: {ex}")
        return

    if cmd == ".b64" and arg:
        await e.edit(base64.b64encode(arg.encode("utf-8")).decode("ascii"))
        return

    if cmd == ".db64" and arg:
        try:
            await e.edit(base64.b64decode(arg.encode("ascii")).decode("utf-8"))
        except Exception as ex:
            await e.edit(f"Xato: {ex}")
        return

    if cmd == ".rev" and arg:
        await e.edit(arg[::-1])
        return

    if cmd == ".upper" and arg:
        await e.edit(arg.upper())
        return

    if cmd == ".lower" and arg:
        await e.edit(arg.lower())
        return

    if cmd == ".count":
        rep = await e.get_reply_message()
        body = arg or (rep.raw_text if rep else "")
        await e.edit(
            f"Belgilar: {len(body)}\n"
            f"Bo'shliqsiz: {len(body.replace(' ', ''))}\n"
            f"So'zlar: {len(body.split())}\n"
            f"Qatorlar: {len(body.splitlines()) or 0}"
        )
        return

    if cmd == ".stats":
        st = store.get_stats(acc)
        total, deleted = store.archive_counts(acc)
        await e.edit(
            f"STATISTIKA — {store.acc_name(acc)}\n"
            f"Arxiv: {total} (o'chirilgan: {deleted})\n"
            f"Salomlar: {st.get('greetings', 0)}\n"
            f"AFK javoblar: {st.get('afk_replies', 0)}\n"
            f"Kalit so'z javoblar: {st.get('kw_replies', 0)}\n"
            f"Tahrirlar: {st.get('edits_caught', 0)}\n"
            f"O'chirishlar: {st.get('deletes_caught', 0)}\n"
            f"TTL media: {st.get('ttl_saved', 0)}"
        )
        return

    if cmd == ".save":
        rep = await e.get_reply_message()
        if not rep:
            return await e.edit("Saqlash uchun xabarga reply qiling.")
        try:
            await rep.forward_to("me")
            await e.delete()
        except Exception as ex:
            await e.edit(f"Xato: {ex}")
        return

    if cmd == ".del":
        rep = await e.get_reply_message()
        if rep:
            try:
                await rep.delete()
            except Exception:
                pass
        try:
            await e.delete()
        except Exception:
            pass
        return


def attach(acc: int, c):
    def reg(fn, ev):
        async def w(e):
            try:
                await fn(acc, e)
            except Exception:
                log.exception("handler xato (%s, acc=%s)", fn.__name__, acc)
        c.add_event_handler(w, ev)

    priv = lambda e: e.is_private
    reg(h_save, events.NewMessage())
    reg(h_ttl_media, events.NewMessage(incoming=True, func=priv))
    reg(h_mine, events.NewMessage(outgoing=True, func=priv))
    reg(h_dot_cmd, events.NewMessage(outgoing=True))
    reg(h_autoread, events.NewMessage(incoming=True, func=priv))
    reg(h_greet, events.NewMessage(incoming=True, func=priv))
    reg(h_afk, events.NewMessage(incoming=True, func=priv))
    reg(h_kw_reply, events.NewMessage(incoming=True, func=priv))
    reg(h_edit, events.MessageEdited())
    reg(h_del, events.MessageDeleted())
