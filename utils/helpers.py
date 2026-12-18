import re
import html
import logging
from pyrogram import filters
import config
from database import db


def esc(s):
    return html.escape(str(s), quote=False)


def is_owner(uid):
    return uid in config.OWNER_IDS


def is_admin(uid):
    return uid in config.OWNER_IDS or uid in (db.cfg("admins") or [])


async def _adm(_, __, u):
    return bool(u.from_user) and is_admin(u.from_user.id)

admin_f = filters.create(_adm)


def fmt_dur(sec):
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        m, s = divmod(sec, 60)
        return f"{m} min" + (f" {s}s" if s else "")
    h, r = divmod(sec, 3600)
    m = r // 60
    return f"{h} hr" + (f" {m} min" if m else "")


async def log(client, text, kind="always"):
    """kind: always | events | users"""
    if not config.LOG_CHANNEL:
        return
    if kind == "events" and not db.cfg("log_events"):
        return
    if kind == "users" and not db.cfg("log_new_user"):
        return
    try:
        await client.send_message(config.LOG_CHANNEL, text)
    except Exception as e:
        logging.warning("log failed: %s", e)


# ---- "Story Name Ep 12" parsing for auto-index ----
_EP_RES = [
    re.compile(r"^(?P<n>.+?)[\s.\-|:•\[\(]*\b(?:episode|ep|part|pt)\.?[\s.\-#:]*(?P<e>\d{1,5})\b", re.I),
    re.compile(r"^(?P<n>.+?)[\s.\-|:•]+(?P<e>\d{1,5})\s*[\]\)]?\s*$", re.I),
]


def clean_name(s):
    s = re.sub(r"[_.]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -|:•[]()~")
    return s


def parse_name_ep(text):
    if not text:
        return None
    first = text.strip().splitlines()[0]
    first = re.sub(r"\.(mp3|m4a|mp4|mkv|aac|ogg|wav|zip|pdf|opus)$", "", first, flags=re.I)
    first = first.replace("_", " ")
    for r in _EP_RES:
        m = r.match(first)
        if m:
            name = clean_name(m.group("n"))
            if len(name) >= 2:
                return name, int(m.group("e"))
    return None
