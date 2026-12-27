from __future__ import annotations

import asyncio
import hashlib
from html import escape as html_escape
import os
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field, field_validator, model_validator

from app.alerts import check_and_trigger_alerts
from app.database import get_conn, init_db
from app.deals import (
    compute_product_summary,
    get_compare_data,
    get_market_trend,
    get_product_history,
)
from app.fetcher import run_daily_price_check
from app.fx import get_fx_snapshot, refresh_fx_rates
from app.security import (
    _extract_client_ip,
    is_allowed_discord_webhook,
    is_allowed_retailer_url,
    is_valid_http_url,
    require_admin,
    require_admin_ip,
)
from app.seo import CATEGORY_PAGES, PageMeta, category_page, home_page, product_page, public_url, render_page

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


async def _daily_scheduler_loop() -> None:
    """Background loop that runs a price check once every 24 hours."""
    while True:
        await asyncio.sleep(24 * 60 * 60)
        try:
            await run_daily_price_check()
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    await refresh_fx_rates()
    task = asyncio.create_task(_daily_scheduler_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(
    title="SiliconPulse — Daily RAM & GPU Price Tracker",
    version="1.0.0",
    lifespan=lifespan,
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


RegionType = Literal["US", "IN", "UK", "EU", "CA", "AU", "JP", "SG", "AE", "BR", "GLOBAL"]
CountryType = Literal["US", "IN", "UK", "EU", "CA", "AU", "JP", "SG", "AE", "BR"]
REGION_CURRENCY_MAP = {
    "US": "USD",
    "IN": "INR",
    "UK": "GBP",
    "EU": "EUR",
    "CA": "CAD",
    "AU": "AUD",
    "JP": "JPY",
    "SG": "SGD",
    "AE": "AED",
    "BR": "BRL",
}


class RetailerInput(BaseModel):
    retailer: str = Field(..., min_length=2, max_length=60)
    region: CountryType = "US"
    url: str
    price: float = Field(..., gt=0)

    @field_validator("url")
    @classmethod
    def validate_retailer_url(cls, v: str) -> str:
        cleaned = v.strip()
        if not is_allowed_retailer_url(cleaned):
            raise ValueError("Retailer URL must be http(s) on an allowlisted retailer domain")
        return cleaned


class ProductCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    brand: str = Field(..., min_length=1, max_length=60)
    category: Literal["GPU", "RAM", "SSD"]
    subcategory: str = ""
    perf_tier: str = ""
    specs: str = Field(..., min_length=2, max_length=200)
    capacity_gb: float = Field(..., gt=0)
    msrp: float = Field(..., gt=0)
    image_url: str = ""
    listings: list[RetailerInput] = Field(..., min_length=1)

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, v: str) -> str:
        cleaned = v.strip()
        if cleaned and not is_valid_http_url(cleaned):
            raise ValueError("Image URL must be a valid public http(s) URL")
        return cleaned


class ManualPriceUpdate(BaseModel):
    retailer: str = Field(..., min_length=2, max_length=60)
    region: CountryType = "US"
    price: float = Field(..., gt=0)
    in_stock: bool = True


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt():
    return f"User-agent: *\nAllow: /\nSitemap: {public_url('sitemap.xml')}\n"


@app.get("/sitemap.xml")
def sitemap_xml():
    # Every address here must equal the canonical address that page declares.
    urls = [home_page().canonical]
    urls.extend(category_page(category).canonical for category in CATEGORY_PAGES)
    with get_conn() as conn:
        for row in conn.execute("SELECT id, name, specs FROM products ORDER BY id").fetchall():
            urls.append(product_page(row["id"], row["name"], row["specs"]).canonical)

    items_xml = "\n".join(f"  <url><loc>{u}</loc></url>" for u in urls)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{items_xml}\n"
        "</urlset>\n"
    )
    return Response(content=xml, media_type="application/xml")


