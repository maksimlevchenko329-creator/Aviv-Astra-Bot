"""Cloudflare Quick Tunnel bootstrap for the private Aviv Astra management API.

The connector binary is downloaded from an official, version-pinned Cloudflare
release and checked against its published SHA-256 before execution.
"""
import hashlib
import json
import logging
import os
import platform
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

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
_url_ready = threading.Event()
_process = None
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
            with _lock:
                _public_url = match.group(0)
            _url_ready.set()
    code = process.wait()
    logger.warning("cloudflared exited with code %s", code)


def start_quick_tunnel(port: int, api_enabled: bool = True) -> None:
    """Start a temporary HTTPS endpoint forwarding to the local API."""
    global _process, _public_url
    if not api_enabled:
        logger.info("Cloudflare Tunnel skipped because the management API is disabled.")
        return
    if os.getenv("CLOUDFLARE_TUNNEL_ENABLED", "1").strip().lower() in {
        "0", "false", "no", "off"
    }:
        logger.info("Cloudflare Quick Tunnel disabled by configuration.")
        return
    try:
        binary = _binary_path()
        with _lock:
            _public_url = None
            _url_ready.clear()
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



def publish_origin_to_worker(base_url: str) -> bool:
    """Publish a verified Quick Tunnel origin to the persistent Cloudflare Worker."""
    worker_url = os.getenv(
        "CLOUDFLARE_WORKER_API_URL",
        "https://aviv-astra-api.maksimlevchenko329.workers.dev",
    ).strip().rstrip("/")
    secret = os.getenv("CLOUDFLARE_ORIGIN_UPDATE_SECRET", "").strip()
    if not secret:
        logger.error("Persistent API origin was not updated: CLOUDFLARE_ORIGIN_UPDATE_SECRET is missing.")
        return False
    if not valid_public_tunnel_url(base_url):
        logger.error("Refusing to publish an invalid Quick Tunnel URL.")
        return False
    payload = json.dumps({"url": base_url}).encode("utf-8")
    request = urllib.request.Request(
        worker_url + "/_internal/origin",
        data=payload,
        headers={
            "Authorization": "Bearer " + secret,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cache-Control": "no-store",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
            if response.status == 200 and result.get("ok") is True and result.get("updated") is True:
                logger.info("Persistent Cloudflare Worker origin updated successfully.")
                return True
            logger.error("Cloudflare Worker rejected origin update (HTTP %s).", response.status)
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError):
        logger.exception("Could not update persistent Cloudflare Worker origin.")
    return False


def valid_public_tunnel_url(value: str) -> bool:
    if not isinstance(value, str) or len(value) > 200:
        return False
    try:
        parsed = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(value)
        return (
            parsed.scheme == "https"
            and bool(re.fullmatch(r"[a-z0-9-]+\\.trycloudflare\\.com", parsed.hostname or "", re.I))
            and not parsed.username and not parsed.password and not parsed.port
            and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
        )
    except ValueError:
        return False


def get_public_url() -> str | None:
    """Return latest Cloudflare hostname even before public readiness verification."""
    with _lock:
        return _public_url


def is_public_api_ready(base_url: str | None = None) -> bool:
    """Check current public endpoint without waiting for the startup retry loop."""
    url = base_url or get_public_url()
    return bool(url and _probe_public_api(url))


def _probe_public_api(base_url: str) -> bool:
    """Return true only when public DNS, TLS, the tunnel and API health all work."""
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/health",
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache, no-store",
            "User-Agent": "Aviv-Astra-Tunnel-Readiness/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read().decode("utf-8"))
            return payload.get("ok") is True and payload.get("service") == "aviv-astra-api"
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as error:
        logger.debug("Public API readiness probe failed for %s: %s", base_url, error)
        return False


def wait_for_public_url(timeout: float = 900.0, retry_interval: float = 5.0) -> str | None:
    """Wait for the hostname and verify public DNS, HTTPS and /v1/health before returning it.

    Quick Tunnel DNS publication can be delayed after cloudflared prints its URL.
    Never expose an unverified hostname to the owner or mobile/desktop clients.
    """
    deadline = time.monotonic() + max(0.0, timeout)
    while not _url_ready.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.error("Cloudflare did not assign a Quick Tunnel hostname before timeout.")
            return None
        _url_ready.wait(min(0.5, remaining))

    with _lock:
        base_url = _public_url
    if not base_url:
        return None

    logger.info("Quick Tunnel hostname received; checking public DNS, HTTPS and /v1/health.")
    next_status_log = time.monotonic()
    while time.monotonic() < deadline:
        if _probe_public_api(base_url):
            logger.info("Public HTTPS API readiness verified: DNS, TLS, tunnel and /v1/health passed.")
            return base_url
        now = time.monotonic()
        if now >= next_status_log:
            logger.warning("Quick Tunnel hostname is assigned but public API is not reachable yet; retrying.")
            next_status_log = now + 30.0
        time.sleep(min(max(0.1, retry_interval), max(0.0, deadline - time.monotonic())))

    logger.error("Quick Tunnel public DNS/HTTPS API did not become ready within %.0f seconds.", timeout)
    return None
