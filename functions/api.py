import hmac
import logging
import os
import threading
from datetime import datetime, timedelta, timezone

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from functions.database import db

logger = logging.getLogger("Aviv Astra.API")
API_TOKEN = os.getenv("API_TOKEN", "").strip()
API_HOST = os.getenv("API_HOST", "0.0.0.0").strip()
API_PORT = int(os.getenv("PORT", os.getenv("API_PORT", "8000")))

app = FastAPI(
    title="Aviv Astra API",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


def require_api_token(authorization: str | None = Header(default=None)) -> None:
    if not API_TOKEN:
        raise HTTPException(status_code=503, detail="API authentication is not configured")
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not supplied or not hmac.compare_digest(supplied, API_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing API token")


@app.get("/v1/health")
def health(_: None = Depends(require_api_token)):
    return {"ok": True, "service": "aviv-astra-api", "utc": datetime.now(timezone.utc).isoformat()}


@app.get("/v1/overview")
def overview(_: None = Depends(require_api_token)):
    with db() as conn:
        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        approved_count = conn.execute("SELECT COUNT(*) FROM users WHERE status='approved'").fetchone()[0]
        pending_count = conn.execute("SELECT COUNT(*) FROM users WHERE status='pending'").fetchone()[0]
        connection_count = conn.execute(
            "SELECT COUNT(*) FROM business_connections WHERE is_enabled=1"
        ).fetchone()[0]
        message_count = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        deleted_count = conn.execute("SELECT COUNT(*) FROM messages WHERE is_deleted=1").fetchone()[0]
        edited_count = conn.execute(
            "SELECT COUNT(*) FROM message_versions WHERE version_number > 1"
        ).fetchone()[0]
        since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        recent_events = conn.execute(
            "SELECT COUNT(*) FROM message_versions WHERE recorded_at >= ?", (since,)
        ).fetchone()[0]
    return {
        "users_total": user_count,
        "users_approved": approved_count,
        "users_pending": pending_count,
        "active_connections": connection_count,
        "messages_saved": message_count,
        "messages_deleted": deleted_count,
        "message_edits": edited_count,
        "message_versions_last_24h": recent_events,
    }


@app.get("/v1/events")
def events(
    _: None = Depends(require_api_token),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    kind: str | None = Query(default=None, pattern="^(message|edit|delete)$"),
):
    with db() as conn:
        rows = conn.execute("""
            SELECT event_kind, connection_id, chat_id, message_id, sender_id,
                   sender_username, sender_name, message_text, version_number, created_at
            FROM (
                SELECT 'message' AS event_kind, v.connection_id, v.chat_id, v.message_id,
                       m.sender_id, m.sender_username, m.sender_name,
                       v.message_text, v.version_number, v.recorded_at AS created_at
                FROM message_versions v
                JOIN messages m USING(connection_id, chat_id, message_id)
                WHERE v.version_number = 1
                UNION ALL
                SELECT 'edit', v.connection_id, v.chat_id, v.message_id,
                       m.sender_id, m.sender_username, m.sender_name,
                       v.message_text, v.version_number, v.recorded_at
                FROM message_versions v
                JOIN messages m USING(connection_id, chat_id, message_id)
                WHERE v.version_number > 1
                UNION ALL
                SELECT 'delete', connection_id, chat_id, message_id,
                       sender_id, sender_username, sender_name,
                       current_text, version_count, updated_at
                FROM messages WHERE is_deleted = 1
            )
            WHERE (? IS NULL OR event_kind = ?)
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """, (kind, kind, limit, offset)).fetchall()
    return {
        "items": [
            {
                "type": row["event_kind"],
                "connection_id": row["connection_id"],
                "chat_id": row["chat_id"],
                "message_id": row["message_id"],
                "sender_id": row["sender_id"],
                "sender_username": row["sender_username"],
                "sender_name": row["sender_name"],
                "text": row["message_text"],
                "version": row["version_number"],
                "created_at": row["created_at"],
            }
            for row in rows
        ],
        "limit": limit,
        "offset": offset,
    }


@app.get("/v1/users")
def users(
    _: None = Depends(require_api_token),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status: str | None = Query(default=None),
):
    allowed_statuses = {"owner", "approved", "unregistered", "pending", "rejected", "pupi", "blacklisted"}
    if status is not None and status not in allowed_statuses:
        raise HTTPException(status_code=400, detail="Unsupported user status")
    with db() as conn:
        rows = conn.execute("""
            SELECT user_id, telegram_username, first_name, status, created_at, updated_at, status_until
            FROM users
            WHERE (? IS NULL OR status = ?)
            ORDER BY updated_at DESC
            LIMIT ? OFFSET ?
        """, (status, status, limit, offset)).fetchall()
    return {
        "items": [dict(row) for row in rows],
        "limit": limit,
        "offset": offset,
    }


def start_api_server() -> None:
    if not API_TOKEN:
        logger.warning("API_TOKEN is not set; management API is disabled.")
        return

    def serve() -> None:
        config = uvicorn.Config(app, host=API_HOST, port=API_PORT, log_level="info")
        server = uvicorn.Server(config)
        server.run()

    thread = threading.Thread(target=serve, name="aviv-astra-api", daemon=True)
    thread.start()
    logger.info("Management API starting on %s:%s", API_HOST, API_PORT)