@app.get("/deals.xml")
def deals_rss(region: RegionType = "US"):
    """RSS 2.0 feed of top hardware deals."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM products").fetchall()
        summaries = [compute_product_summary(conn, r, region=region) for r in rows]
    summaries.sort(key=lambda x: (x["deal_score"], x["pct_below_avg"]), reverse=True)
    top = summaries[:15]

    items_xml = []
    for item in top:
        link = html_escape(public_url(f"?product={item['id']}&region={region}"))
        title = html_escape(f"{item['name']} — {item['currency']} {item['best_price']} ({item['deal_badge']})")
        desc = html_escape(
            f"{item['specs']} | Best on {item.get('best_retailer') or 'Retailer'}: "
            f"{item['currency']} {item['best_price']} (MSRP {item['msrp']}, "
            f"{item['pct_below_avg']}% below 30d avg)"
        )
        items_xml.append(
            f"    <item>\n"
            f"      <title>{title}</title>\n"
            f"      <link>{link}</link>\n"
            f"      <guid isPermaLink=\"true\">{link}</guid>\n"
            f"      <description>{desc}</description>\n"
            f"    </item>"
        )

    rss = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        "    <title>SiliconPulse — Top GPU, RAM &amp; SSD Deals</title>\n"
        f"    <link>{html_escape(public_url())}</link>\n"
        "    <description>Daily tracked GPU, RAM, and SSD price drops and all-time lows.</description>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n</rss>\n"
    )
    return Response(content=rss, media_type="application/rss+xml")


def _page_meta(request: Request) -> PageMeta:
    """Pick the title and canonical address for the product or category in the query."""
    product = request.query_params.get("product")
    if product:
        # Ten digits is far above any real id and still fits SQLite's integer type.
        if product.isascii() and product.isdigit() and len(product) <= 10:
            with get_conn() as conn:
                row = conn.execute(
                    "SELECT * FROM products WHERE id = ?", (int(product),)
                ).fetchone()
                if row:
                    summary = compute_product_summary(conn, row, region="US")
                    return product_page(
                        row["id"],
                        row["name"],
                        row["specs"],
                        image_url=summary.get("image_url") or "",
                        brand=summary.get("brand") or "",
                        category=summary.get("category") or "",
                        price=summary.get("best_price"),
                        currency=summary.get("currency") or "USD",
                    )
        return home_page(found=False)

    category = request.query_params.get("category", "").upper()
    if category in CATEGORY_PAGES:
        return category_page(category)
    return home_page()


BOT_UA_MARKERS = ("bot", "crawl", "spider", "slurp", "bingpreview", "headless", "curl/", "wget/")


_IP_COUNTRY_CACHE: dict[str, str] = {}


def _extract_visitor_country(request: Request) -> str:
    """Read visitor ISO country code from Cloudflare / proxy headers."""
    for header in ("CF-IPCountry", "X-Country-Code", "CloudFront-Viewer-Country", "X-Vercel-IP-Country"):
        val = request.headers.get(header, "").strip().upper()
        if val and val not in ("XX", "T1", "UNKNOWN") and len(val) <= 8:
            return val
    return "Unknown"


async def _lookup_country_by_ip(ip_str: str) -> Optional[str]:
    """Lookup 2-letter ISO country code for a public IP address."""
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"https://api.country.is/{ip_str}")
            if resp.status_code == 200:
                code = str(resp.json().get("country", "")).strip().upper()
                if code and code not in ("XX", "T1", "UNKNOWN") and len(code) <= 8:
                    return code
    except Exception:
        pass
    return None


async def _resolve_country_and_update(row_id: int, ip_str: str) -> None:
    """Resolve country in the background and update the page_views row."""
    code = await _lookup_country_by_ip(ip_str)
    if not code:
        return
    if len(_IP_COUNTRY_CACHE) >= 2048:
        _IP_COUNTRY_CACHE.clear()
    _IP_COUNTRY_CACHE[ip_str] = code
    try:
        with get_conn() as conn:
            conn.execute("UPDATE page_views SET country = ? WHERE id = ?", (code, row_id))
    except Exception:
        pass


def _record_page_view(request: Request) -> None:
    """Record a privacy-preserving page view (hashed IP, bots excluded)."""
    if request.method != "GET":
        return
    ua = request.headers.get("User-Agent", "").strip()
    ua_lower = ua.lower()
    if any(marker in ua_lower for marker in BOT_UA_MARKERS):
        return

    client_ip = _extract_client_ip(request)
    ip_str = str(client_ip) if client_ip else "unknown"
    visit_date = date.today().isoformat()
    salt = os.environ.get("ADMIN_SECRET", "sp-salt")
    visitor_hash = hashlib.sha256(f"{visit_date}:{ip_str}:{salt}".encode("utf-8")).hexdigest()[:16]
    country = _extract_visitor_country(request)
    needs_geo_lookup = False
    if (
        country == "Unknown"
        and client_ip is not None
        and not (client_ip.is_private or client_ip.is_loopback or client_ip.is_reserved)
    ):
        cached = _IP_COUNTRY_CACHE.get(ip_str)
        if cached:
            country = cached
        else:
            needs_geo_lookup = True

    q = str(request.url.query or "").strip()
    path_label = f"/?{q[:120]}" if q else "/"

    try:
        with get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO page_views (visit_date, path, visitor_hash, country, user_agent)
                VALUES (?, ?, ?, ?, ?)
                """,
                (visit_date, path_label, visitor_hash, country, ua[:120]),
            )
            row_id = cur.lastrowid
        if needs_geo_lookup and row_id:
            asyncio.create_task(_resolve_country_and_update(row_id, ip_str))
    except Exception:
        pass


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_index(request: Request):
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return {"message": "SiliconPulse API is running. Frontend not found."}
    meta = _page_meta(request)
    if meta.found:
        _record_page_view(request)
    page = render_page(index_path.read_text(encoding="utf-8"), meta)
    return HTMLResponse(page, status_code=200 if meta.found else 404)


