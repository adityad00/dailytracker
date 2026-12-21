# SiliconPulse — Daily US RAM & GPU Price Tracker

A local-first web application that tracks daily prices for **GPUs** and **RAM kits** across **Amazon, Newegg, Best Buy, and B&H Photo**, highlights the best deals, and visualizes 30-day price history.

## Features
- **Top Deals Spotlight**: Automatically scores and surfaces the best deals based on % below 30-day average, % off MSRP, and All-Time Low status.
- **30-Day Daily Price History**: Interactive Chart.js multi-retailer price charts for every GPU and RAM kit.
- **Hybrid Daily Price Fetcher**:
  - Runs automatically every 24 hours in the background (or on demand via **Run Daily Check**).
  - Attempts live HTML price extraction for configured retailer URLs and falls back cleanly to cached/seeded prices when a retailer blocks or rate-limits scraping.
- **Track Custom Hardware & Manual Updates**: Add any GPU or RAM kit with retailer URLs, or update a retailer's price inline.

## Quick Start

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.

## Run Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
