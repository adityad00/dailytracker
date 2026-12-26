from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_tracker.db"
    os.environ["TRACKER_DB_PATH"] = str(db_file)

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
    assert len(body["history"]["datasets"]) == 4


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
    create_res = client.post("/api/products", json=payload)
    assert create_res.status_code == 201
    created = create_res.json()["product"]
    pid = created["id"]
    assert created["best_price"] == 729.99
    assert created["best_retailer"] == "Amazon"

    # Manual price drop -> should become All-Time Low
    upd_res = client.post(
        f"/api/products/{pid}/price",
        json={"retailer": "Amazon", "price": 699.99, "in_stock": True},
    )
    assert upd_res.status_code == 200
    updated = upd_res.json()["product"]
    assert updated["best_price"] == 699.99
    assert updated["is_all_time_low"] is True

    del_res = client.delete(f"/api/products/{pid}")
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
    )
    assert create_res.status_code == 201
    alert_id = create_res.json()["alert"]["id"]

    check_res = client.post("/api/alerts/check")
    assert check_res.status_code == 200
    assert check_res.json()["count"] >= 1

    list_res = client.get("/api/alerts")
    assert list_res.status_code == 200
    assert len(list_res.json()["events"]) >= 1

    del_res = client.delete(f"/api/alerts/{alert_id}")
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
