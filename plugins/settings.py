from pyrogram import Client, filters
from pyrogram.errors import MessageNotModified
from database import db
from utils import state as S
from utils.ui import btn, kb, chunk
from utils.helpers import esc, admin_f
from utils.deliver import worker_url
import config

# key: (type, label, extra)   t=toggle  c=cycle  n=number(min,max)  s=text(html?)
SPEC = {
    "fsub_on": ("t", "Force-Sub"),
    "fsub_autoapprove": ("t", "Auto-approve join requests"),
    "ad_mode": ("c", "Ad mode", ["off", "timed", "every"]),
    "ad_free_hours": ("n", "Free hours after 1 ad", (1, 720)),
    "worker_url": ("s", "Worker URL", False),
    "auto_delete": ("t", "Auto-delete files"),
    "delete_after": ("n", "Delete after (sec)", (10, 172800)),
    "delete_notice": ("t", "Show delete notice"),
    "protect": ("t", "Forward/save protection"),
    "caption_tpl": ("s", "Caption template", True),
    "batch_default": ("c", "Default batch mode", ["auto", "manual"]),
    "batch_size": ("n", "Auto batch size", (1, 50)),
    "kb_per_page": ("n", "Stories on main keyboard", (4, 30)),
    "kb_batch_per_page": ("n", "Batch buttons per page", (2, 30)),
    "miniapp_on": ("t", "Mini App for View All"),
    "index_on": ("t", "Auto-index DB channel"),
    "auto_create": ("t", "Auto-create new stories"),
    "announce_on": ("t", "Announce new episodes"),
    "log_events": ("t", "Log events"),
    "log_new_user": ("t", "Log new users"),
    "admin_bypass": ("t", "Admins bypass force-sub/ads"),
    "backup_on": ("t", "Daily backup to log channel"),
    "welcome_text": ("s", "Welcome text", True),
}
SECTIONS = {
    "fs": ("🔐 Force-Sub", ["fsub_on", "fsub_autoapprove"]),
    "ad": ("📺 Ads (Monetag)", ["ad_mode", "ad_free_hours", "worker_url"]),
    "dl": ("🗑 Auto-Delete & Protection", ["auto_delete", "delete_after", "delete_notice", "protect", "caption_tpl"]),
    "bt": ("📦 Batches & Keyboard", ["batch_default", "batch_size", "kb_per_page", "kb_batch_per_page", "miniapp_on"]),
    "dc": ("🗄 DB Channels", []),
    "ix": ("🗂 Indexing & Posts", ["index_on", "auto_create", "announce_on"]),
    "lg": ("📝 Logs & Misc", ["log_events", "log_new_user", "admin_bypass", "backup_on", "welcome_text"]),
}
KEY_SEC = {k: s for s, (_, ks) in SECTIONS.items() for k in ks}


def _short(v):
    v = str(v or "")
    return (v[:22] + "…") if len(v) > 22 else (v or "—")


def main_view():
    rows = chunk([btn(t, f"sp|{s}") for s, (t, _) in SECTIONS.items()], 2)
    return "⚙️ <b>Board Settings</b>\nChoose a section. Every change is live, no restart needed.", kb(rows)


