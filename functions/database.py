import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from config import DB_PATH


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            telegram_username TEXT,
            first_name TEXT,
            status TEXT NOT NULL DEFAULT 'unregistered',
            form_name TEXT,
            age INTEGER,
            gender TEXT,
            submitted_username TEXT,
            registration_step TEXT,
            draft_name TEXT,
            draft_age INTEGER,
            draft_gender TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            submitted_at TEXT,
            status_until TEXT,
            restriction_reason TEXT
        );
        CREATE TABLE IF NOT EXISTS moderation_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_users_status ON users(status);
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
        CREATE TABLE IF NOT EXISTS media_files (
            connection_id TEXT NOT NULL,
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            version_number INTEGER NOT NULL,
            media_type TEXT NOT NULL,
            relative_path TEXT NOT NULL,
            file_name TEXT,
            mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
            file_size INTEGER NOT NULL DEFAULT 0,
            archived_at TEXT NOT NULL,
            PRIMARY KEY (connection_id, chat_id, message_id, version_number)
        );
        CREATE INDEX IF NOT EXISTS idx_media_files_message
            ON media_files(connection_id, chat_id, message_id, version_number);
        CREATE TABLE IF NOT EXISTS app_pairing_codes (
            code_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            consumed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_app_pairing_user
            ON app_pairing_codes(user_id, consumed_at);
        CREATE TABLE IF NOT EXISTS app_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            device_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            last_used_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_app_sessions_user
            ON app_sessions(user_id);
        CREATE INDEX IF NOT EXISTS idx_messages_chat
            ON messages(connection_id, chat_id, message_id);
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
        if "chat_username" not in columns:
            conn.execute("ALTER TABLE messages ADD COLUMN chat_username TEXT")
        media_columns = {row["name"] for row in conn.execute("PRAGMA table_info(media_files)")}
        if "downloaded_at" not in media_columns:
            conn.execute("ALTER TABLE media_files ADD COLUMN downloaded_at TEXT")
        if "delete_after" not in media_columns:
            conn.execute("ALTER TABLE media_files ADD COLUMN delete_after TEXT")
        if "cloud_deleted_at" not in media_columns:
            conn.execute("ALTER TABLE media_files ADD COLUMN cloud_deleted_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_media_files_expiry ON media_files(delete_after, cloud_deleted_at)")
        session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(app_sessions)")}
        if "platform" not in session_columns:
            conn.execute("ALTER TABLE app_sessions ADD COLUMN platform TEXT NOT NULL DEFAULT 'android'")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS desktop_pairing_requests (
                code_hash TEXT PRIMARY KEY,
                poll_hash TEXT NOT NULL UNIQUE,
                device_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                approved_user_id INTEGER,
                consumed_at TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_desktop_pairing_expiry ON desktop_pairing_requests(expires_at, consumed_at)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS desktop_transfers (
                file_id TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL,
                uploaded_by_device TEXT NOT NULL,
                file_name TEXT NOT NULL,
                mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                file_size INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                relative_path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_desktop_transfers_owner_expiry ON desktop_transfers(owner_user_id, expires_at)")


def get_user(user_id: int):
    with db() as conn:
        return conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def ensure_user(user_id: int, username: str | None, first_name: str | None):
    now = now_iso()
    with db() as conn:
        conn.execute("""
            INSERT INTO users(user_id, telegram_username, first_name, status, created_at, updated_at)
            VALUES (?, ?, ?, 'unregistered', ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                telegram_username=excluded.telegram_username,
                first_name=excluded.first_name,
                updated_at=excluded.updated_at
        """, (user_id, username, first_name, now, now))
        return conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def update_user(user_id: int, **fields) -> None:
    allowed = {
        "status", "form_name", "age", "gender", "submitted_username",
        "registration_step", "draft_name", "draft_age", "draft_gender",
        "submitted_at", "status_until", "restriction_reason"
    }
    fields = {key: value for key, value in fields.items() if key in allowed}
    if not fields:
        return
    fields["updated_at"] = now_iso()
    assignments = ", ".join(f"{key}=?" for key in fields)
    with db() as conn:
        conn.execute(
            f"UPDATE users SET {assignments} WHERE user_id=?",
            (*fields.values(), user_id)
        )


def log_moderation(user_id: int, action: str, details: str = "") -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO moderation_logs(user_id, action, details, created_at) VALUES (?, ?, ?, ?)",
            (user_id, action, details, now_iso())
        )


def list_users(status: str | None = None):
    with db() as conn:
        if status:
            return conn.execute(
                "SELECT * FROM users WHERE status=? ORDER BY updated_at DESC", (status,)
            ).fetchall()
        return conn.execute("SELECT * FROM users ORDER BY updated_at DESC").fetchall()


def expire_pupi(user_id: int) -> bool:
    row = get_user(user_id)
    if not row or row["status"] != "pupi" or not row["status_until"]:
        return False
    try:
        until = datetime.fromisoformat(row["status_until"])
    except ValueError:
        return False
    if until <= datetime.now(timezone.utc):
        update_user(user_id, status="unregistered", status_until=None, restriction_reason=None)
        log_moderation(user_id, "pupi_expired")
        return True
    return False
