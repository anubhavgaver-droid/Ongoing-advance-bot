from pyrogram import Client, filters
from database import db
from utils.helpers import esc, log
from utils.browse import main_kb, show_card


@Client.on_message(filters.command("start") & filters.private)
async def start(c, m):
    u = m.from_user
    new = await db.add_user(u.id, u.first_name or "")
    if new:
        uname = f"@{u.username}" if u.username else "—"
        await log(c, f"👤 <b>New user</b>\n{esc(u.first_name)} • {esc(uname)} • <code>{u.id}</code>", "users")
    mk, page, pages, total = await main_kb(await db.get_page(u.id))
    if len(m.command) > 1 and m.command[1].startswith("s_") and m.command[1][2:].isdigit():
        await show_card(c, m.chat.id, int(m.command[1][2:]))
        if new:
            await m.reply_text("📚 Use the keyboard below to browse more stories.", reply_markup=mk)
        return
    text = (db.cfg("welcome_text") or "Welcome!").replace("{name}", esc(u.first_name or "there"))
    await m.reply_text(text, reply_markup=mk)


@Client.on_message(filters.command("help") & filters.private)
async def help_(c, m):
    await m.reply_text(
        "ℹ️ <b>How to use</b>\n\n• Tap a story on the keyboard\n• Choose a batch, then an episode\n"
        "• Use <b>Next/Back</b> for more stories, or type a name to search\n• <b>View All</b> opens the full list")
