import json
import html
import logging
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from config import BOT_TOKEN, OWNER_USER_IDS
from functions.api import current_session, require_owner
from functions.database import db, ensure_user, update_user, log_moderation, now_iso

logger = logging.getLogger("Aviv Astra.AppManagement")
router = APIRouter(prefix="/v1")


def notify_owners(text: str) -> None:
    if not BOT_TOKEN:
        logger.warning("Cannot notify owners: BOT_TOKEN is not configured.")
        return
    for owner_id in OWNER_USER_IDS:
        payload = json.dumps({"chat_id": owner_id, "text": text, "parse_mode": "HTML"}).encode("utf-8")
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data=payload, headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                result = json.loads(response.read().decode("utf-8"))
                if not result.get("ok"):
                    logger.warning("Telegram notification rejected: %s", result)
        except Exception:
            logger.exception("Could not notify owner about app action.")


def _business_call(method: str, payload: dict) -> None:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Bot token is not configured.")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            result = json.loads(error.read().decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=502, detail="Telegram API request failed.") from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Telegram API unavailable: {error}") from error
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("description", "Telegram rejected the request."))
    return result.get("result")


class ConversationMessageCreate(BaseModel):
    text: str = Field(min_length=1, max_length=4096)
    reply_to_message_id: int | None = Field(default=None, gt=0)


