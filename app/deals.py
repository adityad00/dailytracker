from __future__ import annotations

import sqlite3
from typing import Any

from app.fx import get_rate

CURRENCY_META: dict[str, dict[str, Any]] = {
    "USD": {"symbol": "$"},
    "INR": {"symbol": "₹"},
    "GBP": {"symbol": "£"},
    "EUR": {"symbol": "€"},
    "CAD": {"symbol": "CA$"},
    "AUD": {"symbol": "A$"},
    "JPY": {"symbol": "¥"},
    "SGD": {"symbol": "S$"},
    "AED": {"symbol": "AED "},
    "BRL": {"symbol": "R$"},
}

REGION_CURRENCY: dict[str, str] = {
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
    "GLOBAL": "USD",
}


def _to_usd(amount: float, currency: str) -> float:
    rate = get_rate(currency)
    return round(amount / rate, 2) if rate else amount


def _from_usd(amount_usd: float, currency: str) -> float:
    rate = get_rate(currency)
    val = amount_usd * rate
    if currency in ("INR", "JPY"):
        return float(round(val))
    return round(val, 2)


def compute_product_summary(
    conn: sqlite3.Connection, product_row: sqlite3.Row, region: str = "US"
) -> dict[str, Any]:
    """Compute current best price, retailer breakdown, 30d avg, all-time low, and deal score."""
    product_id = product_row["id"]
    region = region.upper() if region else "US"
    target_currency = REGION_CURRENCY.get(region, "USD")
    target_symbol = CURRENCY_META[target_currency]["symbol"]

    msrp_usd = float(product_row["msrp"])
    msrp = msrp_usd if region == "GLOBAL" else _from_usd(msrp_usd, target_currency)
    capacity_gb = float(product_row["capacity_gb"]) or 1.0

    if region == "GLOBAL":
        listings = conn.execute(
            """
            SELECT id, retailer, region, currency, url, in_stock, last_status, last_checked
            FROM retailer_listings
            WHERE product_id = ?
            ORDER BY region, retailer
            """,
            (product_id,),
        ).fetchall()
    else:
        listings = conn.execute(
            """
            SELECT id, retailer, region, currency, url, in_stock, last_status, last_checked
            FROM retailer_listings
            WHERE product_id = ? AND region = ?
            ORDER BY retailer
            """,
            (product_id, region),
        ).fetchall()

    retailer_prices: list[dict[str, Any]] = []

    for listing in listings:
        l_curr = listing["currency"]
        l_sym = CURRENCY_META.get(l_curr, {}).get("symbol", "$")
        latest = conn.execute(
            """
            SELECT price, recorded_date, source
            FROM price_history
            WHERE listing_id = ?
            ORDER BY recorded_date DESC, id DESC
            LIMIT 1
            """,
            (listing["id"],),
        ).fetchone()

        history_stats = conn.execute(
            """
            SELECT MIN(price) AS min_price, AVG(price) AS avg_price
            FROM price_history
            WHERE listing_id = ?
            """,
            (listing["id"],),
        ).fetchone()

        raw_current = float(latest["price"]) if latest else None
        raw_min = (
            float(history_stats["min_price"])
            if history_stats and history_stats["min_price"] is not None
            else None
        )
        raw_avg = (
            float(history_stats["avg_price"])
            if history_stats and history_stats["avg_price"] is not None
            else None
        )

        if region == "GLOBAL" and raw_current is not None:
            current_price = _to_usd(raw_current, l_curr)
            atl_val = _to_usd(raw_min, l_curr) if raw_min is not None else None
            avg_val = _to_usd(raw_avg, l_curr) if raw_avg is not None else None
        else:
            current_price = round(raw_current, 2) if raw_current is not None else None
            atl_val = round(raw_min, 2) if raw_min is not None else None
            avg_val = round(raw_avg, 2) if raw_avg is not None else None

        retailer_label = (
            f"{listing['retailer']} ({listing['region']})"
            if region == "GLOBAL"
            else listing["retailer"]
        )

        retailer_prices.append(
            {
                "listing_id": listing["id"],
                "retailer": retailer_label,
                "raw_retailer": listing["retailer"],
                "region": listing["region"],
                "local_currency": l_curr,
                "local_symbol": l_sym,
                "local_price": raw_current,
                "url": listing["url"],
                "in_stock": bool(listing["in_stock"]),
                "last_status": listing["last_status"],
                "last_checked": listing["last_checked"],
                "current_price": current_price,
                "recorded_date": latest["recorded_date"] if latest else None,
                "source": latest["source"] if latest else None,
                "all_time_low": atl_val,
                "avg_30d": avg_val,
            }
        )

    best_listing = min(
        (r for r in retailer_prices if r["current_price"] is not None and r["in_stock"]),
        key=lambda r: r["current_price"],
        default=None,
    )
    if best_listing is None:
        best_listing = min(
            (r for r in retailer_prices if r["current_price"] is not None),
            key=lambda r: r["current_price"],
            default=None,
        )

    best_price = best_listing["current_price"] if best_listing else None

    # Build daily best-price series in target currency
    if region == "GLOBAL":
        daily_rows = conn.execute(
            """
            SELECT ph.recorded_date, rl.currency, MIN(ph.price) AS min_p
            FROM price_history ph
            JOIN retailer_listings rl ON rl.id = ph.listing_id
            WHERE rl.product_id = ?
            GROUP BY ph.recorded_date, rl.currency
            ORDER BY ph.recorded_date ASC
            """,
            (product_id,),
        ).fetchall()
        day_map: dict[str, list[float]] = {}
        for r in daily_rows:
            usd_p = _to_usd(float(r["min_p"]), r["currency"])
            day_map.setdefault(r["recorded_date"], []).append(usd_p)
        daily_best = sorted((d, min(vals)) for d, vals in day_map.items())
    else:
        daily_rows = conn.execute(
            """
            SELECT ph.recorded_date, MIN(ph.price) AS best_day_price
            FROM price_history ph
            JOIN retailer_listings rl ON rl.id = ph.listing_id
            WHERE rl.product_id = ? AND rl.region = ?
            GROUP BY ph.recorded_date
            ORDER BY ph.recorded_date ASC
            """,
            (product_id, region),
        ).fetchall()
        daily_best = [(r["recorded_date"], float(r["best_day_price"])) for r in daily_rows]

    all_time_low = (
        round(min(p for _, p in daily_best), 2) if daily_best else best_price
    )
    recent_30 = [p for _, p in daily_best[-30:]]
    avg_30d = round(sum(recent_30) / len(recent_30), 2) if recent_30 else best_price

    pct_below_avg = 0.0
    pct_below_msrp = 0.0
    is_all_time_low = False
    price_per_gb = None
    deal_score = 0
    deal_badge = "Fair Price"

    if best_price is not None:
        price_per_gb = round(best_price / capacity_gb, 2)
        if avg_30d and avg_30d > 0:
            pct_below_avg = round(((avg_30d - best_price) / avg_30d) * 100, 1)
        if msrp > 0:
            pct_below_msrp = round(((msrp - best_price) / msrp) * 100, 1)
        if all_time_low is not None and best_price <= all_time_low + (10 if target_currency in ("INR", "JPY") else 0.5):
            is_all_time_low = True

        score = max(0.0, pct_below_avg) * 2.5 + max(0.0, pct_below_msrp) * 1.5
        if is_all_time_low:
            score += 20.0
        deal_score = min(100, round(score))

        if is_all_time_low and (pct_below_avg >= 3 or pct_below_msrp >= 5):
            deal_badge = "All-Time Low"
        elif deal_score >= 35 or pct_below_avg >= 8 or pct_below_msrp >= 15:
            deal_badge = "Great Deal"
        elif deal_score >= 18 or pct_below_avg >= 4 or pct_below_msrp >= 8:
            deal_badge = "Good Deal"

    def _calc_change(lookback_days: int) -> dict[str, float]:
        if len(daily_best) < 2:
            return {"amount": 0.0, "pct": 0.0}
        latest_val = daily_best[-1][1]
        idx = max(0, len(daily_best) - 1 - lookback_days)
        prev_val = daily_best[idx][1]
        diff = round(latest_val - prev_val, 2)
        pct = round((diff / prev_val) * 100, 2) if prev_val > 0 else 0.0
        return {"amount": diff, "pct": pct}

    changes = {
        "1d": _calc_change(1),
        "7d": _calc_change(7),
        "30d": _calc_change(30),
        "365d": _calc_change(365),
    }
    sparkline = [p for _, p in daily_best[-30:]]

    return {
        "id": product_id,
        "name": product_row["name"],
        "brand": product_row["brand"],
        "category": product_row["category"],
        "subcategory": product_row["subcategory"] if "subcategory" in product_row.keys() else "",
        "perf_tier": product_row["perf_tier"] if "perf_tier" in product_row.keys() else "",
        "specs": product_row["specs"],
        "image_url": product_row["image_url"] if "image_url" in product_row.keys() else "",
        "capacity_gb": capacity_gb,
        "region": region,
        "currency": target_currency,
        "currency_symbol": target_symbol,
        "msrp": msrp,
        "best_price": best_price,
        "best_retailer": best_listing["retailer"] if best_listing else None,
        "best_url": best_listing["url"] if best_listing else None,
        "all_time_low": all_time_low,
        "avg_30d": avg_30d,
        "pct_below_avg": pct_below_avg,
        "pct_below_msrp": pct_below_msrp,
        "is_all_time_low": is_all_time_low,
        "price_per_gb": price_per_gb,
        "deal_score": deal_score,
        "deal_badge": deal_badge,
        "changes": changes,
        "sparkline": sparkline,
        "retailers": retailer_prices,
    }


