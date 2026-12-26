from __future__ import annotations

import time
from typing import Any

import httpx

DEFAULT_RATES: dict[str, float] = {
    "USD": 1.0,
    "INR": 84.5,
    "GBP": 0.79,
    "EUR": 0.92,
    "CAD": 1.38,
    "AUD": 1.54,
    "JPY": 154.0,
    "SGD": 1.35,
    "AED": 3.67,
    "BRL": 5.85,
}

_fx_cache: dict[str, Any] = {
    "rates": dict(DEFAULT_RATES),
    "source": "static",
    "updated_at": 0.0,
}

FX_TTL_SECONDS = 24 * 60 * 60


async def refresh_fx_rates(force: bool = False) -> dict[str, Any]:
    """Fetch live USD exchange rates from open.er-api.com (no key required) with 24h cache."""
    now = time.time()
    if not force and _fx_cache["source"] == "live" and (now - _fx_cache["updated_at"]) < FX_TTL_SECONDS:
        return dict(_fx_cache)

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get("https://open.er-api.com/v6/latest/USD")
            if resp.status_code == 200:
                data = resp.json()
                api_rates = data.get("rates", {})
                if api_rates:
                    merged = dict(DEFAULT_RATES)
                    for code in merged:
                        if code in api_rates and isinstance(api_rates[code], (int, float)):
                            merged[code] = float(api_rates[code])
                    _fx_cache["rates"] = merged
                    _fx_cache["source"] = "live"
                    _fx_cache["updated_at"] = now
    except Exception:
        # Keep existing cached or static rates on network failure
        pass

    return dict(_fx_cache)


def get_rate(currency: str) -> float:
    return float(_fx_cache["rates"].get(currency, DEFAULT_RATES.get(currency, 1.0)))


def get_fx_snapshot() -> dict[str, Any]:
    return {
        "base": "USD",
        "source": _fx_cache["source"],
        "rates": dict(_fx_cache["rates"]),
    }
