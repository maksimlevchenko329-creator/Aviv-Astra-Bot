import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from config import OWNER_USER_IDS
from functions.database import db, get_user, expire_pupi


PAIRING_TTL_MINUTES = 5
SESSION_TTL_DAYS = 30


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_pairing_code(user_id: int) -> str:
    """Create a short-lived, single-use code for an approved Telegram account."""
    if user_id not in OWNER_USER_IDS:
        expire_pupi(user_id)
        row = get_user(user_id)
        if not row or row["status"] != "approved":
            raise PermissionError("Only the owner and approved users can link the app.")

    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(12))
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(minutes=PAIRING_TTL_MINUTES)).isoformat()
    with db() as conn:
        conn.execute(
            "DELETE FROM app_pairing_codes WHERE user_id=? AND consumed_at IS NULL",
            (user_id,),
        )
        conn.execute(
            "INSERT INTO app_pairing_codes(code_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)",
            (_digest(code), user_id, now.isoformat(), expires),
        )
    return code


def exchange_pairing_code(code: str, device_name: str = "Android device") -> tuple[str, dict] | None:
    normalized = (code or "").strip().upper()
    if len(normalized) != 12 or not normalized.isalnum():
        return None

    code_hash = _digest(normalized)
    now = datetime.now(timezone.utc)
    # Read and close the database connection before checking user status. expire_pupi()
    # may write to the same SQLite database and must not run inside this read transaction.
    with db() as conn:
        row = conn.execute(
            "SELECT user_id,expires_at,consumed_at FROM app_pairing_codes WHERE code_hash=?",
            (code_hash,),
        ).fetchone()

    if not row or row["consumed_at"]:
        return None
    try:
        expires = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        return None
    if expires <= now:
        with db() as conn:
            conn.execute("DELETE FROM app_pairing_codes WHERE code_hash=?", (code_hash,))
        return None

    user_id = int(row["user_id"])
    if user_id not in OWNER_USER_IDS:
        expire_pupi(user_id)
        user = get_user(user_id)
        if not user or user["status"] != "approved":
            with db() as conn:
                conn.execute("DELETE FROM app_pairing_codes WHERE code_hash=?", (code_hash,))
            return None

    token = secrets.token_urlsafe(32)
    expires_at = (now + timedelta(days=SESSION_TTL_DAYS)).isoformat()
    with db() as conn:
        consumed = conn.execute(
            "UPDATE app_pairing_codes SET consumed_at=? WHERE code_hash=? AND consumed_at IS NULL",
            (now.isoformat(), code_hash),
        )
        if consumed.rowcount != 1:
            return None
        conn.execute(
            "INSERT INTO app_sessions(token_hash,user_id,device_name,created_at,expires_at,last_used_at) "
            "VALUES(?,?,?,?,?,?)",
            (_digest(token), user_id, (device_name or "Android device")[:80],
             now.isoformat(), expires_at, now.isoformat()),
        )
    return token, {
        "user_id": user_id,
        "role": "owner" if user_id in OWNER_USER_IDS else "approved",
        "expires_at": expires_at,
    }


def get_app_session(token: str) -> dict | None:
    if not token:
        return None
    token_hash = _digest(token)
    now = datetime.now(timezone.utc)
    # Close the session lookup before expire_pupi() potentially writes to SQLite.
    with db() as conn:
        row = conn.execute(
            "SELECT user_id,device_name,expires_at,platform FROM app_sessions WHERE token_hash=?",
            (token_hash,),
        ).fetchone()

    if not row:
        return None
    try:
        expires = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        expires = now
    if expires <= now:
        with db() as conn:
            conn.execute("DELETE FROM app_sessions WHERE token_hash=?", (token_hash,))
        return None

    user_id = int(row["user_id"])
    if user_id not in OWNER_USER_IDS:
        expire_pupi(user_id)
        user = get_user(user_id)
        if not user or user["status"] != "approved":
            with db() as conn:
                conn.execute("DELETE FROM app_sessions WHERE token_hash=?", (token_hash,))
            return None

    with db() as conn:
        updated = conn.execute(
            "UPDATE app_sessions SET last_used_at=? WHERE token_hash=?",
            (now.isoformat(), token_hash),
        )
        if updated.rowcount != 1:
            return None
    return {
        "user_id": user_id,
        "role": "owner" if user_id in OWNER_USER_IDS else "approved",
        "device_name": row["device_name"],
        "platform": row["platform"],
    }


