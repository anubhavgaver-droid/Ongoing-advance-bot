import re
import math
from pyrogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from pyrogram.errors import MessageNotModified
import config
from database import db
from utils.ui import btn, kb, chunk
from utils.helpers import esc

BACK, NEXT, ALL = "⬅️ Back", "Next ➡️", "📚 View All"
PREFIX = "📖 "
S_VIEW = "🔍 VIEW ALL"
S_FULL = "📦 FULL DELIVERY (ALL FILES)"
S_LATEST = "📥 LATEST EPISODE"
S_CANCEL = "❌ CANCEL"
FILES_RE = re.compile(r"^Files Ep (\d+) To (\d+)$")
BPAGE = 24


async def main_kb(page=0):
    """Main keyboard: latest stories + View All (Mini App). No Next/Back here."""
    per = int(db.cfg("kb_per_page") or 10)
    total = await db.count_stories()
    items = await db.list_stories(limit=per)
    rows = chunk([KeyboardButton(PREFIX + s["title"]) for s in items], 2)
    if db.cfg("miniapp_on") and config.WEB_URL:
        mid = KeyboardButton(ALL, web_app=WebAppInfo(url=config.WEB_URL + "/app"))
    else:
        mid = KeyboardButton(ALL)
    rows.append([mid])
    mk = ReplyKeyboardMarkup(rows, resize_keyboard=True, placeholder="Pick a story or type a name…")
    return mk, 0, 1, total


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


# ---------------- story card ----------------
def card_lines(st, n):
    done = st.get("status", "ongoing") == "completed"
    L = [f"♨️ <b>Story :</b> {esc(st['title'])}",
         f"🔰 <b>Status :</b> {'Completed ✅' if done else 'Ongoing 🟢'}"]
    if st.get("platform"):
        L.append(f"🖥️ <b>Platform :</b> {esc(st['platform'])}")
    if st.get("genre"):
        L.append(f"🧩 <b>Genre :</b> {esc(st['genre'])}")
    total = st.get("total") or n
    L.append(f"🎬 <b>Episodes :</b> {total}")
    if st.get("total") and n != st["total"] and not done:
        L.append(f"🎧 <b>Available :</b> {n}")
    return "\n".join(L)


def card_text(st, n, last=None):
    t = card_lines(st, n)
    if st.get("desc"):
        t += f"\n\n<i>{esc(st['desc'][:500])}</i>"
    return t


def story_kb(st, eps, page=0):
    """Bottom keyboard of an opened story. Batch buttons are paged; Back/Next show only when needed."""
    mx = max(eps) if eps else 0
    bl = batches(st, eps)
    per = max(2, int(db.cfg("kb_batch_per_page") or 10))
    pages = max(1, math.ceil(len(bl) / per))
    page %= pages
    sl = bl[page * per:(page + 1) * per]
    rows = chunk([KeyboardButton(f"Files Ep {lo} To {min(hi, mx)}") for _, _, lo, hi in sl], 2)
    if pages > 1:
        rows.append([KeyboardButton(BACK), KeyboardButton(NEXT)])
    rows.append([KeyboardButton(S_VIEW)])
    if st.get("status", "ongoing") == "ongoing" and eps:
        rows.append([KeyboardButton(S_LATEST)])
    rows.append([KeyboardButton(S_FULL)])
    rows.append([KeyboardButton(S_CANCEL)])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True, placeholder="Choose a batch…"), page, pages


async def share_link(client, st):
    code = await db.ensure_code(st)
    return f"https://t.me/{client.me.username}?start=story_{code}"


async def post_text(client, st, n):
    link = await share_link(client, st)
    return f"➕ <b>New story added!</b>\n\n{card_lines(st, n)}\n\n🔗 <b>Shareable Link:</b>\n{link}", link


async def post_new_story(client, st):
    """'New story added!' post with poster + share link into the update channel."""
    if not config.UPDATE_CHANNEL:
        return False
    n = await db.ep_count(st["_id"])
    text, link = await post_text(client, st, n)
    mk = kb([[btn("▶️ Open in Bot", url=link)]])
    fid = await story_photo_fid(client, st)
    if fid:
        await client.send_photo(config.UPDATE_CHANNEL, fid, caption=text, reply_markup=mk)
    else:
        await client.send_message(config.UPDATE_CHANNEL, text, reply_markup=mk)
    return True


# ---------------- old inline helpers (still used by older messages) ----------------
def card_markup(st, bl, page=0):
    sid = st["_id"]
    rows = []
    if st.get("last_ep"):
        rows.append([btn("📥 Get Latest Episode", f"ep|{sid}|last")])
    pages = max(1, math.ceil(len(bl) / BPAGE))
    page = max(0, min(page, pages - 1))
    sl = bl[page * BPAGE:(page + 1) * BPAGE]
    rows += chunk([btn(f"📦 {lbl}", f"bt|{sid}|{bid}") for bid, lbl, lo, hi in sl], 3)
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
    """Poster + details with the story's bottom keyboard (batch buttons)."""
    if q:
        try:
            await q.answer()
        except Exception:
            pass
    st = await db.get_story(sid)
    if not st or st.get("hidden"):
        await client.send_message(chat_id, "❌ Story not found.")
        return
    eps = await db.ep_numbers(sid)
    await db.set_cur(chat_id, sid)
    mk, _, _ = story_kb(st, eps, 0)
    await db.set_bpage(chat_id, 0)
    text = card_text(st, len(eps))
    fid = await story_photo_fid(client, st)
    if fid:
        await client.send_photo(chat_id, fid, caption=text, reply_markup=mk)
    else:
        await client.send_message(chat_id, text, reply_markup=mk)
