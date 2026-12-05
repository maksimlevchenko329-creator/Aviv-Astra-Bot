import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, TypeHandler

APP_NAME = "Aviv Astra"
APP_VERSION = "0.1.0"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_USER_ID_RAW = os.getenv("OWNER_USER_ID", "").strip()
DB_PATH = Path(os.getenv("DB_PATH", "/data/aviv_astra.sqlite3"))

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(APP_NAME)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_owner_id() -> int | None:
    if not OWNER_USER_ID_RAW:
        return None
    try:
        return int(OWNER_USER_ID_RAW)
    except ValueError:
        raise RuntimeError("OWNER_USER_ID must be a numeric Telegram user ID.")


@contextmanager
def open_db() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with open_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS business_connections (
                connection_id TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL,
                owner_chat_id INTEGER NOT NULL,
                is_enabled INTEGER NOT NULL DEFAULT 1,
                rights_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                connection_id TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                sender_id INTEGER,
                sender_username TEXT,
                sender_name TEXT,
                chat_username TEXT,
                message_type TEXT NOT NULL,
                current_text TEXT,
                current_json TEXT NOT NULL,
                version_count INTEGER NOT NULL DEFAULT 1,
                is_deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (connection_id, chat_id, message_id)
            );

            CREATE TABLE IF NOT EXISTS message_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                connection_id TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                version_number INTEGER NOT NULL,
                update_id INTEGER,
                message_json TEXT NOT NULL,
                message_text TEXT,
                message_type TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                UNIQUE (connection_id, chat_id, message_id, version_number),
                UNIQUE (update_id)
            );

            CREATE INDEX IF NOT EXISTS idx_messages_chat
                ON messages(connection_id, chat_id, message_id);
            """
        )
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(messages)")
        }
        if "chat_username" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN chat_username TEXT")


def message_type_and_media(message: Any) -> tuple[str, dict[str, Any] | None]:
    fields = (
        "photo", "video", "animation", "document", "audio", "voice",
        "video_note", "sticker", "contact", "location", "venue",
        "poll", "dice", "game", "paid_media", "story",
    )
    for field in fields:
        value = getattr(message, field, None)
        if value is not None:
            if field == "photo" and isinstance(value, (list, tuple)) and value:
                item = value[-1]
            else:
                item = value
            try:
                media = item.to_dict()
            except AttributeError:
                media = {"value": str(item)}
            return field, media
    if getattr(message, "text", None):
        return "text", None
    if getattr(message, "caption", None):
        return "caption", None
    return "other", None


def message_text(message: Any) -> str | None:
    return getattr(message, "text", None) or getattr(message, "caption", None)


def sender_details(message: Any) -> tuple[int | None, str | None, str | None]:
    sender = getattr(message, "from_user", None)
    if sender is None:
        return None, None, None
    return sender.id, sender.username, sender.full_name


def save_message(
    connection_id: str,
    message: Any,
    update_id: int,
    edited: bool = False,
) -> tuple[int, bool]:
    chat_id = message.chat_id
    message_id = message.message_id
    sender_id, username, sender_name = sender_details(message)
    chat_username = getattr(message.chat, "username", None)
    msg_type, _media = message_type_and_media(message)
    body = message_text(message)
    snapshot = message.to_json()
    now = utc_now()

    with open_db() as conn:
        existing = conn.execute(
            """
            SELECT version_count, current_json
            FROM messages
            WHERE connection_id=? AND chat_id=? AND message_id=?
            """,
            (connection_id, chat_id, message_id),
        ).fetchone()

        if existing is None:
            version_number = 1
            conn.execute(
                """
                INSERT INTO messages (
                    connection_id, chat_id, message_id, sender_id,
                    sender_username, sender_name, chat_username, message_type,
                    current_text, current_json, version_count, is_deleted,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
                """,
                (
                    connection_id, chat_id, message_id, sender_id, username,
                    sender_name, chat_username, msg_type, body, snapshot, now, now,
                ),
            )
        else:
            if not edited:
                return int(existing["version_count"]), False
            if existing["current_json"] == snapshot:
                return int(existing["version_count"]), False
            version_number = int(existing["version_count"]) + 1
            conn.execute(
                """
                UPDATE messages
                SET sender_id=?, sender_username=?, sender_name=?, chat_username=?,
                    message_type=?, current_text=?, current_json=?,
                    version_count=?, is_deleted=0, updated_at=?
                WHERE connection_id=? AND chat_id=? AND message_id=?
                """,
                (
                    sender_id, username, sender_name, chat_username, msg_type,
                    body, snapshot, version_number, now, connection_id, chat_id, message_id,
                ),
            )

        conn.execute(
            """
            INSERT OR IGNORE INTO message_versions (
                connection_id, chat_id, message_id, version_number,
                update_id, message_json, message_text, message_type, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                connection_id, chat_id, message_id, version_number,
                update_id, snapshot, body, msg_type, now,
            ),
        )
        return version_number, True


