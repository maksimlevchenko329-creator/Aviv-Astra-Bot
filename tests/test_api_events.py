import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from functions import database
from functions.api import events


class EventJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "events.sqlite3"
        self.path_patch = patch.object(database, "DB_PATH", self.db_path)
        self.path_patch.start()
        database.init_db()
        now = database.now_iso()
        with database.db() as conn:
            conn.execute(
                """INSERT INTO business_connections
                   (connection_id, owner_user_id, owner_chat_id, is_enabled, rights_json, updated_at)
                   VALUES (?, ?, ?, 1, '{}', ?)""",
                ("owner-connection", 9001, 9001, now),
            )
            conn.execute(
                """INSERT INTO messages
                   (connection_id, chat_id, message_id, sender_id, sender_username, sender_name,
                    chat_username, message_type, current_text, current_json, version_count,
                    is_deleted, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'text', ?, '{}', 2, 1, ?, ?)""",
                ("owner-connection", 9001, 55, 9001, "owner", "Project Owner",
                 "sample_chat", "edited owner message", now, now),
            )
            for version, text, update_id in (
                (1, "original owner message", 7001),
                (2, "edited owner message", 7002),
            ):
                conn.execute(
                    """INSERT INTO message_versions
                       (connection_id, chat_id, message_id, version_number, update_id,
                        message_json, message_text, message_type, recorded_at)
                       VALUES (?, ?, ?, ?, ?, '{}', ?, 'text', ?)""",
                    ("owner-connection", 9001, 55, version, update_id, text, now),
                )

    def tearDown(self):
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def test_owner_messages_edits_and_deletions_are_included(self):
        result = events(
            session={"role": "owner", "user_id": 9001},
            limit=50,
            offset=0,
            kind=None,
            chat_id=None,
            search=None,
        )
        kinds = [item["type"] for item in result["items"]]
        self.assertCountEqual(kinds, ["message", "edit", "delete"])
        self.assertTrue(all(item["sender_id"] == 9001 for item in result["items"]))


if __name__ == "__main__":
    unittest.main()
