import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from functions import api
from functions.database import init_db


class DesktopFileTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.media_dir = root / "media"
        self.db_path = root / "test.sqlite3"
        self.db_patch = patch("functions.database.DB_PATH", self.db_path)
        self.api_media_patch = patch.object(api, "MEDIA_DIR", self.media_dir)
        self.retention_media_patch = patch("functions.media_retention.MEDIA_DIR", self.media_dir)
        self.cleanup_patch = patch("functions.media_retention.cleanup_expired_media")
        self.db_patch.start()
        self.api_media_patch.start()
        self.retention_media_patch.start()
        self.cleanup_patch.start()
        init_db()
        self.client = TestClient(api.app)
        self.original_overrides = dict(api.app.dependency_overrides)

    def tearDown(self):
        api.app.dependency_overrides.clear()
        api.app.dependency_overrides.update(self.original_overrides)
        self.cleanup_patch.stop()
        self.retention_media_patch.stop()
        self.api_media_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def authorize(self, user_id=900000001, platform="desktop"):
        api.app.dependency_overrides[api.current_session] = lambda: {
            "platform": platform,
            "user_id": user_id,
            "device_name": "Test PC",
            "role": "owner",
        }

    def test_desktop_upload_is_listed_and_downloadable_for_same_account(self):
        self.authorize()
        response = self.client.post(
            "/v1/desktop/files/send",
            content=b"test payload",
            headers={
                "Content-Type": "text/plain",
                "X-File-Name": "report.txt",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        uploaded = response.json()
        self.assertEqual(uploaded["file_size"], len(b"test payload"))
        self.assertEqual(len(uploaded["file_id"]), 32)

        listing = self.client.get("/v1/desktop/files")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.json()["items"]), 1)
        self.assertEqual(listing.json()["items"][0]["file_id"], uploaded["file_id"])
        self.assertIn("expires_at", listing.json()["items"][0])

        downloaded = self.client.get(f"/v1/desktop/files/{uploaded['file_id']}")
        self.assertEqual(downloaded.status_code, 200)
        self.assertEqual(downloaded.content, b"test payload")
        self.assertIn("attachment", downloaded.headers.get("content-disposition", ""))

    def test_android_session_cannot_upload(self):
        self.authorize(platform="android")
        response = self.client.post(
            "/v1/desktop/files/send",
            content=b"payload",
            headers={"Content-Type": "application/octet-stream", "X-File-Name": "sample.bin"},
        )
        self.assertEqual(response.status_code, 403)

    def test_other_account_cannot_list_or_download_file(self):
        self.authorize()
        uploaded = self.client.post(
            "/v1/desktop/files/send",
            content=b"private",
            headers={"Content-Type": "text/plain", "X-File-Name": "private.txt"},
        ).json()
        self.authorize(user_id=900000002, platform="android")
        self.assertEqual(self.client.get("/v1/desktop/files").json()["items"], [])
        denied = self.client.get(f"/v1/desktop/files/{uploaded['file_id']}")
        self.assertEqual(denied.status_code, 404)

    def test_upload_over_20_mb_is_rejected(self):
        self.authorize()
        response = self.client.post(
            "/v1/desktop/files/send",
            content=b"x" * (20 * 1024 * 1024 + 1),
            headers={"Content-Type": "application/octet-stream", "X-File-Name": "large.bin"},
        )
        self.assertEqual(response.status_code, 413)


if __name__ == "__main__":
    unittest.main()
