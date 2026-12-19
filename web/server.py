import hmac
import json
import time
import asyncio
import logging
from pathlib import Path
from aiohttp import web
from rapidfuzz import process, fuzz
import config
from database import db
from utils.security import hmac_hex, verify_init_data, poster_sig
from utils.browse import story_photo_fid, batches
from utils.deliver import run_action
from utils.helpers import log

APP_HTML = Path(__file__).parent / "app.html"
POSTERS = {}
PER = 12


def _poster(s):
    ref = s.get("photo_ref") or []
    return f"/api/poster/{s['_id']}?v={ref[1]}&s={poster_sig(s['_id'])}" if ref else ""


def _genres(s):
    return [g.strip() for g in (s.get("genre") or "").replace("/", ",").split(",") if g.strip()]


async def health(_):
    return web.Response(text="ok")


async def miniapp(_):
    return web.Response(text=APP_HTML.read_text("utf-8"), content_type="text/html",
                        headers={"Cache-Control": "no-store"})


async def api_info(req):
    return web.json_response({"bot": req.app["client"].me.username})


async def ad_complete(req):
    """Called by the Cloudflare Worker after the viewer finished the ad."""
    raw = await req.read()
    sig = req.headers.get("X-Signature", "")
    if not config.SHARED_SECRET or not hmac.compare_digest(sig, hmac_hex(config.SHARED_SECRET, raw)):
        return web.json_response({"ok": False, "err": "bad_signature"}, status=403)
    try:
        data = json.loads(raw)
        n, uid = str(data["n"]), int(data["u"])
    except Exception:
        return web.json_response({"ok": False, "err": "bad_request"}, status=400)
    doc = await db.claim_ad_req(n, uid)
    if not doc:
        return web.json_response({"ok": False, "err": "expired_or_used"}, status=410)
    c = req.app["client"]
    mode = db.cfg("ad_mode")
    if mode == "timed":
        await db.set_ad_until(uid, time.time() + int(db.cfg("ad_free_hours") or 6) * 3600)
    await log(c, f"📺 Ad completed • user <code>{uid}</code> • mode <b>{mode}</b>", "events")
    asyncio.create_task(run_action(c, uid, doc["action"], bypass_ad=True))
    return web.json_response({"ok": True})


async def api_stories(req):
    d = await req.json()
    if not verify_init_data(d.get("initData", "")):
        return web.json_response({"ok": False}, status=401)
    q = db.norm(d.get("q", ""))
    genre = (d.get("genre") or "").strip().lower()
    status = d.get("status") or ""
    page = max(0, int(d.get("page", 0)))
    everything = await db.list_stories()
    allst = everything
    if genre:
        allst = [s for s in allst if genre in [g.lower() for g in _genres(s)]]
    if status in ("ongoing", "completed"):
        allst = [s for s in allst if s.get("status", "ongoing") == status]
    if q:
        sub = [s for s in allst if q in s["key"]]
        if sub:
            allst = sub
        else:
            hits = process.extract(q, [s["key"] for s in allst], scorer=fuzz.WRatio, limit=60, score_cutoff=55)
            allst = [allst[i] for _, _, i in hits]
    items = [{"sid": s["_id"], "title": s["title"], "ep": s.get("last_ep", 0),
              "status": s.get("status", "ongoing"), "genre": ", ".join(_genres(s)[:2]), "poster": _poster(s)}
             for s in allst[page * PER:(page + 1) * PER]]
    out = {"ok": True, "items": items, "more": len(allst) > (page + 1) * PER, "bot": req.app["client"].me.username}
    if page == 0:
        out["genres"] = sorted({g for s in everything for g in _genres(s)})
    return web.json_response(out)


async def api_story(req):
    d = await req.json()
    if not verify_init_data(d.get("initData", "")):
        return web.json_response({"ok": False}, status=401)
    st = await db.get_story(int(d.get("sid", 0)))
    if not st or st.get("hidden"):
        return web.json_response({"ok": False, "err": "not_found"}, status=404)
    eps = await db.ep_numbers(st["_id"])
    mx = max(eps) if eps else 0
    code = await db.ensure_code(st)
    return web.json_response({
        "ok": True, "sid": st["_id"], "title": st["title"], "desc": st.get("desc", ""),
        "genre": ", ".join(_genres(st)), "platform": st.get("platform", ""), "status": st.get("status", "ongoing"),
        "total": st.get("total") or 0, "available": len(eps), "latest": mx, "poster": _poster(st),
        "ranges": [{"lo": lo, "hi": min(hi, mx)} for _, _, lo, hi in batches(st, eps)],
        "link": f"https://t.me/{req.app['client'].me.username}?start=story_{code}",
    })


async def api_send(req):
    """Mini App range tap -> files go to the user's PM. If the user never started the bot -> redirect."""
    d = await req.json()
    user = verify_init_data(d.get("initData", ""))
    if not user:
        return web.json_response({"ok": False}, status=401)
    try:
        sid, lo, hi = int(d["sid"]), int(d["lo"]), int(d["hi"])
    except Exception:
        return web.json_response({"ok": False}, status=400)
    st = await db.get_story(sid)
    if not st:
        return web.json_response({"ok": False, "err": "not_found"}, status=404)
    c = req.app["client"]
    uid = int(user["id"])
    if not await db.user_exists(uid):
        code = await db.ensure_code(st)
        return web.json_response({"ok": True, "status": "start", "link": f"https://t.me/{c.me.username}?start=story_{code}"})
    asyncio.create_task(run_action(c, uid, f"rg|{sid}|{lo}-{hi}"))
    return web.json_response({"ok": True, "status": "sent"})


async def api_poster(req):
    sid = int(req.match_info["sid"])
    if not hmac.compare_digest(req.query.get("s", ""), poster_sig(sid)):
        return web.Response(status=403)
    st = await db.get_story(sid)
    if not st:
        return web.Response(status=404)
    key = (sid, tuple(st.get("photo_ref") or []))
    data = POSTERS.get(key)
    if data is None:
        c = req.app["client"]
        fid = await story_photo_fid(c, st)
        if not fid:
            return web.Response(status=404)
        f = await c.download_media(fid, in_memory=True)
        data = bytes(f.getbuffer())
        if len(POSTERS) > 150:
            POSTERS.pop(next(iter(POSTERS)))
        POSTERS[key] = data
    return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


async def start_web(client):
    app = web.Application()
    app["client"] = client
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    app.router.add_get("/app", miniapp)
    app.router.add_get("/api/info", api_info)
    app.router.add_post("/api/stories", api_stories)
    app.router.add_post("/api/story", api_story)
    app.router.add_post("/api/send", api_send)
    app.router.add_get("/api/poster/{sid}", api_poster)
    app.router.add_post("/api/ad-complete", ad_complete)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config.PORT).start()
    logging.info("web server on :%s", config.PORT)
