from datetime import datetime, timedelta, timezone
import html
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from functions.access import is_owner
from functions.database import db, ensure_user, get_user, update_user, list_users, log_moderation, now_iso


async def handle_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    query = update.callback_query
    if query is None or not (query.data or "").startswith("admin:"):
        return False
    await query.answer()
    if not is_owner(update.effective_user.id if update.effective_user else None):
        await query.edit_message_text("⛔ <b>Доступ запрещён</b>\nУправление доступно только владельцу.")
        return True
    _, action, raw_id = query.data.split(":")
    user_id = int(raw_id)
    row = get_user(user_id)
    if not row:
        await query.edit_message_text("⚠️ <b>Пользователь не найден</b>")
        return True
    if action == "approve":
        update_user(user_id, status="approved", status_until=None, restriction_reason=None)
        log_moderation(user_id, "approved")
        await context.bot.send_message(user_id, "✅ Ваша регистрация одобрена. Добро пожаловать в Aviv Astra! Используйте /menu.")
        await query.edit_message_text(f"🟢 <b>Заявка одобрена</b>\nПользователь: <code>{user_id}</code>")
    elif action == "reject":
        update_user(user_id, status="rejected", registration_step=None)
        log_moderation(user_id, "rejected")
        await context.bot.send_message(user_id, "❌ Ваша заявка отклонена. Если считаете это ошибкой, свяжитесь с владельцем.")
        await query.edit_message_text(f"🔴 <b>Заявка отклонена</b>\nПользователь: <code>{user_id}</code>")
    return True


async def pending_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users("pending")
    if not rows:
        await update.effective_message.reply_text("📭 <b>Новых заявок нет</b>\nВсе обращения рассмотрены.")
        return
    lines = ["🌌 <b>ОЖИДАЮЩИЕ ЗАЯВКИ</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        lines.append(f"👤 {html.escape(str(row['form_name'] or 'Без имени'))} · <code>{row['user_id']}</code> · @{html.escape(str(row['submitted_username'] or 'не указан'))}")
    await update.effective_message.reply_text("\n".join(lines))


async def users_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users()
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    lines = ["🌌 <b>ПОЛЬЗОВАТЕЛИ AVIV ASTRA</b>", "━━━━━━━━━━━━━━━━━━", f"👥 Всего: <b>{len(rows)}</b>"]
    lines.extend(f"▫️ {html.escape(str(key))}: <b>{value}</b>" for key, value in sorted(counts.items()))
    await update.effective_message.reply_text("\n".join(lines))


async def restrict_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    args = context.args
    if len(args) < 2 or args[0] not in {"blacklist", "pupi"}:
        await update.effective_message.reply_text(
            "<b>Формат ограничения</b>\n<code>/restrict blacklist USER_ID [причина]</code>\n<code>/restrict pupi USER_ID DAYS [причина]</code>"
        )
        return
    mode = args[0]
    try:
        user_id = int(args[1])
    except ValueError:
        await update.effective_message.reply_text("⚠️ <b>USER_ID должен быть числом.</b>")
        return
    ensure_user(user_id, None, None)
    row = get_user(user_id)
    if mode == "blacklist":
        reason = " ".join(args[2:]) or "Не указана"
        update_user(user_id, status="blacklisted", status_until=None, restriction_reason=reason, registration_step=None)
        log_moderation(user_id, "blacklisted", reason)
        await update.effective_message.reply_text(f"⛔ <b>Пользователь добавлен в бессрочный ЧС</b>\nID: <code>{user_id}</code>")
    else:
        if len(args) < 3 or not args[2].isdigit() or int(args[2]) < 1:
            await update.effective_message.reply_text("⚠️ <b>Укажите срок в днях</b>\n<code>/restrict pupi USER_ID DAYS [причина]</code>")
            return
        days = int(args[2])
        reason = " ".join(args[3:]) or "Временное ограничение"
        until = datetime.now(timezone.utc) + timedelta(days=days)
        update_user(user_id, status="pupi", status_until=until.isoformat(), restriction_reason=reason, registration_step=None)
        log_moderation(user_id, "pupi", f"{days} days; {reason}")
        await update.effective_message.reply_text(f"🟡 <b>Добавлен в пупи-список</b>\nID: <code>{user_id}</code>\nДо: <code>{until:%d.%m.%Y %H:%M} UTC</code>")


async def unrestrict_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("<b>Формат:</b> <code>/unrestrict USER_ID</code>")
        return
    user_id = int(context.args[0])
    if not get_user(user_id):
        await update.effective_message.reply_text("Пользователь не найден.")
        return
    update_user(user_id, status="unregistered", status_until=None, restriction_reason=None, registration_step=None)
    log_moderation(user_id, "restriction_removed")
    await update.effective_message.reply_text(f"🟢 <b>Ограничение снято</b>\nID: <code>{user_id}</code>\nПользователь сможет подать заявку заново.")


async def blocklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users("blacklisted")
    lines = ["⛔ <b>ЧЁРНЫЙ СПИСОК</b>", "━━━━━━━━━━━━━━━━━━"]
    lines.extend(f"▫️ <code>{r['user_id']}</code> — {html.escape(str(r['form_name'] or r['first_name'] or 'без имени'))}" for r in rows)
    await update.effective_message.reply_text("\n".join(lines))


async def pupi_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update.effective_user.id if update.effective_user else None):
        return
    rows = list_users("pupi")
    lines = ["🟡 <b>ПУПИ-СПИСОК</b>", "━━━━━━━━━━━━━━━━━━"]
    lines.extend(f"▫️ <code>{r['user_id']}</code> — до <code>{html.escape(str(r['status_until'] or '—'))}</code>" for r in rows)
    await update.effective_message.reply_text("\n".join(lines))
