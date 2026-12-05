from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import ContextTypes

from config import APP_NAME, APP_VERSION
from functions.access import gate, is_owner, status_for
from functions.database import get_user


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    if not await gate(update, context):
        return
    await menu(update, context)


async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    keyboard = [
        [KeyboardButton("👤 Профиль"), KeyboardButton("📚 Помощь")],
        [KeyboardButton("🗂 Секретарь"), KeyboardButton("📊 Статус")],
    ]
    if is_owner(update.effective_user.id):
        keyboard.extend([
            [KeyboardButton("⏳ Заявки"), KeyboardButton("👥 Пользователи")],
            [KeyboardButton("⛔ ЧС"), KeyboardButton("🟡 Пупи-список")],
        ])
    await update.effective_message.reply_text(
        f"🌌 {APP_NAME} v{APP_VERSION}\nГлавное меню:",
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True, is_persistent=True)
    )


async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    user = update.effective_user
    if is_owner(user.id):
        text = (
            "👑 Профиль владельца Aviv Astra\\n"
            f"Telegram ID: {user.id}\\nUsername: @{user.username or 'не указан'}"
        )
    else:
        row = get_user(user.id)
        text = (
            "👤 Ваш профиль Aviv Astra\\n\\n"
            f"Имя: {row['form_name'] or '—'}\\n"
            f"Возраст: {row['age'] or '—'}\\n"
            f"Пол: {row['gender'] or '—'}\\n"
            f"Username: @{row['submitted_username'] or 'не указан'}\\n"
            f"Telegram ID: {user.id}\\n"
            "Статус: одобрен"
        )
    await update.effective_message.reply_text(text)
    try:
        photos = await context.bot.get_user_profile_photos(user.id, limit=1)
        if photos.total_count:
            await update.effective_message.reply_photo(
                photos.photos[0][-1].file_id,
                caption="Текущая аватарка Telegram"
            )
    except Exception:
        # Profile photo visibility depends on what Telegram exposes to the bot.
        pass


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await update.effective_message.reply_text(
        "📚 Справка Aviv Astra\n\n"
        "/start — главное меню\n"
        "/menu — открыть меню\n"
        "/profile — ваш профиль\n"
        "/help — помощь\n"
        "/register — регистрация\n"
        "/status — статус доступа\n"
        "/ping — проверка связи\n"
        "/about — о проекте\n"
        "/secretary — состояние Секретаря\n"
        "/id — Telegram ID\n"
        "/connections — Business-подключения (владелец)\n"
        "/pending — заявки (владелец)\n"
        "/users — статистика пользователей (владелец)\n"
        "/restrict — ограничение доступа (владелец)\n"
        "/unrestrict — снять ограничение (владелец)\n"
        "/blacklist — список ЧС (владелец)\n"
        "/pupi — пупи-список (владелец)\n\n"
        "Неизвестные команды начинаются с / или ! и подскажут открыть /help."
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    user = update.effective_user
    if is_owner(user.id):
        await update.effective_message.reply_text("👑 Статус: владелец, полный доступ.")
        return
    status = status_for(user)
    if status == "blacklisted":
        await gate(update, context)
        return
    if status == "pupi":
        return
    labels = {
        "approved": "Одобрен",
        "pending": "Ожидает рассмотрения",
        "rejected": "Заявка отклонена",
        "unregistered": "Не зарегистрирован",
    }
    await update.effective_message.reply_text(f"Статус: {labels.get(status, status)}")


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return

    import time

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
        "🏓 Aviv Astra — онлайн\n"
        f"📡 Пинг: {latency_ms:.0f} мс\n"
        f"⏱ Время онлайн: {uptime}"
    )


async def about(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await update.effective_message.reply_text(
        f"🌌 {APP_NAME} v{APP_VERSION}\nИнтеллектуальный ассистент для Telegram Business."
    )


async def secretary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await update.effective_message.reply_text(
        "🗂 Секретарь (Logger) сохраняет доступные Telegram Business-сообщения, "
        "версии изменений и уведомления об удалениях."
    )
