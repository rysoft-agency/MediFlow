"""Telegramsiz brauzerda ko'rish uchun imzolangan lokal havola (24 soat amal qiladi).

Ishlatish: python scripts/dev_link.py [telegram_id]
ID berilmasa, birinchi administrator sifatida kiradi."""
import json
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlencode

sys.path.insert(0, str(Path(__file__).parent.parent))
from app import config  # noqa: E402
from app.auth import sign  # noqa: E402

if not config.BOT_TOKEN or not config.ADMIN_IDS:
    sys.exit(".env faylida BOT_TOKEN va ADMIN_IDS ni to'ldiring")
data = {"auth_date": str(int(time.time())), "user": json.dumps({"id": int(sys.argv[1]) if len(sys.argv) > 1 else min(config.ADMIN_IDS)})}
data["hash"] = sign(data, config.BOT_TOKEN)
print(f"http://127.0.0.1:{config.PORT}/#tgWebAppData={quote(urlencode(data))}")