import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from functions import api, app_management, database


class ConversationActionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(database, "DB_PATH", Path(self.temp.name) / "actions.sqlite3")
        self.db_patch.start()
        database.init_db()
        now = database.now_iso()
        with database.db() as conn:
            conn.execute(
                """INSERT INTO business_connections
                   (connection_id, owner_user_id, owner_chat_id, is_enabled, rights_json, updated_at)
                   VALUES (?, ?, ?, 1, ?, ?)""",
                ("connection-1", 9001, 9001,
                 '{"can_reply":true,"can_delete_sent_messages":true,"can_delete_all_messages":false}', now),
            )
            for message_id, sender_id in ((101, 9001), (102, 7002)):
                conn.execute(
                    """INSERT INTO messages
                       (connection_id, chat_id, message_id, sender_id, sender_username, sender_name,
                        chat_username, message_type, current_text, current_json, version_count,
                        is_deleted, created_at, updated_at)
                       VALUES (?, ?, ?, ?, '', '', '', 'text', 'hello', '{}', 1, 0, ?, ?)""",
                    ("connection-1", 7002, message_id, sender_id, now, now),
                )
        self.overrides = dict(api.app.dependency_overrides)
        api.app.dependency_overrides[api.current_session] = lambda: {
            "platform": "desktop", "user_id": 9001, "role": "owner"
        }
        self.business_call_patch = patch.object(app_management, "_business_call", return_value={"message_id": 999})
        self.business_call = self.business_call_patch.start()
        self.client = TestClient(api.app)

    def tearDown(self):
        self.business_call_patch.stop()
        api.app.dependency_overrides.clear()
        api.app.dependency_overrides.update(self.overrides)
        self.db_patch.stop()
        self.temp.cleanup()

    def test_send_message_uses_business_connection_and_reply_parameters(self):
        response = self.client.post(
            "/v1/conversations/connection-1/7002/messages",
            json={"text": "  Hello  ", "reply_to_message_id": 101},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.business_call.assert_called_once_with("sendMessage", {
            "business_connection_id": "connection-1",
            "chat_id": 7002,
            "text": "Hello",
            "reply_parameters": {"message_id": 101},
        })

    def test_edit_is_limited_to_messages_sent_by_business_owner(self):
        allowed = self.client.patch(
            "/v1/conversations/connection-1/7002/messages/101",
            json={"text": "Updated"},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        denied = self.client.patch(
            "/v1/conversations/connection-1/7002/messages/102",
            json={"text": "Not mine"},
        )
        self.assertEqual(denied.status_code, 403)

    def test_delete_uses_distinct_business_rights(self):
        own = self.client.delete("/v1/conversations/connection-1/7002/messages/101")
        self.assertEqual(own.status_code, 200, own.text)
        other = self.client.delete("/v1/conversations/connection-1/7002/messages/102")
        self.assertEqual(other.status_code, 403)

    def test_non_owner_cannot_access_another_accounts_connection(self):
        api.app.dependency_overrides[api.current_session] = lambda: {
            "platform": "desktop", "user_id": 1234, "role": "approved"
        }
        response = self.client.post(
            "/v1/conversations/connection-1/7002/messages",
            json={"text": "No access"},
        )
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
