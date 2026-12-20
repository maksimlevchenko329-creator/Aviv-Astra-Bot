import asyncio
import hashlib
import json
import mimetypes
import logging
import os
import threading
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from functions.app_auth import (
    exchange_pairing_code, get_app_session, revoke_app_session,
    create_desktop_pairing, poll_desktop_pairing,
)
from functions.database import db
from config import BOT_TOKEN, MEDIA_DIR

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


class DesktopPairingCreate(BaseModel):
    device_name: str = Field(default="Windows PC", min_length=1, max_length=80)


class DesktopPairingPoll(BaseModel):
    poll_token: str = Field(min_length=32, max_length=128)


class MediaArchiveAck(BaseModel):
    connection_id: str = Field(min_length=1, max_length=256)
    chat_id: int
    message_id: int
    version: int = Field(ge=1)
    sha256: str = Field(pattern="^[a-fA-F0-9]{64}$")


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


@app.post("/v1/desktop/files/send")
async def desktop_send_file(
    request: Request,
    session: dict = Depends(current_session),
):
    """Store a Desktop upload for seven days so the paired Android app can download it."""
    if session.get("platform") != "desktop":
        raise HTTPException(status_code=403, detail="Desktop session required")

    max_size = 20 * 1024 * 1024
    try:
        declared_size = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid content length")
    if declared_size > max_size:
        raise HTTPException(status_code=413, detail="File exceeds the 20 MB limit")

    chunks = []
    received_size = 0
    async for chunk in request.stream():
        received_size += len(chunk)
        if received_size > max_size:
            raise HTTPException(status_code=413, detail="File exceeds the 20 MB limit")
        chunks.append(chunk)
    file_bytes = b"".join(chunks)
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Empty file")

    raw_name = urllib.parse.unquote(request.headers.get("x-file-name", "")).strip()
    file_name = os.path.basename(raw_name.replace("\\", "/")).replace('"', "_").strip()
    if not file_name or file_name in {".", ".."} or len(file_name) > 180:
        raise HTTPException(status_code=400, detail="Invalid file name")
    if any(ord(char) < 32 or ord(char) == 127 for char in file_name):
        raise HTTPException(status_code=400, detail="Invalid file name")

    mime_type = (request.headers.get("content-type") or "application/octet-stream").split(";", 1)[0].strip()
    if not mime_type or "/" not in mime_type or any(char.isspace() or char in {'"', "\\"} for char in mime_type):
        mime_type = "application/octet-stream"

    from functions.media_retention import cleanup_expired_media
    cleanup_expired_media()
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=7)).isoformat()
    file_id = uuid4().hex
    user_id = int(session["user_id"])
    relative_path = f"desktop_transfers/{user_id}/{file_id}.bin"
    media_root = MEDIA_DIR.resolve()
    target = (MEDIA_DIR / relative_path).resolve()
    if not target.is_relative_to(media_root):
        raise HTTPException(status_code=400, detail="Invalid storage path")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(file_bytes)
    digest = hashlib.sha256(file_bytes).hexdigest()
    try:
        with db() as conn:
            conn.execute(
                """INSERT INTO desktop_transfers(
                    file_id, owner_user_id, uploaded_by_device, file_name, mime_type,
                    file_size, sha256, relative_path, created_at, expires_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    file_id, user_id, (session.get("device_name") or "Windows PC")[:80],
                    file_name, mime_type, len(file_bytes), digest, relative_path,
                    now.isoformat(), expires_at,
                ),
            )
    except Exception:
        target.unlink(missing_ok=True)
        raise

    return {
        "ok": True,
        "file_id": file_id,
        "file_name": file_name,
        "mime_type": mime_type,
        "file_size": len(file_bytes),
        "sha256": digest,
        "created_at": now.isoformat(),
        "expires_at": expires_at,
    }


@app.get("/v1/desktop/files")
def desktop_list_files(session: dict = Depends(current_session)):
    """List unexpired transfers belonging only to the authenticated Telegram account."""
    from functions.media_retention import cleanup_expired_media
    cleanup_expired_media()
    with db() as conn:
        rows = conn.execute(
            """SELECT file_id, file_name, mime_type, file_size, sha256,
                      uploaded_by_device, created_at, expires_at
               FROM desktop_transfers
               WHERE owner_user_id=? AND expires_at>?
               ORDER BY created_at DESC""",
            (int(session["user_id"]), datetime.now(timezone.utc).isoformat()),
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@app.get("/v1/desktop/files/{file_id}")
def desktop_download_file(file_id: str, session: dict = Depends(current_session)):
    """Download a transfer only from the same Telegram account that uploaded it."""
    if len(file_id) != 32 or any(char not in "0123456789abcdef" for char in file_id.lower()):
        raise HTTPException(status_code=404, detail="Файл не найден.")
    with db() as conn:
        row = conn.execute(
            """SELECT file_name, mime_type, relative_path, expires_at
               FROM desktop_transfers WHERE file_id=? AND owner_user_id=?""",
            (file_id, int(session["user_id"])),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Файл не найден.")
    try:
        expires = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        raise HTTPException(status_code=404, detail="Файл не найден.")
    if expires <= datetime.now(timezone.utc):
        from functions.media_retention import cleanup_expired_media
        cleanup_expired_media()
        raise HTTPException(status_code=410, detail="Срок хранения файла истёк.")
    media_root = MEDIA_DIR.resolve()
    stored_file = (MEDIA_DIR / row["relative_path"]).resolve()
    if not stored_file.is_relative_to(media_root) or not stored_file.is_file():
        raise HTTPException(status_code=404, detail="Файл больше недоступен.")
    return FileResponse(
        path=stored_file,
        media_type=row["mime_type"] or "application/octet-stream",
        filename=row["file_name"],
        content_disposition_type="attachment",
        headers={"Cache-Control": "private, no-store"},
    )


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
    notify_owners("📱 <b>AVIV ASTRA APP ПРИВЯЗАНО</b>\n━━━━━━━━━━━━━━━━━━\nУстройство успешно авторизовано.\nTelegram ID: <code>{}</code>\nРоль: <b>{}</b>".format(account["user_id"], account["role"]))
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_at": account["expires_at"],
        "account": {"user_id": account["user_id"], "role": account["role"]},
    }


@app.post("/v1/desktop/pairing")
def desktop_pairing_create(payload: DesktopPairingCreate):
    challenge = create_desktop_pairing(payload.device_name)
    return {
        "pairing_code": challenge["code"],
        "telegram_url": "https://t.me/AvivAstra_bot?start=" + challenge["code"],
        "poll_token": challenge["poll_token"],
        "expires_at": challenge["expires_at"],
        "poll_interval_seconds": 2,
    }


@app.post("/v1/desktop/pairing/poll")
def desktop_pairing_poll(payload: DesktopPairingPoll):
    result = poll_desktop_pairing(payload.poll_token)
    if result is None:
        raise HTTPException(status_code=404, detail="Pairing request expired, consumed, or unknown")
    return result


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
    chat_id: int | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
):
    owner = session["role"] == "owner"
    user_id = session["user_id"]
    with db() as conn:
        rows = conn.execute("""
            WITH event_rows AS (
                SELECT 'message' AS event_kind,
                       v.connection_id AS connection_id,
                       v.chat_id AS chat_id,
                       v.message_id AS message_id,
                       m.sender_id AS sender_id,
                       m.sender_username AS sender_username,
                       m.sender_name AS sender_name,
                       v.message_text AS message_text,
                       v.version_number AS version_number,
                       v.recorded_at AS created_at,
                       NULL AS original_text,
                       m.chat_username AS chat_username,
                       m.message_type AS media_type
                FROM message_versions AS v
                JOIN messages AS m
                  ON m.connection_id = v.connection_id
                 AND m.chat_id = v.chat_id
                 AND m.message_id = v.message_id
                JOIN business_connections AS bc
                  ON bc.connection_id = v.connection_id
                WHERE v.version_number = 1

                UNION ALL

                SELECT 'edit' AS event_kind,
                       v.connection_id AS connection_id,
                       v.chat_id AS chat_id,
                       v.message_id AS message_id,
                       m.sender_id AS sender_id,
                       m.sender_username AS sender_username,
                       m.sender_name AS sender_name,
                       v.message_text AS message_text,
                       v.version_number AS version_number,
                       v.recorded_at AS created_at,
                       (SELECT old.message_text
                          FROM message_versions AS old
                         WHERE old.connection_id = v.connection_id
                           AND old.chat_id = v.chat_id
                           AND old.message_id = v.message_id
                           AND old.version_number = v.version_number - 1) AS original_text,
                       m.chat_username AS chat_username,
                       m.message_type AS media_type
                FROM message_versions AS v
                JOIN messages AS m
                  ON m.connection_id = v.connection_id
                 AND m.chat_id = v.chat_id
                 AND m.message_id = v.message_id
                JOIN business_connections AS bc
                  ON bc.connection_id = v.connection_id
                WHERE v.version_number > 1

                UNION ALL

                SELECT 'delete' AS event_kind,
                       m.connection_id AS connection_id,
                       m.chat_id AS chat_id,
                       m.message_id AS message_id,
                       m.sender_id AS sender_id,
                       m.sender_username AS sender_username,
                       m.sender_name AS sender_name,
                       m.current_text AS message_text,
                       m.version_count AS version_number,
                       m.updated_at AS created_at,
                       NULL AS original_text,
                       m.chat_username AS chat_username,
                       m.message_type AS media_type
                FROM messages AS m
                JOIN business_connections AS bc
                  ON bc.connection_id = m.connection_id
                WHERE m.is_deleted = 1
            )
            SELECT e.event_kind, e.connection_id, e.chat_id, e.message_id,
                   e.sender_id, e.sender_username, e.sender_name, e.message_text,
                   e.version_number, e.created_at, e.original_text, e.chat_username, e.media_type
              FROM event_rows AS e
             WHERE (? IS NULL OR e.event_kind = ?)
               AND (? IS NULL OR e.chat_id = ?)
               AND (? IS NULL OR LOWER(COALESCE(e.message_text,'')) LIKE '%' || LOWER(?) || '%'
                    OR LOWER(COALESCE(e.sender_username,'')) LIKE '%' || LOWER(?) || '%')
               AND (? = 1 OR e.connection_id IN (
                   SELECT bc2.connection_id
                     FROM business_connections AS bc2
                    WHERE bc2.owner_user_id = ?
               ))
             ORDER BY e.created_at DESC
             LIMIT ? OFFSET ?
        """, (kind, kind, chat_id, chat_id, search, search, search, int(owner), user_id, limit, offset)).fetchall()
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
                "original_text": row["original_text"],
                "chat_username": row["chat_username"],
                "media_type": row["media_type"],
            }
            for row in rows
        ],
        "limit": limit,
        "offset": offset,
    }


@app.get("/v1/conversations")
def conversations(session: dict = Depends(current_session)):
    user_id = session["user_id"]
    owner = session["role"] == "owner"
    with db() as conn:
        rows = conn.execute("""
            SELECT m.connection_id, m.chat_id,
                   MAX(m.chat_username) AS chat_username,
                   MAX(CASE WHEN m.sender_id != bc.owner_user_id THEN m.sender_username END) AS peer_username,
                   MAX(CASE WHEN m.sender_id != bc.owner_user_id THEN m.sender_name END) AS peer_name,
                   COUNT(*) AS message_count, MAX(m.updated_at) AS last_activity
            FROM messages m JOIN business_connections bc ON bc.connection_id=m.connection_id
            WHERE (?=1 OR bc.owner_user_id=?)
            GROUP BY m.connection_id, m.chat_id ORDER BY last_activity DESC
        """, (int(owner), user_id)).fetchall()
    return {"items": [{
        "connection_id": r["connection_id"], "chat_id": r["chat_id"],
        "username": r["peer_username"] or r["chat_username"], "name": r["peer_name"],
        "message_count": r["message_count"], "last_activity": r["last_activity"]
    } for r in rows]}


@app.get("/v1/conversations/{connection_id}/{chat_id}")
def conversation_messages(
    connection_id: str, chat_id: int, session: dict = Depends(current_session),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=200),
):
    with db() as conn:
        connection = conn.execute(
            "SELECT owner_user_id FROM business_connections WHERE connection_id=?", (connection_id,)
        ).fetchone()
        if not connection or (session["role"] != "owner" and connection["owner_user_id"] != session["user_id"]):
            raise HTTPException(status_code=404, detail="Переписка не найдена.")
        rows = conn.execute("""
            SELECT m.*, bc.owner_user_id,
                   (SELECT v.message_text FROM message_versions v
                    WHERE v.connection_id=m.connection_id AND v.chat_id=m.chat_id
                      AND v.message_id=m.message_id AND v.version_number=1) AS original_text
            FROM messages m JOIN business_connections bc USING(connection_id)
            WHERE m.connection_id=? AND m.chat_id=?
              AND (? IS NULL OR LOWER(COALESCE(m.current_text,'')) LIKE '%' || LOWER(?) || '%')
            ORDER BY m.message_id ASC LIMIT ? OFFSET ?
        """, (connection_id, chat_id, search, search, limit, offset)).fetchall()
    return {"items": [{
        "message_id": r["message_id"], "sender_id": r["sender_id"],
        "sender_username": r["sender_username"], "sender_name": r["sender_name"],
        "is_owner": r["sender_id"] == r["owner_user_id"],
        "text": r["current_text"], "original_text": r["original_text"],
        "type": r["message_type"], "is_deleted": bool(r["is_deleted"]),
        "created_at": r["created_at"], "updated_at": r["updated_at"],
        "message": json.loads(r["current_json"])
    } for r in rows], "limit": limit, "offset": offset}


@app.get("/v1/conversations/{connection_id}/{chat_id}/export")
def export_conversation_page(
    connection_id: str, chat_id: int, session: dict = Depends(current_session),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """Return a page of messages with every retained revision and media metadata."""
    with db() as conn:
        connection = conn.execute(
            "SELECT owner_user_id FROM business_connections WHERE connection_id=?",
            (connection_id,),
        ).fetchone()
        if not connection or (
            session["role"] != "owner" and connection["owner_user_id"] != session["user_id"]
        ):
            raise HTTPException(status_code=404, detail="Переписка не найдена.")
        total = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE connection_id=? AND chat_id=?",
            (connection_id, chat_id),
        ).fetchone()[0]
        rows = conn.execute("""
            SELECT * FROM messages
            WHERE connection_id=? AND chat_id=?
            ORDER BY message_id DESC
            LIMIT ? OFFSET ?
        """, (connection_id, chat_id, limit, offset)).fetchall()
        items = []
        for row in rows:
            versions = conn.execute("""
                SELECT version_number, update_id, message_json, message_text,
                       message_type, recorded_at
                FROM message_versions
                WHERE connection_id=? AND chat_id=? AND message_id=?
                ORDER BY version_number ASC
            """, (connection_id, chat_id, row["message_id"])).fetchall()
            media = conn.execute("""
                SELECT version_number, media_type, file_name, mime_type,
                       file_size, archived_at, cloud_deleted_at
                FROM media_files
                WHERE connection_id=? AND chat_id=? AND message_id=?
                ORDER BY version_number ASC
            """, (connection_id, chat_id, row["message_id"])).fetchall()
            items.append({
                "message_id": row["message_id"],
                "sender_id": row["sender_id"],
                "sender_username": row["sender_username"],
                "sender_name": row["sender_name"],
                "chat_username": row["chat_username"],
                "type": row["message_type"],
                "text": row["current_text"],
                "message": json.loads(row["current_json"] or "{}"),
                "version_count": row["version_count"],
                "is_deleted": bool(row["is_deleted"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "deleted_at": row["deleted_at"] if "deleted_at" in row.keys() else None,
                "versions": [{
                    "version": version["version_number"],
                    "update_id": version["update_id"],
                    "text": version["message_text"],
                    "type": version["message_type"],
                    "recorded_at": version["recorded_at"],
                    "message": json.loads(version["message_json"] or "{}"),
                } for version in versions],
                "media": [dict(media_row) for media_row in media],
            })
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


@app.get("/v1/media/{connection_id}/{chat_id}/{message_id}")
def message_media(
    connection_id: str, chat_id: int, message_id: int,
    version: int | None = Query(default=None, ge=1),
    session: dict = Depends(current_session),
):
    with db() as conn:
        row = conn.execute("""
            SELECT COALESCE(mv.message_json, m.current_json) AS media_json, bc.owner_user_id,
                   mf.relative_path AS archived_path, mf.mime_type AS archived_mime,
                   mf.file_name AS archived_name, mf.cloud_deleted_at
            FROM messages AS m
            JOIN business_connections AS bc ON bc.connection_id=m.connection_id
            LEFT JOIN media_files AS mf
              ON mf.connection_id=m.connection_id
             AND mf.chat_id=m.chat_id
             AND mf.message_id=m.message_id
             AND mf.version_number=COALESCE(?,(
                 SELECT MAX(mf2.version_number) FROM media_files AS mf2
                  WHERE mf2.connection_id=m.connection_id
                    AND mf2.chat_id=m.chat_id AND mf2.message_id=m.message_id
             ))
            LEFT JOIN message_versions AS mv
              ON mv.connection_id=m.connection_id AND mv.chat_id=m.chat_id
             AND mv.message_id=m.message_id AND mv.version_number=mf.version_number
            WHERE m.connection_id=? AND m.chat_id=? AND m.message_id=?
        """, (version, connection_id, chat_id, message_id)).fetchone()
    if not row or (session["role"] != "owner" and row["owner_user_id"] != session["user_id"]):
        raise HTTPException(status_code=404, detail="Медиа не найдено.")
    if row["cloud_deleted_at"]:
        raise HTTPException(status_code=410, detail="Облачная копия удалена после сохранения в локальном архиве приложения.")
    if row["archived_path"]:
        media_root = MEDIA_DIR.resolve()
        archived_file = (MEDIA_DIR / row["archived_path"]).resolve()
        if archived_file.is_relative_to(media_root) and archived_file.is_file():
            return FileResponse(
                path=archived_file,
                media_type=row["archived_mime"] or "application/octet-stream",
                filename=row["archived_name"] or archived_file.name,
                content_disposition_type="inline",
                headers={"Cache-Control": "private, max-age=3600"},
            )
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram Bot API не настроен.")
    try:
        payload = json.loads(row["media_json"] or "{}")
        # current_json stores the Telegram update envelope; media fields live
        # inside its message object. Accept direct message JSON as well.
        if isinstance(payload, dict):
            for envelope_key in (
                "message", "edited_message", "business_message",
                "edited_business_message", "channel_post", "edited_channel_post",
            ):
                nested = payload.get(envelope_key)
                if isinstance(nested, dict):
                    payload = nested
                    break
        media = None
        for field in ("photo", "sticker", "video", "animation", "document", "audio", "voice", "video_note"):
            value = payload.get(field)
            if field == "photo" and isinstance(value, list) and value:
                media = max(
                    (item for item in value if isinstance(item, dict)),
                    key=lambda item: item.get("file_size", 0),
                    default=None,
                )
            elif isinstance(value, dict):
                media = value
            if media:
                break
        if not media or not media.get("file_id"):
            raise HTTPException(status_code=404, detail="У сообщения нет доступного вложения.")
        file_id = media["file_id"]
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getFile?file_id={urllib.parse.quote(file_id)}"
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            metadata = json.loads(response.read().decode("utf-8"))
        if not metadata.get("ok"):
            raise HTTPException(status_code=502, detail="Telegram не вернул файл.")
        file_path = metadata["result"]["file_path"]
        file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
        with urllib.request.urlopen(file_url, timeout=25) as response:
            content = response.read()
            content_type = response.headers.get("Content-Type", "application/octet-stream")
        if not content_type or content_type == "application/octet-stream":
            content_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
        filename = file_path.rsplit("/", 1)[-1] or f"aviv-{message_id}"
        disposition_name = urllib.parse.quote(filename, safe="")
        return Response(
            content=content,
            media_type=content_type,
            headers={
                "Cache-Control": "private, max-age=300",
                "Content-Disposition": f"inline; filename*=UTF-8''{disposition_name}",
            },
        )
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("Could not load Telegram media")
        raise HTTPException(status_code=502, detail="Не удалось загрузить медиа из Telegram.") from error



@app.get("/v1/media/archive")
def media_archive(session: dict = Depends(current_session)):
    from functions.media_retention import cleanup_expired_media
    cleanup_expired_media()
    owner = session["role"] == "owner"
    with db() as conn:
        rows = conn.execute("""
            SELECT mf.connection_id, mf.chat_id, mf.message_id, mf.version_number,
                   mf.media_type, mf.file_name, mf.mime_type, mf.file_size, mf.archived_at
            FROM media_files mf
            JOIN business_connections bc ON bc.connection_id=mf.connection_id
            WHERE mf.cloud_deleted_at IS NULL AND (?=1 OR bc.owner_user_id=?)
            ORDER BY mf.archived_at ASC
        """, (int(owner), session["user_id"])).fetchall()
    return {"items": [{
        "connection_id": r["connection_id"], "chat_id": r["chat_id"],
        "message_id": r["message_id"], "version": r["version_number"],
        "type": r["media_type"], "file_name": r["file_name"],
        "mime_type": r["mime_type"], "file_size": r["file_size"],
        "archived_at": r["archived_at"]
    } for r in rows]}


@app.post("/v1/media/archive/ack")
def acknowledge_media(payload: MediaArchiveAck, session: dict = Depends(current_session)):
    import hashlib
    from datetime import timedelta
    with db() as conn:
        row = conn.execute("""
            SELECT mf.relative_path, bc.owner_user_id
            FROM media_files mf JOIN business_connections bc ON bc.connection_id=mf.connection_id
            WHERE mf.connection_id=? AND mf.chat_id=? AND mf.message_id=? AND mf.version_number=?
              AND mf.cloud_deleted_at IS NULL
        """, (payload.connection_id, payload.chat_id, payload.message_id, payload.version)).fetchone()
        if not row or (session["role"] != "owner" and row["owner_user_id"] != session["user_id"]):
            raise HTTPException(status_code=404, detail="Вложение не найдено.")
        root = MEDIA_DIR.resolve()
        path = (MEDIA_DIR / row["relative_path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(status_code=404, detail="Облачный файл недоступен.")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest.lower() != payload.sha256.lower():
            raise HTTPException(status_code=409, detail="Контрольная сумма не совпадает. Файл не подтверждён.")
        now = datetime.now(timezone.utc)
        expiry = (now + timedelta(days=7)).isoformat()
        conn.execute("""
            UPDATE media_files SET downloaded_at=COALESCE(downloaded_at, ?),
                   delete_after=COALESCE(delete_after, ?)
            WHERE connection_id=? AND chat_id=? AND message_id=? AND version_number=?
        """, (now.isoformat(), expiry, payload.connection_id, payload.chat_id, payload.message_id, payload.version))
    return {"ok": True, "verified": True, "cloud_delete_after": expiry}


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
        import time
        from functions.media_retention import cleanup_expired_media
        def cleanup_loop():
            while True:
                try:
                    cleanup_expired_media()
                except Exception:
                    logger.exception("Media archive cleanup failed")
                time.sleep(3600)
        threading.Thread(target=cleanup_loop, name="aviv-media-cleanup", daemon=True).start()
        config = uvicorn.Config(app, host=API_HOST, port=API_PORT, log_level="info")
        server = uvicorn.Server(config)
        server.run()

    thread = threading.Thread(target=serve, name="aviv-astra-api", daemon=True)
    thread.start()
    logger.info("Management API starting on %s:%s", API_HOST, API_PORT)


from functions.app_management import router as app_management_router
app.include_router(app_management_router)


class SendConversationMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4096)
    reply_to_message_id: int | None = Field(default=None, ge=1)


@app.post("/v1/conversations/{connection_id}/{chat_id}/messages")
def send_conversation_message(
    connection_id: str, chat_id: int, payload: SendConversationMessage,
    session: dict = Depends(current_session),
):
    """Send a text reply through an authorized Telegram Business connection."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Сообщение не может быть пустым.")
    with db() as conn:
        connection = conn.execute(
            "SELECT owner_user_id, is_enabled, rights_json FROM business_connections WHERE connection_id=?",
            (connection_id,),
        ).fetchone()
    if not connection or (
        session["role"] != "owner" and connection["owner_user_id"] != session["user_id"]
    ):
        raise HTTPException(status_code=404, detail="Подключение не найдено.")
    if not connection["is_enabled"]:
        raise HTTPException(status_code=409, detail="Подключение Секретаря отключено.")
    try:
        rights = json.loads(connection["rights_json"] or "{}")
    except (TypeError, ValueError):
        rights = {}
    if not rights.get("can_reply", False):
        raise HTTPException(status_code=403, detail="У бота нет права отвечать в этом чате. Проверь права Business-подключения.")
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram Bot API не настроен.")
    telegram_payload = {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "text": text,
    }
    if payload.reply_to_message_id is not None:
        telegram_payload["reply_parameters"] = {
            "message_id": payload.reply_to_message_id,
            "allow_sending_without_reply": True,
        }
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=json.dumps(telegram_payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        logger.exception("Telegram Business sendMessage failed")
        raise HTTPException(status_code=502, detail="Telegram не смог отправить сообщение.") from error
    if not result.get("ok"):
        description = str(result.get("description") or "Telegram отклонил отправку.")
        raise HTTPException(status_code=502, detail=description[:300])
    message = result.get("result") or {}
    return {"ok": True, "message_id": message.get("message_id"), "date": message.get("date")}


class EditConversationMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class DeleteConversationMessage(BaseModel):
    message_id: int = Field(ge=1)


def _call_telegram_business(method: str, payload: dict) -> dict:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram Bot API не настроен.")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except Exception as error:
        logger.exception("Telegram Business %s failed", method)
        raise HTTPException(status_code=502, detail="Telegram не смог выполнить операцию.") from error
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=str(result.get("description") or "Telegram отклонил операцию.")[:300])
    return result.get("result") or {}


