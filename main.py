import asyncio
import logging
import os
import time
from datetime import datetime, timezone

from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, MessageHandler,
    TypeHandler, Defaults, filters
)

from telegram.constants import ParseMode

from config import APP_NAME, PROJECT_VERSION, BOT_TOKEN, OWNER_USER_IDS, LOG_LEVEL, DB_PATH
from functions.database import init_db
from functions.registration import handle_registration_callback
from functions.admin import handle_admin_callback
from functions.router import COMMANDS, handle_message, unknown_command
from functions.user import handle_menu_callback
from functions.logger import handle_update as handle_business_update
from functions.api import API_ENABLED, API_PORT, start_api_server
from functions.tunnel import start_quick_tunnel, wait_for_public_url, publish_origin_to_worker
from functions.supabase_gateway import publish_origin_to_supabase

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
logger = logging.getLogger(APP_NAME)


async def on_error(update: object, context) -> None:
    error = context.error
    if error is None:
        logger.error("Unknown application error; update=%r", update)
        return
    logger.error("Unhandled Telegram update error; update=%r", update,
                 exc_info=(type(error), error, error.__traceback__))


def format_uptime(seconds: float) -> str:
    total = max(0, int(seconds))
    days, remainder = divmod(total, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f"{days} дн.")
    if hours or days:
        parts.append(f"{hours} ч.")
    if minutes or hours or days:
        parts.append(f"{minutes} мин.")
    parts.append(f"{secs} сек.")
    return " ".join(parts)


async def notify_tunnel_ready(app: Application) -> None:
    """Verify Quick Tunnel and publish it to Supabase, retaining Cloudflare fallback."""
    tunnel_url = await asyncio.to_thread(wait_for_public_url, 900.0, 5.0)
    if tunnel_url:
        supabase_ready = await asyncio.to_thread(publish_origin_to_supabase, tunnel_url)
        if supabase_ready:
            message = (
                "🔐 <b>ПОСТОЯННЫЙ HTTPS API SUPABASE ОБНОВЛЁН</b>\n"
                "<code>https://stdvjnekembqvgwrbesx.supabase.co/functions/v1/gateway</code>\n"
                "✅ Quick Tunnel проверен и опубликован в новом шлюзе."
            )
        else:
            cloudflare_ready = await asyncio.to_thread(publish_origin_to_worker, tunnel_url)
            if cloudflare_ready:
                message = (
                    "⚠️ <b>SUPABASE GATEWAY НЕ ОБНОВЛЁН</b>\n"
                    "Старый Cloudflare Worker остался резервным адресом.\n"
                    "Проверь SUPABASE_GATEWAY_UPDATE_TOKEN."
                )
            else:
                message = (
                    "⚠️ <b>ВРЕМЕННЫЙ HTTPS API РАБОТАЕТ</b>\n"
                    f"<code>{tunnel_url}</code>\n"
                    "❗ Постоянные шлюзы не обновлены. Проверь настройки токенов."
                )
    else:
        message = (
            "⚠️ <b>HTTPS API НЕ ПОДТВЕРЖДЁН</b>\n"
            "Cloudflare выдал адрес, но публичный DNS/HTTPS и /v1/health "
            "не прошли проверку за 15 минут. Адрес не опубликован."
        )
    for owner_id in OWNER_USER_IDS:
        try:
            await app.bot.send_message(chat_id=owner_id, text=message)
        except Exception:
            logger.exception("Could not send tunnel readiness notification to owner %s.", owner_id)


async def notify_owners_online(app: Application) -> None:
    app.bot_data["started_monotonic"] = time.monotonic()
    started_at = datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M:%S UTC")
    message = (
        f"🌌 <b>{APP_NAME}</b>\n"
        f"🚀 Версия проекта: <code>v{PROJECT_VERSION}</code>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🟢 <b>СИСТЕМА ЗАПУЩЕНА</b>\n"
        f"🕒 Время запуска: <code>{started_at}</code>\n"
        "⚙️ Режим: <code>Long Polling</code>"
    )
    tunnel_enabled = os.getenv("CLOUDFLARE_TUNNEL_ENABLED", "1").strip().lower() not in {
        "0", "false", "no", "off"
    }
    if API_ENABLED and tunnel_enabled:
        message += (
            "\n\n⏳ <b>Проверка HTTPS API</b>"
            "\nПроверяю публичный DNS, TLS и /v1/health. "
            "Адрес будет отправлен только после успешной проверки."
        )
    elif not API_ENABLED:
        message += "\n\nℹ️ <b>Management API отключён.</b>"
    else:
        message += "\n\nℹ️ <b>Cloudflare Tunnel отключён настройкой.</b>"

    for owner_id in OWNER_USER_IDS:
        try:
            await app.bot.send_message(chat_id=owner_id, text=message)
        except Exception:
            logger.exception(
                "Could not send startup notification to owner %s. "
                "The owner must open the bot chat and press /start first.",
                owner_id
            )

    if API_ENABLED and tunnel_enabled:
        app.create_task(notify_tunnel_ready(app), name="notify-public-tunnel-readiness")


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Create a .env file beside main.py using .env.example.")
    if not OWNER_USER_IDS:
        raise RuntimeError("OWNER_USER_IDS must contain at least one numeric Telegram ID.")

    init_db()
    start_api_server()
    start_quick_tunnel(API_PORT, API_ENABLED)
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .defaults(Defaults(parse_mode=ParseMode.HTML))
        .post_init(notify_owners_online)
        .build()
    )

    for name, handler in COMMANDS.items():
        app.add_handler(CommandHandler(name, handler))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    app.add_handler(CallbackQueryHandler(handle_registration_callback, pattern=r"^reg:"))
    app.add_handler(CallbackQueryHandler(handle_menu_callback, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(handle_admin_callback, pattern=r"^admin:"))
    app.add_error_handler(on_error)
    app.add_handler(MessageHandler(filters.ALL, handle_message), group=1)
    from telegram import Update
    app.add_handler(TypeHandler(Update, handle_business_update), group=2)

    logger.info("%s project v%s; owners=%s; database=%s starting",
                APP_NAME, PROJECT_VERSION, len(OWNER_USER_IDS), DB_PATH)
    app.run_polling(
        allowed_updates=[
            "message", "callback_query", "business_connection",
            "business_message", "edited_business_message", "deleted_business_messages"
        ],
        drop_pending_updates=False
    )


if __name__ == "__main__":
    main()
