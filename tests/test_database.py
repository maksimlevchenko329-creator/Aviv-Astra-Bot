import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

TEMP_DIR = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = os.path.join(TEMP_DIR.name, "test.sqlite3")

from functions.database import init_db, ensure_user, get_user, update_user, expire_pupi


class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()

    def test_user_registration_state(self):
        ensure_user(123456, "tester", "Test")
        row = get_user(123456)
        self.assertEqual(row["status"], "unregistered")
        update_user(123456, status="pending", form_name="Test User", age=18,
                    gender="Не хочу указывать", submitted_username="tester")
        self.assertEqual(get_user(123456)["status"], "pending")
        update_user(123456, status="approved")
        self.assertEqual(get_user(123456)["status"], "approved")

    def test_pupi_expiration(self):
        ensure_user(654321, "temporary", "Temporary")
        expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        update_user(654321, status="pupi", status_until=expired)
        self.assertTrue(expire_pupi(654321))
        row = get_user(654321)
        self.assertEqual(row["status"], "unregistered")
        self.assertIsNone(row["status_until"])


if __name__ == "__main__":
    unittest.main()