@app.get("/admin", include_in_schema=False, dependencies=[Depends(require_admin_ip)])
def serve_admin():
    admin_path = STATIC_DIR / "admin.html"
    if not admin_path.exists():
        raise HTTPException(status_code=404, detail="Admin page not found")
    return HTMLResponse(admin_path.read_text(encoding="utf-8"))


@app.get("/api/products")
def list_products(
    category: Optional[Literal["GPU", "RAM", "SSD"]] = None,
    subcategory: Optional[str] = None,
    perf_tier: Optional[str] = None,
    min_vram: Optional[float] = None,
    region: RegionType = "US",
    search: Optional[str] = None,
    deals_only: bool = False,
    sort: Literal["deal_score", "price_asc", "price_desc", "value", "drop_1d", "drop_30d"] = "deal_score",
):
    with get_conn() as conn:
        query = "SELECT * FROM products WHERE 1=1"
        params: list = []
        if category:
            query += " AND category = ?"
            params.append(category)
        if subcategory:
            query += " AND LOWER(subcategory) = ?"
            params.append(subcategory.lower())
        if perf_tier:
            query += " AND LOWER(perf_tier) = ?"
            params.append(perf_tier.lower())
        if min_vram is not None:
            query += " AND capacity_gb >= ?"
            params.append(min_vram)
        if search:
            query += " AND (LOWER(name) LIKE ? OR LOWER(brand) LIKE ? OR LOWER(specs) LIKE ?)"
            term = f"%{search.lower()}%"
            params.extend([term, term, term])

        rows = conn.execute(query, params).fetchall()
        items = [compute_product_summary(conn, row, region=region) for row in rows]

    if deals_only:
        items = [i for i in items if i["deal_badge"] != "Fair Price"]

    if sort == "deal_score":
        items.sort(key=lambda x: (x["deal_score"], x["pct_below_avg"]), reverse=True)
    elif sort == "price_asc":
        items.sort(key=lambda x: x["best_price"] or 1e9)
    elif sort == "price_desc":
        items.sort(key=lambda x: x["best_price"] or 0, reverse=True)
    elif sort == "value":
        items.sort(key=lambda x: x["price_per_gb"] or 1e9)
    elif sort == "drop_1d":
        items.sort(key=lambda x: x["changes"]["1d"]["pct"])
    elif sort == "drop_30d":
        items.sort(key=lambda x: x["changes"]["30d"]["pct"])

    return {"products": items, "count": len(items), "region": region}


