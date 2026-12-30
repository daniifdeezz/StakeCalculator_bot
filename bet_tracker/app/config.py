import os
from datetime import datetime

try:
    from zoneinfo import ZoneInfo
except ImportError:                       # pragma: no cover
    ZoneInfo = None

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
# Any OpenRouter model with image input works; check the exact id on
# openrouter.ai/models before changing it.
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "anthropic/claude-sonnet-5.5")
DATA_DIR = os.environ.get("DATA_DIR", "./data")
# Comma-separated Telegram user ids allowed to use the bot. Empty = nobody:
# the bot answers with your id so you can add it.
ALLOWED_USERS = {int(x) for x in os.environ.get("ALLOWED_USERS", "").replace(" ", "").split(",") if x}
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
# Optional second bot (BotFather) only for the alerts followed from the
# extension; without it they come from the tracker's bot.
ALERTS_BOT_TOKEN = os.environ.get("ALERTS_BOT_TOKEN", "")
# Railway sets RAILWAY_PUBLIC_DOMAIN once a public domain is generated. With a
# URL the bot runs on a webhook; without one it falls back to polling (local).
PUBLIC_URL = os.environ.get("PUBLIC_URL") or (
    "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"] if os.environ.get("RAILWAY_PUBLIC_DOMAIN") else "")

LOCAL_TZ_NAME = os.environ.get("BOT_TIMEZONE", "Europe/Madrid")
try:
    LOCAL_TZ = ZoneInfo(LOCAL_TZ_NAME) if ZoneInfo else None
except Exception:
    LOCAL_TZ = None


def now_local():
    """Naive wall-clock time in LOCAL_TZ (every stored timestamp is naive local)."""
    if LOCAL_TZ is None:
        return datetime.now()
    return datetime.now(LOCAL_TZ).replace(tzinfo=None)


def now_str():
    return now_local().strftime("%Y-%m-%d %H:%M")


# The daily copy of the database goes to your chat from this hour on (0-23);
# -1 turns it off.
try:
    BACKUP_HOUR = int(os.environ.get("BACKUP_HOUR", "5"))
except ValueError:
    BACKUP_HOUR = 5
