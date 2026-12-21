"""Publish the active Quick Tunnel origin to the Supabase API gateway."""
import json
import logging
import os
import urllib.error
import urllib.request

from functions.tunnel import valid_public_tunnel_url

logger = logging.getLogger("Aviv Astra.SupabaseGateway")

DEFAULT_GATEWAY_URL = (
    "https://stdvjnekembqvgwrbesx.supabase.co/functions/v1/gateway"
)


def publish_origin_to_supabase(base_url: str) -> bool:
    """Publish a verified Cloudflare Quick Tunnel URL to the Supabase gateway."""
    gateway_url = os.getenv(
        "SUPABASE_GATEWAY_API_URL", DEFAULT_GATEWAY_URL
    ).strip().rstrip("/")
    secret = os.getenv("SUPABASE_GATEWAY_UPDATE_TOKEN", "").strip()

    if not secret:
        logger.error(
            "Supabase gateway origin was not updated: "
            "SUPABASE_GATEWAY_UPDATE_TOKEN is missing."
        )
        return False
    if not valid_public_tunnel_url(base_url):
        logger.error("Refusing to publish an invalid Quick Tunnel URL to Supabase.")
        return False

    payload = json.dumps({"url": base_url}).encode("utf-8")
    request = urllib.request.Request(
        gateway_url + "/_internal/origin",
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
            if (
                response.status == 200
                and result.get("ok") is True
                and result.get("updated") is True
            ):
                logger.info("Supabase gateway origin updated successfully.")
                return True
            logger.error(
                "Supabase gateway rejected origin update (HTTP %s).",
                response.status,
            )
    except (
        OSError,
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        ValueError,
    ):
        logger.exception("Could not update Supabase gateway origin.")
    return False
