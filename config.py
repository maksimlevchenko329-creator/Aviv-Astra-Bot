import os
from pathlib import Path

from dotenv import load_dotenv

# Load the .env file located beside this module. Existing process environment
# variables take precedence, which is useful for hosting-panel overrides.
ENV_FILE = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=ENV_FILE, override=False)

APP_NAME = "Aviv Astra"
APP_VERSION = "0.7.24"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_USER_IDS = {
    int(value.strip())
    for value in os.getenv("OWNER_USER_IDS", "8079498739").split(",")
    if value.strip()
}
# Keep the SQLite database inside the deployed project volume by default.
DB_PATH = Path(os.getenv("DB_PATH", "data/aviv_astra.sqlite3"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
BLACKLIST_REPLY_COOLDOWN = 5
