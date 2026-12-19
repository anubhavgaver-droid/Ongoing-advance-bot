import re
import io
import json
import time
import asyncio
from pyrogram import Client, filters
from pyrogram.errors import FloodWait, UserIsBlocked, InputUserDeactivated, PeerIdInvalid
import config
from database import db
from utils import state as S
from utils.ui import btn, kb, chunk
from utils.helpers import esc, admin_f, is_owner, primary_db, parse_msg_ref, parse_name_ep
from utils.tasks import make_backup
from utils.browse import post_text, post_new_story

START_T = time.time()


# ---------------- add story ----------------
@Client.on_message(filters.command("addstory") & filters.private & admin_f)
async def addstory(c, m):
    S.put(m.from_user.id, "new_title")
    await m.reply_text("📝 Send the <b>story name</b>.\n/cancel to stop.")


@S.on("new_title")
async def h_new_title(c, m, st):
    t = (m.text or "").strip()
    if not t:
        return await m.reply_text("Please send the name as text.")
    if await db.find_story_key(db.norm(t)):
        S.clear(m.from_user.id)
        return await m.reply_text("⚠️ A story with this name already exists.")
    S.put(m.from_user.id, "new_photo", title=t)
    await m.reply_text("🖼 Send the <b>poster photo</b> (or send <code>skip</code>).")


async def _save_photo(c, m):
    chan = primary_db()
    if not chan:
        raise RuntimeError("No database channel set (DB_CHANNEL env or /settings -> DB Channels)")
    cp = await m.copy(chan)
    return [chan, cp.id]


def _nxt(uid, st, kind, **kw):
    data = {k: v for k, v in st.items() if k != "k"}
    data.update(kw)
    S.put(uid, kind, **data)


@S.on("new_photo")
async def h_new_photo(c, m, st):
    ref = None
    if m.photo:
        ref = await _save_photo(c, m)
    elif (m.text or "").strip().lower() != "skip":
        return await m.reply_text("Send a photo, or <code>skip</code>.")
    _nxt(m.from_user.id, st, "new_platform", ref=ref)
    await m.reply_text("🖥️ Send the <b>platform</b> (e.g. <code>Pratilipi FM</code>) or <code>skip</code>.")


@S.on("new_platform")
async def h_new_platform(c, m, st):
    t = (m.text or "").strip()
    _nxt(m.from_user.id, st, "new_genre", platform="" if t.lower() == "skip" else t)
    await m.reply_text("🧩 Send the <b>genre</b> (e.g. <code>Romance</code>) or <code>skip</code>.")


@S.on("new_genre")
async def h_new_genre(c, m, st):
    t = (m.text or "").strip()
    _nxt(m.from_user.id, st, "new_total", genre="" if t.lower() == "skip" else t)
    await m.reply_text("🎬 Send the <b>total episodes</b> number (e.g. <code>201</code>) or <code>skip</code>.")


@S.on("new_total")
async def h_new_total(c, m, st):
    t = (m.text or "").strip().lower()
    if t != "skip" and not t.isdigit():
        return await m.reply_text("Send a number, or <code>skip</code>.")
    _nxt(m.from_user.id, st, "new_bsize", total=0 if t == "skip" else int(t))
    await m.reply_text("📦 Send <b>episodes per button</b> (e.g. <code>100</code> gives Ep 1-100, 101-200…) or <code>skip</code> for the default.")


@S.on("new_bsize")
async def h_new_bsize(c, m, st):
    t = (m.text or "").strip().lower()
    if t != "skip" and (not t.isdigit() or not 1 <= int(t) <= 500):
        return await m.reply_text("Send a number (1-500), or <code>skip</code>.")
    _nxt(m.from_user.id, st, "new_status", bsize=0 if t == "skip" else int(t))
    await m.reply_text("🔰 Choose the <b>status</b>:",
                       reply_markup=kb([[btn("🟢 Ongoing", "ns|o"), btn("✅ Completed", "ns|c")]]))


