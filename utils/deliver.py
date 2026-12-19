import time
import asyncio
import logging
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import FloodWait, UserNotParticipant
import config
from database import db
from utils.ui import btn, kb
from utils.helpers import esc, is_admin, fmt_dur, log
from utils.security import sign_ad
from utils.browse import batches
from utils.tasks import schedule_delete

ACTIVE = set()
JOINED = (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.MEMBER)


def worker_url():
    return (db.cfg("worker_url") or config.WORKER_URL or "").rstrip("/")


# ---------------- force-sub ----------------
async def missing_channels(client, uid):
    """Channels the user still has to join. Request-mode channels pass if a request is pending.
    If a user was accepted and later left, the stored request is gone, so the channel shows again."""
    miss = []
    for ch in (db.cfg("fsub_channels") or []):
        cid = int(ch["id"])
        try:
            m = await client.get_chat_member(cid, uid)
            joined = m.status in JOINED or (m.status == ChatMemberStatus.RESTRICTED and getattr(m, "is_member", True))
        except UserNotParticipant:
            joined = False
        except Exception as e:
            logging.warning("fsub check failed for %s: %s", cid, e)
            continue
        if joined:
            await db.del_req(uid, cid)
            continue
        if ch.get("mode") == "request" and await db.has_req(uid, cid):
            continue
        miss.append(ch)
    return miss


async def send_fsub_prompt(client, uid, miss, action):
    rows = []
    for ch in miss:
        label = ("📨 Request to Join " if ch.get("mode") == "request" else "📢 Join ") + ch["title"][:28]
        if ch.get("link"):
            rows.append([btn(label, url=ch["link"])])
    rows.append([btn("🔄 Try Again", f"rt|{action}")])
    await client.send_message(
        uid, "🔒 <b>Join required</b>\n\nJoin (or send a request to) the channel(s) below, then tap <b>Try Again</b>.",
        reply_markup=kb(rows))


# ---------------- ads ----------------
async def ad_required(uid):
    mode = db.cfg("ad_mode")
    if mode not in ("timed", "every") or not worker_url() or not config.SHARED_SECRET:
        return False
    if mode == "timed" and await db.get_ad_until(uid) > time.time():
        return False
    return True


async def send_ad_prompt(client, uid, action):
    n = await db.new_ad_req(uid, action)
    url = f"{worker_url()}/?n={n}&u={uid}&s={sign_ad(n, uid)}"
    if db.cfg("ad_mode") == "timed":
        t = f"watch one short ad to unlock <b>{fmt_dur(int(db.cfg('ad_free_hours')) * 3600)}</b> of free access"
    else:
        t = "watch a short ad to get this file"
    await client.send_message(
        uid, f"📺 <b>Unlock required</b>\n\nPlease {t}.\nYour file is sent automatically right after the ad.",
        reply_markup=kb([[btn("▶️ Watch Ad & Unlock", web=url)]]))


async def gates(client, uid, action, bypass_ad):
    if is_admin(uid) and db.cfg("admin_bypass"):
        return True
    if db.cfg("fsub_on"):
        miss = await missing_channels(client, uid)
        if miss:
            await send_fsub_prompt(client, uid, miss, action)
            return False
    if not bypass_ad and await ad_required(uid):
        await send_ad_prompt(client, uid, action)
        return False
    return True


# ---------------- delivery ----------------
async def send_ep(client, uid, st, ep, _retry=True):
    cap = (db.cfg("caption_tpl") or "").replace("{story}", esc(st["title"])).replace("{ep}", str(ep["ep"]))
    try:
        m = await client.copy_message(uid, ep["chat_id"], ep["msg_id"], caption=cap or None,
                                      protect_content=bool(db.cfg("protect")))
        return m.id
    except FloodWait as e:
        if _retry:
            await asyncio.sleep(e.value + 1)
            return await send_ep(client, uid, st, ep, False)
    except Exception as e:
        await log(client, f"⚠️ Send failed: <b>{esc(st['title'])}</b> Ep {ep['ep']} → <code>{uid}</code>\n<code>{esc(e)}</code>", "events")
    return None


async def run_action(client, uid, action, bypass_ad=False):
    key = (uid, action)
    if key in ACTIVE:
        return
    ACTIVE.add(key)
    try:
        await _run(client, uid, action, bypass_ad)
    except Exception as e:
        logging.exception("run_action")
        await log(client, f"⚠️ run_action error: <code>{esc(e)}</code>", "events")
    finally:
        ACTIVE.discard(key)


async def _run(client, uid, action, bypass_ad):
    try:
        kind, sid, arg = action.split("|")
        sid = int(sid)
    except ValueError:
        return
    st = await db.get_story(sid)
    if not st:
        await client.send_message(uid, "❌ Story not found.")
        return
    if not await gates(client, uid, action, bypass_ad):
        return
    eps = await db.ep_numbers(sid)
    if kind == "ep":
        n = (max(eps) if eps else 0) if arg == "last" else (int(arg) if arg.isdigit() else 0)
        d = await db.get_episode(sid, n)
        docs = [d] if d else []
    elif kind == "rg":
        try:
            lo, hi = (1, 10 ** 9) if arg == "all" else tuple(map(int, arg.split("-")))
        except ValueError:
            return
        docs = await db.episodes_in(sid, lo, hi)
    else:
        b = next((x for x in batches(st, eps) if str(x[0]) == arg), None)
        docs = await db.episodes_in(sid, b[2], b[3]) if b else []
    if not docs:
        await client.send_message(uid, "❌ Episode not available yet.")
        return
    sent = []
    for d in docs:
        mid = await send_ep(client, uid, st, d)
        if mid:
            sent.append(mid)
        if len(docs) > 1:
            await asyncio.sleep(0.6)
    if sent and db.cfg("auto_delete"):
        secs = int(db.cfg("delete_after") or 600)
        ids = list(sent)
        if db.cfg("delete_notice"):
            extra = "🛡 Forwarding and saving are disabled." if db.cfg("protect") else "↪️ Forward them now if you want to keep them."
            nm = await client.send_message(
                uid, f"⏳ <b>{len(sent)} file(s)</b> will be deleted in <b>{fmt_dur(secs)}</b>.\n{extra}")
            ids.append(nm.id)
        await schedule_delete(uid, ids, secs)
