import re
from telegram import Update
from telegram.ext import ContextTypes

from functions.access import gate, is_owner, status_for
from functions.database import get_user
from functions.registration import start_registration, handle_registration_message
from functions.user import start, menu, profile, help_command, status_command, ping, about, secretary, MENU_TEXT_ACTIONS
from functions.admin import pending_command, users_command, restrict_command, unrestrict_command, blocklist_command, pupi_command
from functions.logger import handle_update as handle_business_update



async def _id(update, context):
    if await gate(update, context):
        await update.effective_message.reply_text(f"🆔 <b>Ваш Telegram ID</b>\n<code>{update.effective_user.id}</code>")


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
        await update.effective_message.reply_text("🔌 <b>Business-подключений пока нет</b>\nПодключите Aviv Astra в настройках Telegram Business.")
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
    "start": start, "menu": menu, "profile": profile, "help": help_command,
    "register": start_registration, "status": status_command, "ping": ping,
    "about": about, "secretary": secretary, "id": _id,
    "pending": pending_command, "users": users_command, "restrict": restrict_command,
    "unrestrict": unrestrict_command, "blacklist": blocklist_command, "pupi": pupi_command,
    "connections": connections, "logger": logger_command, "stats": stats_command,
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
    # Slash commands are handled in the default handler group. Do not treat
    # their text as an answer to an in-progress registration form.
    if text.startswith("/"):
        return

    # Reply-keyboard buttons send their labels as ordinary text messages.
    # Route those labels to the same handlers as slash commands.
    status = status_for(user)
    if status == "approved" or is_owner(user.id):
        action = MENU_TEXT_ACTIONS.get(text)
        if action:
            handler = COMMANDS.get(action)
            if handler:
                original = context.args
                context.args = []
                try:
                    await handler(update, context)
                finally:
                    context.args = original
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
