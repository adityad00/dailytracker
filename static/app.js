const savedRegion = localStorage.getItem("sp_region") || "US";

const state = {
  category: "",
  region: savedRegion,
  search: "",
  dealsOnly: false,
  sort: "deal_score",
  marketDays: 30,
  marketLabel: "1M",
  modalProductId: null,
  modalDays: 30,
  chartInstance: null,
  marketChartInstance: null,
};

const REGION_META = {
  US: { label: "United States", currency: "USD", symbol: "$" },
  IN: { label: "India", currency: "INR", symbol: "₹" },
  UK: { label: "United Kingdom", currency: "GBP", symbol: "£" },
  EU: { label: "Europe", currency: "EUR", symbol: "€" },
  CA: { label: "Canada", currency: "CAD", symbol: "CA$" },
  AU: { label: "Australia", currency: "AUD", symbol: "A$" },
  JP: { label: "Japan", currency: "JPY", symbol: "¥" },
  SG: { label: "Singapore", currency: "SGD", symbol: "S$" },
  AE: { label: "UAE", currency: "AED", symbol: "AED " },
  BR: { label: "Brazil", currency: "BRL", symbol: "R$" },
  GLOBAL: { label: "Global (All Regions)", currency: "USD", symbol: "$" },
};

const CURRENCY_SYMBOLS = {
  USD: "$",
  INR: "₹",
  GBP: "£",
  EUR: "€",
  CAD: "CA$",
  AUD: "A$",
  JPY: "¥",
  SGD: "S$",
  AED: "AED ",
  BRL: "R$",
};

const RETAILER_COLORS = [
  "#f59e0b",
  "#3b82f6",
  "#06b6d4",
  "#10b981",
  "#a855f7",
  "#ec4899",
];

const RANGE_LABELS = {
  2: "Today (vs. Yesterday)",
  7: "Past 1 Week",
  30: "Past 1 Month",
  365: "Past 1 Year",
};

