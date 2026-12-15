"""Cloudflare Quick Tunnel bootstrap for the private Aviv Astra management API.

The connector binary is downloaded from an official, version-pinned Cloudflare
release and checked against its published SHA-256 before execution. A hostname
is not considered ready until DNS resolves and the public HTTPS health endpoint
returns the expected service identity.
"""
import hashlib
import json
import logging
import os
import platform
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger("Aviv Astra.Tunnel")

CLOUDFLARED_VERSION = "2026.12.0"
_RELEASE_BASE = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    f"{CLOUDFLARED_VERSION}"
)
_ASSETS = {
    "x86_64": (
        "cloudflared-linux-amd64",
        "55a73f40dfac9bee4a3bde83d8e8ff9364ba35816c4921adca949dc4fb9ba3ef",
    ),
    "amd64": (
        "cloudflared-linux-amd64",
        "55a73f40dfac9bee4a3bde83d8e8ff9364ba35816c4921adca949dc4fb9ba3ef",
    ),
    "aarch64": (
        "cloudflared-linux-arm64",
        "113022beb797eb4bb1fa4a32f451aac7ea013dbfad1a55ee22b59c424bf2d373",
    ),
    "arm64": (
        "cloudflared-linux-arm64",
        "113022beb797eb4bb1fa4a32f451aac7ea013dbfad1a55ee22b59c424bf2d373",
    ),
}
_URL_PATTERN = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)
_public_url = None
_url_available = threading.Event()
_connection_ready = threading.Event()
_process_exited = threading.Event()
_process = None
_last_port = None
_lock = threading.Lock()


def _binary_path() -> Path:
    machine = platform.machine().lower()
    asset = _ASSETS.get(machine)
    if not asset:
        raise RuntimeError(f"Unsupported CPU architecture for cloudflared: {machine}")
    filename, expected_sha256 = asset
    directory = Path(os.getenv("TMPDIR", "/tmp")) / "aviv-astra"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename

    if target.is_file():
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest == expected_sha256:
            return target
        target.unlink()

    url = f"{_RELEASE_BASE}/{filename}"
    temporary = target.with_suffix(".download")
    digest = hashlib.sha256()
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "Aviv-Astra-Tunnel/2"}
        )
        with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                output.write(chunk)
        actual = digest.hexdigest()
        if actual != expected_sha256:
            raise RuntimeError(
                f"cloudflared SHA-256 mismatch: expected {expected_sha256}, got {actual}"
            )
        temporary.replace(target)
        target.chmod(0o755)
        return target
    finally:
        if temporary.exists():
            temporary.unlink()


def _consume_output(process: subprocess.Popen) -> None:
    global _public_url
    if process.stdout is None:
        return
    for line in process.stdout:
        clean = line.strip()
        if clean:
            logger.info("[cloudflared] %s", clean[:500])
        match = _URL_PATTERN.search(clean)
        if match:
            candidate = match.group(0).rstrip("/")
            with _lock:
                _public_url = candidate
            # The hostname banner can precede DNS publication. Do not probe it yet.
            _url_available.set()
        if "registered tunnel connection" in clean.lower():
            _connection_ready.set()
    code = process.wait()
    with _lock:
        if _process is process:
            _process_exited.set()
    logger.warning("cloudflared exited with code %s", code)


def start_quick_tunnel(port: int, api_enabled: bool = True) -> None:
    """Start a temporary HTTPS endpoint forwarding to the local API."""
    global _process, _public_url, _last_port
    if not api_enabled:
        logger.info("Cloudflare Tunnel skipped because the management API is disabled.")
        return
    if os.getenv("CLOUDFLARE_TUNNEL_ENABLED", "1").strip().lower() in {
        "0", "false", "no", "off"
    }:
        logger.info("Cloudflare Quick Tunnel disabled by configuration.")
        return
    try:
        with _lock:
            _public_url = None
            _last_port = int(port)
            _url_available.clear()
            _connection_ready.clear()
            _process_exited.clear()
        binary = _binary_path()
        _process = subprocess.Popen(
            [
                str(binary), "tunnel", "--no-autoupdate",
                "--url", f"http://127.0.0.1:{int(port)}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        threading.Thread(
            target=_consume_output, args=(_process,),
            name="cloudflare-quick-tunnel", daemon=True,
        ).start()
        logger.info("Cloudflare Quick Tunnel process started for local API port %s.", port)
    except Exception:
        logger.exception("Could not start Cloudflare Quick Tunnel; the Telegram bot will continue.")


def verify_public_url(url: str, request_timeout: float = 5.0) -> bool:
    """Return True only when DNS resolves and the public API health check succeeds."""
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
            or not parsed.hostname.endswith(".trycloudflare.com")
        ):
            return False

        # Force an explicit DNS check so temporary resolver failures are visible
        # and retried instead of being mistaken for a ready tunnel.
        socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)

        request = urllib.request.Request(
            f"{url.rstrip('/')}/v1/health",
            headers={"Accept": "application/json", "User-Agent": "Aviv-Astra-Health/1"},
        )
        with urllib.request.urlopen(request, timeout=request_timeout) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read().decode("utf-8"))
        return payload.get("ok") is True and payload.get("service") == "aviv-astra-api"
    except (OSError, ValueError, TypeError, json.JSONDecodeError, urllib.error.URLError) as error:
        # Keep the actual failure visible in Kerit Cloud's INFO-level console.
        # This distinguishes DNS failures from TLS, timeout, HTTP and JSON errors.
        logger.info(
            "Quick Tunnel readiness probe failed (%s): %s",
            type(error).__name__, error,
        )
        return False
    except Exception:
        logger.exception("Unexpected error while checking public API readiness for %s", url)
        return False