def get_connection(connection_id: str) -> sqlite3.Row | None:
    with open_db() as conn:
        return conn.execute(
            "SELECT * FROM business_connections WHERE connection_id=?",
            (connection_id,),
        ).fetchone()


async def send_owner_notice(
    context: ContextTypes.DEFAULT_TYPE,
    connection_id: str,
    text: str,
) -> None:
    connection = get_connection(connection_id)
    if connection is None or not connection["is_enabled"]:
        logger.warning("Cannot send notice: business connection is not active.")
        return
    await context.bot.send_message(
        chat_id=int(connection["owner_chat_id"]),
        text=text,
        disable_web_page_preview=True,
    )


def describe_chat(message: Any) -> str:
    username = getattr(message.chat, "username", None)
    if username:
        return f"@{username}"
    return f"чат ID {message.chat_id}"


def deleted_message_notice(row: sqlite3.Row) -> str:
    chat_username = row["chat_username"]
    chat_label = f"@{chat_username}" if chat_username else f"чат ID {row['chat_id']}"
    body = row["current_text"]
    msg_type = row["message_type"]
    labels = {
            "photo": "[Фото]",
            "video": "[Видео]",
            "animation": "[GIF]",
            "document": "[Документ]",
            "audio": "[Аудио]",
            "voice": "[Голосовое сообщение]",
            "video_note": "[Видеосообщение]",
            "sticker": "[Стикер]",
            "contact": "[Контакт]",
            "location": "[Геолокация]",
            "venue": "[Место]",
            "poll": "[Опрос]",
            "dice": "[Игральная кость]",
            "game": "[Игра]",
            "paid_media": "[Платное медиа]",
            "story": "[История]",
        }
    media_label = labels.get(msg_type, "[Сообщение без текста]")
    if body and msg_type in labels:
        quote = f"{media_label}\n«{body[:2800]}»"
    elif body:
        quote = f"«{body[:3000]}»"
    else:
        quote = media_label
    return (
        "🗑 Сообщение удалено в переписке с "
        f"{chat_label}.\n\n"
        f"{quote}\n\n"
        f"ID сообщения: {row['message_id']}"
    )


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None or update.effective_message is None:
        return
    owner_id = get_owner_id()
    if owner_id is not None and user.id != owner_id:
        await update.effective_message.reply_text("⛔ Доступ закрыт.")
        return

    await update.effective_message.reply_text(
        f"🌌 {APP_NAME} v{APP_VERSION}\n\n"
        f"Базовое ядро Logger запущено.\n"
        f"Ваш Telegram ID: {user.id}\n\n"
        "Для защиты панели задайте этот ID в FadeHost "
        "как переменную OWNER_USER_ID.\n"
        "Затем подключите бота к Telegram Business и выдайте "
        "только необходимые разрешения."
    )


