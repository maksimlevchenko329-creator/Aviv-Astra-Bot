from datetime import datetime, timezone
import html
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import OWNER_USER_IDS
from functions.database import db, ensure_user, get_user, update_user, log_moderation
from functions.access import gate, is_owner, status_for

GENDER_OPTIONS = ["Мужской", "Женский", "Другое", "Не хочу указывать"]


def _owner_card(user_id: int, row) -> str:
    username = row["submitted_username"] or "не указан"
    return (
        "📝 Новая заявка Aviv Astra\n\n"
        f"👤 <b>Имя:</b> {html.escape(str(row['form_name'] or '—'))}\n"
        f"🎂 <b>Возраст:</b> {html.escape(str(row['age'] or '—'))}\n"
        f"⚧ <b>Пол:</b> {html.escape(str(row['gender'] or '—'))}\n"
        f"🔗 <b>Username:</b> {html.escape(str(username))}\n"
        f"🆔 <b>Telegram ID:</b> <code>{user_id}</code>\n"
        f"🕒 <b>Заявка:</b> <code>{html.escape(str(row['submitted_at'] or '—'))}</code>"
    )


async def start_registration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    if is_owner(user.id):
        await message.reply_text("👑 У владельца уже есть полный доступ.")
        return
    row = ensure_user(user.id, user.username, user.first_name)
    status = status_for(user)
    if status == "blacklisted":
        await gate(update, context)
        return
    if status == "pupi":
        await message.reply_text("⛔ В данный момент вам временно ограничен доступ к Aviv Astra.")
        for owner_id in OWNER_USER_IDS:
            await context.bot.send_message(
                owner_id,
                "⚠️ Попытка регистрации пользователя из пупи-списка.\n"
                f"Telegram ID: {user.id}\n"
                f"🔗 Username: @{html.escape(user.username)}" if user.username else
                "🔗 Username: не указан"
            )
        log_moderation(user.id, "pupi_registration_attempt")
        return
    if status == "pending":
        await message.reply_text("⏳ Ваша заявка уже отправлена и ожидает рассмотрения.")
        return
    if status == "approved":
        await message.reply_text("✅ Вы уже зарегистрированы. Используйте /menu.")
        return
    update_user(user.id, status="unregistered", registration_step="name",
                draft_name=None, draft_age=None, draft_gender=None)
    await message.reply_text("📝 Регистрация Aviv Astra\n\nКак вас зовут? Укажите имя.")


async def handle_registration_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None or not message.text:
        return False
    if is_owner(user.id):
        return False
    row = get_user(user.id)
    if not row or row["status"] != "unregistered" or not row["registration_step"]:
        return False
    value = message.text.strip()
    step = row["registration_step"]
    if step == "name":
        if len(value) < 2 or len(value) > 60:
            await message.reply_text("Имя должно содержать от 2 до 60 символов. Попробуйте ещё раз.")
            return True
        update_user(user.id, draft_name=value, registration_step="age")
        await message.reply_text("🎂 <b>Шаг 2 из 4 · Возраст</b>\nУкажите количество полных лет.")
        return True
    if step == "age":
        if not value.isdigit() or not 1 <= int(value) <= 120:
            await message.reply_text("Укажите возраст числом от 1 до 120.")
            return True
        update_user(user.id, draft_age=int(value), registration_step="gender")
        buttons = [[InlineKeyboardButton(g, callback_data=f"reg:gender:{i}")]
                   for i, g in enumerate(GENDER_OPTIONS)]
        await message.reply_text("⚧ <b>Шаг 3 из 4 · Пол</b>\nВыберите подходящий вариант:", reply_markup=InlineKeyboardMarkup(buttons))
        return True
    if step == "username":
        clean = value.removeprefix("@").strip()
        if clean and (len(clean) < 5 or len(clean) > 32 or not clean.replace("_", "a").isalnum()):
            await message.reply_text("Укажите корректный Telegram username или отправьте «нет».")
            return True
        if clean.lower() in {"нет", "no", "нету", "-"}:
            clean = "не указан"
        update_user(user.id, submitted_username=clean, registration_step="confirm")
        await _show_confirmation(update, context)
        return True
    if step == "confirm":
        await message.reply_text("Подтвердите заявку кнопками ниже.")
        await _show_confirmation(update, context)
        return True
    return False


