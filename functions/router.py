import re
from telegram import Update
from telegram.ext import ContextTypes

from functions.access import gate, is_owner, status_for
from functions.database import get_user
from functions.registration import start_registration, handle_registration_message
from functions.user import start, menu, profile, help_command, settings_command, status_command, ping, about, secretary
from functions.admin import pending_command, users_command, restrict_command, unrestrict_command, blocklist_command, pupi_command
from functions.logger import handle_update as handle_business_update
from functions.app_auth import create_pairing_code
from functions.tunnel import get_current_tunnel_url


async def _id(update, context):
    if await gate(update, context):
        await update.effective_message.reply_text(f"🆔 <b>Ваш Telegram ID</b>\n<code>{update.effective_user.id}</code>")


async def linkapp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None or not await gate(update, context):
        return
    if message.chat.type != "private":
        await message.reply_text("🔐 Для привязки приложения открой личный чат с ботом и отправь /linkapp.")
        return
    try:
        code = create_pairing_code(user.id)
    except PermissionError:
        await message.reply_text("⛔ Привязка приложения доступна только владельцу и одобренным пользователям.")
        return
    await message.reply_text(
        "📱 <b>ПРИВЯЗКА AVIV ASTRA</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Твой одноразовый код: <code>{code}</code>\n\n"
        "Введи его в приложении Aviv Astra. Код действует 5 минут и подходит только для одной привязки. "
        "Не отправляй его другим людям."
    )




async def tunnel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None:
        return
    if not is_owner(user.id):
        await message.reply_text("⛔ Команда доступна только владельцу.")
        return
    url = get_current_tunnel_url()
    if not url:
        await message.reply_text(
            "⚠️ <b>Quick Tunnel пока не выдал адрес.</b>\\n"
            "Проверьте логи cloudflared после запуска."
        )
        return
    await message.reply_text(
        "🔎 <b>Текущий Quick Tunnel</b>\\n"
        f"<code>{url}</code>\\n\\n"
        "⚠️ <b>Это адрес, обнаруженный в выводе cloudflared.</b> "
        "Он может ещё не пройти DNS/HTTPS-проверку /v1/health. "
        "Для подключения приложения используйте его только после сообщения «HTTPS API готов»."
    )


async def connections(update, context):
    if not await gate(update, context):
        return
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("⛔ <b>Недостаточно прав</b>\nЭта команда доступна только владельцу.")
        return
    from functions.database import db
    with db() as conn:
        rows = conn.execute("SELECT connection_id,is_enabled FROM business_connections").fetchall()
    if not rows:
        await update.effective_message.reply_text("🔌 <b>Подключений через автоматизацию чатов пока нет</b>\nПодключите Aviv Astra: Настройки Telegram → Аккаунт → Автоматизация чатов.")
        return
    await update.effective_message.reply_text("\n".join(
        f"▫️ <code>{r['connection_id'][:14]}…</code> — {'🟢 активно' if r['is_enabled'] else '🔴 отключено'}" for r in rows
    ))


async def logger_command(update, context):
    if not await gate(update, context):
        return
    if not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("⛔ Команда доступна владельцу.")
        return
    from functions.database import db
    with db() as conn:
        count = conn.execute("SELECT COUNT(*) n FROM messages").fetchone()["n"]
        deleted = conn.execute("SELECT COUNT(*) n FROM messages WHERE is_deleted=1").fetchone()["n"]
        versions = conn.execute("SELECT COUNT(*) n FROM message_versions").fetchone()["n"]
    await update.effective_message.reply_text(
        f"🗂 <b>СЕКРЕТАРЬ · СТАТИСТИКА</b>\n━━━━━━━━━━━━━━━━━━\n💬 Сообщений: <b>{count}</b>\n🗑 Удалённых: <b>{deleted}</b>\n🧾 Сохранённых версий: <b>{versions}</b>"
    )


async def stats_command(update, context):
    await logger_command(update, context)


COMMANDS = {
    "start": start, "menu": menu, "profile": profile, "help": help_command, "settings": settings_command,
    "register": start_registration, "status": status_command, "ping": ping,
    "about": about, "secretary": secretary, "id": _id, "linkapp": linkapp,
    "pending": pending_command, "users": users_command, "restrict": restrict_command,
    "unrestrict": unrestrict_command, "blacklist": blocklist_command, "pupi": pupi_command,
    "connections": connections, "logger": logger_command, "stats": stats_command, "tunnel": tunnel_command,
}


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and is_owner(user.id):
        await update.effective_message.reply_text("⚠️ <b>Неизвестная команда</b>\nОткройте /help, чтобы посмотреть доступные команды.")
        return
    await gate(update, context)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # This router is only for direct messages sent to the bot.
    # Business updates are handled separately by logger.py.
    if update.message is None:
        return
    user = update.effective_user
    message = update.message
    if not user:
        return
    if not message.text:
        status = status_for(user)
        if status == "blacklisted":
            await gate(update, context)
        elif status not in {"approved", "pupi"} and not is_owner(user.id):
            await message.reply_text("🔐 <b>Доступ пока не открыт</b>\nЧтобы пользоваться Aviv Astra, начните регистрацию: /register.")
        return

    text = message.text.strip()
    if text.startswith("/"):
        return

    match = re.match(r"^!([A-Za-z_][A-Za-z0-9_]*)(?:@\w+)?(?:\s+(.*))?$", text)
    if match:
        name = match.group(1).lower()
        args_text = match.group(2) or ""
        status = status_for(user)
        if status == "pupi" and name != "register":
            return
        handler = COMMANDS.get(name)
        if handler is None:
            if status == "approved" or is_owner(user.id):
                await unknown_command(update, context)
            elif status == "blacklisted":
                await gate(update, context)
            else:
                await message.reply_text("🔐 Для использования Aviv Astra необходимо пройти регистрацию. Отправьте /register.")
            return
        original = context.args
        context.args = args_text.split() if args_text else []
        try:
            await handler(update, context)
        finally:
            context.args = original
        return

    status = status_for(user)
    if status == "blacklisted":
        await gate(update, context)
        return
    if status == "pupi":
        return
    if status != "approved" and not is_owner(user.id):
        row = get_user(user.id)
        if row and row["registration_step"]:
            handled = await handle_registration_message(update, context)
            if handled:
                return
        await message.reply_text("🔐 Для использования Aviv Astra необходимо пройти регистрацию. Отправьте /register.")
