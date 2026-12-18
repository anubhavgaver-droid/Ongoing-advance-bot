import math
from pyrogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from pyrogram.errors import MessageNotModified
import config
from database import db
from utils.ui import btn, kb, chunk
from utils.helpers import esc

BACK, NEXT, ALL = "⬅️ Back", "Next ➡️", "📚 View All"
PREFIX = "📖 "
BPAGE = 24


async def main_kb(page):
    """Custom reply keyboard: stories from DB, Back / View All / Next."""
    per = int(db.cfg("kb_per_page") or 10)
    total = await db.count_stories()
    pages = max(1, math.ceil(total / per))
    page %= pages
    items = await db.list_stories(skip=page * per, limit=per)
    rows = chunk([KeyboardButton(PREFIX + s["title"]) for s in items], 2)
    if db.cfg("miniapp_on") and config.WEB_URL:
        mid = KeyboardButton(ALL, web_app=WebAppInfo(url=config.WEB_URL + "/app"))
    else:
        mid = KeyboardButton(ALL)
    rows.append([KeyboardButton(BACK), mid, KeyboardButton(NEXT)])
    mk = ReplyKeyboardMarkup(rows, resize_keyboard=True, placeholder="Pick a story or type a name…")
    return mk, page, pages, total


def batches(st, eps):
    """-> list of (bid, label, lo, hi). Auto: blocks by size. Manual: admin-defined ranges."""
    mode = st.get("bmode") or db.cfg("batch_default")
    size = int(st.get("bsize") or db.cfg("batch_size") or 10)
    out = []
    if mode == "manual":
        for i, b in enumerate(st.get("batches", [])):
            have = [e for e in eps if b["a"] <= e <= b["b"]]
            if have:
                out.append((i, b.get("n") or f'{b["a"]}-{b["b"]}', b["a"], b["b"]))
    else:
        for k in sorted({(e - 1) // size for e in eps}):
            lo, hi = k * size + 1, (k + 1) * size
            have = [e for e in eps if lo <= e <= hi]
            out.append((k, f"{have[0]}-{have[-1]}", lo, hi))
    return out


def card_text(st, n, last):
    status = "🟢 Ongoing" if st.get("status", "ongoing") == "ongoing" else "✅ Completed"
    t = f"📖 <b>{esc(st['title'])}</b>\n\n{status}\n🎧 Episodes: <b>{n}</b>"
    if last:
        t += f" (latest: Ep {last})"
    if st.get("desc"):
        t += f"\n\n<i>{esc(st['desc'][:600])}</i>"
    return t


def card_markup(st, bl, page=0):
    sid = st["_id"]
    rows = []
    if st.get("last_ep"):
        rows.append([btn("📥 Get Latest Episode", f"ep|{sid}|last")])
    pages = max(1, math.ceil(len(bl) / BPAGE))
    page = max(0, min(page, pages - 1))
    sl = bl[page * BPAGE:(page + 1) * BPAGE]
    rows += chunk([btn(f"📦 {lbl}", f"bt|{sid}|{bid}") for bid, lbl, lo, hi in sl], 3)
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(btn("⬅️", f"bp|{sid}|{page - 1}"))
        nav.append(btn(f"{page + 1}/{pages}", "noop"))
        if page < pages - 1:
            nav.append(btn("➡️", f"bp|{sid}|{page + 1}"))
        rows.append(nav)
    return kb(rows)


def batch_markup(st, bid, eps_in):
    sid = st["_id"]
    rows = chunk([btn(str(e), f"ep|{sid}|{e}") for e in eps_in[:80]], 5)
    rows.append([btn(f"📦 Send All ({eps_in[0]}-{eps_in[-1]})", f"all|{sid}|{bid}")])
    rows.append([btn("⬅️ Back", f"st|{sid}")])
    return kb(rows)


async def story_photo_fid(client, st):
    """Poster is stored in the DB channel, so it survives a bot/token change."""
    ref = st.get("photo_ref")
    if not ref:
        return None
    me = client.me.id if getattr(client, "me", None) else 0
    if st.get("fid") and st.get("fid_bot") == me:
        return st["fid"]
    try:
        m = await client.get_messages(ref[0], ref[1])
        fid = m.photo.file_id
        await db.update_story(st["_id"], fid=fid, fid_bot=me)
        st["fid"], st["fid_bot"] = fid, me
        return fid
    except Exception:
        return None


async def edit_card(q, text, mk):
    try:
        if q.message.photo or q.message.video:
            await q.message.edit_caption(text, reply_markup=mk)
        else:
            await q.message.edit_text(text, reply_markup=mk)
    except MessageNotModified:
        pass


async def show_card(client, chat_id, sid, q=None, page=0):
    st = await db.get_story(sid)
    if not st or st.get("hidden"):
        if q:
            await q.answer("Story not available", show_alert=True)
        else:
            await client.send_message(chat_id, "❌ Story not found.")
        return
    eps = await db.ep_numbers(sid)
    text = card_text(st, len(eps), st.get("last_ep"))
    mk = card_markup(st, batches(st, eps), page)
    if q:
        await edit_card(q, text, mk)
        return
    fid = await story_photo_fid(client, st)
    if fid:
        await client.send_photo(chat_id, fid, caption=text, reply_markup=mk)
    else:
        await client.send_message(chat_id, text, reply_markup=mk)