def wait_for_public_url(timeout: float = 300.0, poll_interval: float = 5.0) -> str | None:
    """Wait for a registered connector, allow DNS publication, then verify HTTPS health."""
    deadline = time.monotonic() + max(0.0, timeout)
    next_log = 0.0
    startup_restarts = 0
    max_startup_restarts = 2

    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if not _url_available.wait(min(1.0, remaining)):
            if _process_exited.is_set() and startup_restarts < max_startup_restarts:
                with _lock:
                    port = _last_port
                if port:
                    startup_restarts += 1
                    logger.warning(
                        "cloudflared exited before assigning a usable hostname; "
                        "starting a fresh Quick Tunnel (attempt %s/%s).",
                        startup_restarts, max_startup_restarts,
                    )
                    start_quick_tunnel(port, api_enabled=True)
            continue

        with _lock:
            candidate = _public_url
            process = _process
        if not candidate:
            _url_available.clear()
            continue

        # cloudflared prints the URL before it is necessarily resolvable.
        # Wait for the edge connector registration before making the first DNS
        # query; an early NXDOMAIN can be negatively cached by the resolver.
        while not _connection_ready.is_set() and time.monotonic() < deadline:
            if _process_exited.is_set():
                break
            _connection_ready.wait(min(1.0, max(0.0, deadline - time.monotonic())))

        if not _connection_ready.is_set():
            if _process_exited.is_set() and startup_restarts < max_startup_restarts:
                with _lock:
                    port = _last_port
                if port:
                    startup_restarts += 1
                    logger.warning(
                        "cloudflared exited before registering an edge connection; "
                        "restarting Quick Tunnel (attempt %s/%s).",
                        startup_restarts, max_startup_restarts,
                    )
                    start_quick_tunnel(port, api_enabled=True)
                    continue
            if process is not None and process.poll() is None:
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
                continue
            break

        # Cloudflare documents that a newly assigned trycloudflare hostname may
        # take time to become reachable. Avoid an immediate negative DNS lookup.
        grace_deadline = min(deadline, time.monotonic() + 20.0)
        while time.monotonic() < grace_deadline and not _process_exited.is_set():
            time.sleep(min(0.5, max(0.0, grace_deadline - time.monotonic())))

        if _process_exited.is_set():
            if startup_restarts < max_startup_restarts:
                with _lock:
                    port = _last_port
                if port:
                    startup_restarts += 1
                    logger.warning(
                        "cloudflared exited during Quick Tunnel startup; "
                        "restarting with a fresh hostname (attempt %s/%s).",
                        startup_restarts, max_startup_restarts,
                    )
                    start_quick_tunnel(port, api_enabled=True)
                    continue
            break

        if verify_public_url(candidate):
            logger.info("Cloudflare tunnel is publicly reachable and API health check passed: %s", candidate)
            return candidate

        now = time.monotonic()
        if now >= next_log:
            logger.info(
                "Cloudflare connector is registered; public DNS/HTTPS health is still pending. "
                "The last probe failure is logged above; retrying."
            )
            next_log = now + 10.0
        time.sleep(min(max(0.1, poll_interval), max(0.0, deadline - time.monotonic())))

    logger.error(
        "Cloudflare tunnel did not pass connector registration and DNS/HTTPS health checks "
        "within %.1f seconds; the hostname will not be sent as a ready API URL.",
        max(0.0, timeout),
    )
    return None


def get_current_tunnel_url() -> str | None:
    """Return the latest hostname printed by cloudflared, even if health is pending."""
    with _lock:
        return _public_url
