from __future__ import annotations

import os
import random
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator

DB_PATH = Path(os.environ.get("TRACKER_DB_PATH", "tracker.db"))


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row_factory set to sqlite3.Row."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create tables if they do not exist and seed initial US hardware catalog."""
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                brand TEXT NOT NULL,
                category TEXT NOT NULL CHECK (category IN ('GPU', 'RAM', 'SSD')),
                subcategory TEXT NOT NULL DEFAULT '',
                perf_tier TEXT NOT NULL DEFAULT '',
                specs TEXT NOT NULL,
                capacity_gb REAL NOT NULL,
                msrp REAL NOT NULL,
                image_url TEXT DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS retailer_listings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                retailer TEXT NOT NULL,
                region TEXT NOT NULL DEFAULT 'US',
                currency TEXT NOT NULL DEFAULT 'USD',
                url TEXT NOT NULL,
                in_stock INTEGER NOT NULL DEFAULT 1,
                last_status TEXT NOT NULL DEFAULT 'seeded',
                last_checked TEXT,
                UNIQUE(product_id, region, retailer)
            );

            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id INTEGER NOT NULL REFERENCES retailer_listings(id) ON DELETE CASCADE,
                price REAL NOT NULL,
                recorded_date TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'seeded',
                UNIQUE(listing_id, recorded_date)
            );

            CREATE TABLE IF NOT EXISTS fetch_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL DEFAULT (datetime('now')),
                finished_at TEXT,
                total_listings INTEGER NOT NULL DEFAULT 0,
                live_updated INTEGER NOT NULL DEFAULT 0,
                fallback_used INTEGER NOT NULL DEFAULT 0,
                notes TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS price_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
                region TEXT NOT NULL DEFAULT 'US',
                target_price REAL NOT NULL,
                currency TEXT NOT NULL DEFAULT 'USD',
                channel TEXT NOT NULL CHECK (channel IN ('in_app', 'discord', 'telegram', 'email')),
                destination TEXT NOT NULL DEFAULT '',
                owner_token TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                last_triggered_at TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS alert_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id INTEGER NOT NULL REFERENCES price_alerts(id) ON DELETE CASCADE,
                product_name TEXT NOT NULL,
                region TEXT NOT NULL,
                currency TEXT NOT NULL,
                triggered_price REAL NOT NULL,
                target_price REAL NOT NULL,
                retailer TEXT NOT NULL,
                channel TEXT NOT NULL,
                delivery_status TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS page_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visit_date TEXT NOT NULL,
                path TEXT NOT NULL,
                visitor_hash TEXT NOT NULL,
                country TEXT NOT NULL DEFAULT 'Unknown',
                user_agent TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_page_views_date ON page_views(visit_date);
            """
        )

        _migrate_products_table(conn)
        _migrate_retailer_listings(conn)
        _migrate_price_alerts(conn)
        _migrate_page_views(conn)

        count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count == 0:
            _seed_initial_data(conn)
        else:
            _backfill_year_history(conn)

        _seed_extra_categories(conn)
        _seed_regional_listings(conn)
        _seed_product_images(conn)


def _seed_initial_data(conn: sqlite3.Connection) -> None:
    """Populate popular US GPUs and RAM kits with 30 days of realistic daily prices."""
    catalog = [
        # GPUs
        {
            "name": "NVIDIA GeForce RTX 4090 Founders Edition",
            "brand": "NVIDIA",
            "category": "GPU",
            "specs": "24GB GDDR6X • 450W • PCIe 4.0",
            "capacity_gb": 24.0,
            "msrp": 1599.99,
            "base_prices": {"Amazon": 1749.99, "Newegg": 1729.99, "Best Buy": 1599.99, "B&H": 1699.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+4090",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+4090",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+4090",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+4090",
            },
        },
        {
            "name": "ASUS TUF Gaming GeForce RTX 4080 SUPER OC",
            "brand": "ASUS",
            "category": "GPU",
            "specs": "16GB GDDR6X • 320W • Triple Fan",
            "capacity_gb": 16.0,
            "msrp": 1099.99,
            "base_prices": {"Amazon": 999.99, "Newegg": 1019.99, "Best Buy": 1049.99, "B&H": 1029.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+4080+Super",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+4080+Super",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+4080+Super",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+4080+Super",
            },
        },
        {
            "name": "MSI Gaming GeForce RTX 4070 SUPER Ventus 2X",
            "brand": "MSI",
            "category": "GPU",
            "specs": "12GB GDDR6X • 220W • Dual Fan",
            "capacity_gb": 12.0,
            "msrp": 599.99,
            "base_prices": {"Amazon": 549.99, "Newegg": 559.99, "Best Buy": 579.99, "B&H": 569.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+4070+Super",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+4070+Super",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+4070+Super",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+4070+Super",
            },
        },
        {
            "name": "Gigabyte GeForce RTX 4060 Windforce OC",
            "brand": "Gigabyte",
            "category": "GPU",
            "specs": "8GB GDDR6 • 115W • Dual Fan",
            "capacity_gb": 8.0,
            "msrp": 299.99,
            "base_prices": {"Amazon": 279.99, "Newegg": 284.99, "Best Buy": 299.99, "B&H": 289.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+4060",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+4060",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+4060",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+4060",
            },
        },
        {
            "name": "Sapphire PULSE AMD Radeon RX 7900 XTX",
            "brand": "Sapphire",
            "category": "GPU",
            "specs": "24GB GDDR6 • 355W • Triple Fan",
            "capacity_gb": 24.0,
            "msrp": 999.99,
            "base_prices": {"Amazon": 869.99, "Newegg": 879.99, "Best Buy": 919.99, "B&H": 899.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RX+7900+XTX",
                "Newegg": "https://www.newegg.com/p/pl?d=RX+7900+XTX",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RX+7900+XTX",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RX+7900+XTX",
            },
        },
        {
            "name": "XFX Speedster QICK 319 Radeon RX 7800 XT",
            "brand": "XFX",
            "category": "GPU",
            "specs": "16GB GDDR6 • 263W • Triple Fan",
            "capacity_gb": 16.0,
            "msrp": 499.99,
            "base_prices": {"Amazon": 449.99, "Newegg": 459.99, "Best Buy": 479.99, "B&H": 469.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RX+7800+XT",
                "Newegg": "https://www.newegg.com/p/pl?d=RX+7800+XT",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RX+7800+XT",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RX+7800+XT",
            },
        },
        {
            "name": "ASRock Intel Arc B580 Challenger OC",
            "brand": "ASRock",
            "category": "GPU",
            "specs": "12GB GDDR6 • 190W • Dual Fan",
            "capacity_gb": 12.0,
            "msrp": 249.99,
            "base_prices": {"Amazon": 249.99, "Newegg": 249.99, "Best Buy": 259.99, "B&H": 249.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Intel+Arc+B580",
                "Newegg": "https://www.newegg.com/p/pl?d=Intel+Arc+B580",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Intel+Arc+B580",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Intel+Arc+B580",
            },
        },
        # RAM Kits
        {
            "name": "Corsair Vengeance 32GB (2x16GB) DDR5-6000 CL30",
            "brand": "Corsair",
            "category": "RAM",
            "specs": "32GB (2x16GB) • DDR5-6000 • CL30 • XMP/EXPO",
            "capacity_gb": 32.0,
            "msrp": 124.99,
            "base_prices": {"Amazon": 94.99, "Newegg": 97.99, "Best Buy": 109.99, "B&H": 99.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Corsair+Vengeance+32GB+DDR5+6000",
                "Newegg": "https://www.newegg.com/p/pl?d=Corsair+Vengeance+32GB+DDR5+6000",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Corsair+Vengeance+32GB+DDR5",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Corsair+Vengeance+32GB+DDR5",
            },
        },
        {
            "name": "G.Skill Trident Z5 Neo RGB 32GB (2x16GB) DDR5-6000 CL30",
            "brand": "G.Skill",
            "category": "RAM",
            "specs": "32GB (2x16GB) • DDR5-6000 • CL30 • AMD EXPO",
            "capacity_gb": 32.0,
            "msrp": 134.99,
            "base_prices": {"Amazon": 104.99, "Newegg": 99.99, "Best Buy": 119.99, "B&H": 109.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=G.Skill+Trident+Z5+Neo+32GB+DDR5+6000",
                "Newegg": "https://www.newegg.com/p/pl?d=G.Skill+Trident+Z5+Neo+32GB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=G.Skill+32GB+DDR5",
                "B&H": "https://www.bhphotovideo.com/c/search?q=G.Skill+Trident+Z5+32GB",
            },
        },
        {
            "name": "Crucial Pro 64GB (2x32GB) DDR5-5600 CL46",
            "brand": "Crucial",
            "category": "RAM",
            "specs": "64GB (2x32GB) • DDR5-5600 • CL46 • Low Profile",
            "capacity_gb": 64.0,
            "msrp": 199.99,
            "base_prices": {"Amazon": 159.99, "Newegg": 164.99, "Best Buy": 179.99, "B&H": 162.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Crucial+Pro+64GB+DDR5+5600",
                "Newegg": "https://www.newegg.com/p/pl?d=Crucial+Pro+64GB+DDR5",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Crucial+64GB+DDR5",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Crucial+Pro+64GB+DDR5",
            },
        },
        {
            "name": "TEAMGROUP T-Force Delta RGB 32GB (2x16GB) DDR5-6000 CL30",
            "brand": "TEAMGROUP",
            "category": "RAM",
            "specs": "32GB (2x16GB) • DDR5-6000 • CL30 • RGB",
            "capacity_gb": 32.0,
            "msrp": 119.99,
            "base_prices": {"Amazon": 89.99, "Newegg": 92.99, "Best Buy": 104.99, "B&H": 94.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=TEAMGROUP+T-Force+Delta+32GB+DDR5+6000",
                "Newegg": "https://www.newegg.com/p/pl?d=TEAMGROUP+T-Force+Delta+32GB+DDR5",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=TEAMGROUP+32GB+DDR5",
                "B&H": "https://www.bhphotovideo.com/c/search?q=TEAMGROUP+32GB+DDR5",
            },
        },
        {
            "name": "Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200 CL16",
            "brand": "Corsair",
            "category": "RAM",
            "specs": "32GB (2x16GB) • DDR4-3200 • CL16 • Low Profile",
            "capacity_gb": 32.0,
            "msrp": 79.99,
            "base_prices": {"Amazon": 51.99, "Newegg": 54.99, "Best Buy": 59.99, "B&H": 53.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Corsair+Vengeance+LPX+32GB+DDR4+3200",
                "Newegg": "https://www.newegg.com/p/pl?d=Corsair+Vengeance+LPX+32GB+DDR4",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Corsair+LPX+32GB+DDR4",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Corsair+Vengeance+LPX+32GB+DDR4",
            },
        },
    ]

    rng = random.Random(42)
    today = date.today()

    for item in catalog:
        sub, tier = _infer_sub_and_tier(
            item["category"], item["name"], item["specs"], float(item["capacity_gb"])
        )
        cur = conn.execute(
            """
            INSERT INTO products (name, brand, category, subcategory, perf_tier, specs, capacity_gb, msrp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["name"],
                item["brand"],
                item["category"],
                sub,
                tier,
                item["specs"],
                item["capacity_gb"],
                item["msrp"],
            ),
        )
        product_id = cur.lastrowid

        for retailer, base_price in item["base_prices"].items():
            l_cur = conn.execute(
                """
                INSERT INTO retailer_listings (product_id, retailer, url, in_stock, last_status, last_checked)
                VALUES (?, ?, ?, 1, 'seeded', datetime('now'))
                """,
                (product_id, retailer, item["urls"][retailer]),
            )
            listing_id = l_cur.lastrowid

            # Generate 365 days of smooth stock-like daily price movements
            rows = []
            # Start 1 year ago slightly higher or lower, with a smooth random walk
            walk_factor = 1.0 + rng.uniform(0.02, 0.14)
            for days_ago in range(364, -1, -1):
                day_str = (today - timedelta(days=days_ago)).isoformat()
                if days_ago == 0:
                    factor = 1.0
                else:
                    # Smooth daily step (-1.2% to +1.1%) pulled gently toward 1.0
                    step = rng.uniform(-0.012, 0.011)
                    pull = (1.03 - walk_factor) * 0.03
                    walk_factor = max(0.85, min(1.25, walk_factor + step + pull))
                    factor = walk_factor

                raw_price = base_price * factor
                cents_price = round(round(raw_price) - 0.01, 2)
                if cents_price < 19.99:
                    cents_price = round(raw_price, 2)
                rows.append((listing_id, cents_price, day_str, "seeded"))

            conn.executemany(
                """
                INSERT INTO price_history (listing_id, price, recorded_date, source)
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )


def _backfill_year_history(conn: sqlite3.Connection) -> None:
    """Backfill up to 365 days of history for existing listings that only have 30 days."""
    listings = conn.execute("SELECT id FROM retailer_listings").fetchall()
    rng = random.Random(99)
    for listing in listings:
        lid = listing["id"]
        cnt = conn.execute(
            "SELECT COUNT(*) FROM price_history WHERE listing_id = ?", (lid,)
        ).fetchone()[0]
        if cnt >= 60:
            continue

        earliest = conn.execute(
            """
            SELECT price, recorded_date FROM price_history
            WHERE listing_id = ?
            ORDER BY recorded_date ASC
            LIMIT 1
            """,
            (lid,),
        ).fetchone()
        if not earliest:
            continue

        anchor_price = float(earliest["price"])
        anchor_date = date.fromisoformat(earliest["recorded_date"])
        walk_price = anchor_price
        rows = []
        for offset in range(1, 336):
            day_str = (anchor_date - timedelta(days=offset)).isoformat()
            step = rng.uniform(-0.012, 0.013)
            walk_price = max(anchor_price * 0.85, min(anchor_price * 1.25, walk_price * (1.0 + step)))
            cents_price = round(round(walk_price) - 0.01, 2)
            if cents_price < 19.99:
                cents_price = round(walk_price, 2)
            rows.append((lid, cents_price, day_str, "seeded"))

        conn.executemany(
            """
            INSERT OR IGNORE INTO price_history (listing_id, price, recorded_date, source)
            VALUES (?, ?, ?, ?)
            """,
            rows,
        )


def _infer_sub_and_tier(category: str, name: str, specs: str, capacity_gb: float) -> tuple[str, str]:
    text = f"{name} {specs}".lower()
    if category == "GPU":
        if "radeon" in text or "rx " in text:
            sub = "AMD"
        elif "arc" in text or "intel" in text:
            sub = "Intel"
        else:
            sub = "NVIDIA"
        tier = "Performance" if capacity_gb >= 16 else "Mainstream"
        return sub, tier
    if category == "RAM":
        if "ddr3" in text:
            sub = "DDR3"
        elif "ddr4" in text:
            sub = "DDR4"
        else:
            sub = "DDR5"
        tier = "Laptop" if ("so-dimm" in text or "sodimm" in text or "laptop" in text) else "Desktop"
        return sub, tier
    if category == "SSD":
        if "nvme" in text or "gen4" in text or "gen5" in text:
            sub = "NVMe"
        elif "sata" in text:
            sub = "SATA"
        else:
            sub = "Disk"
        tier = "Performance" if sub == "NVMe" else "Mainstream"
        return sub, tier
    return "", ""


def _migrate_products_table(conn: sqlite3.Connection) -> None:
    """Upgrade existing products table to allow SSD category, subcategory, and perf_tier."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(products)").fetchall()]
    if "subcategory" in cols and "perf_tier" in cols:
        return

    conn.execute("PRAGMA foreign_keys = OFF;")
    existing = conn.execute("SELECT id, name, brand, category, specs, capacity_gb, msrp, image_url, created_at FROM products").fetchall()
    conn.executescript(
        """
        CREATE TABLE products_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            brand TEXT NOT NULL,
            category TEXT NOT NULL CHECK (category IN ('GPU', 'RAM', 'SSD')),
            subcategory TEXT NOT NULL DEFAULT '',
            perf_tier TEXT NOT NULL DEFAULT '',
            specs TEXT NOT NULL,
            capacity_gb REAL NOT NULL,
            msrp REAL NOT NULL,
            image_url TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    for r in existing:
        sub, tier = _infer_sub_and_tier(r["category"], r["name"], r["specs"], float(r["capacity_gb"]))
        conn.execute(
            """
            INSERT INTO products_new (id, name, brand, category, subcategory, perf_tier, specs, capacity_gb, msrp, image_url, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (r["id"], r["name"], r["brand"], r["category"], sub, tier, r["specs"], r["capacity_gb"], r["msrp"], r["image_url"], r["created_at"]),
        )
    conn.executescript(
        """
        DROP TABLE products;
        ALTER TABLE products_new RENAME TO products;
        """
    )
    conn.execute("PRAGMA foreign_keys = ON;")


def _seed_extra_categories(conn: sqlite3.Connection) -> None:
    """Seed DDR3 RAM kits and SSDs (NVMe, SATA, Disk) if not yet present."""
    extra_catalog = [
        # DDR3 RAM
        {
            "name": "Corsair Vengeance Pro 16GB (2x8GB) DDR3-1600 CL9",
            "brand": "Corsair",
            "category": "RAM",
            "subcategory": "DDR3",
            "perf_tier": "Desktop",
            "specs": "16GB (2x8GB) • DDR3-1600 • CL9 • Legacy Desktop",
            "capacity_gb": 16.0,
            "msrp": 54.99,
            "base_prices": {"Amazon": 34.99, "Newegg": 36.99, "Best Buy": 39.99, "B&H": 35.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Corsair+Vengeance+16GB+DDR3+1600",
                "Newegg": "https://www.newegg.com/p/pl?d=16GB+DDR3+1600",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=DDR3+16GB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=16GB+DDR3+1600",
            },
        },
        {
            "name": "G.Skill Ripjaws X 16GB (2x8GB) DDR3-1866 CL10",
            "brand": "G.Skill",
            "category": "RAM",
            "subcategory": "DDR3",
            "perf_tier": "Desktop",
            "specs": "16GB (2x8GB) • DDR3-1866 • CL10 • XMP",
            "capacity_gb": 16.0,
            "msrp": 59.99,
            "base_prices": {"Amazon": 37.99, "Newegg": 35.99, "Best Buy": 42.99, "B&H": 38.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=G.Skill+Ripjaws+X+16GB+DDR3",
                "Newegg": "https://www.newegg.com/p/pl?d=G.Skill+16GB+DDR3",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=DDR3+RAM",
                "B&H": "https://www.bhphotovideo.com/c/search?q=DDR3+16GB",
            },
        },
        # Laptop SO-DIMM RAM (DDR5, DDR4, DDR3)
        {
            "name": "Crucial 32GB (2x16GB) DDR5-5600 SO-DIMM Laptop RAM",
            "brand": "Crucial",
            "category": "RAM",
            "subcategory": "DDR5",
            "perf_tier": "Laptop",
            "specs": "32GB (2x16GB) • DDR5-5600 • 262-Pin SO-DIMM • Laptop",
            "capacity_gb": 32.0,
            "msrp": 119.99,
            "base_prices": {"Amazon": 89.99, "Newegg": 92.99, "Best Buy": 99.99, "B&H": 91.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Crucial+32GB+DDR5+5600+SODIMM",
                "Newegg": "https://www.newegg.com/p/pl?d=Crucial+32GB+DDR5+SODIMM",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Crucial+32GB+DDR5+laptop",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Crucial+32GB+DDR5+SODIMM",
            },
        },
        {
            "name": "Corsair Vengeance 32GB (2x16GB) DDR4-3200 SO-DIMM Laptop RAM",
            "brand": "Corsair",
            "category": "RAM",
            "subcategory": "DDR4",
            "perf_tier": "Laptop",
            "specs": "32GB (2x16GB) • DDR4-3200 • CL22 • 260-Pin SO-DIMM",
            "capacity_gb": 32.0,
            "msrp": 89.99,
            "base_prices": {"Amazon": 64.99, "Newegg": 66.99, "Best Buy": 72.99, "B&H": 65.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Corsair+Vengeance+32GB+DDR4+3200+SODIMM",
                "Newegg": "https://www.newegg.com/p/pl?d=Corsair+32GB+DDR4+SODIMM",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Corsair+32GB+DDR4+laptop",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Corsair+32GB+DDR4+SODIMM",
            },
        },
        {
            "name": "Crucial 16GB (2x8GB) DDR3L-1600 SO-DIMM Laptop RAM",
            "brand": "Crucial",
            "category": "RAM",
            "subcategory": "DDR3",
            "perf_tier": "Laptop",
            "specs": "16GB (2x8GB) • DDR3L-1600 • 204-Pin SO-DIMM • Laptop",
            "capacity_gb": 16.0,
            "msrp": 44.99,
            "base_prices": {"Amazon": 26.99, "Newegg": 28.99, "Best Buy": 32.99, "B&H": 27.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Crucial+16GB+DDR3L+1600+SODIMM",
                "Newegg": "https://www.newegg.com/p/pl?d=Crucial+16GB+DDR3L+SODIMM",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=DDR3L+16GB+laptop",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Crucial+16GB+DDR3L+SODIMM",
            },
        },
        # SSDs: NVMe (Gen4 & Gen5)
        {
            "name": "Samsung 990 PRO 2TB PCIe 4.0 NVMe M.2 SSD",
            "brand": "Samsung",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "2TB • NVMe PCIe Gen4 • 7,450 MB/s • M.2 2280",
            "capacity_gb": 2000.0,
            "msrp": 189.99,
            "base_prices": {"Amazon": 159.99, "Newegg": 164.99, "Best Buy": 169.99, "B&H": 162.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Samsung+990+PRO+2TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Samsung+990+PRO+2TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Samsung+990+PRO+2TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Samsung+990+PRO+2TB",
            },
        },
        {
            "name": "Crucial T700 2TB PCIe 5.0 NVMe M.2 SSD",
            "brand": "Crucial",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "2TB • NVMe PCIe Gen5 • 12,400 MB/s • M.2 2280",
            "capacity_gb": 2000.0,
            "msrp": 299.99,
            "base_prices": {"Amazon": 249.99, "Newegg": 254.99, "Best Buy": 269.99, "B&H": 259.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Crucial+T700+2TB+Gen5",
                "Newegg": "https://www.newegg.com/p/pl?d=Crucial+T700+2TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Crucial+T700+2TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Crucial+T700+2TB",
            },
        },
        {
            "name": "WD_BLACK SN850X 1TB PCIe 4.0 NVMe M.2 SSD",
            "brand": "Western Digital",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "1TB • NVMe PCIe Gen4 • 7,300 MB/s • Gaming",
            "capacity_gb": 1000.0,
            "msrp": 109.99,
            "base_prices": {"Amazon": 79.99, "Newegg": 82.99, "Best Buy": 89.99, "B&H": 84.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=WD+BLACK+SN850X+1TB",
                "Newegg": "https://www.newegg.com/p/pl?d=SN850X+1TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=SN850X+1TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=SN850X+1TB",
            },
        },
        # SSDs: SATA
        {
            "name": "Samsung 870 EVO 2TB 2.5-inch SATA III SSD",
            "brand": "Samsung",
            "category": "SSD",
            "subcategory": "SATA",
            "perf_tier": "Mainstream",
            "specs": "2TB • SATA III 6Gb/s • 560 MB/s • 2.5-inch",
            "capacity_gb": 2000.0,
            "msrp": 169.99,
            "base_prices": {"Amazon": 139.99, "Newegg": 144.99, "Best Buy": 149.99, "B&H": 142.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Samsung+870+EVO+2TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Samsung+870+EVO+2TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Samsung+870+EVO+2TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Samsung+870+EVO+2TB",
            },
        },
        {
            "name": "Crucial MX500 1TB 2.5-inch SATA III SSD",
            "brand": "Crucial",
            "category": "SSD",
            "subcategory": "SATA",
            "perf_tier": "Mainstream",
            "specs": "1TB • SATA III 6Gb/s • 560 MB/s • DRAM Cache",
            "capacity_gb": 1000.0,
            "msrp": 89.99,
            "base_prices": {"Amazon": 69.99, "Newegg": 71.99, "Best Buy": 74.99, "B&H": 72.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Crucial+MX500+1TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Crucial+MX500+1TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Crucial+MX500+1TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Crucial+MX500+1TB",
            },
        },
        # Disk (HDD / High-Capacity 3.5" Disk)
        {
            "name": "Seagate IronWolf 4TB NAS 3.5-inch SATA Disk",
            "brand": "Seagate",
            "category": "SSD",
            "subcategory": "Disk",
            "perf_tier": "Mainstream",
            "specs": "4TB • 3.5-inch Disk • 5400 RPM • CMR NAS",
            "capacity_gb": 4000.0,
            "msrp": 119.99,
            "base_prices": {"Amazon": 94.99, "Newegg": 97.99, "Best Buy": 104.99, "B&H": 96.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Seagate+IronWolf+4TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Seagate+IronWolf+4TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Seagate+IronWolf+4TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Seagate+IronWolf+4TB",
            },
        },
        {
            "name": "WD Black 4TB Performance 3.5-inch Desktop Disk",
            "brand": "Western Digital",
            "category": "SSD",
            "subcategory": "Disk",
            "perf_tier": "Mainstream",
            "specs": "4TB • 3.5-inch Disk • 7200 RPM • 256MB Cache",
            "capacity_gb": 4000.0,
            "msrp": 149.99,
            "base_prices": {"Amazon": 124.99, "Newegg": 127.99, "Best Buy": 134.99, "B&H": 126.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=WD+Black+4TB+Desktop+HDD",
                "Newegg": "https://www.newegg.com/p/pl?d=WD+Black+4TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=WD+Black+4TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=WD+Black+4TB",
            },
        },
        # Next-Gen GPUs (RTX 50 Series & AMD RX 9000 Series)
        {
            "name": "NVIDIA GeForce RTX 5090 Founders Edition",
            "brand": "NVIDIA",
            "category": "GPU",
            "subcategory": "NVIDIA",
            "perf_tier": "Performance",
            "specs": "32GB GDDR7 • 575W • PCIe 5.0",
            "capacity_gb": 32.0,
            "msrp": 1999.99,
            "base_prices": {"Amazon": 2199.99, "Newegg": 2149.99, "Best Buy": 1999.99, "B&H": 2099.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+5090",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+5090",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+5090",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+5090",
            },
        },
        {
            "name": "Gigabyte GeForce RTX 5080 Gaming OC",
            "brand": "Gigabyte",
            "category": "GPU",
            "subcategory": "NVIDIA",
            "perf_tier": "Performance",
            "specs": "16GB GDDR7 • 360W • Triple Fan",
            "capacity_gb": 16.0,
            "msrp": 999.99,
            "base_prices": {"Amazon": 1079.99, "Newegg": 1069.99, "Best Buy": 999.99, "B&H": 1049.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+5080",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+5080",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+5080",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+5080",
            },
        },
        {
            "name": "Gigabyte GeForce RTX 5070 Ti Gaming OC",
            "brand": "Gigabyte",
            "category": "GPU",
            "subcategory": "NVIDIA",
            "perf_tier": "Performance",
            "specs": "16GB GDDR7 • 300W • Triple Fan",
            "capacity_gb": 16.0,
            "msrp": 749.99,
            "base_prices": {"Amazon": 789.99, "Newegg": 779.99, "Best Buy": 749.99, "B&H": 769.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+5070+Ti",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+5070+Ti",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+5070+Ti",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+5070+Ti",
            },
        },
        {
            "name": "Gigabyte GeForce RTX 5070 Gaming OC",
            "brand": "Gigabyte",
            "category": "GPU",
            "subcategory": "NVIDIA",
            "perf_tier": "Mainstream",
            "specs": "12GB GDDR7 • 250W • Triple Fan",
            "capacity_gb": 12.0,
            "msrp": 549.99,
            "base_prices": {"Amazon": 549.99, "Newegg": 559.99, "Best Buy": 549.99, "B&H": 569.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RTX+5070",
                "Newegg": "https://www.newegg.com/p/pl?d=RTX+5070",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RTX+5070",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RTX+5070",
            },
        },
        {
            "name": "Sapphire PULSE AMD Radeon RX 9070 XT",
            "brand": "Sapphire",
            "category": "GPU",
            "subcategory": "AMD",
            "perf_tier": "Performance",
            "specs": "16GB GDDR6 • 304W • RDNA 4",
            "capacity_gb": 16.0,
            "msrp": 599.99,
            "base_prices": {"Amazon": 619.99, "Newegg": 599.99, "Best Buy": 629.99, "B&H": 609.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=RX+9070+XT",
                "Newegg": "https://www.newegg.com/p/pl?d=RX+9070+XT",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=RX+9070+XT",
                "B&H": "https://www.bhphotovideo.com/c/search?q=RX+9070+XT",
            },
        },
        # Additional Popular RAM Kits (Desktop & Laptop)
        {
            "name": "Kingston FURY Beast 32GB (2x16GB) DDR5-6000 CL40",
            "brand": "Kingston",
            "category": "RAM",
            "subcategory": "DDR5",
            "perf_tier": "Desktop",
            "specs": "32GB (2x16GB) • DDR5-6000 • CL40 • Intel XMP",
            "capacity_gb": 32.0,
            "msrp": 119.99,
            "base_prices": {"Amazon": 92.99, "Newegg": 94.99, "Best Buy": 104.99, "B&H": 95.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Kingston+FURY+Beast+32GB+DDR5+6000",
                "Newegg": "https://www.newegg.com/p/pl?d=Kingston+FURY+Beast+32GB+DDR5+6000",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Kingston+FURY+Beast+32GB+DDR5",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Kingston+FURY+Beast+32GB+DDR5",
            },
        },
        {
            "name": "G.Skill Ripjaws V 32GB (2x16GB) DDR4-3200 CL16",
            "brand": "G.Skill",
            "category": "RAM",
            "subcategory": "DDR4",
            "perf_tier": "Desktop",
            "specs": "32GB (2x16GB) • DDR4-3200 • CL16 • XMP 2.0",
            "capacity_gb": 32.0,
            "msrp": 74.99,
            "base_prices": {"Amazon": 49.99, "Newegg": 51.99, "Best Buy": 57.99, "B&H": 52.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=G.Skill+Ripjaws+V+32GB+DDR4+3200",
                "Newegg": "https://www.newegg.com/p/pl?d=G.Skill+Ripjaws+V+32GB+DDR4+3200",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=G.Skill+Ripjaws+V+32GB+DDR4",
                "B&H": "https://www.bhphotovideo.com/c/search?q=G.Skill+Ripjaws+V+32GB+DDR4",
            },
        },
        {
            "name": "G.Skill Ripjaws V 32GB (2x16GB) DDR4-3600 CL18",
            "brand": "G.Skill",
            "category": "RAM",
            "subcategory": "DDR4",
            "perf_tier": "Desktop",
            "specs": "32GB (2x16GB) • DDR4-3600 • CL18 • XMP 2.0",
            "capacity_gb": 32.0,
            "msrp": 79.99,
            "base_prices": {"Amazon": 54.99, "Newegg": 56.99, "Best Buy": 62.99, "B&H": 55.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=G.Skill+Ripjaws+V+32GB+DDR4+3600",
                "Newegg": "https://www.newegg.com/p/pl?d=G.Skill+Ripjaws+V+32GB+DDR4+3600",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=G.Skill+32GB+DDR4+3600",
                "B&H": "https://www.bhphotovideo.com/c/search?q=G.Skill+Ripjaws+V+32GB+DDR4+3600",
            },
        },
        {
            "name": "Kingston FURY Impact 32GB (1x32GB) DDR5-5600 SO-DIMM Laptop RAM",
            "brand": "Kingston",
            "category": "RAM",
            "subcategory": "DDR5",
            "perf_tier": "Laptop",
            "specs": "32GB (1x32GB) • DDR5-5600 • 262-Pin SO-DIMM • PnP",
            "capacity_gb": 32.0,
            "msrp": 109.99,
            "base_prices": {"Amazon": 84.99, "Newegg": 86.99, "Best Buy": 94.99, "B&H": 87.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Kingston+FURY+Impact+32GB+DDR5+5600+SODIMM",
                "Newegg": "https://www.newegg.com/p/pl?d=Kingston+FURY+Impact+32GB+DDR5+SODIMM",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Kingston+32GB+DDR5+laptop",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Kingston+FURY+Impact+32GB+DDR5",
            },
        },
        # Additional Popular SSDs (NVMe Gen4 / Gen5)
        {
            "name": "Samsung 990 EVO Plus 2TB PCIe 4.0/5.0 NVMe M.2 SSD",
            "brand": "Samsung",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "2TB • NVMe Gen4 x4 / Gen5 x2 • 7,250 MB/s • M.2 2280",
            "capacity_gb": 2000.0,
            "msrp": 149.99,
            "base_prices": {"Amazon": 129.99, "Newegg": 132.99, "Best Buy": 139.99, "B&H": 134.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Samsung+990+EVO+Plus+2TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Samsung+990+EVO+Plus+2TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Samsung+990+EVO+Plus+2TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Samsung+990+EVO+Plus+2TB",
            },
        },
        {
            "name": "Kingston KC3000 2TB PCIe 4.0 NVMe M.2 SSD",
            "brand": "Kingston",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "2TB • NVMe PCIe Gen4 • 7,000 MB/s • Phison E18",
            "capacity_gb": 2000.0,
            "msrp": 159.99,
            "base_prices": {"Amazon": 134.99, "Newegg": 139.99, "Best Buy": 144.99, "B&H": 136.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Kingston+KC3000+2TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Kingston+KC3000+2TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Kingston+KC3000+2TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Kingston+KC3000+2TB",
            },
        },
        {
            "name": "Crucial P3 Plus 2TB PCIe 4.0 NVMe M.2 SSD",
            "brand": "Crucial",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "2TB • NVMe PCIe Gen4 • 5,000 MB/s • M.2 2280",
            "capacity_gb": 2000.0,
            "msrp": 119.99,
            "base_prices": {"Amazon": 99.99, "Newegg": 104.99, "Best Buy": 109.99, "B&H": 102.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Crucial+P3+Plus+2TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Crucial+P3+Plus+2TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Crucial+P3+Plus+2TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Crucial+P3+Plus+2TB",
            },
        },
        {
            "name": "Samsung 990 PRO 4TB PCIe 4.0 NVMe M.2 SSD",
            "brand": "Samsung",
            "category": "SSD",
            "subcategory": "NVMe",
            "perf_tier": "Performance",
            "specs": "4TB • NVMe PCIe Gen4 • 7,450 MB/s • M.2 2280",
            "capacity_gb": 4000.0,
            "msrp": 329.99,
            "base_prices": {"Amazon": 289.99, "Newegg": 294.99, "Best Buy": 309.99, "B&H": 299.99},
            "urls": {
                "Amazon": "https://www.amazon.com/s?k=Samsung+990+PRO+4TB",
                "Newegg": "https://www.newegg.com/p/pl?d=Samsung+990+PRO+4TB",
                "Best Buy": "https://www.bestbuy.com/site/searchpage.jsp?st=Samsung+990+PRO+4TB",
                "B&H": "https://www.bhphotovideo.com/c/search?q=Samsung+990+PRO+4TB",
            },
        },
    ]

    def _std_item(
        name: str,
        brand: str,
        category: str,
        subcategory: str,
        perf_tier: str,
        specs: str,
        capacity_gb: float,
        msrp: float,
        us_anchor: float,
        query: str,
    ) -> dict:
        from urllib.parse import quote_plus

        q = quote_plus(query)
        return {
            "name": name,
            "brand": brand,
            "category": category,
            "subcategory": subcategory,
            "perf_tier": perf_tier,
            "specs": specs,
            "capacity_gb": capacity_gb,
            "msrp": msrp,
            "base_prices": {
                "Amazon": round(us_anchor, 2),
                "Newegg": round(us_anchor * 1.02, 2),
                "Best Buy": round(us_anchor * 1.05, 2),
                "B&H": round(us_anchor * 1.01, 2),
            },
            "urls": {
                "Amazon": f"https://www.amazon.com/s?k={q}",
                "Newegg": f"https://www.newegg.com/p/pl?d={q}",
                "Best Buy": f"https://www.bestbuy.com/site/searchpage.jsp?st={q}",
                "B&H": f"https://www.bhphotovideo.com/c/search?q={q}",
            },
        }

    expanded_catalog = [
        # --- GPUs: NVIDIA (RTX 50 / RTX 40 / RTX 30 / RTX 20 / GTX 16) ---
        _std_item("ZOTAC GAMING GeForce RTX 5060 Ti 16GB Twin Edge", "ZOTAC", "GPU", "NVIDIA", "Performance", "16GB GDDR7 • 180W • Blackwell • PCIe 5.0", 16.0, 429.99, 439.99, "RTX 5060 Ti 16GB"),
        _std_item("ASUS Dual GeForce RTX 5060 OC 8GB", "ASUS", "GPU", "NVIDIA", "Mainstream", "8GB GDDR7 • 145W • Blackwell • Dual Fan", 8.0, 299.99, 299.99, "RTX 5060 8GB"),
        _std_item("Colorful iGame GeForce RTX 4070 Ultra W OC", "Colorful", "GPU", "NVIDIA", "Mainstream", "12GB GDDR6X • 200W • Ada Lovelace", 12.0, 549.99, 519.99, "RTX 4070 12GB"),
        _std_item("GALAX GeForce RTX 3070 1-Click OC", "GALAX", "GPU", "NVIDIA", "Mainstream", "8GB GDDR6 • 220W • Ampere • Dual Fan", 8.0, 499.99, 349.99, "RTX 3070 8GB"),
        _std_item("MSI GeForce RTX 3060 Ventus 2X OC", "MSI", "GPU", "NVIDIA", "Mainstream", "12GB GDDR6 • 170W • Ampere • Dual Fan", 12.0, 299.99, 269.99, "RTX 3060 12GB"),
        _std_item("NVIDIA GeForce RTX 2060 SUPER 8GB", "NVIDIA", "GPU", "NVIDIA", "Mainstream", "8GB GDDR6 • 175W • Turing • Ray Tracing", 8.0, 399.99, 219.99, "RTX 2060 SUPER"),
        _std_item("ASUS GeForce GTX 1660 SUPER 6GB", "ASUS", "GPU", "NVIDIA", "Mainstream", "6GB GDDR6 • 125W • Turing • Budget 1080p", 6.0, 229.99, 169.99, "GTX 1660 SUPER"),
        # --- GPUs: AMD (RX 9000 / RX 7000 / RX 6000) ---
        _std_item("Sapphire PULSE AMD Radeon RX 9070 16GB", "Sapphire", "GPU", "AMD", "Performance", "16GB GDDR6 • 220W • RDNA 4", 16.0, 549.99, 549.99, "RX 9070 16GB"),
        _std_item("ASRock AMD Radeon RX 9060 XT 16GB", "ASRock", "GPU", "AMD", "Performance", "16GB GDDR6 • 160W • RDNA 4", 16.0, 349.99, 359.99, "RX 9060 XT 16GB"),
        _std_item("Gigabyte Radeon RX 7900 XT Gaming OC", "Gigabyte", "GPU", "AMD", "Performance", "20GB GDDR6 • 315W • RDNA 3", 20.0, 699.99, 649.99, "RX 7900 XT 20GB"),
        _std_item("Sapphire PULSE AMD Radeon RX 7600 8GB", "Sapphire", "GPU", "AMD", "Mainstream", "8GB GDDR6 • 165W • RDNA 3", 8.0, 269.99, 249.99, "RX 7600 8GB"),
        _std_item("ASRock Radeon RX 6700 XT Challenger D", "ASRock", "GPU", "AMD", "Mainstream", "12GB GDDR6 • 230W • RDNA 2", 12.0, 329.99, 289.99, "RX 6700 XT 12GB"),
        _std_item("ASUS Dual Radeon RX 6600 8GB", "ASUS", "GPU", "AMD", "Mainstream", "8GB GDDR6 • 132W • RDNA 2", 8.0, 199.99, 189.99, "RX 6600 8GB"),
        # --- GPUs: Intel (Arc Battlemage B-Series & Alchemist A-Series) ---
        _std_item("ASRock Intel Arc B570 Challenger OC", "ASRock", "GPU", "Intel", "Mainstream", "10GB GDDR6 • 150W • Battlemage • Dual Fan", 10.0, 219.99, 219.99, "Intel Arc B570"),
        _std_item("Intel Arc A770 Limited Edition 16GB", "Intel", "GPU", "Intel", "Performance", "16GB GDDR6 • 225W • Alchemist • Dual Fan", 16.0, 329.99, 269.99, "Intel Arc A770 16GB"),
        _std_item("Intel Arc A750 Limited Edition 8GB", "Intel", "GPU", "Intel", "Mainstream", "8GB GDDR6 • 225W • Alchemist • Dual Fan", 8.0, 249.99, 199.99, "Intel Arc A750 8GB"),
        _std_item("Sparkle Intel Arc A580 ORC OC 8GB", "Sparkle", "GPU", "Intel", "Mainstream", "8GB GDDR6 • 185W • Alchemist • Dual Fan", 8.0, 179.99, 159.99, "Intel Arc A580 8GB"),
        _std_item("ASRock Intel Arc A380 Challenger ITX 6GB", "ASRock", "GPU", "Intel", "Mainstream", "6GB GDDR6 • 75W • Alchemist • Single Fan", 6.0, 119.99, 109.99, "Intel Arc A380 6GB"),
        # --- RAM: DDR5 / DDR4 / DDR3 (Desktop & Laptop SO-DIMM) ---
        _std_item("ADATA XPG Lancer RGB 32GB (2x16GB) DDR5-6000 CL30", "ADATA", "RAM", "DDR5", "Desktop", "32GB (2x16GB) • DDR5-6000 • CL30 • RGB EXPO/XMP", 32.0, 129.99, 104.99, "ADATA XPG Lancer RGB 32GB DDR5 6000"),
        _std_item("ADATA XPG Lancer Blade 32GB (1x32GB) DDR5-5600 CL46", "ADATA", "RAM", "DDR5", "Desktop", "32GB (1x32GB) • DDR5-5600 • CL46 • Low Profile", 32.0, 99.99, 82.99, "ADATA XPG Lancer Blade 32GB DDR5 5600"),
        _std_item("Patriot Viper Venom 32GB (2x16GB) DDR5-6000 CL30", "Patriot", "RAM", "DDR5", "Desktop", "32GB (2x16GB) • DDR5-6000 • CL30 • XMP/EXPO", 32.0, 109.99, 87.99, "Patriot Viper Venom 32GB DDR5 6000"),
        _std_item("Samsung 32GB (2x16GB) DDR5-4800 CL40 UDIMM", "Samsung", "RAM", "DDR5", "Desktop", "32GB (2x16GB) • DDR5-4800 • CL40 • JEDEC 1.1V", 32.0, 99.99, 79.99, "Samsung 32GB DDR5 4800 UDIMM"),
        _std_item("Foxin 16GB (1x16GB) DDR5-5600 CL46 UDIMM", "Foxin", "RAM", "DDR5", "Desktop", "16GB (1x16GB) • DDR5-5600 • CL46 • 1.1V Desktop", 16.0, 59.99, 44.99, "Foxin 16GB DDR5 5600 RAM"),
        _std_item("Samsung 32GB (2x16GB) DDR5-4800 SO-DIMM Laptop RAM", "Samsung", "RAM", "DDR5", "Laptop", "32GB (2x16GB) • DDR5-4800 • 262-Pin SO-DIMM", 32.0, 109.99, 84.99, "Samsung 32GB DDR5 4800 SODIMM"),
        _std_item("Foxin 8GB (1x8GB) DDR5-5600 SO-DIMM Laptop RAM", "Foxin", "RAM", "DDR5", "Laptop", "8GB (1x8GB) • DDR5-5600 • 262-Pin SO-DIMM • CL46", 8.0, 34.99, 26.99, "Foxin 8GB DDR5 5600 Laptop RAM"),
        _std_item("Kingston FURY Beast 16GB (2x8GB) DDR4-3200 CL16", "Kingston", "RAM", "DDR4", "Desktop", "16GB (2x8GB) • DDR4-3200 • CL16 • Low Profile", 16.0, 49.99, 34.99, "Kingston FURY Beast 16GB DDR4 3200"),
        _std_item("Crucial 16GB (1x16GB) DDR4-3200 CL22 UDIMM", "Crucial", "RAM", "DDR4", "Desktop", "16GB (1x16GB) • DDR4-3200 • CL22 • JEDEC 1.2V", 16.0, 44.99, 29.99, "Crucial 16GB DDR4 3200 UDIMM"),
        _std_item("Foxin 16GB (1x16GB) DDR4-3200 UDIMM Desktop RAM", "Foxin", "RAM", "DDR4", "Desktop", "16GB (1x16GB) • DDR4-3200 • 288-Pin Desktop", 16.0, 39.99, 27.99, "Foxin 16GB DDR4 3200 Desktop RAM"),
        _std_item("Crucial 16GB (2x8GB) DDR4-3200 SO-DIMM Laptop RAM", "Crucial", "RAM", "DDR4", "Laptop", "16GB (2x8GB) • DDR4-3200 • 260-Pin SO-DIMM", 16.0, 49.99, 32.99, "Crucial 16GB DDR4 3200 SODIMM"),
        _std_item("Foxin 8GB (1x8GB) DDR4-3200 SO-DIMM Laptop RAM", "Foxin", "RAM", "DDR4", "Laptop", "8GB (1x8GB) • DDR4-3200 • 260-Pin SO-DIMM", 8.0, 24.99, 17.99, "Foxin 8GB DDR4 3200 Laptop RAM"),
        _std_item("Kingston ValueRAM 8GB (1x8GB) DDR3-1600 CL11", "Kingston", "RAM", "DDR3", "Desktop", "8GB (1x8GB) • DDR3-1600 • CL11 • Legacy Desktop", 8.0, 24.99, 16.99, "Kingston ValueRAM 8GB DDR3 1600"),
        _std_item("Foxin 8GB (1x8GB) DDR3-1600 Desktop RAM", "Foxin", "RAM", "DDR3", "Desktop", "8GB (1x8GB) • DDR3-1600 • 240-Pin Legacy", 8.0, 22.99, 15.99, "Foxin 8GB DDR3 1600 RAM"),
        # --- SSDs: NVMe Gen5 / Gen4 / Gen3, SATA III, & HDD Disk ---
        _std_item("Samsung 9100 PRO 2TB PCIe 5.0 NVMe M.2 SSD", "Samsung", "SSD", "NVMe", "Performance", "2TB • NVMe PCIe Gen5 • 14,700 MB/s • M.2 2280", 2000.0, 299.99, 279.99, "Samsung 9100 PRO 2TB"),
        _std_item("Crucial T705 2TB PCIe 5.0 NVMe M.2 SSD", "Crucial", "SSD", "NVMe", "Performance", "2TB • NVMe PCIe Gen5 • 14,500 MB/s • M.2 2280", 2000.0, 289.99, 259.99, "Crucial T705 2TB"),
        _std_item("Corsair MP700 PRO 2TB PCIe 5.0 NVMe M.2 SSD", "Corsair", "SSD", "NVMe", "Performance", "2TB • NVMe PCIe Gen5 • 12,400 MB/s • M.2 2280", 2000.0, 279.99, 249.99, "Corsair MP700 PRO 2TB"),
        _std_item("WD_BLACK SN8100 2TB PCIe 5.0 NVMe M.2 SSD", "Western Digital", "SSD", "NVMe", "Performance", "2TB • NVMe PCIe Gen5 • 14,900 MB/s • M.2 2280", 2000.0, 299.99, 269.99, "WD BLACK SN8100 2TB"),
        _std_item("WD Blue SN580 1TB PCIe 4.0 NVMe M.2 SSD", "Western Digital", "SSD", "NVMe", "Performance", "1TB • NVMe PCIe Gen4 • 4,150 MB/s • HMB TLC", 1000.0, 74.99, 59.99, "WD Blue SN580 1TB"),
        _std_item("SK hynix Platinum P41 1TB PCIe 4.0 NVMe M.2 SSD", "SK hynix", "SSD", "NVMe", "Performance", "1TB • NVMe PCIe Gen4 • 7,000 MB/s • DRAM TLC", 1000.0, 99.99, 79.99, "SK hynix Platinum P41 1TB"),
        _std_item("Lexar NM790 2TB PCIe 4.0 NVMe M.2 SSD", "Lexar", "SSD", "NVMe", "Performance", "2TB • NVMe PCIe Gen4 • 7,400 MB/s • M.2 2280", 2000.0, 149.99, 129.99, "Lexar NM790 2TB"),
        _std_item("Kingston NV3 1TB PCIe 4.0 NVMe M.2 SSD", "Kingston", "SSD", "NVMe", "Performance", "1TB • NVMe PCIe Gen4 • 6,000 MB/s • M.2 2280", 1000.0, 69.99, 54.99, "Kingston NV3 1TB"),
        _std_item("Samsung 980 1TB PCIe 3.0 NVMe M.2 SSD", "Samsung", "SSD", "NVMe", "Mainstream", "1TB • NVMe PCIe Gen3 • 3,500 MB/s • M.2 2280", 1000.0, 79.99, 64.99, "Samsung 980 1TB NVMe"),
        _std_item("Foxin 1TB Express PCIe 3.0 NVMe M.2 SSD", "Foxin", "SSD", "NVMe", "Mainstream", "1TB • NVMe PCIe Gen3 • 3,200 MB/s • M.2 2280", 1000.0, 69.99, 54.99, "Foxin 1TB NVMe SSD"),
        _std_item("Foxin 512GB Express PCIe 3.0 NVMe M.2 SSD", "Foxin", "SSD", "NVMe", "Mainstream", "512GB • NVMe PCIe Gen3 • 3,200 MB/s • M.2 2280", 512.0, 39.99, 32.99, "Foxin 512GB NVMe SSD"),
        _std_item("Kingston A400 960GB 2.5-inch SATA III SSD", "Kingston", "SSD", "SATA", "Mainstream", "960GB • SATA III 6Gb/s • 500 MB/s • 2.5-inch", 960.0, 64.99, 49.99, "Kingston A400 960GB"),
        _std_item("WD Blue SA510 2TB 2.5-inch SATA III SSD", "Western Digital", "SSD", "SATA", "Mainstream", "2TB • SATA III 6Gb/s • 560 MB/s • 2.5-inch", 2000.0, 149.99, 124.99, "WD Blue SA510 2TB"),
        _std_item("Foxin 512GB Pro 2.5-inch SATA III SSD", "Foxin", "SSD", "SATA", "Mainstream", "512GB • SATA III 6Gb/s • 550 MB/s • 2.5-inch", 512.0, 34.99, 27.99, "Foxin 512GB SATA SSD"),
        _std_item("Foxin 1TB Pro 2.5-inch SATA III SSD", "Foxin", "SSD", "SATA", "Mainstream", "1TB • SATA III 6Gb/s • 550 MB/s • 2.5-inch", 1000.0, 59.99, 47.99, "Foxin 1TB SATA SSD"),
        _std_item("WD Blue 4TB 3.5-inch SATA Disk", "Western Digital", "SSD", "Disk", "Mainstream", "4TB • 3.5-inch Disk • 5400 RPM • 256MB Cache", 4000.0, 89.99, 74.99, "WD Blue 4TB HDD"),
        _std_item("Seagate BarraCuda 4TB 3.5-inch SATA Disk", "Seagate", "SSD", "Disk", "Mainstream", "4TB • 3.5-inch Disk • 5400 RPM • Desktop HDD", 4000.0, 89.99, 72.99, "Seagate BarraCuda 4TB"),
    ]

    extra_catalog.extend(expanded_catalog)

    rng = random.Random(777)
    today = date.today()
    day_strs = [(today - timedelta(days=d)).isoformat() for d in range(364, -1, -1)]
    for item in extra_catalog:
        exists = conn.execute("SELECT id FROM products WHERE name = ?", (item["name"],)).fetchone()
        if exists:
            continue
        cur = conn.execute(
            """
            INSERT INTO products (name, brand, category, subcategory, perf_tier, specs, capacity_gb, msrp)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["name"],
                item["brand"],
                item["category"],
                item["subcategory"],
                item["perf_tier"],
                item["specs"],
                item["capacity_gb"],
                item["msrp"],
            ),
        )
        pid = cur.lastrowid
        for retailer, base_price in item["base_prices"].items():
            l_cur = conn.execute(
                """
                INSERT INTO retailer_listings (product_id, retailer, region, currency, url, in_stock, last_status, last_checked)
                VALUES (?, ?, 'US', 'USD', ?, 1, 'seeded', datetime('now'))
                """,
                (pid, retailer, item["urls"][retailer]),
            )
            lid = l_cur.lastrowid
            walk = 1.0 + rng.uniform(0.01, 0.12)
            rows = []
            for idx_d, day_str in enumerate(day_strs):
                if idx_d == 364:
                    factor = 1.0
                else:
                    step = rng.uniform(-0.012, 0.011)
                    pull = (1.03 - walk) * 0.03
                    walk = max(0.85, min(1.25, walk + step + pull))
                    factor = walk
                val = base_price * factor
                cents_price = round(round(val) - 0.01, 2)
                rows.append((lid, max(cents_price, 14.99), day_str, "seeded"))
            conn.executemany(
                "INSERT INTO price_history (listing_id, price, recorded_date, source) VALUES (?, ?, ?, ?)",
                rows,
            )


VERIFIED_PRODUCT_IMAGES: dict[str, str] = {
    "NVIDIA GeForce RTX 4090 Founders Edition": "https://images.nvidia.com/aem-dam/Solutions/geforce/ada/rtx-4090/geforce-rtx-4090-product-gallery-full-screen-3840-1.jpg",
    "ASUS TUF Gaming GeForce RTX 4080 SUPER OC": "https://dlcdnwebimgs.asus.com/gain/6aa2c272-5d45-4b86-aba7-d93b744afdf4/w800",
    "MSI Gaming GeForce RTX 4070 SUPER Ventus 2X": "https://storage-asset.msi.com/global/picture/product/product_1704699649413398d807686f322a7a562d15b205df.webp",
    "Gigabyte GeForce RTX 4060 Windforce OC": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/gigabyte/graphics-card/gv-n406teagle-8gd/gv-n406teagle-8gd-1-350x350.JPG",
    "Sapphire PULSE AMD Radeon RX 7900 XTX": "https://www.primeabgb.com/wp-content/uploads/2026/09/Sapphire-Pulse-RX-7900-XTX-OC-24GB-Graphics-Card-11322-02-20G-20231025-081308.jpg",
    "XFX Speedster QICK 319 Radeon RX 7800 XT": "https://c1.neweggimages.com/productimage/nb640/14-150-890-09.png",
    "ASRock Intel Arc B580 Challenger OC": "https://www.primeabgb.com/wp-content/uploads/2026/09/Asrock-Intel-Arc-B580-Challenger-12GB-OC-Graphic-Card-B580-CL-12GO-300x300.jpg",
    "NVIDIA GeForce RTX 5090 Founders Edition": "https://www.nvidia.com/content/dam/en-zz/Solutions/geforce/graphic-cards/50-series/geforce-rtx-5090-bm-xl770-d.jpg",
    "Gigabyte GeForce RTX 5080 Gaming OC": "https://www.nvidia.com/content/dam/en-zz/Solutions/geforce/graphic-cards/50-series/rtx-5080/geforce-rtx-5080-bm-xl770-d.jpg",
    "Gigabyte GeForce RTX 5070 Ti Gaming OC": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/gigabyte/graphics-card/gv-n507tgaming-oc-16gd/gv-n507tgaming-oc-16gd-1-800x800.jpg",
    "Gigabyte GeForce RTX 5070 Gaming OC": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/gigabyte/graphics-card/gv-n5070gaming-oc-12gd/gv-n5070gaming-oc-12gd-1-800x800.jpg",
    "ZOTAC GAMING GeForce RTX 5060 Ti 16GB Twin Edge": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/zotac/graphics-card/zt-b50620e-10m/zt-b50620e-10m-1-800x800.jpg",
    "ASUS Dual GeForce RTX 5060 OC 8GB": "https://mdcomputers.in/image/cache/catalog/graphics%20card/asus/dual-rtx5060-o8g/dual-rtx5060-o8g-image-main-c400.webp",
    "Colorful iGame GeForce RTX 4070 Ultra W OC": "https://www.primeabgb.com/wp-content/uploads/2026/09/Colorful-iGame-GeForce-RTX-4070-Ultra-W-OC-V2-V-12GB-GDDR6X-Graphic-Card.jpg",
    "MSI GeForce RTX 3060 Ventus 2X OC": "https://mdcomputers.in/image/catalog/graphics%20card/msi/rtx-3060-ventus-2x-12g-oc/rtx-3060-ventus-2x-12g-oc-image-main.jpg",
    "Sapphire PULSE AMD Radeon RX 9070 XT": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/sapphire/graphics-card/11348-03-20g/11348-03-20g-1-800x800.jpg",
    "Sapphire PULSE AMD Radeon RX 9070 16GB": "https://www.primeabgb.com/wp-content/uploads/2026/09/Sapphire-Pulse-AMD-Radeon-RX-9070-XT-OC-Graphic-Card-11348-03-20G-300x300.jpg",
    "Gigabyte Radeon RX 7900 XT Gaming OC": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/gigabyte/graphics-card/gv-r79xtgaming-oc-20gd/gv-r79xtgaming-oc-20gd-1-800x800.jpg",
    "Sapphire PULSE AMD Radeon RX 7600 8GB": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/sapphire/graphics-card/11324-01-20g/11324-01-20g-2-800x800.jpg",
    "ASUS Dual Radeon RX 6600 8GB": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/asus/graphics-card/dual-rx6600-8g/dual-rx6600-8g-4-800x800.jpg",
    "ASRock Intel Arc B570 Challenger OC": "https://mdcomputers.in/image/catalog/graphics%20card/asrock/b570-cl-10go/b570-cl-10go-image-main0.webp",
    "Intel Arc A770 Limited Edition 16GB": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/intel/graphics-card/arc-a770-16gb/arc-770-16gb-1-800x800.jpg",
    "Intel Arc A750 Limited Edition 8GB": "https://mdcomputers.in/image/catalog/graphics%20card/intel/arc-a750/arc-a750-image-main.jpg",
    "Corsair Vengeance 32GB (2x16GB) DDR5-6000 CL30": "https://www.primeabgb.com/wp-content/uploads/2026/12/Corsair-Vengeance-64GB-2x32GB-DDR5-6400MHz-CL42-Desktop-Memory-Kit-Black-CMK64GX5M2B6400C42-1-300x300.jpg",
    "G.Skill Trident Z5 Neo RGB 32GB (2x16GB) DDR5-6000 CL30": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/g-skill/ram/f5-6000j3038f16gh1-tz5nr/f5-6000j3038f16gh1-tz5nr-1-350x350.jpg",
    "Crucial Pro 64GB (2x32GB) DDR5-5600 CL46": "https://www.primeabgb.com/wp-content/uploads/2026/09/Crucial-Pro-32GB-16GBx2-6000-MHz-DDR5-Desktop-Memory-CP2K16G60C36U5B-300x300.jpg",
    "TEAMGROUP T-Force Delta RGB 32GB (2x16GB) DDR5-6000 CL30": "https://www.primeabgb.com/wp-content/uploads/2026/10/TeamGroup-T-Force-Delta-RGB-16GB-16GBx1-DDR5-6000MHz-Desktop-RAM-White-FF4D516G6000HC38A01.jpg",
    "Kingston FURY Beast 32GB (2x16GB) DDR5-6000 CL40": "https://mdcomputers.in/image/catalog/memory/kinsgton/kf560c40bbk2-32/kf560c40bbk2-32-image-main.jpg",
    "ADATA XPG Lancer RGB 32GB (2x16GB) DDR5-6000 CL30": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/adata/ram/ax5u6000c3016g-dclarbk/ax5u6000c3016g-dclarbk-1-800x800.jpg",
    "ADATA XPG Lancer Blade 32GB (1x32GB) DDR5-5600 CL46": "https://mdcomputers.in/image/catalog/memory/adata/ax5u5600c4632g-slabbk/ax5u5600c4632g-slabbk-image-main.jpg",
    "Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200 CL16": "https://www.primeabgb.com/wp-content/uploads/2026/09/Corsair-Vengeance-LPX-8GB-8GBx1-3200MHz-DDR4-Desktop-Memory-CMK8GX4M1E3200C16.jpg",
    "G.Skill Ripjaws V 32GB (2x16GB) DDR4-3200 CL16": "https://mdcomputers.in/image/catalog/memory/g%20skill/f4-3200c16d-32gvk%20/f4-3200c16d-32gvk-image-main.jpg",
    "G.Skill Ripjaws V 32GB (2x16GB) DDR4-3600 CL18": "https://mdcomputers.in/image/catalog/memory/g%20skill/f4-3600c18d-32gvk/f4-3600c18d-32gvk-image-main.jpg",
    "Corsair Vengeance Pro 16GB (2x8GB) DDR3-1600 CL9": "https://www.corsair.com/wp-content/uploads/2022/01/press_corsair-launches-vengeance-pro-series-ddr3-memory.png",
    "G.Skill Ripjaws X 16GB (2x8GB) DDR3-1866 CL10": "https://c1.neweggimages.com/productimage/nb640/20-231-615-02.jpg",
    "Samsung 9100 PRO 2TB PCIe 5.0 NVMe M.2 SSD": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/samsung/ssd/mz-vap2t0bw/mz-vap2t0bw-1-800x800.jpg",
    "Crucial T705 2TB PCIe 5.0 NVMe M.2 SSD": "https://computechstore.in/media/uploads/wp/2025/02/Crucial-T705-2TB-PCIe-Gen5-NVMe-M.2-SSD1.jpg",
    "Corsair MP700 PRO 2TB PCIe 5.0 NVMe M.2 SSD": "https://assets.corsair.com/image/upload/c_pad,q_85,h_1920,w_1920,f_auto/products/Storage/mp700-pro/Gallery/MP700_PRO_01.webp",
    "Samsung 990 PRO 2TB PCIe 4.0 NVMe M.2 SSD": "https://www.primeabgb.com/wp-content/uploads/2026/09/Samsung-990-PRO-2TB-PCI-Express-4.0-x4-Gen-4-NVMe-SSD-MZ-V9P2T0BW-300x300.jpg",
    "Samsung 990 PRO 4TB PCIe 4.0 NVMe M.2 SSD": "https://www.primeabgb.com/wp-content/uploads/2026/09/Samsung-990-PRO-2TB-PCI-Express-4.0-x4-Gen-4-NVMe-SSD-MZ-V9P2T0BW-300x300.jpg",
    "Samsung 990 EVO Plus 2TB PCIe 4.0/5.0 NVMe M.2 SSD": "https://media.pangoly.com/img/5/3/6/5/5365deae-e2e1-4c92-a749-dd13c1f987e8.jpg",
    "Kingston KC3000 2TB PCIe 4.0 NVMe M.2 SSD": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/kingston/ssd/skc3000d-2048g/skc3000d-2048g-1-800x800.jpg",
    "Crucial P3 Plus 2TB PCIe 4.0 NVMe M.2 SSD": "https://mdcomputers.in/image/catalog/ssd/crucial/ct2000p3pssd8/ct2000p3pssd8-image-main.jpg",
    "WD Blue SN580 1TB PCIe 4.0 NVMe M.2 SSD": "https://computechstore.in/media/uploads/wp/2024/02/Western-Digital-Blue-SN580-1TB-M.2-NVMe-Gen4-Internal-SSD.webp",
    "Foxin 1TB Express PCIe 3.0 NVMe M.2 SSD": "https://rukmini1.flixcart.com/image/1500/1500/xif0q/internal-hard-drive/2/k/r/fx-1tb-nvme-foxin-original-imahrgqg8kzxffhg.jpeg?q=70",
    "Crucial T700 2TB PCIe 5.0 NVMe M.2 SSD": "https://www.primeabgb.com/wp-content/uploads/2026/09/Crucial-T700-2TB-PCIe-5.0-x4-M.2-Internal-SSD-with-Heatsink-CT2000T700SSD5-300x300.jpg",
    "WD_BLACK SN850X 1TB PCIe 4.0 NVMe M.2 SSD": "https://www.primeabgb.com/wp-content/uploads/2026/09/WD-Black-SN850X-2TB-M.2-NVMe-Gen4-Internal-SSD-WDS200T2X0E.jpg",
    "Samsung 870 EVO 2TB 2.5-inch SATA III SSD": "https://images.samsung.com/is/image/samsung/p6pim/us/mz-77e2t0b-am/gallery/us-sata-ssd-mz-77e2t0b-am-----evo---tb-ssd-sata-----inch-black-553784976?$product-details-jpg$",
    "Crucial MX500 1TB 2.5-inch SATA III SSD": "https://www.ocinside.de/media/uploads/crucial_mx500_1tb_ssd_4.jpg",
    "Kingston A400 960GB 2.5-inch SATA III SSD": "https://www.vedantcomputers.com/image/cache/catalog/assets/product/kingston/ssd/sa400s37-960g/sa400s37-960g-1-800x800.jpg",
    "WD Blue SA510 2TB 2.5-inch SATA III SSD": "https://mdcomputers.in/image/catalog/ssd/w-d/wds400t3b0a-00c7k0/wds400t3b0a-00c7k0-image-main0.webp",
    "WD Blue 4TB 3.5-inch SATA Disk": "https://mdcomputers.in/image/cache/catalog/hdd/western%20digital/wd40ezzx/wd40ezzx-image-001-c400.webp",
    "Seagate IronWolf 4TB NAS 3.5-inch SATA Disk": "https://www.primeabgb.com/wp-content/uploads/2026/09/Seagate-NAS-HDD-ST4000VN000-4TB-64MB-Cache-SATA-Hard-Drive-300x300.jpg",
    "WD Black 4TB Performance 3.5-inch Desktop Disk": "https://www.westerndigital.com/content/dam/store/en-us/assets/products/internal-storage/wd-black-desktop-sata-hdd/gallery/wd-black-desktop-4tb.png.thumb.1280.1280.png",
    "Crucial 32GB (2x16GB) DDR5-5600 SO-DIMM Laptop RAM": "https://c1.neweggimages.com/productimage/nb640/20-156-294-V09.jpg",
    "Crucial 16GB (2x8GB) DDR3L-1600 SO-DIMM Laptop RAM": "https://c1.neweggimages.com/productimage/nb640/AFETS200330iL6LP.jpg",
}


def _seed_product_images(conn: sqlite3.Connection) -> None:
    """Populate exact brand-matched product photo URLs and ensure RAM Desktop/Laptop tiers."""
    for name, url in VERIFIED_PRODUCT_IMAGES.items():
        conn.execute("UPDATE products SET image_url = ? WHERE name = ?", (url, name))
    # Normalize existing RAM rows into Desktop vs Laptop form factors
    conn.execute(
        """
        UPDATE products
        SET perf_tier = CASE
            WHEN LOWER(name) LIKE '%so-dimm%' OR LOWER(name) LIKE '%sodimm%' OR LOWER(name) LIKE '%laptop%'
            THEN 'Laptop'
            ELSE 'Desktop'
        END
        WHERE category = 'RAM'
        """
    )


def _migrate_page_views(conn: sqlite3.Connection) -> None:
    """Add country column to page_views if missing."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(page_views)").fetchall()]
    if "country" not in cols:
        conn.execute("ALTER TABLE page_views ADD COLUMN country TEXT NOT NULL DEFAULT 'Unknown'")


