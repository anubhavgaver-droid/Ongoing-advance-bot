import re
import time
import random
import string
import secrets
import datetime as dt
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument, ASCENDING
import config

_mongo = AsyncIOMotorClient(config.MONGO_URI)
D = _mongo[config.DB_NAME]

DEFAULTS = {
    # force-sub
    "fsub_on": False, "fsub_autoapprove": False, "fsub_channels": [],
    # ads (monetag via cloudflare worker)
    "ad_mode": "off",            # off | timed | every
    "ad_free_hours": 6, "worker_url": "",
    # delivery
    "auto_delete": True, "delete_after": 600, "delete_notice": True, "protect": True,
    "caption_tpl": "🎧 <b>{story}</b> — Episode {ep}",
    # batches / keyboard
    "batch_default": "auto", "batch_size": 10, "kb_per_page": 10, "miniapp_on": True,
    # indexing
    "db_channels": [], "kb_batch_per_page": 10,
    "index_on": True, "auto_create": True, "announce_on": True,
    # logs / misc
    "log_events": True, "log_new_user": True, "admin_bypass": True, "backup_on": True,
    "admins": [], "last_backup": 0,
    "welcome_text": "👋 Hello <b>{name}</b>!\n\nPick an ongoing story from the keyboard below 👇\nYou can also type a story name to search.",
}
CFG = {}


def cfg(key):
    return CFG.get(key, DEFAULTS.get(key))


async def init():
    doc = await D.settings.find_one({"_id": "main"}) or {}
    CFG.clear()
    CFG.update({k: v for k, v in doc.items() if k != "_id"})
    await D.episodes.create_index([("sid", ASCENDING), ("ep", ASCENDING)], unique=True)
    await D.stories.create_index("key")
    await D.stories.create_index("code")
    await D.join_requests.create_index([("uid", 1), ("cid", 1)], unique=True)
    await D.delete_queue.create_index("at")
    await D.ad_requests.create_index("n", unique=True)
    await D.ad_requests.create_index("exp", expireAfterSeconds=0)


async def set_cfg(key, value):
    CFG[key] = value
    await D.settings.update_one({"_id": "main"}, {"$set": {key: value}}, upsert=True)


def norm(s):
    return re.sub(r"\W+", " ", (s or "").lower(), flags=re.U).strip()


