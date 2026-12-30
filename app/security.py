from __future__ import annotations

import ipaddress
import os
import secrets
from pathlib import Path
from typing import Optional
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
        "microcenter.com",
        "walmart.com",
        "adorama.com",
        "mdcomputers.in",
        "primeabgb.com",
        "vedantcomputers.com",
        "computechstore.in",
        "elitehubs.com",
        "pcstudio.in",
        "flipkart.com",
        "currys.co.uk",
        "scan.co.uk",
        "overclockers.co.uk",
        "mindfactory.de",
        "caseking.de",
        "alternate.de",
        "computeruniverse.net",
        "proshop.de",
        "galaxus.de",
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
DEFAULT_ADMIN_IPS_FILE = Path(__file__).resolve().parent.parent / "admin_ips.txt"


def _load_allowed_admin_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Load allowed admin IPs/CIDRs from admin_ips.txt and ADMIN_ALLOWED_IPS env var."""
    entries: list[str] = []

    file_override = os.environ.get("ADMIN_ALLOWED_IPS_FILE", "").strip()
    ips_file = Path(file_override) if file_override else DEFAULT_ADMIN_IPS_FILE
    if ips_file.is_file():
        for raw_line in ips_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if line:
                entries.append(line)

    env_ips = os.environ.get("ADMIN_ALLOWED_IPS", "").strip()
    if env_ips:
        for part in env_ips.split(","):
            cleaned = part.strip()
            if cleaned:
                entries.append(cleaned)

    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in entries:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return networks


def _extract_client_ip(request: Request) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Extract visitor IP from proxy headers (Cloudflare / Railway) or socket peer."""
    candidates: list[str] = []
    cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
    if cf_ip:
        candidates.append(cf_ip)
    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        candidates.append(xff.split(",", 1)[0].strip())
    if request.client and request.client.host:
        candidates.append(request.client.host.strip())

    for raw in candidates:
        try:
            return ipaddress.ip_address(raw)
        except ValueError:
            continue
    return None


def require_admin_ip(request: Request) -> None:
    """Enforce admin IP allowlist when entries exist in admin_ips.txt or ADMIN_ALLOWED_IPS."""
    networks = _load_allowed_admin_networks()
    if not networks:
        return
    client_ip = _extract_client_ip(request)
    if client_ip is None or not any(client_ip in net for net in networks):
        raise HTTPException(status_code=403, detail="IP address not authorized")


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
    """Enforce admin IP allowlist (if configured) and ADMIN_SECRET via constant-time compare."""
    require_admin_ip(request)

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
