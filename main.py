import logging
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, MessageHandler,
    TypeHandler, filters
)

from config import APP_NAME, APP_VERSION, BOT_TOKEN, OWNER_USER_IDS, LOG_LEVEL
from database import init_db
from registration import handle_registration_callback, start_registration
from admin import handle_admin_callback
from router import COMMANDS, handle_message, unknown_command
from logger import handle_update as handle_business_update

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
logger = logging.getLogger(APP_NAME)


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Add it as an environment variable in Kerit Cloud.")
    if not OWNER_USER_IDS:
        raise RuntimeError("OWNER_USER_IDS must contain at least one numeric Telegram ID.")

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    for name, handler in COMMANDS.items():
        app.add_handler(CommandHandler(name, handler))
    app.add_handler(CommandHandler("register", start_registration))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    app.add_handler(CallbackQueryHandler(handle_registration_callback, pattern=r"^reg:"))
    app.add_handler(CallbackQueryHandler(handle_admin_callback, pattern=r"^admin:"))
    app.add_handler(MessageHandler(filters.ALL, handle_message), group=1)
    app.add_handler(TypeHandler(type(None), lambda u, c: None), group=2)  # reserved group; no-op
    app.add_handler(TypeHandler(__import__("telegram").Update, handle_business_update), group=2)

    logger.info("%s v%s starting; owners=%s; database=%s",
                APP_NAME, APP_VERSION, len(OWNER_USER_IDS), __import__("config").DB_PATH)
    app.run_polling(
        allowed_updates=[
            "message", "callback_query", "business_connection",
            "business_message", "edited_business_message", "deleted_business_messages"
        ],
        drop_pending_updates=False
    )


if __name__ == "__main__":
    main()