@app.get("/api/deals")
def get_top_deals(
    limit: int = Query(6, ge=1, le=20),
    category: Optional[Literal["GPU", "RAM", "SSD"]] = None,
    region: RegionType = "US",
):
    with get_conn() as conn:
        if category:
            rows = conn.execute("SELECT * FROM products WHERE category = ?", (category,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM products").fetchall()
        items = [compute_product_summary(conn, row, region=region) for row in rows]

    items.sort(key=lambda x: (x["deal_score"], x["pct_below_avg"]), reverse=True)
    return {"deals": items[:limit], "region": region}


@app.get("/api/market-trend")
def market_trend(
    days: int = Query(30, ge=2, le=365),
    category: Optional[Literal["GPU", "RAM", "SSD"]] = None,
    region: RegionType = "US",
):
    with get_conn() as conn:
        trend = get_market_trend(conn, days=days, category=category, region=region)
    return trend


@app.get("/api/fx-rates")
async def fx_rates():
    await refresh_fx_rates()
    return get_fx_snapshot()


@app.get("/api/compare")
def compare_products(
    ids: str = Query(..., description="Comma-separated product IDs (2 to 3)"),
    days: int = Query(30, ge=2, le=365),
    region: RegionType = "US",
):
    try:
        parsed_ids = [int(x.strip()) for x in ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid product IDs")

    if len(parsed_ids) < 2 or len(parsed_ids) > 3:
        raise HTTPException(status_code=400, detail="Select 2 or 3 products to compare")

    with get_conn() as conn:
        return get_compare_data(conn, parsed_ids, days=days, region=region)


@app.get("/api/products/{product_id}")
def get_product_detail(
    product_id: int,
    days: int = Query(30, ge=2, le=365),
    region: RegionType = "US",
):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Product not found")
        summary = compute_product_summary(conn, row, region=region)
        history = get_product_history(conn, product_id, days=days, region=region)
    return {"product": summary, "history": history}


@app.post("/api/products", status_code=201, dependencies=[Depends(require_admin)])
def create_product(payload: ProductCreate):
    today_str = date.today().isoformat()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO products (name, brand, category, specs, capacity_gb, msrp, image_url)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                payload.brand.strip(),
                payload.category,
                payload.specs.strip(),
                payload.capacity_gb,
                payload.msrp,
                payload.image_url.strip(),
            ),
        )
        product_id = cur.lastrowid

        for listing in payload.listings:
            curr = REGION_CURRENCY_MAP.get(listing.region, "USD")
            l_cur = conn.execute(
                """
                INSERT INTO retailer_listings (product_id, retailer, region, currency, url, in_stock, last_status, last_checked)
                VALUES (?, ?, ?, ?, ?, 1, 'manual', datetime('now'))
                """,
                (product_id, listing.retailer.strip(), listing.region, curr, listing.url.strip()),
            )
            conn.execute(
                """
                INSERT INTO price_history (listing_id, price, recorded_date, source)
                VALUES (?, ?, ?, 'manual')
                """,
                (l_cur.lastrowid, round(listing.price, 2), today_str),
            )

        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        summary = compute_product_summary(conn, row, region=payload.listings[0].region)

    return {"product": summary}


@app.delete("/api/products/{product_id}", dependencies=[Depends(require_admin)])
def delete_product(product_id: int):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Product not found")
    return {"deleted": True, "product_id": product_id}


@app.post("/api/products/{product_id}/price", dependencies=[Depends(require_admin)])
async def update_manual_price(product_id: int, payload: ManualPriceUpdate):
    today_str = date.today().isoformat()
    with get_conn() as conn:
        listing = conn.execute(
            """
            SELECT id FROM retailer_listings
            WHERE product_id = ? AND retailer = ? AND region = ?
            """,
            (product_id, payload.retailer, payload.region),
        ).fetchone()

        if not listing:
            raise HTTPException(
                status_code=404,
                detail=f"No {payload.retailer} listing found for product {product_id}",
            )

        conn.execute(
            """
            UPDATE retailer_listings
            SET in_stock = ?, last_status = 'manual', last_checked = datetime('now')
            WHERE id = ?
            """,
            (1 if payload.in_stock else 0, listing["id"]),
        )
        conn.execute(
            """
            INSERT INTO price_history (listing_id, price, recorded_date, source)
            VALUES (?, ?, ?, 'manual')
            ON CONFLICT(listing_id, recorded_date)
            DO UPDATE SET price = excluded.price, source = 'manual'
            """,
            (listing["id"], round(payload.price, 2), today_str),
        )
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        summary = compute_product_summary(conn, row, region=payload.region)

    triggered = await check_and_trigger_alerts(product_id=product_id)
    return {"product": summary, "alerts_triggered": triggered}


class AlertCreate(BaseModel):
    product_id: int
    region: RegionType = "US"
    target_price: float = Field(..., gt=0)
    channel: Literal["in_app", "discord", "telegram", "email"] = "in_app"
    destination: str = ""

    @model_validator(mode="after")
    def validate_alert_channel(self) -> "AlertCreate":
        if self.channel == "discord" and not is_allowed_discord_webhook(self.destination):
            raise ValueError("Discord webhook must start with https://discord.com/api/webhooks/")
        return self


def _get_alert_token(request: Request) -> str:
    return request.headers.get("X-Alert-Token", "").strip()[:128]


def _sanitize_alert_row(row_dict: dict) -> dict:
    row_dict.pop("destination", None)
    row_dict.pop("owner_token", None)
    return row_dict


@app.get("/api/alerts")
def list_alerts(request: Request):
    token = _get_alert_token(request)
    if not token:
        return {"alerts": [], "events": []}
    with get_conn() as conn:
        alerts = [
            _sanitize_alert_row(dict(r))
            for r in conn.execute(
                """
                SELECT a.id, a.product_id, a.region, a.target_price, a.currency,
                       a.channel, a.active, a.last_triggered_at, a.created_at,
                       p.name AS product_name, p.category
                FROM price_alerts a
                JOIN products p ON p.id = a.product_id
                WHERE a.owner_token = ?
                ORDER BY a.id DESC
                """,
                (token,),
            ).fetchall()
        ]
        events = [
            dict(r)
            for r in conn.execute(
                """
                SELECT e.*
                FROM alert_events e
                JOIN price_alerts a ON a.id = e.alert_id
                WHERE a.owner_token = ?
                ORDER BY e.id DESC
                LIMIT 20
                """,
                (token,),
            ).fetchall()
        ]
    return {"alerts": alerts, "events": events}


@app.post("/api/alerts", status_code=201)
def create_alert(payload: AlertCreate, request: Request):
    if payload.channel != "in_app":
        raise HTTPException(
            status_code=422,
            detail="Only in_app alerts are available on the public endpoint",
        )
    token = _get_alert_token(request)
    if not token:
        raise HTTPException(status_code=422, detail="Missing X-Alert-Token header")
    curr = "USD" if payload.region == "GLOBAL" else REGION_CURRENCY_MAP.get(payload.region, "USD")
    with get_conn() as conn:
        prod = conn.execute("SELECT id FROM products WHERE id = ?", (payload.product_id,)).fetchone()
        if not prod:
            raise HTTPException(status_code=404, detail="Product not found")
        cur = conn.execute(
            """
            INSERT INTO price_alerts (product_id, region, target_price, currency, channel, destination, owner_token)
            VALUES (?, ?, ?, ?, ?, '', ?)
            """,
            (
                payload.product_id,
                payload.region,
                round(payload.target_price, 2),
                curr,
                payload.channel,
                token,
            ),
        )
        alert_id = cur.lastrowid
        row = conn.execute(
            """
            SELECT a.id, a.product_id, a.region, a.target_price, a.currency,
                   a.channel, a.active, a.last_triggered_at, a.created_at,
                   p.name AS product_name, p.category
            FROM price_alerts a
            JOIN products p ON p.id = a.product_id
            WHERE a.id = ?
            """,
            (alert_id,),
        ).fetchone()
    return {"alert": _sanitize_alert_row(dict(row))}


@app.delete("/api/alerts/{alert_id}")
def delete_alert(alert_id: int, request: Request):
    token = _get_alert_token(request)
    if not token:
        raise HTTPException(status_code=404, detail="Alert not found")
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM price_alerts WHERE id = ? AND owner_token = ?",
            (alert_id, token),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Alert not found")
    return {"deleted": True, "alert_id": alert_id}


@app.post("/api/alerts/check", dependencies=[Depends(require_admin)])
async def check_alerts_now():
    triggered = await check_and_trigger_alerts()
    return {"triggered": triggered, "count": len(triggered)}


@app.post("/api/refresh", dependencies=[Depends(require_admin)])
async def trigger_refresh(product_id: Optional[int] = None):
    result = await run_daily_price_check(product_id=product_id)
    return result


@app.get("/api/status")
def get_status():
    with get_conn() as conn:
        product_count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        gpu_count = conn.execute("SELECT COUNT(*) FROM products WHERE category = 'GPU'").fetchone()[0]
        ram_count = conn.execute("SELECT COUNT(*) FROM products WHERE category = 'RAM'").fetchone()[0]
        ssd_count = conn.execute("SELECT COUNT(*) FROM products WHERE category = 'SSD'").fetchone()[0]
        listing_count = conn.execute("SELECT COUNT(*) FROM retailer_listings").fetchone()[0]
        logs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM fetch_logs ORDER BY id DESC LIMIT 5"
            ).fetchall()
        ]
    return {
        "products": product_count,
        "gpus": gpu_count,
        "ram_kits": ram_count,
        "ssds": ssd_count,
        "listings": listing_count,
        "recent_logs": logs,
    }