@app.patch("/v1/conversations/{connection_id}/{chat_id}/messages/{message_id}")
def edit_conversation_message(
    connection_id: str, chat_id: int, message_id: int, payload: EditConversationMessage,
    session: dict = Depends(current_session),
):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Текст сообщения не может быть пустым.")
    with db() as conn:
        row = conn.execute("""
            SELECT m.*, bc.owner_user_id, bc.is_enabled, bc.rights_json
            FROM messages m JOIN business_connections bc USING(connection_id)
            WHERE m.connection_id=? AND m.chat_id=? AND m.message_id=?
        """, (connection_id, chat_id, message_id)).fetchone()
    if not row or (session["role"] != "owner" and row["owner_user_id"] != session["user_id"]):
        raise HTTPException(status_code=404, detail="Сообщение не найдено.")
    if not row["is_enabled"]:
        raise HTTPException(status_code=409, detail="Подключение Секретаря отключено.")
    if row["sender_id"] != row["owner_user_id"]:
        raise HTTPException(status_code=403, detail="Можно редактировать только собственные сообщения.")
    if row["is_deleted"] or row["message_type"] != "text":
        raise HTTPException(status_code=409, detail="Редактирование доступно только для неудалённых текстовых сообщений.")
    try:
        rights = json.loads(row["rights_json"] or "{}")
    except (TypeError, ValueError):
        rights = {}
    if not rights.get("can_reply", False):
        raise HTTPException(status_code=403, detail="У бота нет права редактировать сообщения.")
    try:
        created = datetime.fromisoformat(row["created_at"])
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created > timedelta(hours=48):
            raise HTTPException(status_code=409, detail="Telegram разрешает редактировать такое бизнес-сообщение только в течение 48 часов.")
    except ValueError:
        raise HTTPException(status_code=409, detail="Не удалось проверить возраст сообщения.")
    edited = _call_telegram_business("editMessageText", {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
    })
    snapshot = json.dumps(edited, ensure_ascii=False)
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        latest = conn.execute(
            "SELECT version_count FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, chat_id, message_id),
        ).fetchone()
        version = int(latest["version_count"]) + 1
        conn.execute("""
            UPDATE messages SET current_text=?, current_json=?, version_count=?,
                updated_at=? WHERE connection_id=? AND chat_id=? AND message_id=?
        """, (text, snapshot, version, now, connection_id, chat_id, message_id))
        conn.execute("""
            INSERT OR IGNORE INTO message_versions(
                connection_id,chat_id,message_id,version_number,update_id,
                message_json,message_text,message_type,recorded_at
            ) VALUES(?,?,?,?,NULL,?,?,?,?)
        """, (connection_id, chat_id, message_id, version, snapshot, text, "text", now))
    return {"ok": True, "message_id": message_id, "version": version}


