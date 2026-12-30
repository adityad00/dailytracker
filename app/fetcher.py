from __future__ import annotations

import os
import re
from datetime import date
from typing import Optional

import httpx
from bs4 import BeautifulSoup

from urllib.parse import urljoin, urlparse

from app.alerts import check_and_trigger_alerts
from app.database import get_conn
from app.fx import refresh_fx_rates
from app.security import is_allowed_retailer_url

ASIN_RE = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})")

KEEPA_DOMAIN_MAP = {
    "amazon.com": 1,
    "amazon.co.uk": 2,
    "amazon.de": 3,
    "amazon.co.jp": 5,
    "amazon.ca": 6,
    "amazon.in": 10,
    "amazon.com.au": 11,
    "amazon.com.br": 12,
    "amazon.sg": 14,
    "amazon.ae": 15,
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

PRICE_RE = re.compile(r"\$\s*([0-9]{1,4}(?:,[0-9]{3})*(?:\.[0-9]{2})?)")


def _extract_price_from_html(retailer: str, html: str) -> Optional[float]:
    """Best-effort extraction of USD price from a retailer product or search page."""
    soup = BeautifulSoup(html, "html.parser")

    selectors_by_retailer = {
        "Amazon": [
            "span.a-price span.a-offscreen",
            "#priceblock_ourprice",
            "#priceblock_dealprice",
            ".a-price-whole",
        ],
        "Newegg": [
            "li.price-current",
            ".price-current",
            "meta[itemprop='price']",
        ],
        "Best Buy": [
            "div.priceView-hero-price span",
            "[data-testid='customer-price'] span",
        ],
        "B&H": [
            "[data-selenium='pricingPrice']",
            "span[data-selenium='pricingPrice']",
        ],
        "Micro Center": [
            "span[itemprop='price']",
            "meta[itemprop='price']",
            "#pricing",
        ],
        "Walmart": [
            "span[itemprop='price']",
            "meta[itemprop='price']",
            "[data-automation-id='product-price'] span",
        ],
        "Adorama": [
            "strong.your-price",
            "meta[itemprop='price']",
            ".price-value",
        ],
    }

    for sel in selectors_by_retailer.get(retailer, []):
        el = soup.select_one(sel)
        if not el:
            continue
        text = el.get("content") if el.name == "meta" else el.get_text(" ", strip=True)
        if not text:
            continue
        match = PRICE_RE.search(text if "$" in text else f"${text}")
        if match:
            val = float(match.group(1).replace(",", ""))
            if 10.0 <= val <= 10000.0:
                return round(val, 2)

    return None


async def _fetch_amazon_via_optional_api(url: str) -> Optional[float]:
    """Use optional RAINFOREST_API_KEY or KEEPA_API_KEY if configured in env."""
    asin_match = ASIN_RE.search(url)
    if not asin_match:
        return None
    asin = asin_match.group(1)
    host = urlparse(url).netloc.lower().removeprefix("www.")
    amazon_domain = host if host.startswith("amazon.") else "amazon.com"
    keepa_domain_id = KEEPA_DOMAIN_MAP.get(amazon_domain, 1)

    rainforest_key = os.environ.get("RAINFOREST_API_KEY", "").strip()
    if rainforest_key:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://api.rainforestapi.com/request",
                    params={
                        "api_key": rainforest_key,
                        "type": "product",
                        "amazon_domain": amazon_domain,
                        "asin": asin,
                    },
                )
                if r.status_code == 200:
                    val = r.json().get("product", {}).get("buybox_winner", {}).get("price", {}).get("value")
                    if isinstance(val, (int, float)) and val > 0:
                        return round(float(val), 2)
        except Exception:
            pass

    keepa_key = os.environ.get("KEEPA_API_KEY", "").strip()
    if keepa_key:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://api.keepa.com/product",
                    params={"key": keepa_key, "domain": keepa_domain_id, "asin": asin, "stats": 1},
                )
                if r.status_code == 200:
                    products = r.json().get("products", [])
                    if products:
                        curr = products[0].get("stats", {}).get("current", [])
                        if curr and curr[0] > 0:
                            divisor = 1.0 if keepa_domain_id == 5 else 100.0
                            return round(curr[0] / divisor, 2)
        except Exception:
            pass

    return None


def _extract_image_from_html(html: str) -> Optional[str]:
    """Extract the main product image URL from a retailer deal page."""
    soup = BeautifulSoup(html, "html.parser")
    for sel in [
        "#landingImage",
        "#imgBlkFront",
        "img.product-view-img-original",
        "meta[property='og:image']",
        "meta[name='twitter:image']",
    ]:
        el = soup.select_one(sel)
        if not el:
            continue
        src = el.get("content") if el.name == "meta" else (el.get("data-old-hires") or el.get("src"))
        if src and src.startswith("http"):
            return src.strip()
    return None


