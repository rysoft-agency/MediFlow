import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}
WEBAPP_URL = os.getenv("WEBAPP_URL", "")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///clinic.db")
TIMEZONE = ZoneInfo(os.getenv("TIMEZONE", "Asia/Tashkent"))
REMIND_HOURS = int(os.getenv("REMIND_HOURS", "24"))
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
RUN_BOT = os.getenv("RUN_BOT", "1") == "1"
MAX_ACTIVE_PER_PATIENT = int(os.getenv("MAX_ACTIVE_PER_PATIENT", "3"))


def now() -> datetime:
    """Klinika mahalliy vaqti (bazada shu ko'rinishda saqlanadi)."""
    return datetime.now(TIMEZONE).replace(tzinfo=None, microsecond=0)