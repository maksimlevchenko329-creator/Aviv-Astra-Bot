import json
from unittest.mock import Mock, patch

from functions.tunnel import verify_public_url


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps({
            "ok": True,
            "service": "aviv-astra-api",
            "utc": "2026-12-15T00:00:00+00:00",
        }).encode("utf-8")


def test_verify_public_url_requires_dns_and_valid_health_response():
    with patch("functions.tunnel.socket.getaddrinfo") as dns, patch(
        "functions.tunnel.urllib.request.urlopen", return_value=FakeResponse()
    ) as open_url:
        assert verify_public_url("https://sample.trycloudflare.com") is True
    dns.assert_called_once()
    request = open_url.call_args.args[0]
    assert request.full_url == "https://sample.trycloudflare.com/v1/health"


def test_verify_public_url_rejects_dns_failure():
    with patch(
        "functions.tunnel.socket.getaddrinfo", side_effect=OSError("DNS lookup failed")
    ), patch("functions.tunnel.urllib.request.urlopen") as open_url:
        assert verify_public_url("https://sample.trycloudflare.com") is False
    open_url.assert_not_called()


def test_verify_public_url_rejects_wrong_health_service():
    response = Mock()
    response.status = 200
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = b'{"ok": true, "service": "another-service"}'
    with patch("functions.tunnel.socket.getaddrinfo"), patch(
        "functions.tunnel.urllib.request.urlopen", return_value=response
    ):
        assert verify_public_url("https://sample.trycloudflare.com") is False


def test_verify_public_url_rejects_non_quick_tunnel_or_http():
    with patch("functions.tunnel.socket.getaddrinfo") as dns, patch(
        "functions.tunnel.urllib.request.urlopen"
    ) as open_url:
        assert verify_public_url("http://sample.trycloudflare.com") is False
        assert verify_public_url("https://example.com") is False
    dns.assert_not_called()
    open_url.assert_not_called()


def test_verify_public_url_rejects_non_200_response():
    response = Mock()
    response.status = 503
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    with patch("functions.tunnel.socket.getaddrinfo"), patch(
        "functions.tunnel.urllib.request.urlopen", return_value=response
    ):
        assert verify_public_url("https://sample.trycloudflare.com") is False