def revoke_app_session(token: str) -> None:
    if not token:
        return
    with db() as conn:
        conn.execute("DELETE FROM app_sessions WHERE token_hash=?", (_digest(token),))



DESKTOP_PAIRING_TTL_MINUTES = 5


def can_link_device(user_id: int) -> bool:
    if user_id in OWNER_USER_IDS:
        return True
    expire_pupi(user_id)
    user = get_user(user_id)
    return bool(user and user["status"] == "approved")


def create_desktop_pairing(device_name: str = "Windows PC") -> dict:
    """Create an opaque polling secret and a Telegram deep-link code."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(32))
    poll_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(minutes=DESKTOP_PAIRING_TTL_MINUTES)).isoformat()
    with db() as conn:
        conn.execute(
            "DELETE FROM desktop_pairing_requests WHERE consumed_at IS NOT NULL OR expires_at<=?",
            (now.isoformat(),),
        )
        conn.execute(
            "INSERT INTO desktop_pairing_requests(code_hash,poll_hash,device_name,created_at,expires_at) "
            "VALUES(?,?,?,?,?)",
            (_digest(code), _digest(poll_token), (device_name or "Windows PC")[:80],
             now.isoformat(), expires),
        )
    return {"code": code, "poll_token": poll_token, "expires_at": expires}


def approve_desktop_pairing(code: str, user_id: int) -> bool:
    """Bind a pending desktop challenge to an eligible Telegram account."""
    if not can_link_device(user_id):
        return False
    normalized = (code or "").strip()
    if not normalized or len(normalized) > 64:
        return False
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        updated = conn.execute(
            "UPDATE desktop_pairing_requests SET approved_user_id=? "
            "WHERE code_hash=? AND approved_user_id IS NULL AND consumed_at IS NULL AND expires_at>?",
            (user_id, _digest(normalized), now),
        )
        return updated.rowcount == 1


def poll_desktop_pairing(poll_token: str) -> dict | None:
    """Return pending state or issue one desktop session exactly once."""
    if not poll_token or len(poll_token) > 128:
        return None
    poll_hash = _digest(poll_token)
    now = datetime.now(timezone.utc)
    now_text = now.isoformat()
    with db() as conn:
        row = conn.execute(
            "SELECT code_hash,device_name,expires_at,approved_user_id,consumed_at "
            "FROM desktop_pairing_requests WHERE poll_hash=?",
            (poll_hash,),
        ).fetchone()
        if not row or row["consumed_at"]:
            return None
        try:
            expires = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            expires = now
        if expires <= now:
            conn.execute("DELETE FROM desktop_pairing_requests WHERE poll_hash=?", (poll_hash,))
            return None
        if row["approved_user_id"] is None:
            return {"status": "pending", "expires_at": row["expires_at"]}
        user_id = int(row["approved_user_id"])
        # Claim the challenge atomically before issuing the bearer token.
        claimed = conn.execute(
            "UPDATE desktop_pairing_requests SET consumed_at=? "
            "WHERE poll_hash=? AND consumed_at IS NULL AND approved_user_id=?",
            (now_text, poll_hash, user_id),
        )
        if claimed.rowcount != 1:
            return None

    if not can_link_device(user_id):
        return {"status": "revoked"}
    token = secrets.token_urlsafe(32)
    expires_at = (now + timedelta(days=SESSION_TTL_DAYS)).isoformat()
    with db() as conn:
        conn.execute(
            "INSERT INTO app_sessions(token_hash,user_id,device_name,created_at,expires_at,last_used_at,platform) "
            "VALUES(?,?,?,?,?,?,?)",
            (_digest(token), user_id, (row["device_name"] or "Windows PC")[:80],
             now_text, expires_at, now_text, "desktop"),
        )
    return {
        "status": "approved",
        "access_token": token,
        "token_type": "Bearer",
        "expires_at": expires_at,
        "account": {
            "user_id": user_id,
            "role": "owner" if user_id in OWNER_USER_IDS else "approved",
        },
    }
