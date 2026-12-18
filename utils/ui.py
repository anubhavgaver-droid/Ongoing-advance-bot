"""All inline buttons are created here. To change the button look (style / rich format)
for the WHOLE bot, edit btn() only."""
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo


def btn(text, cb=None, url=None, web=None):
    if web:
        return InlineKeyboardButton(text, web_app=WebAppInfo(url=web))
    if url:
        return InlineKeyboardButton(text, url=url)
    return InlineKeyboardButton(text, callback_data=cb or "noop")


def kb(rows):
    return InlineKeyboardMarkup(rows)


def chunk(items, n):
    return [items[i:i + n] for i in range(0, len(items), n)]
