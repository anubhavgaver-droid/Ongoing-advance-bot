from pyrogram import Client
from database import db


def _chan(cid):
    for ch in (db.cfg("fsub_channels") or []):
        if int(ch["id"]) == cid:
            return ch
    return None


@Client.on_chat_join_request()
async def on_request(c, r):
    ch = _chan(r.chat.id)
    if not ch:
        return
    if db.cfg("fsub_autoapprove") and ch.get("mode") == "request":
        try:
            await c.approve_chat_join_request(r.chat.id, r.from_user.id)
            await db.del_req(r.from_user.id, r.chat.id)
            return
        except Exception:
            pass
    await db.add_req(r.from_user.id, r.chat.id)


@Client.on_chat_member_updated()
async def on_member(c, u):
    """Accepted (became member) or left/kicked -> the old request is no longer valid."""
    if not _chan(u.chat.id):
        return
    cm = u.new_chat_member or u.old_chat_member
    user = getattr(cm, "user", None)
    if user:
        await db.del_req(user.id, u.chat.id)