@Client.on_callback_query(admin_f & filters.regex(r"^ns\|"))
async def cb_ns(c, q):
    st = S.STATE.get(q.from_user.id)
    if not st or st.get("k") != "new_status":
        return await q.answer("Expired - send /addstory again", show_alert=True)
    extra = {"bsize": st["bsize"]} if st.get("bsize") else {}
    doc = await db.add_story(st["title"], "", st.get("ref"), platform=st.get("platform", ""),
                             genre=st.get("genre", ""), total=st.get("total", 0),
                             status="completed" if q.data.endswith("|c") else "ongoing", **extra)
    S.clear(q.from_user.id)
    await q.answer()
    if not doc:
        return await q.message.edit_text("⚠️ Story already exists.")
    text, link = await post_text(c, doc, 0)
    await q.message.edit_text(
        f"✅ Saved! <code>#{doc['_id']}</code>\n\n{text}\n\n📤 Upload episodes to a DB channel with caption like "
        f"<code>{esc(doc['title'])} Ep 1</code> (buttons are made automatically), or add files by first/last link from the panel.",
        reply_markup=kb([[btn("📣 Post to update channel", f"m|post|{doc['_id']}")],
                         [btn("⚙️ Open panel", f"m|open|{doc['_id']}")]]))


@Client.on_message(filters.command("cancel") & filters.private & admin_f)
async def cancel(c, m):
    S.clear(m.from_user.id)
    await m.reply_text("❎ Cancelled.")


