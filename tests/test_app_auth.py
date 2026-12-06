import os
import tempfile
import unittest

TEMP_DIR = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = os.path.join(TEMP_DIR.name, "test_app_auth.sqlite3")

from functions.database import init_db, ensure_user, update_user, db
from functions.app_auth import create_pairing_code, exchange_pairing_code, get_app_session, revoke_app_session


class AppAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()

    def setUp(self):
        ensure_user(900000001, "approved_user", "Approved")
        update_user(900000001, status="approved")

    def test_pairing_code_is_single_use_and_session_is_revocable(self):
        code = create_pairing_code(900000001)
        result = exchange_pairing_code(code, "Test Android")
        self.assertIsNotNone(result)
        token, account = result
        self.assertEqual(account["user_id"], 900000001)
        self.assertEqual(account["role"], "approved")
        self.assertIsNotNone(get_app_session(token))
        self.assertIsNone(exchange_pairing_code(code, "Second device"))
        with db() as conn:
            stored = conn.execute("SELECT token_hash FROM app_sessions").fetchone()
        self.assertNotEqual(stored["token_hash"], token)
        revoke_app_session(token)
        self.assertIsNone(get_app_session(token))

    def test_unapproved_user_cannot_create_pairing_code(self):
        ensure_user(900000002, "pending_user", "Pending")
        update_user(900000002, status="pending")
        with self.assertRaises(PermissionError):
            create_pairing_code(900000002)

    def test_revoked_approval_invalidates_existing_app_session(self):
        code = create_pairing_code(900000001)
        token, _ = exchange_pairing_code(code, "Revocation test")
        update_user(900000001, status="blacklisted")
        self.assertIsNone(get_app_session(token))


if __name__ == "__main__":
    unittest.main()
