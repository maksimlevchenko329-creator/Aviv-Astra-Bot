import json
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from functions import api


class DesktopFileTransferTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)
        self.original_overrides = dict(api.app.dependency_overrides)

    def tearDown(self):
        api.app.dependency_overrides.clear()
        api.app.dependency_overrides.update(self.original_overrides)

    def test_desktop_session_sends_document_to_its_telegram_account(self):
        api.app.dependency_overrides[api.current_session] = lambda: {
            "platform": "desktop",
            "user_id": 900000001,
            "role": "owner",
        }
        response_payload = {
            "ok": True,
            "result": {
                "message_id": 77,
                "document": {"file_name": "sample file.pdf", "file_size": 7},
            },
        }
        telegram_response = MagicMock()
        telegram_response.read.return_value = json.dumps(response_payload).encode("utf-8")
        context = MagicMock()
        context.__enter__.return_value = telegram_response

        with patch.object(api, "BOT_TOKEN", "test-token"), patch.object(
            api.urllib.request, "urlopen", return_value=context
        ) as send_document:
            response = self.client.post(
                "/v1/desktop/files/send",
                content=b"payload",
                headers={
                    "Content-Type": "application/pdf",
                    "X-File-Name": "sample%20file.pdf",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message_id"], 77)
        request = send_document.call_args.args[0]
        self.assertIn("/bottest-token/sendDocument", request.full_url)
        self.assertIn(b"900000001", request.data)
        self.assertIn(b"sample file.pdf", request.data)
        self.assertIn(b"payload", request.data)

    def test_android_session_cannot_use_desktop_file_transfer(self):
        api.app.dependency_overrides[api.current_session] = lambda: {
            "platform": "android",
            "user_id": 900000001,
            "role": "owner",
        }
        with patch.object(api, "BOT_TOKEN", "test-token"), patch.object(
            api.urllib.request, "urlopen"
        ) as send_document:
            response = self.client.post(
                "/v1/desktop/files/send",
                content=b"payload",
                headers={
                    "Content-Type": "application/octet-stream",
                    "X-File-Name": "sample.bin",
                },
            )

        self.assertEqual(response.status_code, 403)
        send_document.assert_not_called()


if __name__ == "__main__":
    unittest.main()