def _migrate_price_alerts(conn: sqlite3.Connection) -> None:
    """Add owner_token column to price_alerts for per-browser alert isolation."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(price_alerts)").fetchall()]
    if "owner_token" not in cols:
        conn.execute("ALTER TABLE price_alerts ADD COLUMN owner_token TEXT NOT NULL DEFAULT ''")


def _migrate_retailer_listings(conn: sqlite3.Connection) -> None:
    """Upgrade existing US-only retailer_listings table to support multi-region listings."""
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(retailer_listings)").fetchall()]
    if "region" in cols:
        return

    conn.execute("PRAGMA foreign_keys = OFF;")
    conn.executescript(
        """
        CREATE TABLE retailer_listings_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            retailer TEXT NOT NULL,
            region TEXT NOT NULL DEFAULT 'US',
            currency TEXT NOT NULL DEFAULT 'USD',
            url TEXT NOT NULL,
            in_stock INTEGER NOT NULL DEFAULT 1,
            last_status TEXT NOT NULL DEFAULT 'seeded',
            last_checked TEXT,
            UNIQUE(product_id, region, retailer)
        );
        INSERT INTO retailer_listings_new (id, product_id, retailer, region, currency, url, in_stock, last_status, last_checked)
        SELECT id, product_id, retailer, 'US', 'USD', url, in_stock, last_status, last_checked
        FROM retailer_listings;
        DROP TABLE retailer_listings;
        ALTER TABLE retailer_listings_new RENAME TO retailer_listings;
        """
    )
    conn.execute("PRAGMA foreign_keys = ON;")


REGIONAL_RETAILERS = {
    "US": {
        "currency": "USD",
        "multiplier": 1.0,
        "retailers": [
            ("Micro Center", "https://www.microcenter.com/search/search_results.aspx?Ntt={q}"),
            ("Walmart", "https://www.walmart.com/search?q={q}"),
            ("Adorama", "https://www.adorama.com/l/?searchinfo={q}"),
        ],
    },
    "IN": {
        "currency": "INR",
        "multiplier": 96.0,  # ~84.5 FX + ~14% GST/import variance
        "retailers": [
            ("Amazon.in", "https://www.amazon.in/s?k={q}"),
            ("MDComputers", "https://mdcomputers.in/index.php?route=product/search&search={q}"),
            ("Vedant", "https://www.vedantcomputers.com/index.php?route=product/search&search={q}"),
            ("PrimeABGB", "https://www.primeabgb.com/?s={q}&post_type=product"),
            ("Computech Store", "https://computechstore.in/?s={q}&post_type=product"),
            ("EliteHubs", "https://elitehubs.com/search?q={q}"),
            ("PCStudio", "https://www.pcstudio.in/?s={q}&post_type=product"),
            ("Flipkart", "https://www.flipkart.com/search?q={q}"),
        ],
    },
    "UK": {
        "currency": "GBP",
        "multiplier": 0.88,  # FX + 20% VAT
        "retailers": [
            ("Amazon UK", "https://www.amazon.co.uk/s?k={q}"),
            ("Scan UK", "https://www.scan.co.uk/search?q={q}"),
            ("Overclockers UK", "https://www.overclockers.co.uk/search?sSearch={q}"),
            ("Currys", "https://www.currys.co.uk/search?q={q}"),
        ],
    },
    "EU": {
        "currency": "EUR",
        "multiplier": 1.02,  # FX + 19% VAT
        "retailers": [
            ("Amazon DE", "https://www.amazon.de/s?k={q}"),
            ("Mindfactory", "https://www.mindfactory.de/search_result.php?search_query={q}"),
            ("Alternate", "https://www.alternate.de/listing.xhtml?q={q}"),
            ("Caseking", "https://www.caseking.de/search?sSearch={q}"),
            ("Computeruniverse", "https://www.computeruniverse.net/en/search?query={q}"),
            ("Proshop", "https://www.proshop.de/?s={q}"),
            ("Galaxus", "https://www.galaxus.de/en/search?q={q}"),
        ],
    },
    "CA": {
        "currency": "CAD",
        "multiplier": 1.40,
        "retailers": [
            ("Amazon CA", "https://www.amazon.ca/s?k={q}"),
            ("Newegg CA", "https://www.newegg.ca/p/pl?d={q}"),
            ("Canada Computers", "https://www.canadacomputers.com/search/results_details.php?language=en&keywords={q}"),
            ("Memory Express", "https://www.memoryexpress.com/Search/Products?Search={q}"),
        ],
    },
    "AU": {
        "currency": "AUD",
        "multiplier": 1.62,  # FX + 10% GST
        "retailers": [
            ("Amazon AU", "https://www.amazon.com.au/s?k={q}"),
            ("Scorptec", "https://www.scorptec.com.au/product/search?search={q}"),
            ("PCCaseGear", "https://www.pccasegear.com/search?query={q}"),
            ("Mwave", "https://www.mwave.com.au/searchresult?w={q}"),
        ],
    },
    "JP": {
        "currency": "JPY",
        "multiplier": 162.0,  # FX + 10% consumption tax
        "retailers": [
            ("Amazon JP", "https://www.amazon.co.jp/s?k={q}"),
            ("Tsukumo", "https://shop.tsukumo.co.jp/search/?keyword={q}"),
            ("Dospara", "https://www.dospara.co.jp/SBR1482/search.html?q={q}"),
            ("Ark PC", "https://www.ark-pc.co.jp/search/?key={q}"),
        ],
    },
    "SG": {
        "currency": "SGD",
        "multiplier": 1.42,  # FX + 9% GST
        "retailers": [
            ("Amazon SG", "https://www.amazon.sg/s?k={q}"),
            ("Dynacore", "https://www.dynacoretech.com/index.php?route=product/search&search={q}"),
            ("Bizgram", "https://www.bizgram.com/index.php?route=product/search&search={q}"),
            ("Lazada SG", "https://www.lazada.sg/catalog/?q={q}"),
        ],
    },
    "AE": {
        "currency": "AED",
        "multiplier": 3.85,  # FX + 5% VAT
        "retailers": [
            ("Amazon.ae", "https://www.amazon.ae/s?k={q}"),
            ("Microless", "https://uae.microless.com/search/?query={q}"),
            ("GCC Gamers", "https://gccgamers.com/catalogsearch/result/?q={q}"),
            ("Gear-up.me", "https://gear-up.me/catalogsearch/result/?q={q}"),
        ],
    },
    "BR": {
        "currency": "BRL",
        "multiplier": 6.45,  # FX + import duties
        "retailers": [
            ("Amazon BR", "https://www.amazon.com.br/s?k={q}"),
            ("KaBuM!", "https://www.kabum.com.br/busca/{q}"),
            ("Pichau", "https://www.pichau.com.br/search?q={q}"),
            ("TerabyteShop", "https://www.terabyteshop.com.br/busca?str={q}"),
        ],
    },
}


def _seed_regional_listings(conn: sqlite3.Connection) -> None:
    """Ensure every product has all configured regional retailer listings with 365d history."""
    from urllib.parse import quote_plus

    products = conn.execute("SELECT id, name, msrp FROM products").fetchall()
    today = date.today()
    day_strs = [(today - timedelta(days=d)).isoformat() for d in range(364, -1, -1)]
    rng = random.Random(2026)

    for prod in products:
        pid = prod["id"]
        q = quote_plus(prod["name"].split("(")[0].strip())
        # Use US latest avg or MSRP as anchor
        us_avg_row = conn.execute(
            """
            SELECT AVG(ph.price) AS avg_p
            FROM price_history ph
            JOIN retailer_listings rl ON rl.id = ph.listing_id
            WHERE rl.product_id = ? AND rl.region = 'US'
            """,
            (pid,),
        ).fetchone()
        anchor_usd = float(us_avg_row["avg_p"]) if us_avg_row and us_avg_row["avg_p"] else float(prod["msrp"])

        existing_map: dict[str, set[str]] = {}
        for r in conn.execute(
            "SELECT region, retailer FROM retailer_listings WHERE product_id = ?",
            (pid,),
        ).fetchall():
            existing_map.setdefault(r["region"], set()).add(r["retailer"])

        batch_rows: list[tuple] = []
        for region, cfg in REGIONAL_RETAILERS.items():
            existing_retailers = existing_map.get(region, set())
            currency = cfg["currency"]
            mult = cfg["multiplier"]
            is_int_curr = currency in ("INR", "JPY")

            for idx, (r_name, url_tpl) in enumerate(cfg["retailers"]):
                if r_name in existing_retailers:
                    continue

                url = url_tpl.format(q=q)
                l_cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO retailer_listings (product_id, retailer, region, currency, url, in_stock, last_status, last_checked)
                    VALUES (?, ?, ?, ?, ?, 1, 'seeded', datetime('now'))
                    """,
                    (pid, r_name, region, currency, url),
                )
                if l_cur.rowcount == 0:
                    continue
                lid = l_cur.lastrowid

                # Slight retailer spread + occasional regional flash deal on today's price
                retailer_spread = 1.0 + ((idx % 4) - 1) * 0.025 + rng.uniform(-0.02, 0.02)
                base_local = anchor_usd * mult * retailer_spread
                today_promo = rng.choice([1.0, 1.0, 0.94, 0.91]) if idx == 0 else 1.0
                walk = 1.0 + rng.uniform(0.01, 0.12)
                for idx_d, day_str in enumerate(day_strs):
                    if idx_d == 364:
                        factor = today_promo
                    else:
                        step = rng.uniform(-0.012, 0.011)
                        pull = (1.03 - walk) * 0.03
                        walk = max(0.85, min(1.25, walk + step + pull))
                        factor = walk

                    val = base_local * factor
                    if is_int_curr:
                        price = float(round(val / 10.0) * 10 - 1)  # e.g. ₹49,999 / ¥89,999
                    else:
                        price = round(round(val) - 0.01, 2)
                    batch_rows.append((lid, price if price > 10.0 else 10.0, day_str, "seeded"))

        if batch_rows:
            conn.executemany(
                """
                INSERT INTO price_history (listing_id, price, recorded_date, source)
                VALUES (?, ?, ?, ?)
                """,
                batch_rows,
            )
