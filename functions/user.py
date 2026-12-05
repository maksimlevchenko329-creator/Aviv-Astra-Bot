import html
import time

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    InputMediaPhoto, ReplyKeyboardRemove,
)
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import APP_NAME, APP_VERSION
from functions.access import gate, is_owner, status_for
from functions.database import get_user, db, list_users


def _button(text: str, action: str, style: str = "primary"):
    return InlineKeyboardButton(text, callback_data=f"menu:{action}", style=style)


def _home_keyboard(owner: bool):
    rows = [
        [_button("👤 Профиль", "profile", "primary"),
         _button("📚 Помощь", "help", "primary")],
        [_button("📊 Статус", "status", "primary"),
         _button("🗂 Секретарь", "secretary", "success")],
        [_button("⚙️ Настройки", "settings", "primary"),
         _button("🤖 Автоматизация", "connect", "success")],
    ]
    if owner:
        rows.extend([
            [_button("⏳ Заявки", "pending", "primary"),
             _button("👥 Пользователи", "users", "success")],
            [_button("⛔ Чёрный список", "blacklist", "danger"),
             _button("🟡 Пупи-список", "pupi", "primary")],
            [_button("🔌 Подключения", "connections", "primary")],
        ])
    return InlineKeyboardMarkup(rows)


def _back_keyboard(owner: bool):
    return InlineKeyboardMarkup([
        [_button("⬅️ Главное меню", "home", "primary")],
        [_button("⚙️ Настройки", "settings", "primary"),
         _button("🤖 Автоматизация", "connect", "success")],
    ])


def _settings_keyboard():
    return InlineKeyboardMarkup([
        [_button("🤖 Как подключить бота", "connect", "success")],
        [_button("⬅️ Главное меню", "home", "primary")],
    ])


def _connect_keyboard():
    return InlineKeyboardMarkup([
        [_button("⚙️ Настройки", "settings", "primary"),
         _button("⬅️ Главное меню", "home", "primary")],
    ])


def _home_text():
    return (
        f"🌌 <b>{html.escape(APP_NAME)}</b> <code>v{html.escape(APP_VERSION)}</code>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>Главное меню</b>\n"
        "<i>Выбери нужный раздел.</i>\n\n"
        "👤 Профиль и данные аккаунта\n"
        "🗂 Инструменты Секретаря\n"
        "🤖 Автоматизация чатов и настройки"
    )


async def _profile_view(user, context):
    if is_owner(user.id):
        name = user.full_name or "—"
        age = "—"
        gender = "—"
        status = "👑 Владелец · полный доступ"
        username = user.username or "не указан"
    else:
        row = get_user(user.id)
        name = (row["form_name"] if row else None) or user.full_name or "—"
        age = str(row["age"]) if row and row["age"] else "—"
        gender = (row["gender"] if row else None) or "—"
        username = (row["submitted_username"] if row else None) or user.username or "не указан"
        status = {
            "approved": "🟢 Одобрен",
            "pending": "🟡 Ожидает рассмотрения",
            "rejected": "🔴 Отклонён",
            "blacklisted": "⛔ Доступ закрыт",
            "pupi": "🟡 Временное ограничение",
        }.get(status_for(user), "⚪ Не зарегистрирован")

    text = (
        "👤 <b>ПРОФИЛЬ ПОЛЬЗОВАТЕЛЯ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📝 <b>Имя:</b> {html.escape(str(name))}\n"
        f"🎂 <b>Возраст:</b> {html.escape(str(age))}\n"
        f"⚧ <b>Пол:</b> {html.escape(str(gender))}\n"
        f"🔗 <b>Username:</b> @{html.escape(str(username))}\n"
        f"🆔 <b>Telegram ID:</b> <code>{user.id}</code>\n"
        f"📌 <b>Статус:</b> {status}"
    )
    photo_id = None
    try:
        photos = await context.bot.get_user_profile_photos(user.id, limit=1)
        if photos.total_count and photos.photos and photos.photos[0]:
            photo_id = photos.photos[0][-1].file_id
    except Exception:
        photo_id = None
    if not photo_id:
        text += "\n\n🖼 <i>Аватарка Telegram не найдена или недоступна боту.</i>"
    return text, photo_id