function fmtPrice(val, currency = null) {
  if (val === null || val === undefined) return "—";
  const curr = currency || (REGION_META[state.region] || REGION_META.US).currency;
  const sym = CURRENCY_SYMBOLS[curr] || "$";
  const decimals = curr === "INR" || curr === "JPY" ? 0 : 2;
  return `${sym}${Number(val).toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

function badgeClass(badge) {
  if (badge === "All-Time Low") return "badge-atl";
  if (badge === "Great Deal") return "badge-great";
  if (badge === "Good Deal") return "badge-good";
  return "badge-fair";
}

function formatChange(amount, pct, currency = null) {
  if (amount === undefined || amount === null || Math.abs(amount) < 0.01) {
    return { text: "— 0.0%", cls: "change-flat", color: "#9ca3af" };
  }
  const isDown = amount < 0;
  const arrow = isDown ? "▼" : "▲";
  const sign = isDown ? "-" : "+";
  const absAmt = fmtPrice(Math.abs(amount), currency);
  const absPct = Math.abs(pct).toFixed(1);
  return {
    text: `${arrow} ${sign}${absAmt} (${sign}${absPct}%)`,
    cls: isDown ? "change-down" : "change-up",
    color: isDown ? "#10b981" : "#ef4444",
  };
}

function buildSparklineSVG(values, strokeColor) {
  if (!values || values.length < 2) return "";
  const w = 74;
  const h = 26;
  const pad = 2;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * (w - pad * 2) + pad;
      const y = h - pad - ((v - min) / span) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return `<svg class="sparkline-svg" viewBox="0 0 ${w} ${h}" aria-hidden="true">
    <polyline fill="none" stroke="${strokeColor}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="${points}" />
  </svg>`;
}

function showBanner(msg) {
  const el = document.getElementById("statusBanner");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 6000);
}

async function fetchJSON(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

function syncCategoryUI() {
  document.querySelectorAll("#topModeSwitcher .mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === state.category);
  });
  document.querySelectorAll(".tabs .tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.category === state.category);
  });

  const reg = REGION_META[state.region] || REGION_META.US;
  const catText = state.category ? `${state.category}s` : "GPU & RAM";
  document.getElementById("headerSubtitle").textContent =
    `Daily ${catText} Price Tracker • ${reg.label} (${reg.currency})`;

  const dealsPrefix = state.category ? `Top ${state.category} Deals` : "Today's Top Deals";
  document.getElementById("topDealsHeading").textContent =
    `🔥 ${dealsPrefix} — ${reg.label} (${reg.symbol.trim()})`;
}

async function loadStatus() {
  const data = await fetchJSON("/api/status");
  if (state.category === "GPU") {
    document.getElementById("kpiTotal").textContent = data.gpus;
    document.getElementById("kpiSplit").textContent = "Tracked GPUs";
  } else if (state.category === "RAM") {
    document.getElementById("kpiTotal").textContent = data.ram_kits;
    document.getElementById("kpiSplit").textContent = "Tracked RAM Kits";
  } else {
    document.getElementById("kpiTotal").textContent = data.products;
    document.getElementById("kpiSplit").textContent = `${data.gpus} GPUs • ${data.ram_kits} RAM Kits`;
  }
  document.getElementById("kpiListings").textContent = data.listings;
  if (data.recent_logs && data.recent_logs.length > 0) {
    const latest = data.recent_logs[0];
    document.getElementById("kpiLastSync").textContent = `${latest.live_updated} live / ${latest.fallback_used} cached`;
  }
}

async function loadMarketTrend() {
  const params = new URLSearchParams({
    days: String(state.marketDays),
    region: state.region,
  });
  if (state.category) params.set("category", state.category);

  const data = await fetchJSON(`/api/market-trend?${params.toString()}`);
  const reg = REGION_META[state.region] || REGION_META.US;
  const catLabel = state.category ? `${state.category} Index` : "All Hardware";

  document.getElementById("marketCategoryLabel").textContent = `${catLabel} • ${reg.label}`;
  document.getElementById("marketIndexPrice").textContent = fmtPrice(data.end_price, data.currency);
  document.getElementById("marketRangeLabel").textContent = RANGE_LABELS[state.marketDays] || "";
  document.getElementById("tableTrendLabel").textContent = state.marketLabel;

  const chg = formatChange(data.change_amount, data.change_pct, data.currency);
  const badge = document.getElementById("marketChangeBadge");
  badge.textContent = chg.text;
  badge.className = `change-pill ${chg.cls}`;

  const ctx = document.getElementById("marketChart").getContext("2d");
  if (state.marketChartInstance) state.marketChartInstance.destroy();

  const lineColor = data.change_amount <= 0 ? "#10b981" : "#ef4444";
  const grad = ctx.createLinearGradient(0, 0, 0, 220);
  grad.addColorStop(0, data.change_amount <= 0 ? "rgba(16, 185, 129, 0.28)" : "rgba(239, 68, 68, 0.28)");
  grad.addColorStop(1, "rgba(11, 15, 25, 0.0)");

  state.marketChartInstance = new Chart(ctx, {
    type: "line",
    data: {
      labels: data.dates,
      datasets: [
        {
          label: `Avg Best Price (${data.currency})`,
          data: data.prices,
          borderColor: lineColor,
          backgroundColor: grad,
          fill: true,
          borderWidth: 2.2,
          tension: 0.25,
          pointRadius: data.dates.length <= 10 ? 3 : 0,
          pointHoverRadius: 5,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (c) => `Index Avg: ${fmtPrice(c.parsed.y, data.currency)}`,
          },
        },
      },
      scales: {
        x: {
          ticks: { color: "#9ca3af", maxTicksLimit: 8 },
          grid: { color: "rgba(255,255,255,0.04)" },
        },
        y: {
          ticks: {
            color: "#9ca3af",
            callback: (v) => `${data.currency_symbol}${Number(v).toLocaleString()}`,
          },
          grid: { color: "rgba(255,255,255,0.06)" },
        },
      },
    },
  });
}

async function loadTopDeals() {
  const params = new URLSearchParams({ limit: "4", region: state.region });
  if (state.category) params.set("category", state.category);

  const data = await fetchJSON(`/api/deals?${params.toString()}`);
  const grid = document.getElementById("topDealsGrid");
  grid.innerHTML = "";

  data.deals.forEach((item) => {
    const card = document.createElement("div");
    card.className = "deal-card";
    card.onclick = () => openDetailModal(item.id);

    const diffText =
      item.pct_below_avg > 0
        ? `${item.pct_below_avg}% below 30d avg`
        : item.pct_below_msrp > 0
        ? `${item.pct_below_msrp}% off MSRP`
        : "Best tracked price";

    card.innerHTML = `
      <div class="deal-card-top">
        <span class="badge badge-cat">${item.category}</span>
        <span class="badge ${badgeClass(item.deal_badge)}">${item.deal_badge}</span>
      </div>
      <h3>${item.name}</h3>
      <p class="deal-specs">${item.specs}</p>
      <div class="deal-price-row">
        <div>
          <span class="price-big">${fmtPrice(item.best_price, item.currency)}</span>
          <span class="price-strike">${fmtPrice(item.msrp, item.currency)}</span>
          <div class="deal-specs">${diffText} • on <strong>${item.best_retailer || "—"}</strong></div>
        </div>
        <a href="${item.best_url || "#"}" target="_blank" rel="noopener" class="btn btn-primary btn-sm" onclick="event.stopPropagation()">
          View Deal ↗
        </a>
      </div>
    `;
    grid.appendChild(card);
  });
}

function getChangeKeyForDays(days) {
  if (days <= 2) return "1d";
  if (days <= 7) return "7d";
  if (days <= 30) return "30d";
  return "365d";
}

async function loadProducts() {
  const params = new URLSearchParams({ region: state.region, sort: state.sort });
  if (state.category) params.set("category", state.category);
  if (state.search) params.set("search", state.search);
  if (state.dealsOnly) params.set("deals_only", "true");

  const data = await fetchJSON(`/api/products?${params.toString()}`);
  const tbody = document.getElementById("catalogBody");
  tbody.innerHTML = "";

  const activeDeals = data.products.filter((p) => p.deal_badge !== "Fair Price").length;
  if (!state.search && !state.dealsOnly) {
    document.getElementById("kpiDeals").textContent = activeDeals;
  }

  if (data.products.length === 0) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;color:var(--muted);padding:28px;">No matching hardware found.</td></tr>`;
    return;
  }

  const changeKey = getChangeKeyForDays(state.marketDays);

  data.products.forEach((p) => {
    const chgObj = (p.changes && p.changes[changeKey]) || { amount: 0, pct: 0 };
    const chg = formatChange(chgObj.amount, chgObj.pct, p.currency);
    const spark = buildSparklineSVG(p.sparkline || [], chg.color);

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>
        <div class="prod-name" data-id="${p.id}">${p.name}</div>
        <div class="prod-specs"><span class="badge badge-cat">${p.category}</span> ${p.specs}</div>
      </td>
      <td><strong>${fmtPrice(p.best_price, p.currency)}</strong></td>
      <td>
        <div class="sparkline-cell">
          ${spark}
          <span class="change-pill ${chg.cls}">${chg.text}</span>
        </div>
      </td>
      <td>${p.best_retailer || "—"}</td>
      <td>
        <div>${fmtPrice(p.avg_30d, p.currency)}</div>
        <div class="prod-specs">MSRP ${fmtPrice(p.msrp, p.currency)}</div>
      </td>
      <td>${fmtPrice(p.all_time_low, p.currency)}</td>
      <td>${p.price_per_gb !== null ? `${fmtPrice(p.price_per_gb, p.currency)}/GB` : "—"}</td>
      <td><span class="badge ${badgeClass(p.deal_badge)}">${p.deal_badge}</span></td>
      <td>
        <div class="actions-cell">
          <button class="btn btn-secondary btn-sm history-btn" data-id="${p.id}">📈 History</button>
          <a class="btn btn-primary btn-sm" href="${p.best_url || "#"}" target="_blank" rel="noopener">Buy ↗</a>
          <button class="btn btn-danger btn-sm delete-btn" data-id="${p.id}" title="Remove">✕</button>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  });

  tbody.querySelectorAll(".prod-name, .history-btn").forEach((el) => {
    el.addEventListener("click", () => openDetailModal(Number(el.dataset.id)));
  });

  tbody.querySelectorAll(".delete-btn").forEach((el) => {
    el.addEventListener("click", async () => {
      const id = Number(el.dataset.id);
      await fetchJSON(`/api/products/${id}`, { method: "DELETE" });
      showBanner("Removed product from tracker.");
      await refreshAllViews();
    });
  });
}

