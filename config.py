import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=ENV_FILE, override=False)

APP_NAME = "Aviv Astra"
PROJECT_VERSION = os.getenv("PROJECT_VERSION", "3.20.107").strip() or "3.20.107"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_USER_IDS = {
    int(value.strip())
    for value in os.getenv("OWNER_USER_IDS", "8079498739").split(",")
    if value.strip()
}
DB_PATH = Path(os.getenv("DB_PATH", "data/aviv_astra.sqlite3"))
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", "data/media"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
BLACKLIST_REPLY_COOLDOWN = 5