async def _view(action: str, user, context):
    owner = is_owner(user.id)
    if action == "home":
        return _home_text(), _home_keyboard(owner), None
    if action == "profile":
        text, photo = await _profile_view(user, context)
        return text, _back_keyboard(owner), photo
    if action == "help":
        text = (
            "📚 <b>СПРАВКА AVIV ASTRA</b>\n━━━━━━━━━━━━━━━━━━\n"
            "<b>Основное</b>\n"
            "/start — запуск\n/menu — главное меню\n/profile — профиль\n"
            "/settings — настройки\n/help — справка\n/status — статус\n"
            "/ping — проверка связи\n/about — о проекте\n/secretary — Секретарь\n"
            "/register — регистрация\n\n"
            "<b>Команды владельца</b>\n/connections — подключения через автоматизацию чатов\n"
            "/pending — заявки\n/users — пользователи\n/restrict и /unrestrict — ограничения\n"
            "/blacklist — ЧС\n/pupi — временные ограничения"
        )
        return text, _back_keyboard(owner), None
    if action == "status":
        if owner:
            label = "👑 Владелец · полный доступ"
        else:
            label = {
                "approved": "🟢 Одобрен",
                "pending": "🟡 Ожидает рассмотрения",
                "rejected": "🔴 Заявка отклонена",
                "blacklisted": "⛔ Доступ закрыт",
                "pupi": "🟡 Временное ограничение",
                "unregistered": "⚪ Не зарегистрирован",
            }.get(status_for(user), "⚪ Не зарегистрирован")
        return f"📊 <b>СТАТУС ДОСТУПА</b>\n━━━━━━━━━━━━━━━━━━\n{label}", _back_keyboard(owner), None
    if action == "secretary":
        with db() as conn:
            count = conn.execute("SELECT COUNT(*) n FROM messages").fetchone()["n"]
            deleted = conn.execute("SELECT COUNT(*) n FROM messages WHERE is_deleted=1").fetchone()["n"]
            versions = conn.execute("SELECT COUNT(*) n FROM message_versions").fetchone()["n"]
            links = conn.execute("SELECT COUNT(*) n FROM business_connections WHERE is_enabled=1").fetchone()["n"]
        text = (
            "🗂 <b>СЕКРЕТАРЬ · LOGGER</b>\n━━━━━━━━━━━━━━━━━━\n"
            "Журнал событий переписки, полученных через «Автоматизацию чатов».\n\n"
            f"🔌 Активных подключений: <b>{links}</b>\n"
            f"💬 Сообщений: <b>{count}</b>\n"
            f"🗑 Удалённых: <b>{deleted}</b>\n"
            f"🧾 Версий: <b>{versions}</b>"
        )
        return text, _back_keyboard(owner), None
    if action == "settings":
        text = (
            "⚙️ <b>НАСТРОЙКИ AVIV ASTRA</b>\n━━━━━━━━━━━━━━━━━━\n"
            "Подключение бота к твоему аккаунту через встроенную функцию Telegram.\n\n"
            "📲 Открой Telegram → Настройки → Аккаунт → «Автоматизация чатов».\n"
            "🤖 Выбери <b>Aviv Astra</b> (@AvivAstra_bot).\n"
            "🔐 Настрой доступные чаты, исключения и разрешения.\n\n"
            "💡 Для этого не нужна подписка Telegram Premium."
        )
        return text, _settings_keyboard(), None
    if action == "connect":
        text = (
            "🔗 <b>ПОДКЛЮЧЕНИЕ К АККАУНТУ</b>\n━━━━━━━━━━━━━━━━━━\n"
            "Aviv Astra подключается через встроенную функцию <b>«Автоматизация чатов»</b>. "
            "Отдельная подписка Telegram Premium или платный тариф Telegram Business не требуются.\n\n"
            "<b>Как подключить:</b>\n"
            "1. Открой <b>Настройки</b> Telegram.\n"
            "2. Перейди в <b>Аккаунт</b>.\n"
            "3. Открой <b>Автоматизация чатов</b>.\n"
            "4. Выбери <b>Aviv Astra</b> (@AvivAstra_bot).\n"
            "5. Выбери чаты и выдай необходимые разрешения.\n\n"
            "<b>Важно для работы бота:</b> владелец Aviv Astra должен один раз включить "
            "<b>Secretary Mode</b> для бота в @BotFather. После этого Telegram сможет "
            "передавать боту разрешённые сообщения и события подключения.\n\n"
            "⚠️ Не нужно добавлять Aviv Astra в каждый личный чат отдельно - "
            "доступ настраивается в разделе «Автоматизация чатов»."
        )
        return text, _connect_keyboard(), None
    if action == "connections":
        if not owner:
            return "⛔ <b>Раздел доступен только владельцу.</b>", _back_keyboard(owner), None
        with db() as conn:
            rows = conn.execute(
                "SELECT connection_id,is_enabled,rights_json FROM business_connections ORDER BY updated_at DESC"
            ).fetchall()
        if not rows:
            text = "🔌 <b>BUSINESS-ПОДКЛЮЧЕНИЯ</b>\n━━━━━━━━━━━━━━━━━━\nПока нет подключённых аккаунтов."
        else:
            lines = ["🔌 <b>BUSINESS-ПОДКЛЮЧЕНИЯ</b>", "━━━━━━━━━━━━━━━━━━"]
            for row in rows:
                lines.append(
                    f"▫️ <code>{html.escape(row['connection_id'][:18])}…</code> — "
                    f"{'🟢 активно' if row['is_enabled'] else '🔴 отключено'}"
                )
            text = "\n".join(lines)
        return text, _back_keyboard(owner), None
    if action in {"pending", "users", "blacklist", "pupi"}:
        if not owner:
            return "⛔ <b>Раздел доступен только владельцу.</b>", _back_keyboard(owner), None
        status_filter = {"pending": "pending", "blacklist": "blacklisted", "pupi": "pupi"}.get(action)
        rows = list_users(status_filter)
        titles = {
            "pending": "⏳ <b>ОЖИДАЮЩИЕ ЗАЯВКИ</b>",
            "users": "👥 <b>ПОЛЬЗОВАТЕЛИ AVIV ASTRA</b>",
            "blacklist": "⛔ <b>ЧЁРНЫЙ СПИСОК</b>",
            "pupi": "🟡 <b>ПУПИ-СПИСОК</b>",
        }
        lines = [titles[action], "━━━━━━━━━━━━━━━━━━"]
        if action == "users":
            counts = {}
            for row in rows:
                counts[row["status"]] = counts.get(row["status"], 0) + 1
            lines.append(f"Всего пользователей: <b>{len(rows)}</b>")
            lines.extend(f"▫️ {html.escape(str(key))}: <b>{value}</b>" for key, value in sorted(counts.items()))
        else:
            for row in rows[:30]:
                label = row["form_name"] or row["first_name"] or "без имени"
                lines.append(f"▫️ {html.escape(str(label))} · <code>{row['user_id']}</code>")
            if not rows:
                lines.append("Список пуст.")
            if len(rows) > 30:
                lines.append(f"… и ещё {len(rows) - 30}")
        return "\n".join(lines), _back_keyboard(owner), None
    return "⚠️ <b>Раздел не найден.</b>", _back_keyboard(owner), None