async function openDetailModal(productId, days = state.modalDays) {
  state.modalProductId = productId;
  state.modalDays = days;

  document.querySelectorAll("#modalTimeGroup .pill").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.days) === days);
  });

  const data = await fetchJSON(`/api/products/${productId}?days=${days}&region=${state.region}`);
  const p = data.product;
  const history = data.history;

  document.getElementById("detailCategory").textContent = p.category;
  document.getElementById("detailTitle").textContent = p.name;
  document.getElementById("detailSpecs").textContent = `${p.specs} • ${(REGION_META[state.region] || REGION_META.US).label}`;

  const chgKey = getChangeKeyForDays(days);
  const chgObj = (p.changes && p.changes[chgKey]) || { amount: 0, pct: 0 };
  const chg = formatChange(chgObj.amount, chgObj.pct, p.currency);
  const detailChgBadge = document.getElementById("detailChangeBadge");
  detailChgBadge.textContent = `${chg.text} (${RANGE_LABELS[days] || ""})`;
  detailChgBadge.className = `change-pill ${chg.cls}`;

  document.getElementById("detailMetrics").innerHTML = `
    <div class="metric-box"><span>Best Price</span><strong class="accent-green">${fmtPrice(p.best_price, p.currency)}</strong></div>
    <div class="metric-box"><span>30-Day Avg</span><strong>${fmtPrice(p.avg_30d, p.currency)}</strong></div>
    <div class="metric-box"><span>All-Time Low</span><strong>${fmtPrice(p.all_time_low, p.currency)}</strong></div>
    <div class="metric-box"><span>MSRP</span><strong>${fmtPrice(p.msrp, p.currency)}</strong></div>
    <div class="metric-box"><span>Deal Score</span><strong>${p.deal_score}/100</strong></div>
  `;

  const ctx = document.getElementById("priceChart").getContext("2d");
  if (state.chartInstance) state.chartInstance.destroy();

  state.chartInstance = new Chart(ctx, {
    type: "line",
    data: {
      labels: history.dates,
      datasets: history.datasets.map((ds, idx) => ({
        label: ds.retailer,
        data: ds.prices,
        borderColor: RETAILER_COLORS[idx % RETAILER_COLORS.length],
        backgroundColor: "transparent",
        borderWidth: 2,
        tension: 0.25,
        pointRadius: history.dates.length <= 14 ? 3 : 0,
        pointHoverRadius: 5,
        spanGaps: true,
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: "#e5e7eb" } },
      },
      scales: {
        x: { ticks: { color: "#9ca3af", maxTicksLimit: 8 }, grid: { color: "rgba(255,255,255,0.05)" } },
        y: {
          ticks: {
            color: "#9ca3af",
            callback: (v) => `${history.currency_symbol}${Number(v).toLocaleString()}`,
          },
          grid: { color: "rgba(255,255,255,0.07)" },
        },
      },
    },
  });

  const list = document.getElementById("retailerList");
  list.innerHTML = "";
  p.retailers.forEach((r) => {
    const localNote =
      state.region === "GLOBAL" && r.local_currency !== "USD"
        ? ` (${fmtPrice(r.local_price, r.local_currency)} local)`
        : "";
    const row = document.createElement("div");
    row.className = "retailer-row";
    row.innerHTML = `
      <div class="retailer-meta">
        <strong>${r.retailer} — ${fmtPrice(r.current_price, p.currency)}${localNote}</strong>
        <span class="retailer-status">Status: ${r.last_status} • Low: ${fmtPrice(r.all_time_low, p.currency)}</span>
      </div>
      <div class="retailer-actions">
        <input type="number" step="0.01" class="input inline-price-input" value="${r.local_price ?? ""}" aria-label="Update ${r.retailer} local price" />
        <button class="btn btn-secondary btn-sm save-price-btn">Update (${r.local_currency})</button>
        <a href="${r.url}" target="_blank" rel="noopener" class="btn btn-primary btn-sm">Open ↗</a>
      </div>
    `;

    row.querySelector(".save-price-btn").addEventListener("click", async () => {
      const val = Number(row.querySelector(".inline-price-input").value);
      if (!val || val <= 0) return;
      await fetchJSON(`/api/products/${p.id}/price`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          retailer: r.raw_retailer,
          region: r.region,
          price: val,
          in_stock: true,
        }),
      });
      showBanner(`Updated ${r.retailer} price for ${p.name}.`);
      await openDetailModal(p.id, state.modalDays);
      await refreshAllViews();
    });

    list.appendChild(row);
  });

  document.getElementById("detailModal").classList.remove("hidden");
}