# ---------------- stories ----------------
async def _next_id():
    d = await D.counters.find_one_and_update(
        {"_id": "sid"}, {"$inc": {"v": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return d["v"]


async def _new_code():
    while True:
        c = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
        if not await D.stories.find_one({"code": c}):
            return c


async def ensure_code(st):
    if not st.get("code"):
        st["code"] = await _new_code()
        await D.stories.update_one({"_id": st["_id"]}, {"$set": {"code": st["code"]}})
    return st["code"]


async def find_story_code(code):
    return await D.stories.find_one({"code": code})


async def add_story(title, desc="", photo_ref=None, **extra):
    key = norm(title)
    if await D.stories.find_one({"key": key}):
        return None
    sid = await _next_id()
    now = time.time()
    doc = {"_id": sid, "title": title.strip(), "key": key, "desc": desc, "photo_ref": photo_ref,
           "status": "ongoing", "hidden": False, "last_ep": 0, "created": now, "updated_at": now,
           "code": await _new_code()}
    doc.update(extra)
    await D.stories.insert_one(doc)
    return doc


async def get_story(sid):
    return await D.stories.find_one({"_id": sid})


async def find_story_key(key):
    return await D.stories.find_one({"key": key})


async def story_keys():
    return [(d["key"], d["_id"]) async for d in D.stories.find({}, {"key": 1})]


async def list_stories(skip=0, limit=0, include_hidden=False):
    q = {} if include_hidden else {"hidden": {"$ne": True}}
    cur = D.stories.find(q).sort("updated_at", -1).skip(skip)
    if limit:
        cur = cur.limit(limit)
    return [d async for d in cur]


async def count_stories(include_hidden=False):
    q = {} if include_hidden else {"hidden": {"$ne": True}}
    return await D.stories.count_documents(q)


async def update_story(sid, **fields):
    await D.stories.update_one({"_id": sid}, {"$set": fields})


async def touch_story(sid, ep):
    await D.stories.update_one({"_id": sid}, {"$set": {"updated_at": time.time()}, "$max": {"last_ep": ep}})


async def delete_story(sid):
    await D.episodes.delete_many({"sid": sid})
    await D.stories.delete_one({"_id": sid})


# ---------------- episodes ----------------
async def upsert_episode(sid, ep, chat_id, msg_id, name, size):
    r = await D.episodes.replace_one(
        {"sid": sid, "ep": ep},
        {"sid": sid, "ep": ep, "chat_id": chat_id, "msg_id": msg_id, "name": name,
         "size": size, "added": time.time()}, upsert=True)
    return r.matched_count > 0


async def ep_numbers(sid):
    return [d["ep"] async for d in D.episodes.find({"sid": sid}, {"ep": 1}).sort("ep", 1)]


async def episodes_in(sid, lo, hi):
    return [d async for d in D.episodes.find({"sid": sid, "ep": {"$gte": lo, "$lte": hi}}).sort("ep", 1)]


async def get_episode(sid, ep):
    return await D.episodes.find_one({"sid": sid, "ep": ep})


async def ep_count(sid):
    return await D.episodes.count_documents({"sid": sid})


async def del_episode(sid, ep):
    r = await D.episodes.delete_one({"sid": sid, "ep": ep})
    return r.deleted_count > 0


# ---------------- users ----------------
async def add_user(uid, name):
    r = await D.users.update_one(
        {"_id": uid}, {"$setOnInsert": {"name": name, "joined": time.time(), "page": 0, "ad_until": 0}}, upsert=True)
    return r.upserted_id is not None


async def get_page(uid):
    d = await D.users.find_one({"_id": uid}, {"page": 1})
    return (d or {}).get("page", 0)


async def set_page(uid, page):
    await D.users.update_one({"_id": uid}, {"$set": {"page": page}})


async def user_exists(uid):
    return await D.users.find_one({"_id": uid}, {"_id": 1}) is not None


async def set_bpage(uid, p):
    await D.users.update_one({"_id": uid}, {"$set": {"bpage": p}}, upsert=True)


async def get_bpage(uid):
    d = await D.users.find_one({"_id": uid}, {"bpage": 1})
    return (d or {}).get("bpage", 0)


async def set_cur(uid, sid):
    await D.users.update_one({"_id": uid}, {"$set": {"cur": sid}}, upsert=True)


async def get_cur(uid):
    d = await D.users.find_one({"_id": uid}, {"cur": 1})
    return (d or {}).get("cur")


async def get_ad_until(uid):
    d = await D.users.find_one({"_id": uid}, {"ad_until": 1})
    return (d or {}).get("ad_until", 0)


async def set_ad_until(uid, ts):
    await D.users.update_one({"_id": uid}, {"$set": {"ad_until": ts}}, upsert=True)


async def all_user_ids():
    return [d["_id"] async for d in D.users.find({}, {"_id": 1})]


async def count_users():
    return await D.users.count_documents({})


async def del_user(uid):
    await D.users.delete_one({"_id": uid})


# ---------------- force-sub join requests ----------------
async def add_req(uid, cid):
    await D.join_requests.update_one({"uid": uid, "cid": cid}, {"$set": {"t": time.time()}}, upsert=True)


async def del_req(uid, cid):
    await D.join_requests.delete_one({"uid": uid, "cid": cid})


async def has_req(uid, cid):
    return await D.join_requests.find_one({"uid": uid, "cid": cid}) is not None


# ---------------- ad requests ----------------
async def new_ad_req(uid, action):
    n = secrets.token_urlsafe(8)
    await D.ad_requests.insert_one({"n": n, "uid": uid, "action": action, "used": False,
                                    "exp": dt.datetime.utcnow() + dt.timedelta(hours=1)})
    return n


async def claim_ad_req(n, uid):
    return await D.ad_requests.find_one_and_update(
        {"n": n, "uid": uid, "used": False, "exp": {"$gt": dt.datetime.utcnow()}},
        {"$set": {"used": True}})


# ---------------- delete queue ----------------
async def dq_add(chat_id, ids, at):
    if ids:
        await D.delete_queue.insert_many([{"chat": chat_id, "mid": i, "at": at} for i in ids])


async def dq_due(now, limit=300):
    return [d async for d in D.delete_queue.find({"at": {"$lte": now}}).limit(limit)]


async def dq_remove(ids):
    if ids:
        await D.delete_queue.delete_many({"_id": {"$in": ids}})


async def dq_count():
    return await D.delete_queue.count_documents({})


# ---------------- backup / restore ----------------
BACKUP_COLS = ("settings", "stories", "episodes", "users", "counters")


async def dump():
    out = {}
    for c in BACKUP_COLS:
        out[c] = [d async for d in D[c].find({})]
    for d in out["episodes"]:
        d.pop("_id", None)
    return out


async def restore(data):
    n = 0
    for c in BACKUP_COLS:
        for d in data.get(c, []):
            if c == "episodes":
                await D.episodes.replace_one({"sid": d["sid"], "ep": d["ep"]}, d, upsert=True)
            else:
                await D[c].replace_one({"_id": d["_id"]}, d, upsert=True)
            n += 1
    await init()
    return n