def get_product_history(
    conn: sqlite3.Connection, product_id: int, days: int = 30, region: str = "US"
) -> dict[str, Any]:
    """Return daily price history series grouped by retailer (or region when GLOBAL)."""
    region = region.upper() if region else "US"
    target_currency = REGION_CURRENCY.get(region, "USD")
    target_symbol = CURRENCY_META[target_currency]["symbol"]

    dates_set: set[str] = set()
    series: dict[str, dict[str, float]] = {}

    if region == "GLOBAL":
        # Show best daily price per region in USD so chart stays clean & comparable
        rows = conn.execute(
            """
            SELECT rl.region, rl.currency, ph.recorded_date, MIN(ph.price) AS best_p
            FROM price_history ph
            JOIN retailer_listings rl ON rl.id = ph.listing_id
            WHERE rl.product_id = ?
            GROUP BY rl.region, rl.currency, ph.recorded_date
            ORDER BY ph.recorded_date DESC
            """,
            (product_id,),
        ).fetchall()
        for r in rows:
            label = f"{r['region']} Best"
            dates_set.add(r["recorded_date"])
            series.setdefault(label, {})[r["recorded_date"]] = _to_usd(
                float(r["best_p"]), r["currency"]
            )
        sorted_dates = sorted(dates_set)[-days:]
    else:
        listings = conn.execute(
            """
            SELECT id, retailer
            FROM retailer_listings
            WHERE product_id = ? AND region = ?
            ORDER BY retailer
            """,
            (product_id, region),
        ).fetchall()

        for listing in listings:
            rows = conn.execute(
                """
                SELECT recorded_date, price
                FROM price_history
                WHERE listing_id = ?
                ORDER BY recorded_date DESC
                LIMIT ?
                """,
                (listing["id"], days),
            ).fetchall()
            retailer_map: dict[str, float] = {}
            for r in rows:
                dates_set.add(r["recorded_date"])
                retailer_map[r["recorded_date"]] = float(r["price"])
            series[listing["retailer"]] = retailer_map
        sorted_dates = sorted(dates_set)

    datasets = [
        {"retailer": label, "prices": [date_map.get(d) for d in sorted_dates]}
        for label, date_map in series.items()
    ]

    return {
        "dates": sorted_dates,
        "datasets": datasets,
        "currency": target_currency,
        "currency_symbol": target_symbol,
    }


