import os
from dotenv import load_dotenv

load_dotenv()


def _int(key, default=0):
    try:
        return int(str(os.environ.get(key, default)).strip())
    except ValueError:
        return default


API_ID = _int("API_ID")
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
MONGO_URI = os.environ.get("MONGO_URI", "")
DB_NAME = os.environ.get("DB_NAME", "ongoing_board")
OWNER_IDS = [int(x) for x in os.environ.get("OWNER_IDS", "").replace(",", " ").split()
             if x.lstrip("-").isdigit()]
DB_CHANNEL = _int("DB_CHANNEL")
LOG_CHANNEL = _int("LOG_CHANNEL")
UPDATE_CHANNEL = _int("UPDATE_CHANNEL")
PORT = _int("PORT", 8080)
WEB_URL = (os.environ.get("WEB_URL") or os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/")
WORKER_URL = os.environ.get("WORKER_URL", "").rstrip("/")
SHARED_SECRET = os.environ.get("SHARED_SECRET", "")
