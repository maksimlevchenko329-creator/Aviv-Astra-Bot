import time
from telegram import Update
from telegram.ext import ContextTypes

from config import BLACKLIST_REPLY_COOLDOWN, OWNER_USER_IDS
from functions.database import ensure_user, get_user, expire_pupi

_blacklist_last_reply: dict[int, float] = {}


def is_owner(user_id: int | None) -> bool:
    return user_id is not None and user_id in OWNER_USER_IDS


def status_for(user) -> str:
    if is_owner(user.id):
        return "owner"
    row = ensure_user(user.id, user.username, user.first_name)
    expire_pupi(user.id)
    row = get_user(user.id)
    return row["status"] if row else "unregistered"


async def gate(update: Update, context: ContextTypes.DEFAULT_TYPE, *, reply: bool = True) -> bool:
    user = update.effective_user
    message = update.effective_message
    if user is None:
        return False
    if is_owner(user.id):
        return True
    status = status_for(user)
    if status == "approved":
        return True
    if status == "blacklisted":
        now = time.monotonic()
        last = _blacklist_last_reply.get(user.id, 0.0)
        if reply and message is not None and now - last >= BLACKLIST_REPLY_COOLDOWN:
            await message.reply_text("⛔ Вы находитесь в чёрном списке Aviv Astra. Доступ закрыт бессрочно.")
            _blacklist_last_reply[user.id] = now
        return False
    if status == "pupi":
        return False
    if reply and message is not None:
        if status == "pending":
            text = "⏳ Ваша заявка уже отправлена и ожидает рассмотрения."
        elif status == "rejected":
            text = "❌ Ваша заявка была отклонена. Если хотите подать её повторно, используйте /register."
        else:
            text = "🔐 Для использования Aviv Astra необходимо пройти регистрацию.\\nНажмите /register, чтобы начать."
        await message.reply_text(text)
    return False
