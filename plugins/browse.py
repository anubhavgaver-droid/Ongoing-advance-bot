import math
from pyrogram import Client, filters
from rapidfuzz import process, fuzz
from database import db
from utils.ui import btn, kb
from utils.helpers import esc, log
from utils.browse import (main_kb, show_card, edit_card, batches, batch_markup,
                          BACK, NEXT, ALL, PREFIX)

LAST_Q = {}


async def send_page(c, m, page):
    mk, page, pages, total = await main_kb(page)
    await db.set_page(m.from_user.id, page)
    await m.reply_text(f"📚 <b>Ongoing Stories</b> — page {page + 1}/{pages} • {total} total", reply_markup=mk)


async def all_list(c, chat_id, page, q=None):
    per = 20
    total = await db.count_stories()
    pages = max(1, math.ceil(total / per))
    page = max(0, min(page, pages - 1))
    items = await db.list_stories(skip=page * per, limit=per)
    rows = [[btn(f"📖 {s['title'][:40]}", f"so|{s['_id']}")] for s in items]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(btn("⬅️", f"va|{page - 1}"))
        nav.append(btn(f"{page + 1}/{pages}", "noop"))
        if page < pages - 1:
            nav.append(btn("➡️", f"va|{page + 1}"))
        rows.append(nav)
    text = f"📚 <b>All Stories</b> ({total})"
    if q:
        await q.message.edit_text(text, reply_markup=kb(rows))
    else:
        await c.send_message(chat_id, text, reply_markup=kb(rows))


@Client.on_message(filters.private & filters.text & ~filters.regex(r"^/"), group=1)
async def on_text(c, m):
    t = m.text.strip()
    uid = m.from_user.id
    if t in (BACK, NEXT):
        await send_page(c, m, await db.get_page(uid) + (1 if t == NEXT else -1))
        return
    if t == ALL:
        await all_list(c, m.chat.id, 0)
        return
    name = t[len(PREFIX):].strip() if t.startswith(PREFIX) else t
    st = await db.find_story_key(db.norm(name))
    if st and not st.get("hidden"):
        await show_card(c, m.chat.id, st["_id"])
        return
    allst = await db.list_stories()
    q = db.norm(name)
    keys = [s["key"] for s in allst]
    hits = process.extract(q, keys, scorer=fuzz.WRatio, limit=5, score_cutoff=60) if keys else []
    if hits:
        rows = [[btn(f"📖 {allst[i]['title'][:40]}", f"so|{allst[i]['_id']}")] for _, _, i in hits]
        await m.reply_text("🔎 <b>Did you mean:</b>", reply_markup=kb(rows))
    else:
        LAST_Q[uid] = name[:200]
        await m.reply_text("❌ Story not found.\nWant it added?", reply_markup=kb([[btn("📩 Request this story", "req")]]))


@Client.on_callback_query(filters.regex(r"^req$"))
async def cb_req(c, q):
    name = LAST_Q.pop(q.from_user.id, None)
    if not name:
        await q.answer("Already sent", show_alert=True)
        return
    u = q.from_user
    await log(c, f"📩 <b>Story request</b>\n<code>{esc(name)}</code>\nby {esc(u.first_name)} • <code>{u.id}</code>")
    await q.answer("✅ Request sent to admins", show_alert=True)
    await q.message.edit_text("✅ Request sent. We'll add it soon.")


@Client.on_callback_query(filters.regex(r"^noop$"))
async def cb_noop(c, q):
    await q.answer()


@Client.on_callback_query(filters.regex(r"^va\|"))
async def cb_va(c, q):
    await q.answer()
    await all_list(c, q.message.chat.id, int(q.data.split("|")[1]), q)


@Client.on_callback_query(filters.regex(r"^(so|st|bp|bt)\|"))
async def cb_story(c, q):
    parts = q.data.split("|")
    kind, sid = parts[0], int(parts[1])
    uid = q.from_user.id
    if kind == "so":
        await q.answer()
        await show_card(c, uid, sid)
    elif kind == "st":
        await q.answer()
        await show_card(c, uid, sid, q)
    elif kind == "bp":
        await q.answer()
        await show_card(c, uid, sid, q, page=int(parts[2]))
    else:
        st = await db.get_story(sid)
        if not st:
            await q.answer("Story removed", show_alert=True)
            return
        eps = await db.ep_numbers(sid)
        b = next((x for x in batches(st, eps) if str(x[0]) == parts[2]), None)
        if not b:
            await q.answer("Batch empty", show_alert=True)
            return
        eps_in = [e for e in eps if b[2] <= e <= b[3]]
        await q.answer()
        await edit_card(q, f"📖 <b>{esc(st['title'])}</b>\n📦 Batch <b>{esc(b[1])}</b>\n\nTap an episode, or send the whole batch.",
                        batch_markup(st, b[0], eps_in))
