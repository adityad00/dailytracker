from __future__ import annotations

import sqlite3
from typing import Any


def compute_product_summary(conn: sqlite3.Connection, product_row: sqlite3.Row) -> dict[str, Any]:
    """Compute current best price, retailer breakdown, 30d avg, all-time low, and deal score."""
    product_id = product_row["id"]
    msrp = float(product_row["msrp"])
    capacity_gb = float(product_row["capacity_gb"]) or 1.0

    listings = conn.execute(
        """
        SELECT id, retailer, url, in_stock, last_status, last_checked
        FROM retailer_listings
        WHERE product_id = ?
        ORDER BY retailer
        """,
        (product_id,),
    ).fetchall()

    retailer_prices: list[dict[str, Any]] = []
    all_prices: list[float] = []

    for listing in listings:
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

        current_price = float(latest["price"]) if latest else None
        if current_price is not None:
            all_prices.append(current_price)

        retailer_prices.append(
            {
                "listing_id": listing["id"],
                "retailer": listing["retailer"],
                "url": listing["url"],
                "in_stock": bool(listing["in_stock"]),
                "last_status": listing["last_status"],
                "last_checked": listing["last_checked"],
                "current_price": current_price,
                "recorded_date": latest["recorded_date"] if latest else None,
                "source": latest["source"] if latest else None,
                "all_time_low": round(float(history_stats["min_price"]), 2)
                if history_stats and history_stats["min_price"] is not None
                else None,
                "avg_30d": round(float(history_stats["avg_price"]), 2)
                if history_stats and history_stats["avg_price"] is not None
                else None,
            }
        )

    # Overall product stats across all retailers
    overall_stats = conn.execute(
        """
        SELECT MIN(ph.price) AS all_time_low, AVG(ph.price) AS avg_price
        FROM price_history ph
        JOIN retailer_listings rl ON rl.id = ph.listing_id
        WHERE rl.product_id = ?
        """,
        (product_id,),
    ).fetchone()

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
    all_time_low = (
        round(float(overall_stats["all_time_low"]), 2)
        if overall_stats and overall_stats["all_time_low"] is not None
        else best_price
    )
    avg_30d = (
        round(float(overall_stats["avg_price"]), 2)
        if overall_stats and overall_stats["avg_price"] is not None
        else best_price
    )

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
        if all_time_low is not None and best_price <= all_time_low + 0.5:
            is_all_time_low = True

        # Score out of 100 combining discount vs 30d avg, discount vs MSRP, and all-time-low bonus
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

    # Daily best-price series for stock-style changes & sparkline
    daily_best_rows = conn.execute(
        """
        SELECT ph.recorded_date, MIN(ph.price) AS best_day_price
        FROM price_history ph
        JOIN retailer_listings rl ON rl.id = ph.listing_id
        WHERE rl.product_id = ?
        GROUP BY ph.recorded_date
        ORDER BY ph.recorded_date ASC
        """,
        (product_id,),
    ).fetchall()
    daily_best = [(r["recorded_date"], float(r["best_day_price"])) for r in daily_best_rows]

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
        "specs": product_row["specs"],
        "capacity_gb": capacity_gb,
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


def get_product_history(conn: sqlite3.Connection, product_id: int, days: int = 30) -> dict[str, Any]:
    """Return daily price history series grouped by retailer for Chart.js."""
    listings = conn.execute(
        """
        SELECT id, retailer
        FROM retailer_listings
        WHERE product_id = ?
        ORDER BY retailer
        """,
        (product_id,),
    ).fetchall()

    dates_set: set[str] = set()
    series: dict[str, dict[str, float]] = {}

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
    datasets = []
    for retailer, date_map in series.items():
        datasets.append(
            {
                "retailer": retailer,
                "prices": [date_map.get(d) for d in sorted_dates],
            }
        )

    return {"dates": sorted_dates, "datasets": datasets}


def get_market_trend(
    conn: sqlite3.Connection, days: int = 30, category: str | None = None
) -> dict[str, Any]:
    """
    Return stock-style market index trend (average of each product's daily best price)
    for the requested timeframe (e.g. 2 for Today, 7 for 1W, 30 for 1M, 365 for 1Y).
    """
    where_clause = "WHERE p.category = ?" if category in ("GPU", "RAM") else ""
    params: tuple = (category,) if category in ("GPU", "RAM") else ()

    rows = conn.execute(
        f"""
        SELECT recorded_date, ROUND(AVG(best_price), 2) AS index_price
        FROM (
            SELECT ph.recorded_date, rl.product_id, MIN(ph.price) AS best_price
            FROM price_history ph
            JOIN retailer_listings rl ON rl.id = ph.listing_id
            JOIN products p ON p.id = rl.product_id
            {where_clause}
            GROUP BY ph.recorded_date, rl.product_id
        )
        GROUP BY recorded_date
        ORDER BY recorded_date DESC
        LIMIT ?
        """,
        (*params, days),
    ).fetchall()

    ordered = list(reversed(rows))
    dates = [r["recorded_date"] for r in ordered]
    prices = [float(r["index_price"]) for r in ordered]

    start_price = prices[0] if prices else 0.0
    end_price = prices[-1] if prices else 0.0
    change_amount = round(end_price - start_price, 2)
    change_pct = round((change_amount / start_price) * 100, 2) if start_price > 0 else 0.0

    return {
        "dates": dates,
        "prices": prices,
        "start_price": start_price,
        "end_price": end_price,
        "change_amount": change_amount,
        "change_pct": change_pct,
    }