async def handle_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    owner_id = get_owner_id()

    if update.business_connection:
        connection = update.business_connection
        if owner_id is None or connection.user.id != owner_id:
            logger.warning("Rejected Business connection for user_id=%s", connection.user.id)
            return
        rights = connection.rights.to_dict() if connection.rights else {}
        with open_db() as conn:
            conn.execute(
                """
                INSERT INTO business_connections (
                    connection_id, owner_user_id, owner_chat_id,
                    is_enabled, rights_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(connection_id) DO UPDATE SET
                    owner_user_id=excluded.owner_user_id,
                    owner_chat_id=excluded.owner_chat_id,
                    is_enabled=excluded.is_enabled,
                    rights_json=excluded.rights_json,
                    updated_at=excluded.updated_at
                """,
                (
                    connection.id, connection.user.id, connection.user_chat_id,
                    int(connection.is_enabled), json.dumps(rights), utc_now(),
                ),
            )
        logger.info("Business connection updated: enabled=%s", connection.is_enabled)
        if connection.is_enabled:
            await context.bot.send_message(
                chat_id=connection.user_chat_id,
                text="🌌 Aviv Astra подключён к Telegram Business. Logger готов принимать доступные обновления.",
            )
        return

    message = update.business_message or update.edited_business_message
    if message is not None:
        connection_id = message.business_connection_id
        connection = get_connection(connection_id)
        if connection is None or not connection["is_enabled"]:
            logger.info("Ignored message from unknown or disabled connection.")
            return
        if int(connection["owner_user_id"]) != owner_id:
            logger.warning("Connection owner mismatch; update ignored.")
            return

        edited = update.edited_business_message is not None
        version_number, changed = save_message(
            connection_id, message, update.update_id, edited=edited
        )
        if edited and changed:
            old_version = version_number - 1
            old_text = None
            with open_db() as conn:
                previous = conn.execute(
                    """
                    SELECT message_text FROM message_versions
                    WHERE connection_id=? AND chat_id=? AND message_id=?
                      AND version_number=?
                    """,
                    (connection_id, message.chat_id, message.message_id, old_version),
                ).fetchone()
                if previous:
                    old_text = previous["message_text"]
            sender = describe_chat(message)
            await send_owner_notice(
                context,
                connection_id,
                "✏️ Сообщение изменено в переписке с "
                f"{sender}.\n\n"
                f"Предыдущая версия:\n«{(old_text or '[Медиа/сообщение без текста]')[:1500]}»\n\n"
                f"Новая версия:\n«{(message_text(message) or '[Медиа/сообщение без текста]')[:1500]}»\n\n"
                f"Версия: {version_number}",
            )
        return

    deleted = update.deleted_business_messages
    if deleted is not None:
        connection = get_connection(deleted.business_connection_id)
        if connection is None or not connection["is_enabled"]:
            return
        if int(connection["owner_user_id"]) != owner_id:
            return

        for message_id in deleted.message_ids:
            with open_db() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM messages
                    WHERE connection_id=? AND chat_id=? AND message_id=?
                    """,
                    (deleted.business_connection_id, deleted.chat.id, message_id),
                ).fetchone()
                if row is not None:
                    conn.execute(
                        """
                        UPDATE messages SET is_deleted=1, updated_at=?
                        WHERE connection_id=? AND chat_id=? AND message_id=?
                        """,
                        (
                            utc_now(), deleted.business_connection_id,
                            deleted.chat.id, message_id,
                        ),
                    )
            if row is not None:
                await send_owner_notice(
                    context,
                    deleted.business_connection_id,
                    deleted_message_notice(row),
                )
            else:
                await send_owner_notice(
                    context,
                    deleted.business_connection_id,
                    f"🗑 Удалено сообщение (ID {message_id}), "
                    "но его исходная версия отсутствует в архиве.",
                )
        return

    if update.message and update.message.text:
        if update.message.text.startswith("/start"):
            await handle_start(update, context)


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Add it in FadeHost environment variables.")
    owner_id = get_owner_id()
    if owner_id is None:
        logger.warning(
            "OWNER_USER_ID is not set. /start will show the numeric ID, "
            "but Business connections will be rejected until it is configured."
        )

    init_db()
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", handle_start))
    application.add_handler(TypeHandler(Update, handle_update))

    allowed_updates = [
        "message",
        "business_connection",
        "business_message",
        "edited_business_message",
        "deleted_business_messages",
    ]
    logger.info("%s v%s starting; database=%s", APP_NAME, APP_VERSION, DB_PATH)
    application.run_polling(
        allowed_updates=allowed_updates,
        drop_pending_updates=False,
        close_loop=False,
    )


if __name__ == "__main__":
    main()
