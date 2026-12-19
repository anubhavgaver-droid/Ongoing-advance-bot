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
    arg = m.command[1] if len(m.command) > 1 else ""
    story = None
    if arg.startswith("story_"):
        story = await db.find_story_code(arg[6:])
    elif arg.startswith("s_") and arg[2:].isdigit():
        story = await db.get_story(int(arg[2:]))
    if story:
        await show_card(c, m.chat.id, story["_id"])
        return
    text = (db.cfg("welcome_text") or "Welcome!").replace("{name}", esc(u.first_name or "there"))
    await m.reply_text(text, reply_markup=mk)


@Client.on_message(filters.command("help") & filters.private)
async def help_(c, m):
    await m.reply_text(
        "ℹ️ <b>How to use</b>\n\n• Tap a story on the keyboard\n• Choose a batch, then an episode\n"
        "• Use <b>Next/Back</b> for more stories, or type a name to search\n• <b>View All</b> opens the full list")