def render(sec):
    title, keys = SECTIONS[sec]
    rows = []
    for k in keys:
        sp = SPEC[k]
        v = db.cfg(k)
        lab = f"{'✅' if v else '❌'} {sp[1]}" if sp[0] == "t" else f"{sp[1]}: {_short(v)}"
        rows.append([btn(lab, f"cf|{k}")])
    text = f"<b>{title}</b>\n\nTap a setting to change it."
    if sec == "fs":
        chs = db.cfg("fsub_channels") or []
        for i, ch in enumerate(chs):
            rows.append([btn(f"❌ {ch['title'][:26]} ({'request' if ch.get('mode') == 'request' else 'direct'})", f"fsd|{i}")])
        rows.append([btn("➕ Add channel", "fsa")])
        text += f"\n\nChannels: <b>{len(chs)}</b>. Bot must be admin in each channel."
    if sec == "dc":
        chs = db.cfg("db_channels") or []
        for i, ch in enumerate(chs):
            rows.append([btn(f"❌ {ch['title'][:34]}", f"dcd|{i}")])
        rows.append([btn("➕ Add DB channel", "dca")])
        text += ("\n\nEpisodes uploaded to ANY of these channels are indexed. The <code>DB_CHANNEL</code> env channel "
                 f"{'(' + str(config.DB_CHANNEL) + ') ' if config.DB_CHANNEL else ''}is always included and is used for posters.\n"
                 f"Extra channels: <b>{len(chs)}</b>. Bot must be admin in each.")
    if sec == "ad":
        text += ("\n\n<b>off</b> – no ads\n<b>timed</b> – one ad unlocks free access for N hours\n"
                 "<b>every</b> – an ad on every episode / batch open\n\n"
                 f"Worker: {'✅ ' + esc(worker_url()) if worker_url() else '❌ not set'}\n"
                 f"Shared secret: {'✅' if config.SHARED_SECRET else '❌ set SHARED_SECRET env'}")
    if sec == "dl":
        rows.append([btn(t, f"dp|{s}") for t, s in (("1m", 60), ("5m", 300), ("10m", 600), ("30m", 1800), ("1h", 3600))])
        text += "\n\nQuick timer presets below. Caption variables: <code>{story}</code> <code>{ep}</code>"
    if sec == "lg":
        text += "\n\nWelcome variable: <code>{name}</code>"
    rows.append([btn("⬅️ Back", "sp|main")])
    return text, kb(rows)


async def _show(q, sec):
    t, mk = main_view() if sec == "main" else render(sec)
    try:
        await q.message.edit_text(t, reply_markup=mk)
    except MessageNotModified:
        pass


@Client.on_message(filters.command("settings") & filters.private & admin_f)
async def settings(c, m):
    t, mk = main_view()
    await m.reply_text(t, reply_markup=mk)


@Client.on_callback_query(admin_f & filters.regex(r"^sp\|"))
async def cb_sp(c, q):
    await q.answer()
    await _show(q, q.data.split("|")[1])


@Client.on_callback_query(admin_f & filters.regex(r"^cf\|"))
async def cb_cf(c, q):
    key = q.data[3:]
    sp = SPEC.get(key)
    if not sp:
        return await q.answer()
    if sp[0] == "t":
        await db.set_cfg(key, not db.cfg(key))
    elif sp[0] == "c":
        opts, cur = sp[2], db.cfg(key)
        await db.set_cfg(key, opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else opts[0])
    else:
        S.put(q.from_user.id, "cfg", key=key)
        await q.answer()
        hint = f"Allowed: {sp[2][0]}–{sp[2][1]}" if sp[0] == "n" else "Send <code>clear</code> to empty it."
        cur = esc(db.cfg(key)) if sp[0] == "s" else db.cfg(key)
        return await q.message.reply_text(f"✏️ <b>{sp[1]}</b>\nCurrent: <code>{cur}</code>\n\nSend the new value. {hint}\n/cancel to stop.")
    await q.answer("✅ Saved")
    await _show(q, KEY_SEC[key])


@S.on("cfg")
async def h_cfg(c, m, st):
    key = st["key"]
    sp = SPEC[key]
    raw = (m.text or "").strip()
    if sp[0] == "n":
        if not raw.isdigit() or not sp[2][0] <= int(raw) <= sp[2][1]:
            return await m.reply_text(f"Send a number between {sp[2][0]} and {sp[2][1]}.")
        val = int(raw)
    else:
        val = "" if raw.lower() == "clear" else (m.text.html if sp[2] else raw)
        if key == "worker_url":
            if val and not val.startswith("http"):
                return await m.reply_text("URL must start with https://")
            val = val.rstrip("/")
    await db.set_cfg(key, val)
    S.clear(m.from_user.id)
    t, mk = render(KEY_SEC[key])
    await m.reply_text("✅ Saved\n\n" + t, reply_markup=mk)


@Client.on_callback_query(admin_f & filters.regex(r"^dp\|"))
async def cb_dp(c, q):
    await db.set_cfg("delete_after", int(q.data.split("|")[1]))
    await q.answer("✅ Saved")
    await _show(q, "dl")


# ---------- force-sub channels ----------
@Client.on_callback_query(admin_f & filters.regex(r"^fsa$"))
async def cb_fsa(c, q):
    S.put(q.from_user.id, "fs_add")
    await q.answer()
    await q.message.reply_text("📢 Forward any message from the channel here, or send its ID (<code>-100…</code>).\nThe bot must be admin there.\n/cancel to stop.")