def get_market_trend(
    conn: sqlite3.Connection,
    days: int = 30,
    category: str | None = None,
    region: str = "US",
) -> dict[str, Any]:
    """
    Return stock-style market index trend (average of each product's daily best price)
    for the requested timeframe and region.
    """
    region = region.upper() if region else "US"
    target_currency = REGION_CURRENCY.get(region, "USD")
    target_symbol = CURRENCY_META[target_currency]["symbol"]

    cat_filter = "AND p.category = ?" if category in ("GPU", "RAM", "SSD") else ""

    if region == "GLOBAL":
        params: tuple = (category,) if category in ("GPU", "RAM", "SSD") else ()
        rows = conn.execute(
            f"""
            SELECT ph.recorded_date, rl.product_id, rl.currency, MIN(ph.price) AS best_p
            FROM price_history ph
            JOIN retailer_listings rl ON rl.id = ph.listing_id
            JOIN products p ON p.id = rl.product_id
            WHERE 1=1 {cat_filter}
            GROUP BY ph.recorded_date, rl.product_id, rl.currency
            ORDER BY ph.recorded_date ASC
            """,
            params,
        ).fetchall()
        # Per day & product, take min USD across regions, then average across products
        day_prod: dict[str, dict[int, float]] = {}
        for r in rows:
            usd_p = _to_usd(float(r["best_p"]), r["currency"])
            p_map = day_prod.setdefault(r["recorded_date"], {})
            pid = r["product_id"]
            if pid not in p_map or usd_p < p_map[pid]:
                p_map[pid] = usd_p

        sorted_days = sorted(day_prod.keys())[-days:]
        dates = sorted_days
        prices = [
            round(sum(day_prod[d].values()) / len(day_prod[d]), 2)
            for d in sorted_days
            if day_prod[d]
        ]
    else:
        params_r: tuple = (region, category) if category in ("GPU", "RAM", "SSD") else (region,)
        rows = conn.execute(
            f"""
            SELECT recorded_date, ROUND(AVG(best_price), 2) AS index_price
            FROM (
                SELECT ph.recorded_date, rl.product_id, MIN(ph.price) AS best_price
                FROM price_history ph
                JOIN retailer_listings rl ON rl.id = ph.listing_id
                JOIN products p ON p.id = rl.product_id
                WHERE rl.region = ? {cat_filter}
                GROUP BY ph.recorded_date, rl.product_id
            )
            GROUP BY recorded_date
            ORDER BY recorded_date DESC
            LIMIT ?
            """,
            (*params_r, days),
        ).fetchall()
        ordered = list(reversed(rows))
        dates = [r["recorded_date"] for r in ordered]
        prices = [float(r["index_price"]) for r in ordered]

    start_price = prices[0] if prices else 0.0
    end_price = prices[-1] if prices else 0.0
    change_amount = round(end_price - start_price, 2)
    change_pct = round((change_amount / start_price) * 100, 2) if start_price > 0 else 0.0

    return {
        "region": region,
        "currency": target_currency,
        "currency_symbol": target_symbol,
        "dates": dates,
        "prices": prices,
        "start_price": start_price,
        "end_price": end_price,
        "change_amount": change_amount,
        "change_pct": change_pct,
    }