async def fetch_listing_price(retailer: str, url: str) -> tuple[Optional[float], str]:
    """
    Attempt a live HTTP fetch of a retailer URL.
    Returns (price, status_note). Never raises on network/anti-bot failures.
    """
    if not is_allowed_retailer_url(url):
        return None, "blocked_url"

    if "amazon" in retailer.lower():
        api_price = await _fetch_amazon_via_optional_api(url)
        if api_price is not None:
            return api_price, "live_api"

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=8.0, follow_redirects=False) as client:
            current_url = url
            resp = None
            for _ in range(4):
                resp = await client.get(current_url)
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location", "").strip()
                    next_url = urljoin(current_url, location)
                    if not is_allowed_retailer_url(next_url):
                        return None, "blocked_redirect"
                    current_url = next_url
                    continue
                break
            if resp is None:
                return None, "network_error"
            if resp.status_code in (301, 302, 303, 307, 308):
                return None, "too_many_redirects"
            if resp.status_code in (403, 429, 503):
                return None, f"blocked_{resp.status_code}"
            if resp.status_code >= 400:
                return None, f"http_{resp.status_code}"

            price = _extract_price_from_html(retailer, resp.text)
            if price is not None:
                return price, "live"
            return None, "parse_miss"
    except httpx.TimeoutException:
        return None, "timeout"
    except Exception:
        return None, "network_error"


async def run_daily_price_check(product_id: Optional[int] = None) -> dict:
    """
    Run a daily price check across all (or one) product's retailer listings.
    - If live extraction succeeds, records today's live price.
    - If a retailer blocks/times out, preserves the latest known price for today
      (so daily continuity is maintained) and logs the fallback status transparently.
    """
    today_str = date.today().isoformat()
    await refresh_fx_rates(force=True)

    with get_conn() as conn:
        if product_id is not None:
            listings = conn.execute(
                "SELECT id, retailer, url FROM retailer_listings WHERE product_id = ?",
                (product_id,),
            ).fetchall()
        else:
            listings = conn.execute(
                "SELECT id, retailer, url FROM retailer_listings"
            ).fetchall()

        log_cur = conn.execute(
            "INSERT INTO fetch_logs (total_listings) VALUES (?)",
            (len(listings),),
        )
        log_id = log_cur.lastrowid

    live_updated = 0
    fallback_used = 0

    for listing in listings:
        listing_id = listing["id"]
        retailer = listing["retailer"]
        url = listing["url"]

        live_price, status = await fetch_listing_price(retailer, url)

        with get_conn() as conn:
            if live_price is not None:
                live_updated += 1
                conn.execute(
                    """
                    UPDATE retailer_listings
                    SET last_status = 'live', last_checked = datetime('now')
                    WHERE id = ?
                    """,
                    (listing_id,),
                )
                conn.execute(
                    """
                    INSERT INTO price_history (listing_id, price, recorded_date, source)
                    VALUES (?, ?, ?, 'live')
                    ON CONFLICT(listing_id, recorded_date)
                    DO UPDATE SET price = excluded.price, source = 'live'
                    """,
                    (listing_id, live_price, today_str),
                )
            else:
                fallback_used += 1
                conn.execute(
                    """
                    UPDATE retailer_listings
                    SET last_status = ?, last_checked = datetime('now')
                    WHERE id = ?
                    """,
                    (f"cached ({status})", listing_id),
                )
                # Ensure today has an entry using latest known price if missing
                existing_today = conn.execute(
                    "SELECT 1 FROM price_history WHERE listing_id = ? AND recorded_date = ?",
                    (listing_id, today_str),
                ).fetchone()
                if not existing_today:
                    latest = conn.execute(
                        """
                        SELECT price FROM price_history
                        WHERE listing_id = ?
                        ORDER BY recorded_date DESC, id DESC
                        LIMIT 1
                        """,
                        (listing_id,),
                    ).fetchone()
                    if latest:
                        conn.execute(
                            """
                            INSERT INTO price_history (listing_id, price, recorded_date, source)
                            VALUES (?, ?, ?, 'cached')
                            """,
                            (listing_id, latest["price"], today_str),
                        )

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE fetch_logs
            SET finished_at = datetime('now'),
                live_updated = ?,
                fallback_used = ?,
                notes = ?
            WHERE id = ?
            """,
            (
                live_updated,
                fallback_used,
                f"Checked {len(listings)} listings: {live_updated} live, {fallback_used} cached fallback.",
                log_id,
            ),
        )

    triggered_alerts = await check_and_trigger_alerts(product_id=product_id)

    return {
        "total_listings": len(listings),
        "live_updated": live_updated,
        "fallback_used": fallback_used,
        "alerts_triggered": len(triggered_alerts),
        "date": today_str,
    }
