import json
import logging
import html
from datetime import datetime, timezone

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from functions.access import can_use_secretary
from config import OWNER_USER_IDS
from functions.database import db, now_iso

logger = logging.getLogger("Aviv Astra.Logger")


def _message_type(message):
    for field in ("photo", "video", "animation", "document", "audio", "voice",
                  "video_note", "sticker", "contact", "location", "venue", "poll", "dice"):
        value = getattr(message, field, None)
        if value is not None:
            return field
    return "text" if message.text else "caption" if message.caption else "other"


def _save_message(connection_id, message, update_id, edited=False):
    sender = message.from_user
    snapshot = message.to_json()
    body = message.text or message.caption
    kind = _message_type(message)
    now = now_iso()
    with db() as conn:
        row = conn.execute(
            "SELECT version_count, current_json, current_text FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, message.chat_id, message.message_id)
        ).fetchone()
        previous_text = None
        if row is None:
            version = 1
            conn.execute("""
                INSERT INTO messages(connection_id,chat_id,message_id,sender_id,sender_username,
                sender_name,chat_username,message_type,current_text,current_json,version_count,
                is_deleted,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,1,0,?,?)
            """, (connection_id,message.chat_id,message.message_id,
                  sender.id if sender else None, sender.username if sender else None,
                  sender.full_name if sender else None, message.chat.username, kind, body,
                  snapshot, now, now))
        else:
            if not edited or row["current_json"] == snapshot:
                return int(row["version_count"]), False, row["current_text"]
            previous_text = row["current_text"]
            version = int(row["version_count"]) + 1
            conn.execute("""
                UPDATE messages SET current_text=?,current_json=?,version_count=?,
                message_type=?,is_deleted=0,updated_at=?
                WHERE connection_id=? AND chat_id=? AND message_id=?
            """, (body,snapshot,version,kind,now,connection_id,message.chat_id,message.message_id))
        conn.execute("""
            INSERT OR IGNORE INTO message_versions(connection_id,chat_id,message_id,
            version_number,update_id,message_json,message_text,message_type,recorded_at)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (connection_id,message.chat_id,message.message_id,version,update_id,snapshot,body,kind,now))
        return version, True, previous_text


def _connection(connection_id):
    with db() as conn:
        return conn.execute("SELECT * FROM business_connections WHERE connection_id=?", (connection_id,)).fetchone()


async def _notify_owner(context, connection_id, text):
    row = _connection(connection_id)
    if row and row["is_enabled"]:
        await context.bot.send_message(chat_id=row["owner_chat_id"], text=text, parse_mode=ParseMode.HTML)


def _media_file_id(message_data):
    if not isinstance(message_data, dict):
        return None, None
    for field in ("sticker", "animation", "video", "document", "audio", "voice", "video_note"):
        item = message_data.get(field)
        if isinstance(item, dict) and item.get("file_id"):
            return field, item["file_id"]
    photos = message_data.get("photo")
    if isinstance(photos, list) and photos:
        photo = max((p for p in photos if isinstance(p, dict)),
                    key=lambda p: p.get("file_size", 0), default=None)
        if photo and photo.get("file_id"):
            return "photo", photo["file_id"]
    return None, None


async def _send_deleted_media(context, owner_chat_id, saved):
    if not saved:
        return
    try:
        payload = json.loads(saved["current_json"] or "{}")
        kind, file_id = _media_file_id(payload)
        if not file_id:
            return
        senders = {
            "photo": context.bot.send_photo,
            "video": context.bot.send_video,
            "animation": context.bot.send_animation,
            "document": context.bot.send_document,
            "audio": context.bot.send_audio,
            "voice": context.bot.send_voice,
            "video_note": context.bot.send_video_note,
            "sticker": context.bot.send_sticker,
        }
        sender = senders.get(kind)
        if sender:
            await sender(chat_id=owner_chat_id, **{kind: file_id})
    except Exception:
        logger.exception("Could not resend archived deleted media to owner_chat_id=%s", owner_chat_id)


async def handle_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.business_connection:
        connection = update.business_connection
        if not can_use_secretary(connection.user.id):
            logger.warning("Rejected Business connection for user_id=%s", connection.user.id)
            return
        rights = connection.rights.to_dict() if connection.rights else {}
        with db() as conn:
            conn.execute("""
                INSERT INTO business_connections(connection_id,owner_user_id,owner_chat_id,
                is_enabled,rights_json,updated_at) VALUES(?,?,?,?,?,?)
                ON CONFLICT(connection_id) DO UPDATE SET owner_user_id=excluded.owner_user_id,
                owner_chat_id=excluded.owner_chat_id,is_enabled=excluded.is_enabled,
                rights_json=excluded.rights_json,updated_at=excluded.updated_at
            """, (connection.id,connection.user.id,connection.user_chat_id,
                  int(connection.is_enabled),json.dumps(rights),now_iso()))
        if connection.is_enabled:
            await context.bot.send_message(connection.user_chat_id, "🌌 <b>AVIV ASTRA ПОДКЛЮЧЁН</b>\n━━━━━━━━━━━━━━━━━━\n🗂 Секретарь активен и готов фиксировать события автоматизации чатов Telegram.", parse_mode=ParseMode.HTML)
        return

    message = update.business_message or update.edited_business_message
    if message:
        connection_id = message.business_connection_id
        row = _connection(connection_id)
        if not row or not row["is_enabled"] or not can_use_secretary(row["owner_user_id"]):
            return
        edited = update.edited_business_message is not None
        version, changed, previous_text = _save_message(connection_id, message, update.update_id, edited)
        if edited and changed:
            actor = message.from_user.full_name if message.from_user else "Неизвестный отправитель"
            actor_username = f" (@{message.from_user.username})" if message.from_user and message.from_user.username else ""
            chat_label = f"@{message.chat.username}" if message.chat.username else (message.chat.full_name or str(message.chat_id))
            before = previous_text or "[медиа или сообщение без текста]"
            after = message.text or message.caption or "[медиа или сообщение без текста]"
            await _notify_owner(context, connection_id,
                f"✏️ <b>СООБЩЕНИЕ ИЗМЕНЕНО</b>\n━━━━━━━━━━━━━━━━━━\n"
                f"💬 Чат: <b>{html.escape(chat_label)}</b> (<code>{message.chat_id}</code>)\n"
                f"👤 Изменил: <b>{html.escape(actor)}</b>{html.escape(actor_username)}\n"
                f"🕒 Время: <code>{datetime.now(timezone.utc).strftime('%d.%m.%Y %H:%M:%S UTC')}</code>\n"
                f"↩️ <b>Было:</b>\n<blockquote>{html.escape(before[:2500])}</blockquote>\n"
                f"🆕 <b>Стало:</b>\n<blockquote>{html.escape(after[:2500])}</blockquote>")

        return

    deleted = update.deleted_business_messages
    if deleted:
        row = _connection(deleted.business_connection_id)
        if (
            not row
            or not row["is_enabled"]
            or not can_use_secretary(row["owner_user_id"])
        ):
            logger.warning(
                "Ignored deleted Business messages for an inactive or unauthorized connection"
            )
            return
        for message_id in deleted.message_ids:
            with db() as conn:
                saved = conn.execute("""
                    SELECT * FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?
                """, (deleted.business_connection_id,deleted.chat.id,message_id)).fetchone()
                if saved:
                    conn.execute("""
                        UPDATE messages SET is_deleted=1,updated_at=?
                        WHERE connection_id=? AND chat_id=? AND message_id=?
                    """, (now_iso(),deleted.business_connection_id,deleted.chat.id,message_id))
            text = saved["current_text"] if saved and saved["current_text"] else "[медиа или сообщение без текста]"
            sender_name = (saved["sender_name"] if saved else None) or "Неизвестный отправитель"
            sender_username = f" (@{saved['sender_username']})" if saved and saved["sender_username"] else ""
            chat_label = f"@{deleted.chat.username}" if deleted.chat.username else (deleted.chat.full_name or str(deleted.chat.id))
            await _notify_owner(context, deleted.business_connection_id,
                f"🗑 <b>СООБЩЕНИЕ УДАЛЕНО</b>\n━━━━━━━━━━━━━━━━━━\n"
                f"💬 Чат: <b>{html.escape(chat_label)}</b> (<code>{deleted.chat.id}</code>)\n"
                f"👤 Автор: <b>{html.escape(sender_name)}</b>{html.escape(sender_username)}\n"
                f"🕒 Время фиксации: <code>{datetime.now(timezone.utc).strftime('%d.%m.%Y %H:%M:%S UTC')}</code>\n"
                f"🆔 ID сообщения: <code>{message_id}</code>\n\n"
                f"<b>Содержание:</b>\n<blockquote>{html.escape(text[:2500])}</blockquote>")
            await _send_deleted_media(context, row["owner_chat_id"], saved)
