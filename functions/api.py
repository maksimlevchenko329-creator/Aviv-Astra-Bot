import logging
import os
import threading
from datetime import datetime, timedelta, timezone

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from functions.app_auth import exchange_pairing_code, get_app_session, revoke_app_session
from functions.database import db

logger = logging.getLogger("Aviv Astra.API")
API_HOST = os.getenv("API_HOST", "0.0.0.0").strip()
API_PORT = int(os.getenv("PORT") or os.getenv("API_PORT") or os.getenv("SERVER_PORT") or "8000")
API_ENABLED = os.getenv("API_ENABLED", "1").strip().lower() not in {"0", "false", "no"}

app = FastAPI(
    title="Aviv Astra API",
    version="1.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


class PairingExchange(BaseModel):
    code: str = Field(min_length=12, max_length=32)
    device_name: str = Field(default="Android device", max_length=80)


def current_session(authorization: str | None = Header(default=None)) -> dict:
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not supplied:
        raise HTTPException(status_code=401, detail="Missing bearer session")
    session = get_app_session(supplied)
    if not session:
        raise HTTPException(status_code=401, detail="Invalid or expired app session")
    return session


def require_owner(session: dict = Depends(current_session)) -> dict:
    if session["role"] != "owner":
        raise HTTPException(status_code=403, detail="Owner access required")
    return session


@app.get("/v1/health")
def health():
    return {
        "ok": True,
        "service": "aviv-astra-api",
        "utc": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/v1/auth/exchange")
def auth_exchange(payload: PairingExchange):
    result = exchange_pairing_code(payload.code, payload.device_name)
    if not result:
        raise HTTPException(status_code=401, detail="Invalid, expired, or already used pairing code")
    token, account = result
    from functions.app_management import notify_owners
    notify_owners("📱 <b>AVIV ASTRA APP ПРИВЯЗАНО</b>\\n━━━━━━━━━━━━━━━━━━\\nУстройство успешно авторизовано.\\nTelegram ID: <code>{}</code>\\nРоль: <b>{}</b>".format(account["user_id"], account["role"]))
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_at": account["expires_at"],
        "account": {"user_id": account["user_id"], "role": account["role"]},
    }


@app.get("/v1/auth/me")
def auth_me(session: dict = Depends(current_session)):
    return session


@app.post("/v1/auth/revoke")
def auth_revoke(
    authorization: str | None = Header(default=None),
    session: dict = Depends(current_session),
):
    _, _, token = (authorization or "").partition(" ")
    revoke_app_session(token)
    return {"ok": True}


@app.get("/v1/overview")
def overview(session: dict = Depends(current_session)):
    user_id = session["user_id"]
    owner = session["role"] == "owner"
    with db() as conn:
        if owner:
            user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            approved_count = conn.execute("SELECT COUNT(*) FROM users WHERE status='approved'").fetchone()[0]
            pending_count = conn.execute("SELECT COUNT(*) FROM users WHERE status='pending'").fetchone()[0]
            connection_filter = ""
            params = ()
        else:
            user_count, approved_count, pending_count = 1, 1, 0
            connection_filter = (
                " WHERE connection_id IN "
                "(SELECT connection_id FROM business_connections WHERE owner_user_id=?)"
            )
            params = (user_id,)

        connection_count = conn.execute(
            "SELECT COUNT(*) FROM business_connections WHERE is_enabled=1"
            + ("" if owner else " AND owner_user_id=?"),
            () if owner else (user_id,),
        ).fetchone()[0]
        message_count = conn.execute("SELECT COUNT(*) FROM messages" + connection_filter, params).fetchone()[0]
        deleted_count = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE is_deleted=1"
            + ("" if owner else " AND connection_id IN (SELECT connection_id FROM business_connections WHERE owner_user_id=?)"),
            () if owner else (user_id,),
        ).fetchone()[0]
        edited_count = conn.execute(
            "SELECT COUNT(*) FROM message_versions WHERE version_number > 1"
            + ("" if owner else " AND connection_id IN (SELECT connection_id FROM business_connections WHERE owner_user_id=?)"),
            () if owner else (user_id,),
        ).fetchone()[0]
        since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        recent_events = conn.execute(
            "SELECT COUNT(*) FROM message_versions WHERE recorded_at >= ?"
            + ("" if owner else " AND connection_id IN (SELECT connection_id FROM business_connections WHERE owner_user_id=?)"),
            (since,) if owner else (since, user_id),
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
    session: dict = Depends(current_session),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    kind: str | None = Query(default=None, pattern="^(message|edit|delete)$"),
):
    owner = session["role"] == "owner"
    user_id = session["user_id"]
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
            ) AS events
            WHERE (? IS NULL OR event_kind = ?)
              AND (? = 1 OR connection_id IN (
                  SELECT connection_id FROM business_connections WHERE owner_user_id=?
              ))
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """, (kind, kind, int(owner), user_id, limit, offset)).fetchall()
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
    session: dict = Depends(require_owner),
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
    return {"items": [dict(row) for row in rows], "limit": limit, "offset": offset}


def start_api_server() -> None:
    if not API_ENABLED:
        logger.info("Management API disabled by API_ENABLED.")
        return

    def serve() -> None:
        config = uvicorn.Config(app, host=API_HOST, port=API_PORT, log_level="info")
        server = uvicorn.Server(config)
        server.run()

    thread = threading.Thread(target=serve, name="aviv-astra-api", daemon=True)
    thread.start()
    logger.info("Management API starting on %s:%s", API_HOST, API_PORT)


from functions.app_management import router as app_management_router
app.include_router(app_management_router)
