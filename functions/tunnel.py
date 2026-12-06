"""Cloudflare Quick Tunnel bootstrap for the private Aviv Astra management API.

The connector binary is downloaded from an official, version-pinned Cloudflare
release and checked against its published SHA-256 before execution.
"""
import hashlib
import logging
import os
import platform
import re
import subprocess
import threading
import urllib.request
from pathlib import Path

logger = logging.getLogger("Aviv Astra.Tunnel")

CLOUDFLARED_VERSION = "2026.11.0"
_RELEASE_BASE = (
    "https://github.com/cloudflare/cloudflared/releases/download/"
    f"{CLOUDFLARED_VERSION}"
)
_ASSETS = {
    "x86_64": (
        "cloudflared-linux-amd64",
        "e1bc0cf084fd9e590554fe769a86b1db46701c3f847a43d902f7b974a4e16298",
    ),
    "amd64": (
        "cloudflared-linux-amd64",
        "e1bc0cf084fd9e590554fe769a86b1db46701c3f847a43d902f7b974a4e16298",
    ),
    "aarch64": (
        "cloudflared-linux-arm64",
        "72e0d05a67e09da87cf495e409a28c3cc5994dd23fc66a982eebea6a55923b7d",
    ),
    "arm64": (
        "cloudflared-linux-arm64",
        "72e0d05a67e09da87cf495e409a28c3cc5994dd23fc66a982eebea6a55923b7d",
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
    global _process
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


def wait_for_public_url(timeout: float = 45.0) -> str | None:
    """Wait briefly for Cloudflare to assign the temporary HTTPS hostname."""
    if _url_ready.wait(max(0.0, timeout)):
        with _lock:
            return _public_url
    return None
