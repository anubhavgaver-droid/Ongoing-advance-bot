import asyncio
from pyrogram import Client, filters
from utils.deliver import run_action


@Client.on_callback_query(filters.regex(r"^(ep|all)\|"))
async def cb_action(c, q):
    await q.answer("📤 Preparing…")
    asyncio.create_task(run_action(c, q.from_user.id, q.data))


@Client.on_callback_query(filters.regex(r"^rt\|"))
async def cb_retry(c, q):
    await q.answer()
    try:
        await q.message.delete()
    except Exception:
        pass
    asyncio.create_task(run_action(c, q.from_user.id, q.data[3:]))
