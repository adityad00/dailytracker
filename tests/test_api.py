from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


ADMIN_HEADERS = {"X-Admin-Secret": "test-admin-secret"}
ALERT_HEADERS = {"X-Alert-Token": "browser-token-1"}


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_tracker.db"
    os.environ["TRACKER_DB_PATH"] = str(db_file)
    os.environ["ADMIN_SECRET"] = "test-admin-secret"
    os.environ["ADMIN_ALLOWED_IPS_FILE"] = str(tmp_path / "empty_admin_ips.txt")
    os.environ.pop("ADMIN_ALLOWED_IPS", None)

    # Reload database module path before app lifespan
    from app import database

    database.DB_PATH = db_file

    from app.main import app

    with TestClient(app) as c:
        yield c


def test_seeded_products_and_deals(client: TestClient):
    res = client.get("/api/products")
    assert res.status_code == 200
    data = res.json()
    assert data["count"] >= 18
    categories = {p["category"] for p in data["products"]}
    assert categories == {"GPU", "RAM", "SSD"}

    deals_res = client.get("/api/deals?limit=4")
    assert deals_res.status_code == 200
    deals = deals_res.json()["deals"]
    assert len(deals) == 4
    assert deals[0]["deal_score"] >= deals[-1]["deal_score"]


def test_filter_and_sort(client: TestClient):
    gpu_res = client.get("/api/products?category=GPU&sort=price_asc")
    assert gpu_res.status_code == 200
    gpus = gpu_res.json()["products"]
    assert all(p["category"] == "GPU" for p in gpus)
    prices = [p["best_price"] for p in gpus]
    assert prices == sorted(prices)

    ram_res = client.get("/api/products?category=RAM&search=DDR5-6000")
    assert ram_res.status_code == 200
    rams = ram_res.json()["products"]
    assert len(rams) >= 2
    assert all("DDR5-6000" in p["specs"] or "DDR5-6000" in p["name"] for p in rams)


def test_product_detail_and_30d_history(client: TestClient):
    products = client.get("/api/products").json()["products"]
    pid = products[0]["id"]

    detail = client.get(f"/api/products/{pid}?days=365")
    assert detail.status_code == 200
    body = detail.json()
    assert body["product"]["id"] == pid
    assert "changes" in body["product"]
    assert set(body["product"]["changes"].keys()) == {"1d", "7d", "30d", "365d"}
    assert len(body["product"]["sparkline"]) == 30
    assert len(body["history"]["dates"]) == 365
    assert len(body["history"]["datasets"]) == 7


def test_market_trend_timeframes(client: TestClient):
    for days in (2, 7, 30, 365):
        res = client.get(f"/api/market-trend?days={days}&category=GPU")
        assert res.status_code == 200
        data = res.json()
        assert len(data["dates"]) == days
        assert len(data["prices"]) == days
        assert "change_amount" in data
        assert "change_pct" in data


def test_create_update_and_delete_product(client: TestClient):
    payload = {
        "name": "PNY GeForce RTX 4070 Ti SUPER",
        "brand": "PNY",
        "category": "GPU",
        "specs": "16GB GDDR6X • Triple Fan",
        "capacity_gb": 16,
        "msrp": 799.99,
        "listings": [
            {
                "retailer": "Amazon",
                "url": "https://www.amazon.com/s?k=RTX+4070+Ti+Super",
                "price": 729.99,
            }
        ],
    }
    create_res = client.post("/api/products", json=payload, headers=ADMIN_HEADERS)
    assert create_res.status_code == 201
    created = create_res.json()["product"]
    pid = created["id"]
    assert created["best_price"] == 729.99
    assert created["best_retailer"] == "Amazon"

    # Manual price drop -> should become All-Time Low
    upd_res = client.post(
        f"/api/products/{pid}/price",
        json={"retailer": "Amazon", "price": 699.99, "in_stock": True},
        headers=ADMIN_HEADERS,
    )
    assert upd_res.status_code == 200
    updated = upd_res.json()["product"]
    assert updated["best_price"] == 699.99
    assert updated["is_all_time_low"] is True

    del_res = client.delete(f"/api/products/{pid}", headers=ADMIN_HEADERS)
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True

    missing_res = client.get(f"/api/products/{pid}")
    assert missing_res.status_code == 404


