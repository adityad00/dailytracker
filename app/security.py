from __future__ import annotations

import ipaddress
import os
import secrets
from urllib.parse import urlparse

from fastapi import HTTPException, Request

# Fixed allowlist of supported retailer domains (normalized without leading "www.").
ALLOWED_RETAILER_DOMAINS: frozenset[str] = frozenset(
    {
        "amazon.com",
        "amazon.in",
        "amazon.co.uk",
        "amazon.de",
        "amazon.ca",
        "amazon.com.au",
        "amazon.co.jp",
        "amazon.sg",
        "amazon.ae",
        "amazon.com.br",
        "newegg.com",
        "newegg.ca",
        "bestbuy.com",
        "bhphotovideo.com",
        "mdcomputers.in",
        "primeabgb.com",
        "vedantcomputers.com",
        "currys.co.uk",
        "scan.co.uk",
        "overclockers.co.uk",
        "mindfactory.de",
        "caseking.de",
        "alternate.de",
        "ocinside.de",
        "canadacomputers.com",
        "memoryexpress.com",
        "scorptec.com.au",
        "pccasegear.com",
        "mwave.com.au",
        "dospara.co.jp",
        "shop.tsukumo.co.jp",
        "ark-pc.co.jp",
        "dynacoretech.com",
        "bizgram.com",
        "lazada.sg",
        "uae.microless.com",
        "gccgamers.com",
        "gear-up.me",
        "kabum.com.br",
        "pichau.com.br",
        "terabyteshop.com.br",
        "corsair.com",
        "westerndigital.com",
    }
)

DISCORD_WEBHOOK_PREFIX = "https://discord.com/api/webhooks/"


def _is_blocked_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return False


def is_valid_http_url(url: str) -> bool:
    """Return True if url is an http(s) URL with a non-local public hostname."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return False
    if not parsed.netloc or not parsed.hostname:
        return False
    if _is_blocked_host(parsed.hostname):
        return False
    return True


def is_allowed_retailer_url(url: str) -> bool:
    """Return True if url is http(s) and points to an allowlisted retailer domain."""
    if not is_valid_http_url(url):
        return False
    host = urlparse(url.strip()).hostname or ""
    norm = host.lower().removeprefix("www.")
    if norm in ALLOWED_RETAILER_DOMAINS:
        return True
    return any(norm.endswith(f".{domain}") for domain in ALLOWED_RETAILER_DOMAINS)


def is_allowed_discord_webhook(url: str) -> bool:
    """Return True only for official Discord webhook URLs."""
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned.startswith(DISCORD_WEBHOOK_PREFIX):
        return False
    return len(cleaned) > len(DISCORD_WEBHOOK_PREFIX)


def require_admin(request: Request) -> None:
    """Enforce ADMIN_SECRET via X-Admin-Secret or Bearer token using constant-time compare."""
    expected = os.environ.get("ADMIN_SECRET", "").strip()
    if not expected:
        raise HTTPException(status_code=401, detail="Admin authentication required")

    provided = request.headers.get("X-Admin-Secret", "").strip()
    if not provided:
        auth = request.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            provided = auth[7:].strip()

    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing admin secret")
