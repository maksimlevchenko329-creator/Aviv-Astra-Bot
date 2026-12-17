import json
import unittest
from unittest.mock import patch

from functions import tunnel


class _Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class PublicApiProbeTests(unittest.TestCase):
    @patch("functions.tunnel.urllib.request.urlopen")
    def test_health_endpoint_must_return_expected_service(self, urlopen):
        urlopen.return_value = _Response({"ok": True, "service": "aviv-astra-api"})
        self.assertTrue(tunnel._probe_public_api("https://example.trycloudflare.com"))
        request = urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/v1/health"))
        self.assertEqual(request.get_header("Cache-control"), "no-cache, no-store")

    @patch("functions.tunnel.urllib.request.urlopen")
    def test_unhealthy_or_wrong_service_is_rejected(self, urlopen):
        urlopen.return_value = _Response({"ok": True, "service": "other-api"})
        self.assertFalse(tunnel._probe_public_api("https://example.trycloudflare.com"))
        urlopen.return_value = _Response({"ok": False, "service": "aviv-astra-api"})
        self.assertFalse(tunnel._probe_public_api("https://example.trycloudflare.com"))

    @patch("functions.tunnel.urllib.request.urlopen", side_effect=OSError("DNS NXDOMAIN"))
    def test_dns_failure_is_retryable_not_ready(self, _urlopen):
        self.assertFalse(tunnel._probe_public_api("https://example.trycloudflare.com"))


if __name__ == "__main__":
    unittest.main()