def test_status_endpoint(client: TestClient):
    res = client.get("/api/status")
    assert res.status_code == 200
    data = res.json()
    assert data["products"] >= 12
    assert data["listings"] >= 48


def test_regional_and_global_switching(client: TestClient):
    in_res = client.get("/api/products?region=IN&category=GPU")
    assert in_res.status_code == 200
    in_items = in_res.json()["products"]
    assert len(in_items) >= 7
    assert in_items[0]["currency"] == "INR"
    assert in_items[0]["currency_symbol"] == "₹"
    assert all(p["category"] == "GPU" for p in in_items)

    gl_res = client.get("/api/products?region=GLOBAL&category=RAM")
    assert gl_res.status_code == 200
    gl_items = gl_res.json()["products"]
    assert gl_items[0]["currency"] == "USD"
    assert len(gl_items[0]["retailers"]) >= 16

    deals_ram = client.get("/api/deals?region=IN&category=RAM&limit=4")
    assert deals_ram.status_code == 200
    assert all(d["category"] == "RAM" and d["currency"] == "INR" for d in deals_ram.json()["deals"])

    for reg, curr in [("AU", "AUD"), ("JP", "JPY"), ("SG", "SGD"), ("AE", "AED"), ("BR", "BRL")]:
        r = client.get(f"/api/products?region={reg}&sort=drop_1d")
        assert r.status_code == 200
        items = r.json()["products"]
        assert len(items) >= 12
        assert items[0]["currency"] == curr


def test_fx_rates_and_compare(client: TestClient):
    fx_res = client.get("/api/fx-rates")
    assert fx_res.status_code == 200
    fx = fx_res.json()
    assert fx["base"] == "USD"
    assert "INR" in fx["rates"] and "JPY" in fx["rates"]

    products = client.get("/api/products").json()["products"]
    ids = f"{products[0]['id']},{products[1]['id']}"
    cmp_res = client.get(f"/api/compare?ids={ids}&days=30&region=IN")
    assert cmp_res.status_code == 200
    cmp_data = cmp_res.json()
    assert cmp_data["currency"] == "INR"
    assert len(cmp_data["products"]) == 2
    assert len(cmp_data["datasets"]) == 2
    assert len(cmp_data["dates"]) == 30


def test_seo_endpoints(client: TestClient):
    rob = client.get("/robots.txt")
    assert rob.status_code == 200
    assert "Sitemap:" in rob.text

    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200
    assert "<urlset" in sm.text
    assert "?product=" in sm.text


def test_price_alerts_flow(client: TestClient):
    products = client.get("/api/products?region=US").json()["products"]
    p = products[0]
    pid = p["id"]
    target = round(p["best_price"] + 5.0, 2)  # Should trigger immediately on check

    create_res = client.post(
        "/api/alerts",
        json={
            "product_id": pid,
            "region": "US",
            "target_price": target,
            "channel": "in_app",
            "destination": "",
        },
        headers=ALERT_HEADERS,
    )
    assert create_res.status_code == 201
    alert_id = create_res.json()["alert"]["id"]

    check_res = client.post("/api/alerts/check", headers=ADMIN_HEADERS)
    assert check_res.status_code == 200
    assert check_res.json()["count"] >= 1

    list_res = client.get("/api/alerts", headers=ALERT_HEADERS)
    assert list_res.status_code == 200
    assert len(list_res.json()["events"]) >= 1

    del_res = client.delete(f"/api/alerts/{alert_id}", headers=ALERT_HEADERS)
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True


def test_subfilters_for_gpu_ram_ssd(client: TestClient):
    for gen in ("DDR3", "DDR4", "DDR5"):
        r = client.get(f"/api/products?category=RAM&subcategory={gen}")
        assert r.status_code == 200
        assert len(r.json()["products"]) >= 1

    for sub in ("NVMe", "SATA", "Disk"):
        r = client.get(f"/api/products?category=SSD&subcategory={sub}")
        assert r.status_code == 200
        assert len(r.json()["products"]) >= 2

    amd = client.get("/api/products?category=GPU&subcategory=AMD&min_vram=16")
    assert amd.status_code == 200
    assert len(amd.json()["products"]) >= 2
    assert all(p["capacity_gb"] >= 16 for p in amd.json()["products"])

    laptop_ram = client.get("/api/products?category=RAM&perf_tier=Laptop")
    assert laptop_ram.status_code == 200
    assert len(laptop_ram.json()["products"]) >= 4
    desktop_ram = client.get("/api/products?category=RAM&perf_tier=Desktop")
    assert desktop_ram.status_code == 200
    assert len(desktop_ram.json()["products"]) >= 5