class ConversationMessageEdit(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class ModerationEntry(BaseModel):
    telegram_id: int = Field(gt=0)
    username: str = Field(min_length=5, max_length=33)
    status: str = Field(pattern="^(blacklisted|pupi|approved|unregistered)$")
    reason: str = Field(default="", max_length=500)
    days: int | None = Field(default=None, ge=1, le=3650)


class ProfileUpdate(BaseModel):
    connection_id: str = Field(min_length=1, max_length=256)
    first_name: str | None = Field(default=None, max_length=64)
    last_name: str | None = Field(default=None, max_length=64)
    username: str | None = Field(default=None, max_length=32)
    bio: str | None = Field(default=None, max_length=140)


@router.get("/moderation")
def moderation_list(
    session: dict = Depends(require_owner),
    status: str | None = Query(default=None, pattern="^(blacklisted|pupi|approved|unregistered|pending|rejected)$"),
    limit: int = Query(default=100, ge=1, le=200),
):
    with db() as conn:
        rows = conn.execute(
            "SELECT user_id, telegram_username, first_name, form_name, status, status_until, "
            "restriction_reason, updated_at FROM users WHERE (? IS NULL OR status=?) "
            "ORDER BY updated_at DESC LIMIT ?", (status, status, limit),
        ).fetchall()
    return {"items": [dict(row) for row in rows]}


@router.post("/moderation")
def moderation_add(payload: ModerationEntry, session: dict = Depends(require_owner)):
    username = payload.username.strip().removeprefix("@")
    if not username.replace("_", "a").isalnum() or len(username) < 5:
        raise HTTPException(status_code=422, detail="Укажи корректный Telegram username.")
    if payload.status == "pupi" and payload.days is None:
        raise HTTPException(status_code=422, detail="Для ПС необходимо указать срок в днях.")
    if payload.status != "pupi" and payload.days is not None:
        raise HTTPException(status_code=422, detail="Срок в днях используется только для ПС.")
    with db() as conn:
        previous = conn.execute("SELECT status, telegram_username FROM users WHERE user_id=?", (payload.telegram_id,)).fetchone()
    old_status = previous["status"] if previous else "не зарегистрирован"
    old_username = previous["telegram_username"] if previous else "не указан"
    ensure_user(payload.telegram_id, username, username)
    until = (datetime.now(timezone.utc) + timedelta(days=payload.days)).isoformat() if payload.status == "pupi" else None
    update_user(
        payload.telegram_id, status=payload.status, submitted_username=username,
        status_until=until, restriction_reason=payload.reason.strip() or None,
        registration_step=None,
    )
    log_moderation(payload.telegram_id, f"app_{payload.status}", payload.reason.strip())
    notify_owners(
        "📱 <b>ДЕЙСТВИЕ В AVIV ASTRA APP</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Изменил: <b>Владелец через Aviv Astra</b>\nПользователь: @{username} (<code>{payload.telegram_id}</code>)\n"
        f"Было: <b>{html.escape(old_status)}</b> · @{html.escape(old_username or 'не указан')}\n"
        f"Стало: <b>{html.escape(payload.status)}</b> · @{html.escape(username)}\n"
        f"Причина: {html.escape(payload.reason.strip() or 'не указана')}"
    )
    return {"ok": True, "telegram_id": payload.telegram_id, "username": username, "status": payload.status, "status_until": until}


@router.delete("/moderation/{telegram_id}")
def moderation_remove(telegram_id: int, session: dict = Depends(require_owner)):
    with db() as conn:
        row = conn.execute("SELECT user_id, telegram_username, status FROM users WHERE user_id=?", (telegram_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Пользователь не найден.")
    update_user(telegram_id, status="unregistered", status_until=None, restriction_reason=None, registration_step=None)
    log_moderation(telegram_id, "app_restriction_removed")
    notify_owners(
        "📱 <b>ДЕЙСТВИЕ В AVIV ASTRA APP</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Изменил: <b>Владелец через Aviv Astra</b>\nПользователь: @{html.escape(row['telegram_username'] or 'не указан')} (<code>{telegram_id}</code>)\n"
        f"Было: <b>{html.escape(row['status'])}</b>\nСтало: <b>unregistered</b>."
    )
    return {"ok": True}


@router.get("/connections")
def business_connections(session: dict = Depends(require_owner)):
    with db() as conn:
        rows = conn.execute(
            "SELECT connection_id, owner_user_id, owner_chat_id, is_enabled, rights_json, updated_at "
            "FROM business_connections ORDER BY updated_at DESC"
        ).fetchall()
    return {"items": [{
        "connection_id": row["connection_id"], "owner_user_id": row["owner_user_id"],
        "owner_chat_id": row["owner_chat_id"], "is_enabled": bool(row["is_enabled"]),
        "rights": json.loads(row["rights_json"] or "{}"), "updated_at": row["updated_at"],
    } for row in rows]}


@router.get("/profile")
def get_profile(connection_id: str = Query(min_length=1, max_length=256), session: dict = Depends(require_owner)):
    with db() as conn:
        row = conn.execute(
            "SELECT connection_id, is_enabled, rights_json, owner_user_id, owner_chat_id "
            "FROM business_connections WHERE connection_id=?", (connection_id,),
        ).fetchone()
    if not row or not row["is_enabled"]:
        raise HTTPException(status_code=404, detail="Активное подключение секретаря не найдено.")
    connection = _business_call("getBusinessConnection", {"business_connection_id": connection_id})
    if not connection or not connection.get("is_enabled", False):
        raise HTTPException(status_code=404, detail="Подключение Telegram больше не активно.")
    user_chat_id = connection.get("user_chat_id") or row["owner_chat_id"]
    chat = _business_call("getChat", {"chat_id": user_chat_id})
    user = connection.get("user") or {}
    photo = chat.get("photo") or {}
    return {
        "connection_id": connection_id,
        "first_name": chat.get("first_name") or user.get("first_name", ""),
        "last_name": chat.get("last_name") or user.get("last_name", ""),
        "username": chat.get("username") or user.get("username", ""),
        "bio": chat.get("bio", ""),
        "photo_available": bool(photo.get("big_file_id") or photo.get("small_file_id")),
        "rights": json.loads(row["rights_json"] or "{}"),
        "owner_user_id": row["owner_user_id"],
    }


@router.get("/profile/photo/{connection_id}")
def get_profile_photo(connection_id: str, session: dict = Depends(require_owner)):
    with db() as conn:
        row = conn.execute(
            "SELECT connection_id, is_enabled, owner_chat_id FROM business_connections WHERE connection_id=?",
            (connection_id,),
        ).fetchone()
    if not row or not row["is_enabled"]:
        raise HTTPException(status_code=404, detail="Активное подключение секретаря не найдено.")
    connection = _business_call("getBusinessConnection", {"business_connection_id": connection_id})
    user_chat_id = (connection or {}).get("user_chat_id") or row["owner_chat_id"]
    chat = _business_call("getChat", {"chat_id": user_chat_id})
    photo = chat.get("photo") or {}
    file_id = photo.get("big_file_id") or photo.get("small_file_id")
    if not file_id:
        raise HTTPException(status_code=404, detail="У профиля пока нет фотографии.")
    file_info = _business_call("getFile", {"file_id": file_id})
    file_path = (file_info or {}).get("file_path")
    if not file_path:
        raise HTTPException(status_code=502, detail="Telegram не вернул путь к фотографии.")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}", timeout=20) as image_response:
            image_bytes = image_response.read()
    except Exception as error:
        logger.exception("Could not download Telegram profile photo.")
        raise HTTPException(status_code=502, detail="Не удалось загрузить фото профиля из Telegram.") from error
    return Response(content=image_bytes, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.patch("/profile")
def update_profile(payload: ProfileUpdate, session: dict = Depends(require_owner)):
    with db() as conn:
        row = conn.execute(
            "SELECT connection_id, is_enabled, rights_json, owner_user_id, owner_chat_id FROM business_connections WHERE connection_id=?",
            (payload.connection_id,),
        ).fetchone()
    if not row or not row["is_enabled"]:
        raise HTTPException(status_code=404, detail="Активное подключение Секретаря не найдено.")
    rights = json.loads(row["rights_json"] or "{}")
    changed = []
    diffs = []
    current_chat = _business_call("getChat", {"chat_id": row["owner_chat_id"]})
    if payload.first_name is not None or payload.last_name is not None:
        if not rights.get("can_edit_name"):
            raise HTTPException(status_code=403, detail="Нет права на изменение имени.")
        first_name = (payload.first_name if payload.first_name is not None else current_chat.get("first_name", "")).strip()
        last_name = (payload.last_name if payload.last_name is not None else current_chat.get("last_name", "")).strip()
        if not first_name:
            raise HTTPException(status_code=422, detail="Имя не может быть пустым.")
        old_name = " ".join(x for x in [current_chat.get("first_name", ""), current_chat.get("last_name", "")] if x).strip() or "не указано"
        new_name = " ".join(x for x in [first_name, last_name] if x).strip() or "не указано"
        if old_name != new_name:
            _business_call("setBusinessAccountName", {
                "business_connection_id": payload.connection_id, "first_name": first_name, "last_name": last_name,
            })
            changed.append("имя")
            diffs.append(("Имя", old_name, new_name))
    if payload.username is not None:
        if not rights.get("can_edit_username"):
            raise HTTPException(status_code=403, detail="Секретарю не выдано право менять username.")
        old_username = current_chat.get("username") or "не указан"
        new_username = payload.username.strip().removeprefix("@")
        if old_username.removeprefix("@") != new_username:
            _business_call("setBusinessAccountUsername", {
                "business_connection_id": payload.connection_id, "username": new_username,
            })
            changed.append("username")
            diffs.append(("Username", "@" + old_username.removeprefix("@") if old_username != "не указан" else old_username,
                          "@" + new_username if new_username else "не указан"))
    if payload.bio is not None:
        if not rights.get("can_edit_bio"):
            raise HTTPException(status_code=403, detail="Секретарю не выдано право менять описание.")
        old_bio = current_chat.get("bio", "") or "не указано"
        new_bio = payload.bio or "не указано"
        if old_bio != new_bio:
            _business_call("setBusinessAccountBio", {
                "business_connection_id": payload.connection_id, "bio": payload.bio,
            })
            changed.append("описание")
            diffs.append(("Описание", old_bio, new_bio))
    if not changed:
        raise HTTPException(status_code=422, detail="Нет полей для изменения.")
    if changed:
        details = "\n".join(
            f"<b>{html.escape(label)}:</b>\nБыло: <blockquote>{html.escape(old[:700])}</blockquote>\nСтало: <blockquote>{html.escape(new[:700])}</blockquote>"
            for label, old, new in diffs
        )
        notify_owners(
            "📱 <b>ИЗМЕНЕНИЕ TELEGRAM-ПРОФИЛЯ ИЗ ПРИЛОЖЕНИЯ</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Изменил: <b>Владелец через Aviv Astra</b>\nПодключение владельца: <code>{row['owner_user_id']}</code>\n\n{details}"
        )
    return {"ok": True, "changed": changed, "changes": [{"field": x[0], "before": x[1], "after": x[2]} for x in diffs]}


@router.patch("/connections/{connection_id}")
def set_connection_enabled(connection_id: str, enabled: bool = Query(...), session: dict = Depends(require_owner)):
    with db() as conn:
        previous = conn.execute(
            "SELECT is_enabled, owner_user_id FROM business_connections WHERE connection_id=?", (connection_id,)
        ).fetchone()
        if not previous:
            raise HTTPException(status_code=404, detail="Подключение не найдено.")
        old_state = "включено" if previous["is_enabled"] else "выключено"
        new_state = "включено" if enabled else "выключено"
        updated = conn.execute(
            "UPDATE business_connections SET is_enabled=?, updated_at=? WHERE connection_id=?",
            (int(enabled), now_iso(), connection_id),
        )
    if updated.rowcount != 1:
        raise HTTPException(status_code=404, detail="Подключение не найдено.")
    notify_owners(
        "📱 <b>НАСТРОЙКА СЕКРЕТАРЯ ИЗ ПРИЛОЖЕНИЯ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Изменил: <b>Владелец через Aviv Astra</b>\nПодключение владельца: <code>{previous['owner_user_id']}</code>\n"
        f"Было: <b>{old_state}</b>\nСтало: <b>{new_state}</b>."
    )
    return {"ok": True, "is_enabled": enabled}



@router.post("/profile/photo/{connection_id}")
async def upload_profile_photo(
    connection_id: str,
    request: Request,
    session: dict = Depends(require_owner),
):
    with db() as conn:
        row = conn.execute(
            "SELECT connection_id, is_enabled, rights_json, owner_user_id FROM business_connections WHERE connection_id=?",
            (connection_id,),
        ).fetchone()
    if not row or not row["is_enabled"]:
        raise HTTPException(status_code=404, detail="Активное подключение секретаря не найдено.")
    rights = json.loads(row["rights_json"] or "{}")
    if not rights.get("can_edit_profile_photo"):
        raise HTTPException(status_code=403, detail="В Telegram не выдано право на изменение фото профиля.")
    owner_chat = _business_call("getChat", {"chat_id": row["owner_user_id"]})
    old_photo = owner_chat.get("photo") or {}
    old_photo_exists = bool(old_photo.get("big_file_id") or old_photo.get("small_file_id"))
    content_type = (request.headers.get("content-type") or "").lower()
    if "image/jpeg" not in content_type and "image/jpg" not in content_type:
        raise HTTPException(status_code=415, detail="Отправь фотографию в формате JPEG.")
    photo = await request.body()
    if not photo or len(photo) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Размер фото должен быть от 1 байта до 10 МБ.")

    boundary = "AvivAstraPhotoBoundary"
    marker = b'{"type":"static","photo":"attach://profile_photo"}'
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="business_connection_id"\r\n\r\n{connection_id}\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="photo"\r\n'
        f"Content-Type: application/json\r\n\r\n"
    ).encode("utf-8") + marker + (
        f"\r\n--{boundary}\r\n"
        f'Content-Disposition: form-data; name="profile_photo"; filename="profile.jpg"\r\n'
        f"Content-Type: image/jpeg\r\n\r\n"
    ).encode("utf-8") + photo + f"\r\n--{boundary}--\r\n".encode("utf-8")

    telegram_request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/setBusinessAccountProfilePhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(telegram_request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            result = json.loads(error.read().decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=502, detail="Telegram API request failed.") from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Telegram API unavailable: {error}") from error
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("description", "Telegram rejected the photo."))

    updated_chat = _business_call("getChat", {"chat_id": row["owner_user_id"]})
    new_photo = updated_chat.get("photo") or {}
    new_photo_exists = bool(new_photo.get("big_file_id") or new_photo.get("small_file_id"))
    notify_owners(
        "📱 <b>ИЗМЕНЕНИЕ ФОТО ПРОФИЛЯ ИЗ ПРИЛОЖЕНИЯ</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"Изменил: <b>Владелец через Aviv Astra</b>\nПодключение владельца: <code>{row['owner_user_id']}</code>\n"
        f"Было: <b>{'фото установлено' if old_photo_exists else 'фото отсутствовало'}</b>\n"
        f"Стало: <b>{'фото установлено' if new_photo_exists else 'фото отсутствует'}</b>"
    )
    return {"ok": True}

def _authorized_business_connection(connection_id: str, session: dict) -> dict:
    with db() as conn:
        row = conn.execute(
            "SELECT owner_user_id, is_enabled, rights_json FROM business_connections WHERE connection_id=?",
            (connection_id,),
        ).fetchone()
    if not row or (session.get("role") != "owner" and row["owner_user_id"] != session.get("user_id")):
        raise HTTPException(status_code=404, detail="Подключение не найдено.")
    if not row["is_enabled"]:
        raise HTTPException(status_code=409, detail="Подключение Telegram Business отключено.")
    try:
        rights = json.loads(row["rights_json"] or "{}")
    except (TypeError, ValueError):
        rights = {}
    return {"owner_user_id": int(row["owner_user_id"]), "rights": rights}


@router.post("/conversations/{connection_id}/{chat_id}/messages")
def send_conversation_message(
    connection_id: str,
    chat_id: int,
    payload: ConversationMessageCreate,
    session: dict = Depends(current_session),
):
    connection = _authorized_business_connection(connection_id, session)
    if not connection["rights"].get("can_reply"):
        raise HTTPException(status_code=403, detail="В Telegram не выдано право отвечать на сообщения.")
    request_payload = {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "text": payload.text.strip(),
    }
    if payload.reply_to_message_id is not None:
        request_payload["reply_parameters"] = {"message_id": payload.reply_to_message_id}
    result = _business_call("sendMessage", request_payload)
    return {"ok": True, "message": result}


@router.patch("/conversations/{connection_id}/{chat_id}/messages/{message_id}")
def edit_conversation_message(
    connection_id: str,
    chat_id: int,
    message_id: int,
    payload: ConversationMessageEdit,
    session: dict = Depends(current_session),
):
    connection = _authorized_business_connection(connection_id, session)
    if not connection["rights"].get("can_reply"):
        raise HTTPException(status_code=403, detail="В Telegram не выдано право редактировать сообщения.")
    with db() as conn:
        row = conn.execute(
            "SELECT sender_id FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, chat_id, message_id),
        ).fetchone()
    if not row or int(row["sender_id"] or 0) != connection["owner_user_id"]:
        raise HTTPException(status_code=403, detail="Можно редактировать только сообщения, отправленные от имени владельца.")
    result = _business_call("editMessageText", {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "message_id": message_id,
        "text": payload.text.strip(),
    })
    return {"ok": True, "message": result}


@router.delete("/conversations/{connection_id}/{chat_id}/messages/{message_id}")
def delete_conversation_message(
    connection_id: str,
    chat_id: int,
    message_id: int,
    session: dict = Depends(current_session),
):
    connection = _authorized_business_connection(connection_id, session)
    with db() as conn:
        row = conn.execute(
            "SELECT sender_id FROM messages WHERE connection_id=? AND chat_id=? AND message_id=?",
            (connection_id, chat_id, message_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Сообщение не найдено.")
    is_owner_message = int(row["sender_id"] or 0) == connection["owner_user_id"]
    required_right = "can_delete_sent_messages" if is_owner_message else "can_delete_all_messages"
    if not connection["rights"].get(required_right):
        raise HTTPException(status_code=403, detail="В Telegram не выдано право удалять это сообщение.")
    result = _business_call("deleteBusinessMessages", {
        "business_connection_id": connection_id,
        "chat_id": chat_id,
        "message_ids": [message_id],
    })
    return {"ok": bool(result) if isinstance(result, bool) else True}

