# SiliconPulse® (`deals.pixelbugle.com`) — Project Context

> **Purpose**: Single source of truth for continuing development seamlessly across desktop and the mobile Antigravity app.

---

## 1. Live Production & Repository
- **Production URL**: https://deals.pixelbugle.com (hosted on **Railway**, service `siliconpulse-tracker`)
- **GitHub Repository**: https://github.com/adityad00/dailytracker (`main` branch; pushes trigger automatic Railway redeploys)
- **DNS Provider**: Spaceship (`pixelbugle.com`) — `CNAME deals -> fvoabxhi.up.railway.app` and `TXT _railway-verify.deals`
- **Persistent Storage (Railway)**: Volume mounted at `/data` with `TRACKER_DB_PATH=/data/tracker.db`
- **SEO**: `robots.txt`, dynamic `sitemap.xml`, RSS feed (`/deals.xml`), JSON-LD (`WebSite` + `Product`/`Offer`), and product `og:image` tags are live; `https://deals.pixelbugle.com/sitemap.xml` is submitted in Google Search Console (`sc-domain:pixelbugle.com`) and Bing Webmaster Tools.

---

## 2. Tech Stack & Architecture
- **Backend**: Python 3.12, FastAPI, Uvicorn, SQLite (`tracker.db`), `httpx`, `beautifulsoup4`, `pydantic`
- **Frontend**: Vanilla HTML/CSS/JS (`static/`) + **Chart.js 4.4.3** (CDN) + **Space Grotesk** & **JetBrains Mono** (Google Fonts)
- **Deployment**: Docker (`Dockerfile` exposes `$PORT`, defaults to `8000`)

### File Map
| File | Responsibility |
|---|---|
| `app/main.py` | FastAPI app, lifespan (DB init, FX refresh, 24h scheduler), REST endpoints, `/admin`, `/api/admin/visitors`, `/health`, `/robots.txt`, `/sitemap.xml`, `/deals.xml` |
| `app/security.py` | Admin auth (`ADMIN_SECRET`), IP allowlist (`admin_ips.txt` + `ADMIN_ALLOWED_IPS`), SSRF retailer/webhook allowlists |
| `app/seo.py` | Dynamic `<title>`, canonicals, `og:image`, RSS link, and unicode-escaped JSON-LD (`WebSite` / `Product` + `Offer`) |
| `app/database.py` | SQLite schema (`products`, `retailer_listings`, `price_history`, `price_alerts`, `alert_events`, `page_views`), safe migrations, 365-day seeding, 10-region listings |
| `app/deals.py` | `compute_product_summary`, `get_product_history`, `get_market_trend`, `get_compare_data`, Deal Score (`0–100`) & badges (`All-Time Low`, `Great Deal`, `Good Deal`, `Fair Price`) |
| `app/fetcher.py` | Hybrid daily price checker (`follow_redirects=False` + allowlist check), HTML price/image extractors, optional `RAINFOREST_API_KEY` / `KEEPA_API_KEY` |
| `app/fx.py` | Live USD exchange rates via `open.er-api.com` (24h cache, automatic static fallback) |
| `app/alerts.py` | Price-drop alert evaluator & delivery (`in_app`, plus server-side `discord`/`telegram`/`email` with Discord webhook allowlist) |
| `static/index.html` | Public read-only editorial dark/light UI, hero + chart, Deal cards, Catalog table, Compare/Detail/In-App Alerts modals |
| `static/admin.html` | Protected `/admin` console (IP-restricted + `ADMIN_SECRET`) for Visitor Analytics, Sync, Add Product, Price Updates, Delete, and Alert Checks |
| `static/styles.css` | Dark (`#070709`) & Light (`#f5f5f3`) theme tokens, tactile SVG grain, pill controls, studio product media frames |
| `static/app.js` | XSS-escaped rendering (`escapeHtml`, `safeHttpUrl`), Chart.js charts, SVG sparklines, per-browser `X-Alert-Token`, Copy Deal button, URL query sync, CSV export |
| `admin_ips.txt` | Authorized IPv4/IPv6/CIDR allowlist for `/admin` and admin write APIs |
| `tests/test_api.py` | `pytest` suite (**32 tests** covering API, filters, regions, FX, compare, SEO/RSS/JSON-LD, A1–A4 security, IP allowlist, visitor analytics, and expanded US/IN/EU retailers/catalog) |

---

