"""Tiny conversation state for admin flows (add story, edit, settings prompts)."""
STATE = {}
HANDLERS = {}


def put(uid, kind, **data):
    STATE[uid] = {"k": kind, **data}


def clear(uid):
    STATE.pop(uid, None)


def on(kind):
    def deco(fn):
        HANDLERS[kind] = fn
        return fn
    return deco
