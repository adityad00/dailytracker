# SiliconPulse® (`deals.pixelbugle.com`) — Project Context

> **Purpose**: Single source of truth for continuing development seamlessly across desktop and the mobile Antigravity app.

---

## 1. Live Production & Repository
- **Production URL**: https://deals.pixelbugle.com (hosted on **Railway**, service `siliconpulse-tracker`)
- **GitHub Repository**: https://github.com/adityad00/dailytracker (`main` branch; pushes trigger automatic Railway redeploys)
- **DNS Provider**: Spaceship (`pixelbugle.com`) — `CNAME deals -> fvoabxhi.up.railway.app` and `TXT _railway-verify.deals`
- **Persistent Storage (Railway)**: Volume mounted at `/data` with `TRACKER_DB_PATH=/data/tracker.db`
- **SEO**: `robots.txt` and dynamic `sitemap.xml` are live; `https://deals.pixelbugle.com/sitemap.xml` is submitted in Google Search Console (`sc-domain:pixelbugle.com`) with priority indexing requested.

---

## 2. Tech Stack & Architecture
- **Backend**: Python 3.12, FastAPI, Uvicorn, SQLite (`tracker.db`), `httpx`, `beautifulsoup4`, `pydantic`
- **Frontend**: Vanilla HTML/CSS/JS (`static/`) + **Chart.js 4.4.3** (CDN) + **Space Grotesk** & **JetBrains Mono** (Google Fonts)
- **Deployment**: Docker (`Dockerfile` exposes `$PORT`, defaults to `8000`)

### File Map
| File | Responsibility |
|---|---|
| `app/main.py` | FastAPI app, lifespan (DB init, FX refresh, 24h background scheduler), REST endpoints, `/health`, `/robots.txt`, `/sitemap.xml` |
| `app/database.py` | SQLite schema, safe migrations (`_migrate_products_table`, `_migrate_retailer_listings`), 365-day price history seeding/backfill, 10-region listings, `VERIFIED_PRODUCT_IMAGES` |
| `app/deals.py` | `compute_product_summary`, `get_product_history`, `get_market_trend`, `get_compare_data`, Deal Score (`0–100`) & badges (`All-Time Low`, `Great Deal`, `Good Deal`, `Fair Price`) |
| `app/fetcher.py` | Hybrid daily price checker, HTML price/image extractors, optional multi-region `RAINFOREST_API_KEY` / `KEEPA_API_KEY` Amazon lookups |
| `app/fx.py` | Live USD exchange rates via `open.er-api.com` (24h cache, automatic static fallback) |
| `app/alerts.py` | Price-drop alert evaluator & delivery (`in_app`, `discord`, `telegram`, `email` SMTP) |
| `static/index.html` | Editorial dark/light UI, 3-zone hero + centered chart, Deal cards, Catalog table, Compare/Detail/Alerts/Track modals |
| `static/styles.css` | Dark (`#070709`) & Light (`#f5f5f3`) theme tokens, tactile SVG grain, pill controls, studio product media frames |
| `static/app.js` | State management, Chart.js rendering, SVG sparklines, URL query sync (`?region=...&category=...&product=...`), CSV export |
| `tests/test_api.py` | `pytest` suite (**23 tests** covering API, filters, regions, FX, compare, SEO, and alerts) |

---

## 3. Implemented Features
### Hardware Catalog & Filters
- **GPUs**: Chipset filter (`NVIDIA`, `AMD`, `Intel`) + Focus filter (`Performance`, `Memory (16GB+ VRAM)`)
- **RAM**: Form Factor (`Desktop`, `Laptop (SO-DIMM)`) + Generation (`DDR5`, `DDR4`, `DDR3`)
- **SSDs & Disks**: Storage Type (`NVMe (Gen4/5)`, `SATA SSD`, `Disk (HDD)`)
- **Product Images**: Real verified product photos (`VERIFIED_PRODUCT_IMAGES`) displayed in `150px` studio frames on Deal cards and `58×40px` thumbnails in the Catalog table, with automatic SVG fallback on error.

### Regions & Currencies (10 Countries + Global)
`US` (`USD $`), `IN` (`INR ₹`), `UK` (`GBP £`), `EU` (`EUR €`), `CA` (`CAD CA$`), `AU` (`AUD A$`), `JP` (`JPY ¥`), `SG` (`SGD S$`), `AE` (`AED`), `BR` (`BRL R$`), and `GLOBAL` (compares all regions in `USD $` using live FX rates).

### Analytics, Comparison & Alerts
- **Hero Price Index**: Live index price, `% change` badge, `Period High` / `Period Low` / `Baseline` callouts, dashed baseline, and `Today / 1W / 1M / 1Y` timeframe switcher.
- **Side-by-Side Comparison**: Select 2–3 items via table checkboxes to compare specs, best price, `$/GB`, 30d avg, ATL, and overlaid price history.
- **Price-Drop Alerts**: Set target prices per product & region; evaluated on every 24h sync, manual price update, or `Check Alerts Now`.

---

## 4. Environment Variables (Railway)
- **Required for persistence**: `TRACKER_DB_PATH=/data/tracker.db`
- **Optional (Live Amazon API)**: `KEEPA_API_KEY`, `RAINFOREST_API_KEY`
- **Optional (Alert Channels)**:
  - Discord: `DISCORD_WEBHOOK_URL` (or per-alert webhook URL in UI)
  - Telegram: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
  - Email: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`

---

## 5. Local Development & Testing (Windows PowerShell)
```powershell
# Run tests (23 tests)
.\.venv\Scripts\python.exe -m pytest -v

# Start local dev server
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

---

## 6. Pending / Optional Next Steps
1. **Bing & DuckDuckGo**: Import `pixelbugle.com` into Bing Webmaster Tools from Google Search Console and submit `https://deals.pixelbugle.com/sitemap.xml`.
2. **Cross-Linking**: Add a **"GPU & RAM Deals"** link in `pixelbugle.com` navigation pointing to `https://deals.pixelbugle.com`.
3. **Live API Keys**: Add `KEEPA_API_KEY` or `RAINFOREST_API_KEY` in Railway Variables when ready for 100% live Amazon pricing.
