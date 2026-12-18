import logging
from pyrogram import Client, filters
from utils import state as S
from utils.helpers import esc


async def _has(_, __, m):
    return bool(m.from_user) and m.from_user.id in S.STATE

has_state = filters.create(_has)


@Client.on_message(filters.private & has_state & ~filters.regex(r"^/"), group=-1)
async def dispatch(c, m):
    st = S.STATE.get(m.from_user.id)
    fn = S.HANDLERS.get(st["k"]) if st else None
    if fn:
        try:
            await fn(c, m, st)
        except Exception as e:
            logging.exception("state handler")
            await m.reply_text(f"⚠️ {esc(e)}")
    m.stop_propagation()