def _head(html: str) -> dict:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    canonicals = [el["href"] for el in soup.select('link[rel="canonical"]')]
    assert len(soup.select("head title")) == 1
    return {
        "title": soup.title.get_text(),
        "canonicals": canonicals,
        "og_url": [el["content"] for el in soup.select('meta[property="og:url"]')],
        "robots": [el["content"] for el in soup.select('meta[name="robots"]')],
    }


def test_every_sitemap_address_has_its_own_title_and_canonical(client: TestClient):
    from bs4 import BeautifulSoup

    xml = client.get("/sitemap.xml", headers={"x-forwarded-host": "evil.example"}).text
    addresses = [loc.get_text() for loc in BeautifulSoup(xml, "html.parser").find_all("loc")]
    assert "https://deals.pixelbugle.com/?category=SSD" in addresses
    assert len(addresses) == len(set(addresses))

    titles = set()
    for address in addresses:
        assert address.startswith("https://deals.pixelbugle.com/")
        res = client.get(address.removeprefix("https://deals.pixelbugle.com"))
        assert res.status_code == 200
        head = _head(res.text)
        assert head["canonicals"] == [address]
        assert head["og_url"] == [address]
        assert head["robots"] == []
        titles.add(head["title"])
    assert len(titles) == len(addresses)


@pytest.mark.parametrize(
    ("query", "canonical"),
    [
        ("?region=IN", "/"),
        ("?category=gpu&region=UK", "/?category=GPU"),
        ("?category=CPU", "/"),
        ("?product=1&region=IN&category=RAM", "/?product=1"),
    ],
)
def test_extra_parameters_share_one_canonical(client: TestClient, query: str, canonical: str):
    head = _head(client.get(f"/{query}").text)
    assert head["canonicals"] == [f"https://deals.pixelbugle.com{canonical}"]


@pytest.mark.parametrize("product", ["999999", "abc", "-1", "9" * 40, "\u0661"])
def test_unknown_product_is_not_indexed(client: TestClient, product: str):
    res = client.get("/", params={"product": product})
    assert res.status_code == 404
    head = _head(res.text)
    assert head["robots"] == ["noindex"]
    assert head["canonicals"] == []


def test_product_name_is_escaped_in_the_head(client: TestClient):
    name = '</title><script>alert("x")</script>'
    created = client.post(
        "/api/products",
        json={
            "name": name,
            "brand": "Test",
            "category": "GPU",
            "specs": "16GB",
            "capacity_gb": 16,
            "msrp": 100,
            "listings": [{"retailer": "Amazon", "url": "https://www.amazon.com/dp/B0TEST1234", "price": 90}],
        },
        headers=ADMIN_HEADERS,
    ).json()["product"]
    html = client.get(f"/?product={created['id']}").text
    assert "<script>alert(" not in html
    assert _head(html)["title"].startswith(name)


def test_home_answers_head_and_script_titles_match(client: TestClient):
    assert client.head("/").status_code == 200

    from app.seo import CATEGORY_PAGES, HOME_TITLE

    script = Path("static/app.js").read_text(encoding="utf-8")
    for title in [HOME_TITLE, *(page[0] for page in CATEGORY_PAGES.values())]:
        assert f'"{title}"' in script


