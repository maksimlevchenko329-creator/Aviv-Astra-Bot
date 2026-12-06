import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from functions import database, logger


class FakeTelegramFile:
    file_path = "documents/report.pdf"

    async def download_to_drive(self, custom_path):
        Path(custom_path).write_bytes(b"%PDF-archived-test")


class FakeBot:
    async def get_file(self, file_id):
        self.requested_file_id = file_id
        return FakeTelegramFile()


class FakeContext:
    bot = FakeBot()


class FakeMessage:
    chat_id = 12345
    message_id = 678
    effective_attachment = None

    def to_json(self):
        return json.dumps({
            "document": {
                "file_id": "telegram-file-id",
                "file_unique_id": "unique-id",
                "file_name": "report.pdf",
                "mime_type": "application/pdf",
                "file_size": 18
            }
        })


class MediaArchiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_media_is_saved_and_indexed_without_expiry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with patch.object(database, "DB_PATH", root / "archive.sqlite3"), \
                 patch.object(logger, "MEDIA_DIR", root / "media"):
                database.init_db()
                await logger._archive_message_media(
                    FakeContext(), "connection-1", FakeMessage(), 1
                )
                with database.db() as conn:
                    row = conn.execute(
                        "SELECT * FROM media_files WHERE connection_id=? AND chat_id=? AND message_id=? AND version_number=?",
                        ("connection-1", 12345, 678, 1),
                    ).fetchone()
                self.assertIsNotNone(row)
                archived = root / "media" / row["relative_path"]
                self.assertEqual(archived.read_bytes(), b"%PDF-archived-test")
                self.assertEqual(row["file_name"], "report.pdf")
                self.assertEqual(row["mime_type"], "application/pdf")
                self.assertEqual(row["file_size"], len(b"%PDF-archived-test"))


if __name__ == "__main__":
    unittest.main()
