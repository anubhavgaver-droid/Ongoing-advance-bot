import asyncio
import io
import json
import time
import logging
import aiohttp
import config
from database import db


async def schedule_delete(chat_id, ids, seconds):
    await db.dq_add(chat_id, ids, time.time() + seconds)


async def delete_loop(client):
    """Restart-safe: pending deletions live in MongoDB."""
    while True:
        try:
            due = await db.dq_due(time.time())
            if due:
                by = {}
                for d in due:
                    by.setdefault(d["chat"], []).append(d["mid"])
                for chat, ids in by.items():
                    for i in range(0, len(ids), 100):
                        try:
                            await client.delete_messages(chat, ids[i:i + 100])
                        except Exception as e:
                            logging.warning("delete failed: %s", e)
                await db.dq_remove([d["_id"] for d in due])
        except Exception as e:
            logging.exception("delete_loop: %s", e)
        await asyncio.sleep(15)


async def make_backup():
    data = await db.dump()
    buf = io.BytesIO(json.dumps(data, default=str, ensure_ascii=False).encode())
    buf.name = time.strftime("board-backup-%Y%m%d-%H%M.json")
    return buf


async def backup_loop(client):
    await asyncio.sleep(90)
    while True:
        try:
            if db.cfg("backup_on") and config.LOG_CHANNEL and time.time() - (db.cfg("last_backup") or 0) > 86400:
                await client.send_document(config.LOG_CHANNEL, await make_backup(), caption="🗄 Daily backup")
                await db.set_cfg("last_backup", time.time())
        except Exception as e:
            logging.warning("backup failed: %s", e)
        await asyncio.sleep(1800)


async def keepalive_loop():
    if not config.WEB_URL:
        return
    async with aiohttp.ClientSession() as s:
        while True:
            await asyncio.sleep(600)
            try:
                await s.get(config.WEB_URL + "/health", timeout=aiohttp.ClientTimeout(total=15))
            except Exception:
                pass