## 3. Implemented Features
### Hardware Catalog & Filters (86 Products)
- **GPUs (30)**: Chipset filter (`NVIDIA`, `AMD`, `Intel`) + Focus filter (`Performance`, `Memory (16GB+ VRAM)`) — covers **NVIDIA** (RTX 50 / RTX 40 / RTX 30 / RTX 20 / GTX 16), **AMD** (RX 9000 / RX 7000 / RX 6000), and **Intel** (Arc Battlemage B-series & Alchemist A-series)
- **RAM (28)**: Form Factor (`Desktop`, `Laptop (SO-DIMM)`) + Generation (`DDR5`, `DDR4`, `DDR3`) — Corsair, G.Skill, Crucial, Kingston, Samsung, Foxin, ADATA/XPG, Patriot, TEAMGROUP
- **SSDs & Disks (28)**: Storage Type (`NVMe (Gen3/4/5)`, `SATA SSD`, `Disk (HDD)`) — Samsung, Western Digital, Kingston, Crucial, Foxin, SK hynix, Lexar, Corsair, Seagate
- **Product Images**: Real verified product photos (`VERIFIED_PRODUCT_IMAGES`) displayed in `150px` studio frames on Deal cards and `58×40px` thumbnails in the Catalog table, with automatic SVG fallback on error.

### Regions & Currencies (10 Countries + Global)
`US` (`USD $` — 7 stores: Amazon, Newegg, Best Buy, B&H, Micro Center, Walmart, Adorama), `IN` (`INR ₹` — 8 stores: Amazon.in, MDComputers, Vedant, PrimeABGB, Computech Store, EliteHubs, PCStudio, Flipkart), `EU` (`EUR €` — 7 stores: Amazon DE, Mindfactory, Alternate, Caseking, Computeruniverse, Proshop, Galaxus), `UK` (`GBP £`), `CA` (`CAD CA$`), `AU` (`AUD A$`), `JP` (`JPY ¥`), `SG` (`SGD S$`), `AE` (`AED`), `BR` (`BRL R$`), and `GLOBAL` (compares all regions in `USD $` using live FX rates).

### Analytics, Comparison, Security & Admin
- **Hero Price Index**: Live index price, `% change` badge, `Period High` / `Period Low` / `Baseline` callouts, dashed baseline, and `Today / 1W / 1M / 1Y` timeframe switcher.
- **Side-by-Side Comparison & Sharing**: Compare 2–3 items via checkboxes; 1-click **Copy** button on deal cards copies formatted deal summary + direct `?product=` link.
- **Privacy-Friendly Visitor Analytics (`/admin`)**: Tracks human page views in `page_views` (daily salted `visitor_hash`, bots excluded) with ISO country detection (`CF-IPCountry` or background `api.country.is` lookup), displayed in `/admin` (Today, 7d, All-Time, Daily 14d, Top Pages 7d, Top Countries 7d).
- **Security Hardening (A1–A4)**:
  - **A1**: Write routes require `ADMIN_SECRET` (`X-Admin-Secret` / Bearer); write controls removed from public UI and moved to `/admin`.
  - **A2**: `escapeHtml()` & `safeHttpUrl()` across all frontend renderers; `http(s)` URL validation on server.
  - **A3**: SSRF retailer domain allowlist + `https://discord.com/api/webhooks/` prefix check + `follow_redirects=False`.
  - **A4**: Public alerts restricted to `in_app` only, isolated per browser via `X-Alert-Token`, with `destination` omitted from API responses.
  - **Admin IP Allowlist**: Combined from `admin_ips.txt` and `ADMIN_ALLOWED_IPS` env var.

---

## 4. Environment Variables (Railway)
- **Required for persistence**: `TRACKER_DB_PATH=/data/tracker.db`
- **Required for `/admin` & writes**: `ADMIN_SECRET` (random 32+ char secret)
- **Optional (Admin IP allowlist)**: `ADMIN_ALLOWED_IPS` (comma-separated IPs/CIDRs, merged with `admin_ips.txt`), `ADMIN_ALLOWED_IPS_FILE`
- **Optional (Live Amazon API)**: `KEEPA_API_KEY`, `RAINFOREST_API_KEY`
- **Optional (Alert Channels)**:
  - Discord: `DISCORD_WEBHOOK_URL`
  - Telegram: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
  - Email: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`

---

## 5. Local Development & Testing (Windows PowerShell)
```powershell
# Run tests (31 tests)
.\.venv\Scripts\python.exe -m pytest -v

# Start local dev server
$env:ADMIN_SECRET="dev-secret"
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

---

## 6. Pending / Optional Next Steps
1. **Cross-Linking**: Add a **"GPU & RAM Deals"** link in `pixelbugle.com` navigation pointing to `https://deals.pixelbugle.com`.
2. **Live API Keys**: Add `KEEPA_API_KEY` or `RAINFOREST_API_KEY` in Railway Variables when ready for 100% live Amazon pricing.
3. **Community Distribution**: Share all-time-low deal links in `r/IndianGaming`, `r/buildapcsales`, and PC-building Discords.