@S.on("fs_add")
async def h_fs_add(c, m, st):
    cid = None
    fwd = getattr(m, "forward_from_chat", None) or getattr(getattr(m, "forward_origin", None), "chat", None)
    if fwd:
        cid = fwd.id
    elif (m.text or "").strip().lstrip("-").isdigit():
        cid = int(m.text.strip())
    if not cid:
        return await m.reply_text("Forward a message from the channel, or send its numeric ID.")
    try:
        chat = await c.get_chat(cid)
    except Exception as e:
        return await m.reply_text(f"❌ Can't access that chat: <code>{esc(e)}</code>")
    S.clear(m.from_user.id)
    await m.reply_text(f"📢 <b>{esc(chat.title)}</b>\nChoose how users join:",
                       reply_markup=kb([[btn("🔓 Direct join", f"fsm|{cid}|n"), btn("📨 Join request", f"fsm|{cid}|r")]]))


@Client.on_callback_query(admin_f & filters.regex(r"^fsm\|"))
async def cb_fsm(c, q):
    _, cid, mode = q.data.split("|")
    cid = int(cid)
    try:
        chat = await c.get_chat(cid)
        if mode == "r":
            link = (await c.create_chat_invite_link(cid, creates_join_request=True)).invite_link
        elif chat.username:
            link = f"https://t.me/{chat.username}"
        else:
            link = (await c.create_chat_invite_link(cid)).invite_link
    except Exception as e:
        return await q.answer(f"Failed: {e}"[:180], show_alert=True)
    chs = [x for x in list(db.cfg("fsub_channels") or []) if int(x["id"]) != cid]
    chs.append({"id": cid, "title": chat.title, "mode": "request" if mode == "r" else "normal", "link": link})
    await db.set_cfg("fsub_channels", chs)
    await q.answer("✅ Added")
    t, mk = render("fs")
    await q.message.edit_text("✅ Channel added.\n\n" + t, reply_markup=mk)


@Client.on_callback_query(admin_f & filters.regex(r"^fsd\|"))
async def cb_fsd(c, q):
    i = int(q.data.split("|")[1])
    chs = list(db.cfg("fsub_channels") or [])
    if 0 <= i < len(chs):
        chs.pop(i)
        await db.set_cfg("fsub_channels", chs)
    await q.answer("Removed")
    await _show(q, "fs")


# ---------- extra database channels ----------
@Client.on_callback_query(admin_f & filters.regex(r"^dca$"))
async def cb_dca(c, q):
    S.put(q.from_user.id, "dc_add")
    await q.answer()
    await q.message.reply_text("🗄 Forward any message from the channel here, or send its ID (<code>-100…</code>).\nThe bot must be admin there.\n/cancel to stop.")


@S.on("dc_add")
async def h_dc_add(c, m, st):
    cid = None
    fwd = getattr(m, "forward_from_chat", None) or getattr(getattr(m, "forward_origin", None), "chat", None)
    if fwd:
        cid = fwd.id
    elif (m.text or "").strip().lstrip("-").isdigit():
        cid = int(m.text.strip())
    if not cid:
        return await m.reply_text("Forward a message from the channel, or send its numeric ID.")
    try:
        chat = await c.get_chat(cid)
    except Exception as e:
        return await m.reply_text(f"❌ Can't access that chat: <code>{esc(e)}</code>")
    chs = [x for x in list(db.cfg("db_channels") or []) if int(x["id"]) != cid]
    chs.append({"id": cid, "title": chat.title})
    await db.set_cfg("db_channels", chs)
    S.clear(m.from_user.id)
    t, mk = render("dc")
    await m.reply_text("✅ Channel added.\n\n" + t, reply_markup=mk)


@Client.on_callback_query(admin_f & filters.regex(r"^dcd\|"))
async def cb_dcd(c, q):
    i = int(q.data.split("|")[1])
    chs = list(db.cfg("db_channels") or [])
    if 0 <= i < len(chs):
        chs.pop(i)
        await db.set_cfg("db_channels", chs)
    await q.answer("Removed")
    await _show(q, "dc")
