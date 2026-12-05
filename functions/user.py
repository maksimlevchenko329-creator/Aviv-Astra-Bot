import html
import time

from telegram import (
    Update, ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import APP_NAME, APP_VERSION
from functions.access import gate, is_owner, status_for
from functions.database import get_user


# Text labels are intentionally mapped as well as callback buttons:
# this keeps the persistent reply keyboard fully functional.
MENU_TEXT_ACTIONS = {
    "👤 Профиль": "profile",
    "📚 Помощь": "help",
    "🗂 Секретарь": "secretary",
    "📊 Статус": "status",
    "⏳ Заявки": "pending",
    "👥 Пользователи": "users",
    "⛔ ЧС": "blacklist",
    "🟡 Пупи-список": "pupi",
}


def _reply_keyboard(owner: bool):
    keyboard = [
        [
            KeyboardButton("👤 Профиль", style="primary"),
            KeyboardButton("📚 Помощь", style="primary"),
        ],
        [
            KeyboardButton("🗂 Секретарь", style="success"),
            KeyboardButton("📊 Статус", style="primary"),
        ],
    ]
    if owner:
        keyboard.extend([
            [
                KeyboardButton("⏳ Заявки", style="primary"),
                KeyboardButton("👥 Пользователи", style="success"),
            ],
            [
                KeyboardButton("⛔ ЧС", style="danger"),
                KeyboardButton("🟡 Пупи-список", style="primary"),
            ],
        ])
    return ReplyKeyboardMarkup(
        keyboard, resize_keyboard=True, is_persistent=True,
        input_field_placeholder="Выбери раздел Aviv Astra…",
    )


def _inline_keyboard(owner: bool):
    keyboard = [
        [
            InlineKeyboardButton("👤 Профиль", callback_data="menu:profile", style="primary"),
            InlineKeyboardButton("📚 Помощь", callback_data="menu:help", style="primary"),
        ],
        [
            InlineKeyboardButton("🗂 Секретарь", callback_data="menu:secretary", style="success"),
            InlineKeyboardButton("📊 Статус", callback_data="menu:status", style="primary"),
        ],
    ]
    if owner:
        keyboard.extend([
            [
                InlineKeyboardButton("⏳ Заявки", callback_data="menu:pending", style="primary"),
                InlineKeyboardButton("👥 Пользователи", callback_data="menu:users", style="success"),
            ],
            [
                InlineKeyboardButton("⛔ Чёрный список", callback_data="menu:blacklist", style="danger"),
                InlineKeyboardButton("🟡 Пупи-список", callback_data="menu:pupi", style="primary"),
            ],
        ])
    return InlineKeyboardMarkup(keyboard)


async def handle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    query = update.callback_query
    if query is None or not (query.data or "").startswith("menu:"):
        return False

    await query.answer()
    action = query.data.partition(":")[2]
    handlers = {
        "profile": profile,
        "help": help_command,
        "secretary": secretary,
        "status": status_command,
    }
    if is_owner(update.effective_user.id if update.effective_user else None):
        from functions.admin import pending_command, users_command, blocklist_command, pupi_command
        handlers.update({
            "pending": pending_command,
            "users": users_command,
            "blacklist": blocklist_command,
            "pupi": pupi_command,
        })
    handler = handlers.get(action)
    if handler is None:
        await query.message.reply_text("Раздел не найден. Открой /menu ещё раз.")
        return True
    await handler(update, context)
    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    if not await gate(update, context):
        return
    await menu(update, context)


async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    owner = is_owner(update.effective_user.id)
    text = (
        f"🌌 <b>{html.escape(APP_NAME)}</b> <code>v{html.escape(APP_VERSION)}</code>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>Главное меню</b>\n"
        "<i>Выбери нужный раздел ниже.</i>\n\n"
        "🔹 Быстрый доступ к функциям\n"
        "🔹 Кнопки под сообщением и в клавиатуре"
    )
    await update.effective_message.reply_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=_inline_keyboard(owner),
    )
    # Persistent keyboard is kept for users who prefer sending button labels as text.
    await update.effective_message.reply_text(
        "⌨️ <b>Панель быстрого доступа</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=_reply_keyboard(owner),
    )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    user = update.effective_user
    if is_owner(user.id):
        text = (
            "👑 <b>Профиль владельца Aviv Astra</b>\n\n"
            f"🆔 Telegram ID: <code>{user.id}</code>\n"
            f"🔗 Username: @{html.escape(user.username or 'не указан')}"
        )
    else:
        row = get_user(user.id)
        text = (
            "👤 <b>Ваш профиль Aviv Astra</b>\n\n"
            f"📝 Имя: {html.escape(row['form_name'] or '—')}\n"
            f"🎂 Возраст: {html.escape(str(row['age'] or '—'))}\n"
            f"⚧ Пол: {html.escape(row['gender'] or '—')}\n"
            f"🔗 Username: @{html.escape(row['submitted_username'] or 'не указан')}\n"
            f"🆔 Telegram ID: <code>{user.id}</code>\n"
            "🟢 Статус: одобрен"
        )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)
    try:
        photos = await context.bot.get_user_profile_photos(user.id, limit=1)
        if photos.total_count:
            await update.effective_message.reply_photo(
                photos.photos[0][-1].file_id,
                caption="🖼 <b>Текущая аватарка Telegram</b>",
                parse_mode=ParseMode.HTML,
            )
    except Exception:
        # Profile photo visibility depends on what Telegram exposes to the bot.
        pass


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await update.effective_message.reply_text(
        "📚 <b>Справка Aviv Astra</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>Основное</b>\n"
        "/start — запуск и меню\n"
        "/menu — открыть меню\n"
        "/profile — ваш профиль\n"
        "/help — эта справка\n"
        "/register — регистрация\n"
        "/status — статус доступа\n"
        "/ping — проверка связи\n"
        "/about — о проекте\n"
        "/secretary — состояние Секретаря\n"
        "/id — Telegram ID\n\n"
        "<b>Команды владельца</b>\n"
        "/connections — Business-подключения\n"
        "/pending — ожидающие заявки\n"
        "/users — статистика пользователей\n"
        "/restrict — ограничить доступ\n"
        "/unrestrict — снять ограничение\n"
        "/blacklist — чёрный список\n"
        "/pupi — пупи-список\n\n"
        "<i>Можно нажимать кнопки меню или отправлять их названия текстом.</i>\n"
        "<i>Также поддерживаются команды с префиксом !</i>",
        parse_mode=ParseMode.HTML,
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    user = update.effective_user
    if is_owner(user.id):
        await update.effective_message.reply_text(
            "👑 <b>Статус:</b> владелец, полный доступ.",
            parse_mode=ParseMode.HTML,
        )
        return
    status = status_for(user)
    if status == "blacklisted":
        await gate(update, context)
        return
    if status == "pupi":
        return
    labels = {
        "approved": "🟢 Одобрен",
        "pending": "🟡 Ожидает рассмотрения",
        "rejected": "🔴 Заявка отклонена",
        "unregistered": "⚪ Не зарегистрирован",
    }
    await update.effective_message.reply_text(
        f"<b>Статус:</b> {labels.get(status, html.escape(status))}",
        parse_mode=ParseMode.HTML,
    )


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return

    started = context.application.bot_data.get("started_monotonic")
    if started:
        total = max(0, int(time.monotonic() - started))
        days, remainder = divmod(total, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)
        parts = []
        if days:
            parts.append(f"{days} дн.")
        if hours or days:
            parts.append(f"{hours} ч.")
        if minutes or hours or days:
            parts.append(f"{minutes} мин.")
        parts.append(f"{seconds} сек.")
        uptime = " ".join(parts)
    else:
        uptime = "неизвестно"

    before_send = time.perf_counter()
    response = await update.effective_message.reply_text(
        "🏓 Проверяю соединение с Telegram..."
    )
    latency_ms = (time.perf_counter() - before_send) * 1000
    await response.edit_text(
        "🏓 <b>Aviv Astra — онлайн</b>\n"
        f"📡 Пинг Telegram API: <code>{latency_ms:.0f} мс</code>\n"
        f"⏱ Время онлайн: {html.escape(uptime)}",
        parse_mode=ParseMode.HTML,
    )


async def about(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await update.effective_message.reply_text(
        f"🌌 <b>{html.escape(APP_NAME)}</b> <code>v{html.escape(APP_VERSION)}</code>\n"
        "<i>Интеллектуальный ассистент для Telegram Business.</i>",
        parse_mode=ParseMode.HTML,
    )


async def secretary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await update.effective_message.reply_text(
        "🗂 <b>Секретарь (Logger)</b>\n\n"
        "Сохраняет доступные Telegram Business-сообщения, "
        "версии изменений и уведомления об удалениях.",
        parse_mode=ParseMode.HTML,
    )