def test_a1_write_routes_require_admin_secret_and_public_page_has_no_write_controls(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    write_calls = [
        ("POST", "/api/products", {"name": "X", "brand": "B", "category": "GPU", "specs": "S", "capacity_gb": 8, "msrp": 100, "listings": [{"retailer": "Amazon", "url": "https://www.amazon.com/dp/B0TEST", "price": 90}]}),
        ("DELETE", "/api/products/1", None),
        ("POST", "/api/products/1/price", {"retailer": "Amazon", "price": 90}),
        ("POST", "/api/refresh", None),
        ("POST", "/api/alerts/check", None),
    ]

    for method, path, body in write_calls:
        res_missing = client.request(method, path, json=body)
        assert res_missing.status_code == 401
        res_wrong = client.request(method, path, json=body, headers={"X-Admin-Secret": "wrong-secret"})
        assert res_wrong.status_code == 401

    monkeypatch.setenv("ADMIN_SECRET", "")
    for method, path, body in write_calls:
        res_unset = client.request(method, path, json=body, headers=ADMIN_HEADERS)
        assert res_unset.status_code == 401

    public_html = client.get("/").text
    assert 'id="refreshBtn"' not in public_html
    assert 'id="addProductBtn"' not in public_html
    assert 'id="addProductForm"' not in public_html
    assert 'id="checkAlertsBtn"' not in public_html
    assert client.get("/admin").status_code == 200


def test_a2_xss_escaping_and_url_scheme_validation(client: TestClient):
    payload_name = "<img src=x onerror=alert(1)>"
    res = client.post(
        "/api/products",
        json={
            "name": payload_name,
            "brand": "TestBrand",
            "category": "GPU",
            "specs": "16GB <b>Test</b>",
            "capacity_gb": 16,
            "msrp": 500,
            "listings": [{"retailer": "Amazon", "url": "https://www.amazon.com/dp/B0XSS12345", "price": 450}],
        },
        headers=ADMIN_HEADERS,
    )
    assert res.status_code == 201
    pid = res.json()["product"]["id"]

    page_html = client.get(f"/?product={pid}").text
    assert "<img src=x onerror=alert(1)>" not in page_html

    bad_scheme = client.post(
        "/api/products",
        json={
            "name": "Bad Scheme GPU",
            "brand": "Test",
            "category": "GPU",
            "specs": "8GB",
            "capacity_gb": 8,
            "msrp": 300,
            "listings": [{"retailer": "Amazon", "url": "javascript:alert(1)", "price": 250}],
        },
        headers=ADMIN_HEADERS,
    )
    assert bad_scheme.status_code == 422

    app_js = Path("static/app.js").read_text(encoding="utf-8")
    assert "function escapeHtml(" in app_js
    assert "function safeHttpUrl(" in app_js
    assert "escapeHtml(item.name)" in app_js
    assert "escapeHtml(p.name)" in app_js


def test_a3_ssrf_blocks_local_urls_and_unlisted_webhooks(client: TestClient):
    bad_product = client.post(
        "/api/products",
        json={
            "name": "SSRF Test GPU",
            "brand": "Test",
            "category": "GPU",
            "specs": "8GB",
            "capacity_gb": 8,
            "msrp": 300,
            "listings": [{"retailer": "Amazon", "url": "http://127.0.0.1/internal", "price": 250}],
        },
        headers=ADMIN_HEADERS,
    )
    assert bad_product.status_code == 422

    bad_webhook = client.post(
        "/api/alerts",
        json={
            "product_id": 1,
            "region": "US",
            "target_price": 400,
            "channel": "discord",
            "destination": "http://127.0.0.1/webhook",
        },
        headers=ALERT_HEADERS,
    )
    assert bad_webhook.status_code == 422

    unlisted_domain = client.post(
        "/api/products",
        json={
            "name": "Unlisted Domain GPU",
            "brand": "Test",
            "category": "GPU",
            "specs": "8GB",
            "capacity_gb": 8,
            "msrp": 300,
            "listings": [{"retailer": "Unknown", "url": "https://evil.example.com/item", "price": 250}],
        },
        headers=ADMIN_HEADERS,
    )
    assert unlisted_domain.status_code == 422


def test_a4_alerts_privacy_and_browser_isolation(client: TestClient):
    for ch, dest in [
        ("discord", "https://discord.com/api/webhooks/123/abc"),
        ("telegram", "123456789"),
        ("email", "user@example.com"),
    ]:
        res = client.post(
            "/api/alerts",
            json={
                "product_id": 1,
                "region": "US",
                "target_price": 500,
                "channel": ch,
                "destination": dest,
            },
            headers=ALERT_HEADERS,
        )
        assert res.status_code == 422

    browser_a = {"X-Alert-Token": "browser-a-secret"}
    browser_b = {"X-Alert-Token": "browser-b-secret"}

    created = client.post(
        "/api/alerts",
        json={
            "product_id": 1,
            "region": "US",
            "target_price": 500,
            "channel": "in_app",
            "destination": "",
        },
        headers=browser_a,
    )
    assert created.status_code == 201
    alert_obj = created.json()["alert"]
    assert "destination" not in alert_obj
    assert "owner_token" not in alert_obj

    list_a = client.get("/api/alerts", headers=browser_a).json()["alerts"]
    assert len(list_a) == 1
    assert "destination" not in list_a[0]
    assert "owner_token" not in list_a[0]

    list_b = client.get("/api/alerts", headers=browser_b).json()["alerts"]
    assert list_b == []

    del_b = client.delete(f"/api/alerts/{alert_obj['id']}", headers=browser_b)
    assert del_b.status_code == 404

    del_a = client.delete(f"/api/alerts/{alert_obj['id']}", headers=browser_a)
    assert del_a.status_code == 200


def test_admin_ip_allowlist_from_file_and_env(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ip_file = tmp_path / "admin_ips.txt"
    ip_file.write_text("# office\n203.0.113.10\n", encoding="utf-8")
    monkeypatch.setenv("ADMIN_ALLOWED_IPS_FILE", str(ip_file))
    monkeypatch.setenv("ADMIN_ALLOWED_IPS", "198.51.100.0/24")

    # Unauthorized IP is blocked from /admin and write APIs even with valid secret
    bad_headers = {**ADMIN_HEADERS, "X-Forwarded-For": "192.0.2.99"}
    assert client.get("/admin", headers=bad_headers).status_code == 403
    assert client.post("/api/refresh", headers=bad_headers).status_code == 403

    # IP listed in file is allowed
    file_ok = {**ADMIN_HEADERS, "X-Forwarded-For": "203.0.113.10"}
    assert client.get("/admin", headers=file_ok).status_code == 200

    # IP in env var CIDR is allowed (including via CF-Connecting-IP)
    env_ok = {**ADMIN_HEADERS, "CF-Connecting-IP": "198.51.100.42"}
    assert client.get("/admin", headers=env_ok).status_code == 200
    assert client.post("/api/alerts/check", headers=env_ok).status_code == 200


def test_admin_visitors_analytics(client: TestClient):
    assert client.get("/api/admin/visitors").status_code == 401

    assert client.get("/", headers={"X-Forwarded-For": "203.0.113.5", "CF-IPCountry": "IN", "User-Agent": "Mozilla/5.0"}).status_code == 200
    assert client.get("/?category=GPU", headers={"X-Forwarded-For": "203.0.113.6", "CF-IPCountry": "US", "User-Agent": "Mozilla/5.0"}).status_code == 200
    # Bot User-Agent should be excluded
    assert client.get("/", headers={"X-Forwarded-For": "203.0.113.7", "CF-IPCountry": "US", "User-Agent": "Googlebot/2.1"}).status_code == 200

    res = client.get("/api/admin/visitors", headers=ADMIN_HEADERS)
    assert res.status_code == 200
    data = res.json()
    assert data["today_views"] == 2
    assert data["today_unique"] == 2
    assert data["total_views"] == 2
    paths = {p["path"]: p["views"] for p in data["top_paths"]}
    assert paths.get("/") == 1
    assert paths.get("/?category=GPU") == 1
    countries = {c["country"]: c["views"] for c in data["top_countries"]}
    assert countries.get("IN") == 1
    assert countries.get("US") == 1


def test_visitor_ip_geolocation_fallback(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app import main as app_main

    app_main._IP_COUNTRY_CACHE.clear()

    async def fake_lookup(ip_str: str) -> str | None:
        return "DE" if ip_str == "8.8.4.4" else None

    monkeypatch.setattr(app_main, "_lookup_country_by_ip", fake_lookup)

    # First visit without CF-IPCountry triggers background lookup for 8.8.4.4
    assert client.get("/", headers={"X-Forwarded-For": "8.8.4.4", "User-Agent": "Mozilla/5.0"}).status_code == 200

    res = client.get("/api/admin/visitors", headers=ADMIN_HEADERS)
    assert res.status_code == 200
    countries = {c["country"]: c["views"] for c in res.json()["top_countries"]}
    assert countries.get("DE") == 1


def test_seo_json_ld_og_image_and_rss_feed(client: TestClient):
    home_html = client.get("/").text
    assert 'application/ld+json' in home_html
    assert 'https://schema.org' in home_html
    assert 'rel="alternate" type="application/rss+xml"' in home_html

    prod_html = client.get("/?product=1").text
    assert '"@type": "Product"' in prod_html
    assert '"@type": "Offer"' in prod_html

    rss = client.get("/deals.xml?region=IN")
    assert rss.status_code == 200
    assert rss.headers["content-type"].startswith("application/rss+xml")
    assert "<rss version=\"2.0\">" in rss.text
    assert "<item>" in rss.text


def test_expanded_us_in_eu_retailers_and_catalog(client: TestClient):
    from app import database
    from app.security import is_allowed_retailer_url

    expected_stores = {
        "US": {"Amazon", "Newegg", "Best Buy", "B&H", "Micro Center", "Walmart", "Adorama"},
        "IN": {"Amazon.in", "MDComputers", "Vedant", "PrimeABGB", "Computech Store", "EliteHubs", "PCStudio", "Flipkart"},
        "EU": {"Amazon DE", "Mindfactory", "Alternate", "Caseking", "Computeruniverse", "Proshop", "Galaxus"},
    }

    for region, stores in expected_stores.items():
        res = client.get(f"/api/products?region={region}")
        assert res.status_code == 200
        products = res.json()["products"]
        assert len(products) == 86
        for p in products[:3]:
            retailers = {r["retailer"] for r in p["retailers"]}
            assert retailers == stores
            assert all(is_allowed_retailer_url(r["url"]) for r in p["retailers"])

    all_eu = client.get("/api/products?region=EU").json()["products"]
    all_names = {p["name"] for p in all_eu}
    all_brands = {p["brand"] for p in all_eu}
    all_specs = " | ".join(p["specs"] for p in all_eu)

    # Requested brands & major hardware vendors
    for brand in ("Kingston", "Crucial", "Western Digital", "Foxin", "Samsung", "SK hynix", "Lexar", "ADATA", "Patriot", "Corsair", "G.Skill", "Seagate"):
        assert brand in all_brands

    # Multi-generation GPU coverage across NVIDIA, AMD, and Intel
    for gpu_name in (
        "NVIDIA GeForce RTX 5090 Founders Edition",
        "ZOTAC GAMING GeForce RTX 5060 Ti 16GB Twin Edge",
        "MSI GeForce RTX 3060 Ventus 2X OC",
        "NVIDIA GeForce RTX 2060 SUPER 8GB",
        "ASUS GeForce GTX 1660 SUPER 6GB",
        "Sapphire PULSE AMD Radeon RX 9070 XT",
        "ASRock AMD Radeon RX 9060 XT 16GB",
        "Gigabyte Radeon RX 7900 XT Gaming OC",
        "ASUS Dual Radeon RX 6600 8GB",
        "ASRock Intel Arc B570 Challenger OC",
        "Intel Arc A770 Limited Edition 16GB",
        "Intel Arc A750 Limited Edition 8GB",
        "ASRock Intel Arc A380 Challenger ITX 6GB",
    ):
        assert gpu_name in all_names

    # Multi-generation RAM & Storage coverage
    for token in ("DDR5", "DDR4", "DDR3", "Gen5", "Gen4", "Gen3", "SATA III", "3.5-inch Disk"):
        assert token in all_specs

    # Verify idempotent backfill when an existing DB only had the original 4 retailers per region
    with database.get_conn() as conn:
        conn.execute(
            "DELETE FROM retailer_listings WHERE retailer IN ('Micro Center', 'EliteHubs', 'Flipkart', 'Galaxus')"
        )
    database.init_db()
    for region, store in [("US", "Micro Center"), ("IN", "EliteHubs"), ("IN", "Flipkart"), ("EU", "Galaxus")]:
        detail = client.get(f"/api/products/1?region={region}&days=30").json()
        assert store in {r["retailer"] for r in detail["product"]["retailers"]}

