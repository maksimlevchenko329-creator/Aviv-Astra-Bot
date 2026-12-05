from datetime import datetime, timedelta, timezone
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from access import is_owner
from database import db, get_user, update_user, list_users, log_moderation, now_iso


async def handle_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    query = update.callback_query
    if query is None or not (query.data or "").startswith("admin:"):
        return False
    await query.answer()
    if not is_owner(update.effective_user.id if update.effective_user else None):
        await query.edit_message_text("⛔ Недостаточно прав.")
        return True
    _, action, raw_id = query.data.split(":")
    user_id = int(raw_id)
    row = get_user(user_id)
    if not row:
        await query.edit_message_text("Пользователь не найден.")
        return True
    if action == "approve":
        update_user(user_id, status="approved", status_until=None, restriction_reason=None)
        log_moderation(user_id, "approved")
        await context.bot.send_message(user_id, "✅ Ваша регистрация одобрена. Добро пожаловать в Aviv Astra! Используйте /menu.")
        await query.edit_message_text(f"✅ Пользователь {user_id} одобрен.")
    elif action == "reject":
        update_user(user_id, status="rejected", registration_step=None)
        log_moderation(user_id, "rejected")
        await context.bot.send_message(user_id, "❌ Ваша заявка отклонена. Если считаете это ошибкой, свяжитесь с владельцем.")
        await query.edit_message_text(f"❌ Заявка пользователя {user_id} отклонена.")
    return True


async def pending_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users("pending")
    if not rows:
        await update.effective_message.reply_text("📭 Ожидающих заявок нет.")
        return
    lines = ["⏳ Ожидающие заявки:"]
    for row in rows:
        lines.append(f"• {row['form_name']} | {row['user_id']} | @{row['submitted_username']}")
    await update.effective_message.reply_text("\n".join(lines))


async def users_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users()
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    lines = ["👥 Пользователи Aviv Astra", f"Всего: {len(rows)}"]
    lines.extend(f"• {key}: {value}" for key, value in sorted(counts.items()))
    await update.effective_message.reply_text("\n".join(lines))


async def restrict_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    args = context.args
    if len(args) < 2 or args[0] not in {"blacklist", "pupi"}:
        await update.effective_message.reply_text(
            "Формат:\n/restrict blacklist USER_ID [причина]\n/restrict pupi USER_ID DAYS [причина]"
        )
        return
    mode = args[0]
    try:
        user_id = int(args[1])
    except ValueError:
        await update.effective_message.reply_text("USER_ID должен быть числом.")
        return
    row = get_user(user_id)
    if row is None:
        await update.effective_message.reply_text("Пользователь ещё не взаимодействовал с ботом.")
        return
    if mode == "blacklist":
        reason = " ".join(args[2:]) or "Не указана"
        update_user(user_id, status="blacklisted", status_until=None, restriction_reason=reason, registration_step=None)
        log_moderation(user_id, "blacklisted", reason)
        await update.effective_message.reply_text(f"⛔ Пользователь {user_id} добавлен в бессрочный ЧС.")
    else:
        if len(args) < 3 or not args[2].isdigit() or int(args[2]) < 1:
            await update.effective_message.reply_text("Укажите срок в днях: /restrict pupi USER_ID DAYS [причина]")
            return
        days = int(args[2])
        reason = " ".join(args[3:]) or "Временное ограничение"
        until = datetime.now(timezone.utc) + timedelta(days=days)
        update_user(user_id, status="pupi", status_until=until.isoformat(), restriction_reason=reason, registration_step=None)
        log_moderation(user_id, "pupi", f"{days} days; {reason}")
        await update.effective_message.reply_text(f"⏳ Пользователь {user_id} добавлен в пупи-список до {until:%d.%m.%Y %H:%M} UTC.")


async def unrestrict_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("Формат: /unrestrict USER_ID")
        return
    user_id = int(context.args[0])
    if not get_user(user_id):
        await update.effective_message.reply_text("Пользователь не найден.")
        return
    update_user(user_id, status="unregistered", status_until=None, restriction_reason=None, registration_step=None)
    log_moderation(user_id, "restriction_removed")
    await update.effective_message.reply_text(f"✅ Ограничение для {user_id} снято. Пользователь сможет подать заявку заново.")


async def blocklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users("blacklisted")
    lines = ["⛔ Чёрный список:"]
    lines.extend(f"• {r['user_id']} — {r['form_name'] or r['first_name'] or 'без имени'}" for r in rows)
    await update.effective_message.reply_text("\n".join(lines))


async def pupi_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users("pupi")
    lines = ["🟡 Пупи-список:"]
    lines.extend(f"• {r['user_id']} — до {r['status_until']}" for r in rows)
    await update.effective_message.reply_text("\n".join(lines))
