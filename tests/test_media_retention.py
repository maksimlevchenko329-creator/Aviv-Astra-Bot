import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from functions import database, media_retention


class MediaRetentionTests(unittest.TestCase):
    def test_expired_cloud_copy_removed_but_metadata_kept(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            media_root = root / "media"
            media_root.mkdir()
            archived = media_root / "test.bin"
            archived.write_bytes(b"verified")
            with patch.object(database, "DB_PATH", root / "db.sqlite3"), \
                 patch.object(media_retention, "MEDIA_DIR", media_root):
                database.init_db()
                old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
                with database.db() as conn:
                    conn.execute("""
                        INSERT INTO media_files
                        (connection_id,chat_id,message_id,version_number,media_type,
                         relative_path,file_name,mime_type,file_size,archived_at,downloaded_at,delete_after)
                        VALUES('c',1,2,1,'document','test.bin','test.bin',
                               'application/octet-stream',8,?,?,?)
                    """, (old, old, old))
                self.assertEqual(media_retention.cleanup_expired_media(), 1)
                self.assertFalse(archived.exists())
                with database.db() as conn:
                    row = conn.execute("SELECT * FROM media_files WHERE connection_id='c'").fetchone()
                self.assertIsNotNone(row)
                self.assertIsNotNone(row["cloud_deleted_at"])

    def test_unconfirmed_media_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            media_root = root / "media"
            media_root.mkdir()
            archived = media_root / "test.bin"
            archived.write_bytes(b"unconfirmed")
            with patch.object(database, "DB_PATH", root / "db.sqlite3"), \
                 patch.object(media_retention, "MEDIA_DIR", media_root):
                database.init_db()
                old = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()
                with database.db() as conn:
                    conn.execute("""
                        INSERT INTO media_files
                        (connection_id,chat_id,message_id,version_number,media_type,
                         relative_path,file_name,mime_type,file_size,archived_at)
                        VALUES('c',1,2,1,'document','test.bin','test.bin',
                               'application/octet-stream',11,?)
                    """, (old,))
                self.assertEqual(media_retention.cleanup_expired_media(), 0)
                self.assertTrue(archived.exists())


if __name__ == "__main__":
    unittest.main()