async function refreshAllViews() {
  syncCategoryUI();
  await Promise.all([loadStatus(), loadMarketTrend(), loadTopDeals(), loadProducts()]);
}

// Top-level GPU / RAM Mode Switcher (switches entire UI)
document.querySelectorAll("#topModeSwitcher .mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.category = btn.dataset.mode;
    refreshAllViews();
  });
});

// Country / Global Selector
const regionSelect = document.getElementById("regionSelect");
regionSelect.value = state.region;
regionSelect.addEventListener("change", (e) => {
  state.region = e.target.value;
  localStorage.setItem("sp_region", state.region);
  refreshAllViews();
});

// Market Timeframe Controls
document.querySelectorAll("#marketTimeGroup .pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#marketTimeGroup .pill").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.marketDays = Number(btn.dataset.days);
    state.marketLabel = btn.dataset.label;
    loadMarketTrend();
    loadProducts();
  });
});

document.querySelectorAll("#modalTimeGroup .pill").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (state.modalProductId !== null) {
      openDetailModal(state.modalProductId, Number(btn.dataset.days));
    }
  });
});

// Catalog Tabs (kept in sync with top mode switcher)
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    state.category = tab.dataset.category;
    refreshAllViews();
  });
});

document.getElementById("searchInput").addEventListener("input", (e) => {
  state.search = e.target.value.trim();
  loadProducts();
});