# ---------------- story list + panel ----------------
async def _list_view(page):
    per = 10
    total = await db.count_stories(True)
    pages = max(1, -(-total // per))
    page = max(0, min(page, pages - 1))
    items = await db.list_stories(skip=page * per, limit=per, include_hidden=True)
    rows = [[btn(f"{'🙈 ' if s.get('hidden') else ''}#{s['_id']} {s['title'][:34]}", f"m|open|{s['_id']}")] for s in items]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(btn("⬅️", f"al|{page - 1}"))
        nav.append(btn(f"{page + 1}/{pages}", "noop"))
        if page < pages - 1:
            nav.append(btn("➡️", f"al|{page + 1}"))
        rows.append(nav)
    return f"🗂 <b>Stories</b> ({total})", kb(rows)


@Client.on_message(filters.command("stories") & filters.private & admin_f)
async def stories(c, m):
    t, mk = await _list_view(0)
    await m.reply_text(t, reply_markup=mk)


@Client.on_callback_query(admin_f & filters.regex(r"^al\|"))
async def cb_al(c, q):
    t, mk = await _list_view(int(q.data.split("|")[1]))
    await q.answer()
    await q.message.edit_text(t, reply_markup=mk)


async def _panel(sid):
    st = await db.get_story(sid)
    if not st:
        return "❌ Story not found.", None
    n = await db.ep_count(sid)
    mode = st.get("bmode") or db.cfg("batch_default")
    size = st.get("bsize") or db.cfg("batch_size")
    text = (f"⚙️ <b>{esc(st['title'])}</b> <code>#{sid}</code>\n"
            f"Episodes: <b>{n}</b> • Latest: {st.get('last_ep') or '—'}\n"
            f"Status: <b>{st.get('status', 'ongoing')}</b> • {'🙈 Hidden' if st.get('hidden') else '👁 Visible'}\n"
            f"Poster: {'✅' if st.get('photo_ref') else '❌'} • Batch: <b>{mode}</b> ({size}/batch)\n"
            f"Platform: {esc(st.get('platform') or '—')} • Genre: {esc(st.get('genre') or '—')} • Total eps: {st.get('total') or '—'}")
    if mode == "manual":
        bl = st.get("batches", [])
        text += "\n\nManual batches:\n" + ("\n".join(f"• {esc(b.get('n') or '')} {b['a']}-{b['b']}" for b in bl) if bl else "— none —")
    rows = [
        [btn("👁 Show/Hide", f"m|vis|{sid}"), btn("📌 Ongoing/Completed", f"m|stat|{sid}")],
        [btn("✏️ Rename", f"m|ren|{sid}"), btn("🖼 Poster", f"m|photo|{sid}"), btn("📝 Desc", f"m|desc|{sid}")],
        [btn("🖥 Platform", f"m|pf|{sid}"), btn("🧩 Genre", f"m|gn|{sid}"), btn("🎬 Total eps", f"m|tt|{sid}")],
        [btn("🔗 Share link", f"m|link|{sid}"), btn("📣 Post to channel", f"m|post|{sid}")],
        [btn("🔀 Auto/Manual batch", f"m|bm|{sid}"), btn("🔢 Batch size", f"m|bs|{sid}")],
        [btn("➕ Add manual batch", f"m|ba|{sid}"), btn("🧹 Clear batches", f"m|bc|{sid}")],
        [btn("📥 Add files (first → last link)", f"m|af|{sid}")],
        [btn("🗑 Delete story", f"m|del|{sid}")],
        [btn("⬅️ All stories", "al|0")],
    ]
    return text, kb(rows)


PROMPTS = {
    "ren": "✏️ Send the new <b>title</b>.",
    "photo": "🖼 Send the new <b>poster photo</b>.",
    "desc": "📝 Send the new <b>description</b> (or <code>clear</code>).",
    "bs": "🔢 Send the <b>batch size</b> (1-50) for this story.",
    "pf": "🖥️ Send the <b>platform</b> (or <code>clear</code>).",
    "gn": "🧩 Send the <b>genre</b> (or <code>clear</code>).",
    "tt": "🎬 Send the <b>total episodes</b> number (or <code>clear</code>).",
    "ba": "➕ Send a range like <code>21-30</code> or with a name <code>21-30 Part 3</code>.",
}


@Client.on_callback_query(admin_f & filters.regex(r"^m\|"))
async def cb_manage(c, q):
    _, act, sid = q.data.split("|")
    sid = int(sid)
    st = await db.get_story(sid)
    if not st:
        return await q.answer("Not found", show_alert=True)
    uid = q.from_user.id
    if act == "vis":
        await db.update_story(sid, hidden=not st.get("hidden"))
    elif act == "stat":
        await db.update_story(sid, status="completed" if st.get("status", "ongoing") == "ongoing" else "ongoing")
    elif act == "bm":
        cur = st.get("bmode") or db.cfg("batch_default")
        await db.update_story(sid, bmode="manual" if cur == "auto" else "auto")
    elif act == "bc":
        await db.update_story(sid, batches=[])
    elif act == "del":
        await q.answer()
        return await q.message.edit_text(f"⚠️ Delete <b>{esc(st['title'])}</b> and all its episode records?",
                                         reply_markup=kb([[btn("✅ Yes, delete", f"m|delyes|{sid}"), btn("❌ No", f"m|open|{sid}")]]))
    elif act == "delyes":
        await db.delete_story(sid)
        await q.answer("Deleted")
        t, mk = await _list_view(0)
        return await q.message.edit_text(t, reply_markup=mk)
    elif act == "af":
        S.put(uid, "af_first", sid=sid)
        await q.answer()
        return await q.message.reply_text(
            f"📥 <b>Add files to {esc(st['title'])}</b>\n\nSend the <b>FIRST</b> file's message link "
            "(<code>https://t.me/c/…/123</code>) or forward that file from the DB channel.\n/cancel to stop.")
    elif act == "link":
        await q.answer()
        text, link = await post_text(c, st, await db.ep_count(sid))
        return await q.message.reply_text(text)
    elif act == "post":
        try:
            ok = await post_new_story(c, st)
        except Exception as e:
            return await q.answer(f"Failed: {e}"[:180], show_alert=True)
        return await q.answer("✅ Posted" if ok else "UPDATE_CHANNEL is not set", show_alert=True)
    elif act in PROMPTS:
        S.put(uid, "edit", field=act, sid=sid)
        await q.answer()
        return await q.message.reply_text(PROMPTS[act] + "\n/cancel to stop.")
    await q.answer()
    t, mk = await _panel(sid)
    try:
        await q.message.edit_text(t, reply_markup=mk)
    except Exception:
        pass


@S.on("edit")
async def h_edit(c, m, st):
    f, sid = st["field"], st["sid"]
    s = await db.get_story(sid)
    text = (m.text or "").strip()
    uid = m.from_user.id
    if f == "ren":
        if not text:
            return await m.reply_text("Send text.")
        await db.update_story(sid, title=text, key=db.norm(text))
    elif f == "photo":
        if not m.photo:
            return await m.reply_text("Send a photo.")
        await db.update_story(sid, photo_ref=await _save_photo(c, m), fid=None)
    elif f == "desc":
        await db.update_story(sid, desc="" if text.lower() == "clear" else text)
    elif f in ("pf", "gn"):
        await db.update_story(sid, **{"platform" if f == "pf" else "genre": "" if text.lower() == "clear" else text})
    elif f == "tt":
        if text.lower() != "clear" and not text.isdigit():
            return await m.reply_text("Send a number, or <code>clear</code>.")
        await db.update_story(sid, total=0 if text.lower() == "clear" else int(text))
    elif f == "bs":
        if not text.isdigit() or not 1 <= int(text) <= 50:
            return await m.reply_text("Send a number between 1 and 50.")
        await db.update_story(sid, bsize=int(text))
    elif f == "ba":
        r = re.match(r"^(\d+)\s*-\s*(\d+)\s*(.*)$", text)
        if not r or int(r.group(1)) > int(r.group(2)):
            return await m.reply_text("Format: <code>21-30</code> or <code>21-30 Part 3</code>")
        bl = list(s.get("batches", []))
        bl.append({"a": int(r.group(1)), "b": int(r.group(2)), "n": r.group(3).strip()})
        await db.update_story(sid, batches=bl, bmode="manual")
    S.clear(uid)
    await m.reply_text("✅ Done.", reply_markup=kb([[btn("⚙️ Open panel", f"m|open|{sid}")]]))


def _ep_from(text):
    p = parse_name_ep(text)
    if p:
        return p[1]
    nums = re.findall(r"(?<!\d)(\d{1,4})(?!\d)", text or "")
    return int(nums[-1]) if nums else None


async def import_range(c, chat_id, a, b, sid, start):
    """Index every media message with id a..b of chat_id into story sid.
    start=None -> episode numbers are read from captions; else numbered in order from start."""
    n, added, skipped, lo, hi = (start or 0), 0, 0, None, 0
    for i in range(a, b + 1, 100):
        msgs = await c.get_messages(chat_id, list(range(i, min(i + 100, b + 1))))
        for msg in msgs:
            if not msg or getattr(msg, "empty", False):
                continue
            media = msg.document or msg.video or msg.audio or msg.voice
            if not media:
                continue
            fname = getattr(media, "file_name", "") or ""
            if start is None:
                ep = _ep_from(msg.caption or fname)
                if ep is None:
                    skipped += 1
                    continue
            else:
                ep, n = n, n + 1
            await db.upsert_episode(sid, ep, chat_id, msg.id, fname, getattr(media, "file_size", 0))
            added += 1
            lo = ep if lo is None else min(lo, ep)
            hi = max(hi, ep)
    if hi:
        await db.touch_story(sid, hi)
    return added, skipped, lo, hi


@S.on("af_first")
async def h_af_first(c, m, st):
    ref = await parse_msg_ref(c, m)
    if not ref:
        return await m.reply_text("❌ Send a t.me message link, or forward the file from the DB channel.")
    _nxt(m.from_user.id, st, "af_last", chat=ref[0], a=ref[1])
    await m.reply_text("✅ First file saved. Now send the <b>LAST</b> file's link (or forward it).")


@S.on("af_last")
async def h_af_last(c, m, st):
    ref = await parse_msg_ref(c, m)
    if not ref:
        return await m.reply_text("❌ Send a t.me message link, or forward the file.")
    if ref[0] != st["chat"] or ref[1] < st["a"]:
        return await m.reply_text("❌ The last file must be in the same channel and after the first one.")
    if ref[1] - st["a"] > 5000:
        return await m.reply_text("❌ Range is too big (max 5000 messages at a time).")
    _nxt(m.from_user.id, st, "af_start", b=ref[1])
    await m.reply_text("🔢 Send the <b>starting episode number</b> (e.g. <code>1</code>): files are numbered in order.\n"
                       "Or send <code>auto</code> to read episode numbers from the captions.")


@S.on("af_start")
async def h_af_start(c, m, st):
    t = (m.text or "").strip().lower()
    if t != "auto" and not t.isdigit():
        return await m.reply_text("Send a number, or <code>auto</code>.")
    S.clear(m.from_user.id)
    wait = await m.reply_text("⏳ Indexing files…")
    try:
        added, skipped, lo, hi = await import_range(c, st["chat"], st["a"], st["b"], st["sid"], None if t == "auto" else int(t))
    except Exception as e:
        return await wait.edit_text(f"❌ Failed: <code>{esc(e)}</code>\nBot must be admin in that channel.")
    msg = f"✅ Added <b>{added}</b> files" + (f" (Ep {lo}–{hi})" if lo is not None else "")
    if skipped:
        msg += f"\n⚠️ Skipped {skipped} files without a readable episode number."
    await wait.edit_text(msg, reply_markup=kb([[btn("⚙️ Open panel", f"m|open|{st['sid']}")]]))


@Client.on_message(filters.command("delep") & filters.private & admin_f)
async def delep(c, m):
    a = m.command[1:]
    if len(a) != 2 or not all(x.isdigit() for x in a):
        return await m.reply_text("Usage: <code>/delep story_id episode_no</code>")
    ok = await db.del_episode(int(a[0]), int(a[1]))
    await m.reply_text("✅ Removed." if ok else "Not found.")


# ---------------- stats / admins / broadcast / backup ----------------
@Client.on_message(filters.command("stats") & filters.private & admin_f)
async def stats(c, m):
    eps = await db.D.episodes.count_documents({})
    up = int(time.time() - START_T)
    await m.reply_text(
        f"📊 <b>Stats</b>\n\n👥 Users: <b>{await db.count_users()}</b>\n📖 Stories: <b>{await db.count_stories(True)}</b>\n"
        f"🎧 Episodes: <b>{eps}</b>\n🗑 Pending deletes: <b>{await db.dq_count()}</b>\n⏱ Uptime: {up // 3600}h {up % 3600 // 60}m")


@Client.on_message(filters.command(["addadmin", "deladmin"]) & filters.private)
async def admins(c, m):
    if not is_owner(m.from_user.id):
        return
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text("Usage: <code>/addadmin user_id</code>")
    uid = int(m.command[1])
    cur = set(db.cfg("admins") or [])
    (cur.add if m.command[0] == "addadmin" else cur.discard)(uid)
    await db.set_cfg("admins", sorted(cur))
    await m.reply_text("✅ Admins: " + (", ".join(f"<code>{x}</code>" for x in sorted(cur)) or "—"))


@Client.on_message(filters.command("broadcast") & filters.private & admin_f)
async def broadcast(c, m):
    src = m.reply_to_message
    if not src:
        return await m.reply_text("Reply to a message with /broadcast")
    ids = await db.all_user_ids()
    st = await m.reply_text(f"📣 Sending to {len(ids)} users…")
    ok = bad = 0
    for uid in ids:
        try:
            await src.copy(uid)
            ok += 1
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
            try:
                await src.copy(uid)
                ok += 1
            except Exception:
                bad += 1
        except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
            await db.del_user(uid)
            bad += 1
        except Exception:
            bad += 1
        await asyncio.sleep(0.05)
    await st.edit_text(f"📣 Done. ✅ {ok} • ❌ {bad}")


@Client.on_message(filters.command("backup") & filters.private & admin_f)
async def backup(c, m):
    await m.reply_document(await make_backup(), caption="🗄 Backup (stories, episodes, settings, users)")


@Client.on_message(filters.command("restore") & filters.private & admin_f)
async def restore(c, m):
    r = m.reply_to_message
    if not r or not r.document:
        return await m.reply_text("Reply to a backup .json file with /restore")
    buf = await r.download(in_memory=True)
    try:
        n = await db.restore(json.loads(bytes(buf.getbuffer()).decode()))
    except Exception as e:
        return await m.reply_text(f"❌ Restore failed: <code>{esc(e)}</code>")
    await m.reply_text(f"✅ Restored {n} records.")
