import asyncio
from pyrogram import Client, filters
from rapidfuzz import process, fuzz
import re
import config
from database import db
from utils.ui import btn, kb
from utils.helpers import esc, log, parse_name_ep, db_channels
from utils.browse import story_photo_fid

MEDIA = filters.document | filters.video | filters.audio | filters.voice
PENDING = {}


def _digits(s):
    return re.findall(r"\d+", s)


async def match_story(name):
    key = db.norm(name)
    st = await db.find_story_key(key)
    if st:
        return st
    keys = await db.story_keys()
    if keys:
        r = process.extractOne(key, [k for k, _ in keys], scorer=fuzz.token_sort_ratio, score_cutoff=90)
        # "Story Season 1" must never match "Story Season 2"
        if r and _digits(r[0]) == _digits(key):
            return await db.get_story(keys[r[2]][1])
    return None


async def _announce(c, sid):
    await asyncio.sleep(30)  # collect a burst of uploads into one post
    eps = sorted(PENDING.pop(sid, []))
    st = await db.get_story(sid)
    if not eps or not st or st.get("hidden"):
        return
    rng = f"{eps[0]}" if len(eps) == 1 else f"{eps[0]} – {eps[-1]}"
    text = f"🆕 <b>{esc(st['title'])}</b>\n🎧 Episode <b>{rng}</b> added!"
    mk = kb([[btn("▶️ Open in Bot", url=f"https://t.me/{c.me.username}?start=s_{sid}")]])
    try:
        fid = await story_photo_fid(c, st)
        if fid:
            await c.send_photo(config.UPDATE_CHANNEL, fid, caption=text, reply_markup=mk)
        else:
            await c.send_message(config.UPDATE_CHANNEL, text, reply_markup=mk)
    except Exception as e:
        await log(c, f"⚠️ Announce failed: <code>{esc(e)}</code>", "events")


async def _in_db(_, __, m):
    return m.chat is not None and m.chat.id in db_channels()

in_db = filters.create(_in_db)


@Client.on_message(in_db & MEDIA, group=2)
async def index(c, m):
    if not db.cfg("index_on"):
        return
    media = m.document or m.video or m.audio or m.voice
    fname = getattr(media, "file_name", "") or ""
    parsed = parse_name_ep(m.caption) or parse_name_ep(fname)
    if not parsed:
        await log(c, f"❓ <b>Could not read name/episode</b>\nmsg <code>{m.id}</code> • <code>{esc((m.caption or fname)[:80])}</code>\nCaption format: <code>Story Name Ep 12</code>", "events")
        return
    name, ep = parsed
    st = await match_story(name)
    if not st:
        if not db.cfg("auto_create"):
            await log(c, f"❓ Unknown story <b>{esc(name)}</b> (Ep {ep}) — auto-create is OFF", "events")
            return
        st = await db.add_story(name)
        if not st:
            return
        await log(c, f"🆕 Story auto-created: <b>{esc(name)}</b> <code>#{st['_id']}</code>\nSet its poster from /stories", "events")
    replaced = await db.upsert_episode(st["_id"], ep, m.chat.id, m.id, fname, getattr(media, "file_size", 0))
    await db.touch_story(st["_id"], ep)
    await log(c, f"{'♻️ Replaced' if replaced else '✅ Indexed'}: <b>{esc(st['title'])}</b> — Ep {ep}", "events")
    if db.cfg("announce_on") and config.UPDATE_CHANNEL and not replaced:
        first = st["_id"] not in PENDING
        PENDING.setdefault(st["_id"], set()).add(ep)
        if first:
            asyncio.create_task(_announce(c, st["_id"]))