@app.delete("/v1/conversations/{connection_id}/{chat_id}/messages/{message_id}")
def delete_conversation_message(
    connection_id: str, chat_id: int, message_id: int,
    session: dict = Depends(current_session),
):
    with db() as conn:
        row = conn.execute("""
            SELECT m.sender_id, m.is_deleted, bc.owner_user_id, bc.is_enabled, bc.rights_json
            FROM messages m JOIN business_connections bc USING(connection_id)
            WHERE m.connection_id=? AND m.chat_id=? AND m.message_id=?
        """, (connection_id, chat_id, message_id)).fetchone()
    if not row or (session["role"] != "owner" and row["owner_user_id"] != session["user_id"]):
        raise HTTPException(status_code=404, detail="Сообщение не найдено.")
    if row["is_deleted"]:
        return {"ok": True, "already_deleted": True}
    if not row["is_enabled"]:
        raise HTTPException(status_code=409, detail="Подключение Секретаря отключено.")
    try:
        rights = json.loads(row["rights_json"] or "{}")
    except (TypeError, ValueError):
        rights = {}
    own_message = row["sender_id"] == row["owner_user_id"]
    permitted = rights.get("can_delete_all_messages", False) or (
        own_message and rights.get("can_delete_sent_messages", False)
    )
    if not permitted:
        raise HTTPException(status_code=403, detail="У бота нет права удалять это сообщение.")
    _call_telegram_business("deleteBusinessMessages", {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "message_ids": [message_id],
    })
    with db() as conn:
        conn.execute("""
            UPDATE messages SET is_deleted=1, updated_at=?
            WHERE connection_id=? AND chat_id=? AND message_id=?
        """, (datetime.now(timezone.utc).isoformat(), connection_id, chat_id, message_id))
    return {"ok": True, "message_id": message_id}
