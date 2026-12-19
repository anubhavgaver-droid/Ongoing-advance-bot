import asyncio
import logging
from pyrogram import Client, enums, idle
import config
from database import db
from utils import tasks
from utils.helpers import log, esc, db_channels
from web.server import start_web

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("pyrogram").setLevel(logging.WARNING)

app = Client(
    "board", api_id=config.API_ID, api_hash=config.API_HASH, bot_token=config.BOT_TOKEN,
    plugins=dict(root="plugins"), parse_mode=enums.ParseMode.HTML, in_memory=True,
)


async def warm_peers():
    """A fresh in-memory session doesn't know the channels yet; resolve them once."""
    ids = {config.LOG_CHANNEL, config.UPDATE_CHANNEL, *db_channels()}
    ids |= {int(ch["id"]) for ch in (db.cfg("fsub_channels") or [])}
    for cid in ids:
        if cid:
            try:
                await app.get_chat(cid)
            except Exception as e:
                logging.warning("cannot access chat %s: %s", cid, e)


async def main():
    await db.init()
    await app.start()
    await warm_peers()
    await start_web(app)
    asyncio.create_task(tasks.delete_loop(app))
    asyncio.create_task(tasks.backup_loop(app))
    asyncio.create_task(tasks.keepalive_loop())
    me = app.me
    await log(app, f"✅ <b>Bot started</b> — @{esc(me.username)}\n📖 Stories: {await db.count_stories(True)} • 👥 Users: {await db.count_users()}")
    logging.info("started as @%s", me.username)
    await idle()
    await app.stop()


if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(main())