async def _show_confirmation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    row = get_user(user.id)
    text = (
        "🌌 <b>ПРОВЕРКА АНКЕТЫ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>Имя:</b> {html.escape(str(row['draft_name'] or '—'))}\n"
        f"🎂 <b>Возраст:</b> <code>{row['draft_age']}</code>\n"
        f"⚧ <b>Пол:</b> {html.escape(str(row['draft_gender'] or '—'))}\n"
        f"🔗 <b>Username:</b> {html.escape(str(row['submitted_username'] or '—'))}\n\n"
        "━━━━━━━━━━━━━━━━━━\n<b>Отправить заявку владельцу?</b>"
    )
    keyboard = [[
        InlineKeyboardButton("✅ Отправить", callback_data="reg:submit"),
        InlineKeyboardButton("✏️ Изменить", callback_data="reg:restart"),
    ]]
    await update.effective_message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))


async def handle_registration_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    query = update.callback_query
    user = update.effective_user
    if query is None or user is None or not (query.data or "").startswith("reg:"):
        return False
    await query.answer()
    if is_owner(user.id):
        await query.edit_message_text("У владельца уже есть полный доступ.")
        return True
    status = status_for(user)
    if status in {"blacklisted", "pupi"}:
        await query.edit_message_text("⛔ Регистрация сейчас недоступна.")
        if status == "pupi":
            log_moderation(user.id, "pupi_registration_attempt", "stale registration callback")
            for owner_id in OWNER_USER_IDS:
                await context.bot.send_message(
                    owner_id,
                    f"⚠️ <b>Попытка регистрации из пупи-списка</b>\\n🆔 ID: <code>{user.id}</code>\\n🔗 Username: @{html.escape(user.username or 'не указан')}"
                )
        return True
    row = get_user(user.id)
    action = query.data.split(":")[1]
    if action.startswith("gender"):
        index = int(query.data.rsplit(":", 1)[1])
        if index < 0 or index >= len(GENDER_OPTIONS):
            return True
        update_user(user.id, draft_gender=GENDER_OPTIONS[index], registration_step="username")
        await query.edit_message_text("🔗 <b>Шаг 4 из 4 · Telegram username</b>\nУкажите @username. Если его нет, отправьте «нет».")
        return True
    if action == "restart":
        update_user(user.id, status="unregistered", registration_step="name",
                    draft_name=None, draft_age=None, draft_gender=None, submitted_username=None)
        await query.edit_message_text("Начнём заново. Как вас зовут?")
        return True
    if action == "submit":
        if not row or not row["draft_name"] or not row["draft_age"] or not row["draft_gender"] or not row["submitted_username"]:
            await query.edit_message_text("Анкета заполнена не полностью. Отправьте /register и начните заново.")
            return True
        update_user(
            user.id, status="pending", form_name=row["draft_name"], age=row["draft_age"],
            gender=row["draft_gender"], submitted_at=datetime.now(timezone.utc).isoformat(),
            registration_step=None, draft_name=None, draft_age=None, draft_gender=None
        )
        final_row = get_user(user.id)
        keyboard = [[
            InlineKeyboardButton("✅ Одобрить", callback_data=f"admin:approve:{user.id}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"admin:reject:{user.id}")
        ]]
        for owner_id in OWNER_USER_IDS:
            await context.bot.send_message(
                owner_id, _owner_card(user.id, final_row),
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
        await query.edit_message_text("✅ <b>Заявка отправлена</b>\nВладелец рассмотрит её и сообщит о решении.")
        return True
    return True
