import os
from pathlib import Path

APP_NAME = "Aviv Astra"
APP_VERSION = "0.4.0"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_USER_IDS = {
    int(value.strip())
    for value in os.getenv("OWNER_USER_IDS", "8079498739").split(",")
    if value.strip()
}
# Kerit Cloud provides persistent server storage, but its mount path can vary.
# Use a relative path by default so the database stays inside the deployed project volume.
DB_PATH = Path(os.getenv("DB_PATH", "data/aviv_astra.sqlite3"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
BLACKLIST_REPLY_COOLDOWN = 5
