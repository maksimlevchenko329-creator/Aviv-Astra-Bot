from datetime import datetime, timezone

from config import MEDIA_DIR
from functions.database import db


def cleanup_expired_media(now: datetime | None = None) -> int:
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    removed = 0
    root = MEDIA_DIR.resolve()
    with db() as conn:
        rows = conn.execute("""
            SELECT connection_id, chat_id, message_id, version_number, relative_path
            FROM media_files
            WHERE delete_after IS NOT NULL AND delete_after <= ?
              AND cloud_deleted_at IS NULL
        """, (stamp,)).fetchall()
        for row in rows:
            path = (MEDIA_DIR / row["relative_path"]).resolve()
            if path.is_relative_to(root) and path.is_file():
                path.unlink()
                removed += 1
            conn.execute("""
                UPDATE media_files SET cloud_deleted_at=?
                WHERE connection_id=? AND chat_id=? AND message_id=? AND version_number=?
            """, (stamp, row["connection_id"], row["chat_id"], row["message_id"], row["version_number"]))
    with db() as conn:
        transfers = conn.execute(
            "SELECT file_id, relative_path FROM desktop_transfers WHERE expires_at <= ?",
            (stamp,),
        ).fetchall()
        for row in transfers:
            path = (MEDIA_DIR / row["relative_path"]).resolve()
            if path.is_relative_to(root) and path.is_file():
                path.unlink()
                removed += 1
            conn.execute("DELETE FROM desktop_transfers WHERE file_id=?", (row["file_id"],))
    return removed
