import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from functions import database
from functions.logger import _save_message


class SecretaryLoggerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "secretary.sqlite3"
        self.path_patch = patch.object(database, "DB_PATH", self.db_path)
        self.path_patch.start()
        database.init_db()

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def make_message(text):
        return SimpleNamespace(
            from_user=SimpleNamespace(id=12345, username="sender", full_name="Test Sender"),
            chat_id=777,
            message_id=42,
            chat=SimpleNamespace(username="test_chat"),
            text=text,
            caption=None,
            photo=None,
            video=None,
            animation=None,
            document=None,
            audio=None,
            voice=None,
            video_note=None,
            sticker=None,
            contact=None,
            location=None,
            venue=None,
            poll=None,
            dice=None,
            to_json=lambda: json.dumps({"text": text}),
        )

    def test_new_message_is_saved_once(self):
        message = self.make_message("first version")
        self.assertEqual(_save_message("connection-1", message, 100), (1, True, None))
        self.assertEqual(_save_message("connection-1", message, 100), (1, False, "first version"))

        with database.db() as conn:
            saved = conn.execute(
                "SELECT current_text, version_count FROM messages WHERE connection_id=?",
                ("connection-1",),
            ).fetchone()
            versions = conn.execute(
                "SELECT COUNT(*) FROM message_versions WHERE connection_id=?",
                ("connection-1",),
            ).fetchone()[0]

        self.assertEqual(saved["current_text"], "first version")
        self.assertEqual(saved["version_count"], 1)
        self.assertEqual(versions, 1)

    def test_edit_creates_a_new_version(self):
        first = self.make_message("first version")
        edited = self.make_message("edited version")

        self.assertEqual(_save_message("connection-1", first, 200), (1, True, None))
        self.assertEqual(_save_message("connection-1", edited, 201, edited=True), (2, True, "first version"))
        self.assertEqual(_save_message("connection-1", edited, 202, edited=True), (2, False, "edited version"))

        with database.db() as conn:
            rows = conn.execute(
                "SELECT version_number, message_text FROM message_versions "
                "WHERE connection_id=? ORDER BY version_number",
                ("connection-1",),
            ).fetchall()

        self.assertEqual([(row["version_number"], row["message_text"]) for row in rows],
                         [(1, "first version"), (2, "edited version")])


if __name__ == "__main__":
    unittest.main()
