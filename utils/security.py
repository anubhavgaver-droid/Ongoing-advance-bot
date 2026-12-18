import hmac
import hashlib
import json
import time
from urllib.parse import parse_qsl
import config


def hmac_hex(secret, data):
    if isinstance(data, str):
        data = data.encode()
    return hmac.new(secret.encode(), data, hashlib.sha256).hexdigest()


def sign_ad(n, uid):
    return hmac_hex(config.SHARED_SECRET, f"{n}.{uid}")[:32]


def poster_sig(sid):
    return hmac_hex(config.SHARED_SECRET or config.BOT_TOKEN, f"poster.{sid}")[:24]


def verify_init_data(init_data, max_age=86400):
    """Validate Telegram WebApp initData, return the user dict or None."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got = pairs.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", config.BOT_TOKEN.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get("auth_date", 0)) > max_age:
            return None
        return json.loads(pairs["user"])
    except Exception:
        return None
