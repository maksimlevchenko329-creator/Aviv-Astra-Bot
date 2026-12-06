import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=ENV_FILE, override=False)

APP_NAME = "Aviv Astra"
BOT_VERSION = "2.12.45"
APP_VERSION = os.getenv("APP_VERSION", "2.12.46").strip() or "2.12.46"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_USER_IDS = {
    int(value.strip())
    for value in os.getenv("OWNER_USER_IDS", "8079498739").split(",")
    if value.strip()
}
DB_PATH = Path(os.getenv("DB_PATH", "data/aviv_astra.sqlite3"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
BLACKLIST_REPLY_COOLDOWN = 5