@app.get("/api/admin/visitors", dependencies=[Depends(require_admin)])
def get_admin_visitors():
    today_str = date.today().isoformat()
    week_ago_str = (date.today() - timedelta(days=6)).isoformat()
    two_weeks_ago_str = (date.today() - timedelta(days=13)).isoformat()
    with get_conn() as conn:
        today_row = conn.execute(
            "SELECT COUNT(*) AS views, COUNT(DISTINCT visitor_hash) AS uniq FROM page_views WHERE visit_date = ?",
            (today_str,),
        ).fetchone()
        week_row = conn.execute(
            "SELECT COUNT(*) AS views, COUNT(DISTINCT visitor_hash) AS uniq FROM page_views WHERE visit_date >= ?",
            (week_ago_str,),
        ).fetchone()
        total_row = conn.execute(
            "SELECT COUNT(*) AS views, COUNT(DISTINCT visitor_hash) AS uniq FROM page_views"
        ).fetchone()
        daily = [
            dict(r)
            for r in conn.execute(
                """
                SELECT visit_date AS date, COUNT(*) AS views, COUNT(DISTINCT visitor_hash) AS unique_visitors
                FROM page_views
                WHERE visit_date >= ?
                GROUP BY visit_date
                ORDER BY visit_date DESC
                """,
                (two_weeks_ago_str,),
            ).fetchall()
        ]
        top_paths = [
            dict(r)
            for r in conn.execute(
                """
                SELECT path, COUNT(*) AS views
                FROM page_views
                WHERE visit_date >= ?
                GROUP BY path
                ORDER BY views DESC
                LIMIT 10
                """,
                (week_ago_str,),
            ).fetchall()
        ]
        top_countries = [
            dict(r)
            for r in conn.execute(
                """
                SELECT country, COUNT(*) AS views, COUNT(DISTINCT visitor_hash) AS unique_visitors
                FROM page_views
                WHERE visit_date >= ?
                GROUP BY country
                ORDER BY views DESC
                LIMIT 10
                """,
                (week_ago_str,),
            ).fetchall()
        ]
    return {
        "today_views": today_row["views"],
        "today_unique": today_row["uniq"],
        "last_7d_views": week_row["views"],
        "last_7d_unique": week_row["uniq"],
        "total_views": total_row["views"],
        "total_unique": total_row["uniq"],
        "daily": daily,
        "top_paths": top_paths,
        "top_countries": top_countries,
    }