async def _show_menu_message(message, user, context, action: str):
    text, keyboard, photo_id = await _view(action, user, context)
    # A Telegram text message cannot be converted into a photo by editMessageMedia.
    # Replace it only when a real profile photo is available; otherwise edit in place.
    if photo_id and not message.photo:
        try:
            await message.delete()
        except Exception:
            pass
        await context.bot.send_photo(
            chat_id=message.chat_id,
            photo=photo_id,
            caption=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return
    if message.photo:
        await message.edit_caption(caption=text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    else:
        await message.edit_text(text=text, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def handle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    query = update.callback_query
    user = update.effective_user
    if query is None or user is None or not (query.data or "").startswith("menu:"):
        return False
    await query.answer()
    action = query.data.partition(":")[2]
    await _show_menu_message(query.message, user, context, action)
    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    await menu(update, context)


async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    owner = is_owner(update.effective_user.id)
    # Remove the old persistent reply keyboard before displaying the new menu.
    # This is needed only once after upgrading from the old menu implementation.
    await update.effective_message.reply_text(
        "⌨️ <i>Клавиатура скрыта. Управление находится под меню.</i>",
        parse_mode=ParseMode.HTML,
        reply_markup=ReplyKeyboardRemove(),
    )

    # Start with the user's current avatar as the menu media. Telegram can then
    # update the caption in place for every inline navigation action.
    avatar_id = None
    try:
        photos = await context.bot.get_user_profile_photos(update.effective_user.id, limit=1)
        if photos.total_count and photos.photos and photos.photos[0]:
            avatar_id = photos.photos[0][-1].file_id
    except Exception:
        avatar_id = None

    if avatar_id:
        await update.effective_message.reply_photo(
            avatar_id,
            caption=_home_text(),
            parse_mode=ParseMode.HTML,
            reply_markup=_home_keyboard(owner),
        )
    else:
        await update.effective_message.reply_text(
            _home_text(),
            parse_mode=ParseMode.HTML,
            reply_markup=_home_keyboard(owner),
        )



async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    user = update.effective_user
    text, photo_id = await _profile_view(user, context)
    if photo_id:
        await update.effective_message.reply_photo(
            photo_id, caption=text, parse_mode=ParseMode.HTML,
            reply_markup=_back_keyboard(is_owner(user.id)),
        )
    else:
        await update.effective_message.reply_text(
            text, parse_mode=ParseMode.HTML,
            reply_markup=_back_keyboard(is_owner(user.id)),
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    user = update.effective_user
    text, keyboard, _ = await _view("help", user, context)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def settings_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    user = update.effective_user
    text, keyboard, _ = await _view("settings", user, context)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    user = update.effective_user
    text, keyboard, _ = await _view("status", user, context)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    started = context.application.bot_data.get("started_monotonic")
    uptime = "неизвестно"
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
    before_send = time.perf_counter()
    response = await update.effective_message.reply_text("🏓 Проверяю соединение с Telegram...")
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
        "<i>Интеллектуальный помощник с автоматизацией чатов Telegram.</i>",
        parse_mode=ParseMode.HTML,
    )


async def secretary(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not await gate(update, context):
        return
    user = update.effective_user
    text, keyboard, _ = await _view("secretary", user, context)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
