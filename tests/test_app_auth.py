import os
import tempfile
import unittest

TEMP_DIR = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = os.path.join(TEMP_DIR.name, "test_app_auth.sqlite3")

from functions.database import init_db, ensure_user, update_user, db
from functions.app_auth import (
    create_pairing_code, exchange_pairing_code, get_app_session, revoke_app_session,
    create_desktop_pairing, approve_desktop_pairing, poll_desktop_pairing,
)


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


    def test_desktop_pairing_qr_flow_issues_one_desktop_session(self):
        challenge = create_desktop_pairing("LevMak Windows PC")
        code = challenge["code"]
        poll_token = challenge["poll_token"]
        self.assertEqual(len(code), 32)
        self.assertTrue(code.isalnum() and code.isupper())
        self.assertEqual(poll_desktop_pairing(poll_token)["status"], "pending")
        self.assertTrue(approve_desktop_pairing(code, 900000001))
        result = poll_desktop_pairing(poll_token)
        self.assertEqual(result["status"], "approved")
        session = get_app_session(result["access_token"])
        self.assertEqual(session["platform"], "desktop")
        self.assertEqual(session["device_name"], "LevMak Windows PC")
        self.assertIsNone(poll_desktop_pairing(poll_token))

    def test_desktop_pairing_rejects_wrong_code_and_unapproved_user(self):
        challenge = create_desktop_pairing()
        self.assertFalse(approve_desktop_pairing("WRONG-CODE", 900000001))
        ensure_user(900000003, "not_approved", "Not approved")
        update_user(900000003, status="pending")
        self.assertFalse(approve_desktop_pairing(challenge["code"], 900000003))
        self.assertEqual(poll_desktop_pairing(challenge["poll_token"])["status"], "pending")


if __name__ == "__main__":
    unittest.main()
