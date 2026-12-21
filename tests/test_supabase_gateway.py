import json
import unittest
from unittest.mock import patch

from functions import supabase_gateway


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


class SupabaseGatewayPublisherTests(unittest.TestCase):
    @patch.dict("os.environ", {
        "SUPABASE_GATEWAY_API_URL": "https://stdvjnekembqvgwrbesx.supabase.co/functions/v1/gateway",
        "SUPABASE_GATEWAY_UPDATE_TOKEN": "test-token",
    }, clear=False)
    @patch("functions.supabase_gateway.urllib.request.urlopen")
    def test_publishes_verified_tunnel_origin(self, urlopen):
        urlopen.return_value = _Response({"ok": True, "updated": True})
        self.assertTrue(
            supabase_gateway.publish_origin_to_supabase(
                "https://sample.trycloudflare.com"
            )
        )
        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://stdvjnekembqvgwrbesx.supabase.co/functions/v1/gateway/_internal/origin",
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(json.loads(request.data), {
            "url": "https://sample.trycloudflare.com"
        })

    @patch.dict("os.environ", {
        "SUPABASE_GATEWAY_API_URL": "https://stdvjnekembqvgwrbesx.supabase.co/functions/v1/gateway",
        "SUPABASE_GATEWAY_UPDATE_TOKEN": "test-token",
    }, clear=False)
    @patch("functions.supabase_gateway.urllib.request.urlopen")
    def test_rejects_non_quick_tunnel_origin(self, urlopen):
        self.assertFalse(
            supabase_gateway.publish_origin_to_supabase("https://example.com")
        )
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