document.getElementById("sortSelect").addEventListener("change", (e) => {
  state.sort = e.target.value;
  loadProducts();
});

document.getElementById("dealsOnlyToggle").addEventListener("change", (e) => {
  state.dealsOnly = e.target.checked;
  loadProducts();
});

document.getElementById("refreshBtn").addEventListener("click", async () => {
  const btn = document.getElementById("refreshBtn");
  const spinner = document.getElementById("refreshSpinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");
  try {
    const res = await fetchJSON("/api/refresh", { method: "POST" });
    showBanner(
      `Daily check complete (${res.date}): ${res.live_updated} live updated, ${res.fallback_used} cached fallback.`
    );
    await refreshAllViews();
  } catch (err) {
    showBanner(`Refresh error: ${err.message}`);
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
});

document.getElementById("addProductBtn").addEventListener("click", () => {
  document.getElementById("addModal").classList.remove("hidden");
});

document.querySelectorAll("[data-close]").forEach((el) => {
  el.addEventListener("click", () => {
    document.getElementById(el.dataset.close).classList.add("hidden");
  });
});

document.getElementById("addProductForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const payload = {
    name: fd.get("name"),
    brand: fd.get("brand"),
    category: fd.get("category"),
    specs: fd.get("specs"),
    capacity_gb: Number(fd.get("capacity_gb")),
    msrp: Number(fd.get("msrp")),
    listings: [
      {
        retailer: fd.get("retailer"),
        region: fd.get("region"),
        url: fd.get("url"),
        price: Number(fd.get("price")),
      },
    ],
  };

  try {
    await fetchJSON("/api/products", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    e.target.reset();
    document.getElementById("addModal").classList.add("hidden");
    showBanner(`Added "${payload.name}" to daily tracker.`);
    await refreshAllViews();
  } catch (err) {
    showBanner(`Could not add product: ${err.message}`);
  }
});

document.getElementById("exportCsvBtn").addEventListener("click", async () => {
  const params = new URLSearchParams({ region: state.region, sort: state.sort });
  if (state.category) params.set("category", state.category);
  if (state.search) params.set("search", state.search);
  if (state.dealsOnly) params.set("deals_only", "true");

  const data = await fetchJSON(`/api/products?${params.toString()}`);
  const header = ["Name", "Category", "Region", "Currency", "Best Price", "Best Retailer", "30d Avg", "All-Time Low", "MSRP", "Deal Badge", "URL"];
  const rows = data.products.map((p) => [
    `"${p.name.replace(/"/g, '""')}"`,
    p.category,
    p.region,
    p.currency,
    p.best_price ?? "",
    `"${(p.best_retailer || "").replace(/"/g, '""')}"`,
    p.avg_30d ?? "",
    p.all_time_low ?? "",
    p.msrp ?? "",
    p.deal_badge,
    p.best_url ?? "",
  ]);
  const csv = [header.join(","), ...rows.map((r) => r.join(","))].join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `siliconpulse-${state.region.toLowerCase()}-${state.category ? state.category.toLowerCase() : "all"}.csv`;
  a.click();
});

// Initial load
refreshAllViews();
