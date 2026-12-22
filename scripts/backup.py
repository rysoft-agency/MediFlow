"""Baza zaxira nusxasi. SQLite va PostgreSQL (pg_dump kerak)."""
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from sqlalchemy.engine import make_url  # noqa: E402

from app import config  # noqa: E402

url = make_url(config.DATABASE_URL)
folder = Path("backups")
folder.mkdir(exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

if url.drivername.startswith("sqlite"):
    if not url.database or not Path(url.database).exists():
        sys.exit("Baza fayli topilmadi")
    target = folder / f"clinic-{stamp}.db"
    source, copy = sqlite3.connect(url.database), sqlite3.connect(target)
    with copy:
        source.backup(copy)
    source.close()
    copy.close()
else:
    target = folder / f"clinic-{stamp}.dump"
    env = os.environ | {"PGPASSWORD": url.password or ""}
    subprocess.run(["pg_dump", "-h", url.host or "localhost", "-p", str(url.port or 5432),
                    "-U", url.username, "-Fc", "-f", str(target), url.database], env=env, check=True)
print("Saqlandi:", target)