def get_compare_data(
    conn: sqlite3.Connection,
    product_ids: list[int],
    days: int = 30,
    region: str = "US",
) -> dict[str, Any]:
    """Return side-by-side summaries and aligned daily best-price series for 2-3 products."""
    region = region.upper() if region else "US"
    target_currency = REGION_CURRENCY.get(region, "USD")
    target_symbol = CURRENCY_META[target_currency]["symbol"]

    items: list[dict[str, Any]] = []
    dates_set: set[str] = set()
    series_by_name: dict[str, dict[str, float]] = {}

    for pid in product_ids[:3]:
        row = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
        if not row:
            continue
        summary = compute_product_summary(conn, row, region=region)
        items.append(summary)

        if region == "GLOBAL":
            daily_rows = conn.execute(
                """
                SELECT ph.recorded_date, rl.currency, MIN(ph.price) AS min_p
                FROM price_history ph
                JOIN retailer_listings rl ON rl.id = ph.listing_id
                WHERE rl.product_id = ?
                GROUP BY ph.recorded_date, rl.currency
                ORDER BY ph.recorded_date ASC
                """,
                (pid,),
            ).fetchall()
            day_map: dict[str, float] = {}
            for r in daily_rows:
                usd_p = _to_usd(float(r["min_p"]), r["currency"])
                d = r["recorded_date"]
                if d not in day_map or usd_p < day_map[d]:
                    day_map[d] = usd_p
        else:
            daily_rows = conn.execute(
                """
                SELECT ph.recorded_date, MIN(ph.price) AS best_p
                FROM price_history ph
                JOIN retailer_listings rl ON rl.id = ph.listing_id
                WHERE rl.product_id = ? AND rl.region = ?
                GROUP BY ph.recorded_date
                ORDER BY ph.recorded_date ASC
                """,
                (pid, region),
            ).fetchall()
            day_map = {r["recorded_date"]: float(r["best_p"]) for r in daily_rows}

        dates_set.update(day_map.keys())
        series_by_name[summary["name"]] = day_map

    sorted_dates = sorted(dates_set)[-days:]
    datasets = [
        {"name": name, "prices": [d_map.get(d) for d in sorted_dates]}
        for name, d_map in series_by_name.items()
    ]

    return {
        "region": region,
        "currency": target_currency,
        "currency_symbol": target_symbol,
        "products": items,
        "dates": sorted_dates,
        "datasets": datasets,
    }
