const urlParams = new URLSearchParams(window.location.search);
const paramRegion = (urlParams.get("region") || "").toUpperCase();
const paramCategory = (urlParams.get("category") || "").toUpperCase();
const paramProduct = Number(urlParams.get("product") || 0);

const savedRegion = localStorage.getItem("sp_region") || "US";

const state = {
  category: paramCategory === "GPU" || paramCategory === "RAM" || paramCategory === "SSD" ? paramCategory : "",
  subcategory: "",
  gpuFocus: "",
  region: paramRegion || savedRegion,
  search: "",
  dealsOnly: false,
  sort: "deal_score",
  marketDays: 30,
  marketLabel: "1M",
  // Set from the address, so the first refresh keeps a shared ?product= link intact.
  modalProductId: paramProduct > 0 ? paramProduct : null,
  modalProductName: "",
  modalDays: 30,
  compareIds: [],
  compareDays: 30,
  chartInstance: null,
  marketChartInstance: null,
  compareChartInstance: null,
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

function getChartTheme() {
  const isLight = document.documentElement.getAttribute("data-theme") === "light";
  return {
    tick: isLight ? "#52525b" : "#8b8b96",
    grid: isLight ? "rgba(11,11,14,0.07)" : "rgba(255,255,255,0.045)",
    baseline: isLight ? "rgba(11,11,14,0.28)" : "rgba(255,255,255,0.22)",
    legend: isLight ? "#18181b" : "#e4e4e7",
  };
}

function renderProductMedia(item) {
  const svg = getProductArtworkSVG(item);
  if (item.image_url && (item.image_url.startsWith("http") || item.image_url.startsWith("/"))) {
    const safeAlt = (item.name || "Product").replace(/"/g, "&quot;");
    const safeUrl = item.image_url.replace(/"/g, "&quot;");
    return `<img src="${safeUrl}" alt="${safeAlt}" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='block';" /><span style="display:none;width:100%;height:100%;">${svg}</span>`;
  }
  return svg;
}

function getProductArtworkSVG(item) {
  const name = (item.name || "").toLowerCase();
  const isRadeon = name.includes("radeon") || name.includes("rx ");
  const isIntel = name.includes("arc");
  const isRgb = name.includes("rgb") || name.includes("delta") || name.includes("trident");
  const accent = isRadeon ? "#ef4444" : isIntel ? "#38bdf8" : "#10b981";

  if (item.category === "SSD") {
    const sub = (item.subcategory || "").toLowerCase();
    const specsLower = (item.specs || "").toLowerCase();
    if (sub === "nvme" || specsLower.includes("nvme")) {
      return `<svg viewBox="0 0 180 90" fill="none" aria-hidden="true">
        <rect x="20" y="30" width="140" height="30" rx="4" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-opacity="0.25" />
        <rect x="30" y="36" width="32" height="18" rx="2" fill="#10b981" fill-opacity="0.25" stroke="#10b981" stroke-opacity="0.6" />
        <rect x="70" y="36" width="36" height="18" rx="2" fill="currentColor" fill-opacity="0.16" />
        <rect x="114" y="36" width="34" height="18" rx="2" fill="currentColor" fill-opacity="0.16" />
        <path d="M16 38h4M16 45h4M16 52h4" stroke="#eab308" stroke-width="2" stroke-linecap="round" />
      </svg>`;
    }
    if (sub === "sata" || specsLower.includes("sata iii")) {
      return `<svg viewBox="0 0 180 90" fill="none" aria-hidden="true">
        <rect x="36" y="16" width="108" height="58" rx="7" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-opacity="0.25" />
        <rect x="48" y="26" width="52" height="8" rx="2" fill="#22d3ee" fill-opacity="0.55" />
        <rect x="48" y="42" width="84" height="20" rx="3" fill="currentColor" fill-opacity="0.1" />
        <circle cx="44" cy="22" r="2" fill="currentColor" fill-opacity="0.35" />
        <circle cx="136" cy="22" r="2" fill="currentColor" fill-opacity="0.35" />
        <circle cx="44" cy="68" r="2" fill="currentColor" fill-opacity="0.35" />
        <circle cx="136" cy="68" r="2" fill="currentColor" fill-opacity="0.35" />
      </svg>`;
    }
    return `<svg viewBox="0 0 180 90" fill="none" aria-hidden="true">
      <rect x="34" y="14" width="112" height="62" rx="7" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-opacity="0.25" />
      <circle cx="84" cy="45" r="22" stroke="currentColor" stroke-opacity="0.3" stroke-width="1.5" />
      <circle cx="84" cy="45" r="6" fill="#f59e0b" fill-opacity="0.7" />
      <path d="M114 28l-14 22" stroke="currentColor" stroke-opacity="0.55" stroke-width="2" stroke-linecap="round" />
    </svg>`;
  }

  if (item.category === "RAM") {
    const barColor = isRgb ? "#10b981" : "rgba(161,161,170,0.55)";
    const barColor2 = isRgb ? "#22d3ee" : "rgba(161,161,170,0.35)";
    return `<svg viewBox="0 0 180 90" fill="none" aria-hidden="true">
      <rect x="20" y="16" width="140" height="22" rx="4" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-opacity="0.22" />
      <rect x="26" y="18" width="128" height="4" rx="2" fill="${barColor}" />
      <rect x="34" y="26" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <rect x="64" y="26" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <rect x="94" y="26" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <rect x="124" y="26" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <path d="M28 38v4M36 38v4M44 38v4M52 38v4M68 38v4M76 38v4M84 38v4M92 38v4M108 38v4M116 38v4M124 38v4M132 38v4M148 38v4" stroke="#eab308" stroke-opacity="0.65" stroke-width="1.5" stroke-linecap="round" />
      <rect x="20" y="50" width="140" height="22" rx="4" fill="currentColor" fill-opacity="0.08" stroke="currentColor" stroke-opacity="0.22" />
      <rect x="26" y="52" width="128" height="4" rx="2" fill="${barColor2}" />
      <rect x="34" y="60" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <rect x="64" y="60" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <rect x="94" y="60" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <rect x="124" y="60" width="22" height="8" rx="1.5" fill="currentColor" fill-opacity="0.16" />
      <path d="M28 72v4M36 72v4M44 72v4M52 72v4M68 72v4M76 72v4M84 72v4M92 72v4M108 72v4M116 72v4M124 72v4M132 72v4M148 72v4" stroke="#eab308" stroke-opacity="0.65" stroke-width="1.5" stroke-linecap="round" />
    </svg>`;
  }

  const isTriple = name.includes("tuf") || name.includes("xtx") || name.includes("7800") || name.includes("qick");
  const fans = isTriple
    ? `<circle cx="52" cy="45" r="15" stroke="currentColor" stroke-opacity="0.35" stroke-width="1.5" />
       <circle cx="52" cy="45" r="4" fill="${accent}" />
       <circle cx="90" cy="45" r="15" stroke="currentColor" stroke-opacity="0.35" stroke-width="1.5" />
       <circle cx="90" cy="45" r="4" fill="${accent}" />
       <circle cx="128" cy="45" r="15" stroke="currentColor" stroke-opacity="0.35" stroke-width="1.5" />
       <circle cx="128" cy="45" r="4" fill="${accent}" />`
    : `<circle cx="64" cy="45" r="18" stroke="currentColor" stroke-opacity="0.35" stroke-width="1.5" />
       <circle cx="64" cy="45" r="5" fill="${accent}" />
       <circle cx="116" cy="45" r="18" stroke="currentColor" stroke-opacity="0.35" stroke-width="1.5" />
       <circle cx="116" cy="45" r="5" fill="${accent}" />`;

  return `<svg viewBox="0 0 180 90" fill="none" aria-hidden="true">
    <rect x="18" y="18" width="144" height="54" rx="8" fill="currentColor" fill-opacity="0.07" stroke="currentColor" stroke-opacity="0.24" stroke-width="1.4" />
    <path d="M18 32h144M18 58h144" stroke="currentColor" stroke-opacity="0.07" />
    <rect x="26" y="21" width="38" height="3" rx="1.5" fill="${accent}" />
    ${fans}
    <path d="M36 72v6M44 72v6M52 72v6M60 72v6M68 72v6M76 72v6M84 72v6" stroke="#eab308" stroke-opacity="0.65" stroke-width="2" stroke-linecap="round" />
    <rect x="12" y="14" width="6" height="62" rx="2" fill="currentColor" fill-opacity="0.25" />
  </svg>`;
}

function syncCategoryUI() {
  document.querySelectorAll("#topModeSwitcher .mode-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === state.category);
  });
  document.querySelectorAll("#heroModeSwitcher .hero-switch-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === state.category);
  });
  document.querySelectorAll(".tabs .tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.category === state.category);
  });

  const reg = REGION_META[state.region] || REGION_META.US;
  const catText = state.category ? `${state.category}s` : "GPU, RAM & SSD";
  document.getElementById("headerSubtitle").textContent =
    `Daily ${catText} Price Tracker • ${reg.label} (${reg.currency})`;

  const dealsPrefix = state.category ? `Top ${state.category} Deals` : "Today's Top Deals";
  document.getElementById("topDealsHeading").textContent =
    `${dealsPrefix} — ${reg.label} (${reg.symbol.trim()})`;

  renderSubFilters();
}

function renderSubFilters() {
  const bar = document.getElementById("subFiltersBar");
  if (!bar) return;

  if (!state.category) {
    bar.classList.add("hidden");
    bar.innerHTML = "";
    return;
  }

  bar.classList.remove("hidden");
  if (state.category === "GPU") {
    bar.innerHTML = `
      <div class="sub-filter-group">
        <span class="micro-label">CHIPSET</span>
        <div class="pill-group" data-subgrp="sub">
          <button class="pill ${state.subcategory === "" ? "active" : ""}" data-sub="">All</button>
          <button class="pill ${state.subcategory === "NVIDIA" ? "active" : ""}" data-sub="NVIDIA">NVIDIA</button>
          <button class="pill ${state.subcategory === "AMD" ? "active" : ""}" data-sub="AMD">AMD</button>
          <button class="pill ${state.subcategory === "Intel" ? "active" : ""}" data-sub="Intel">Intel</button>
        </div>
      </div>
      <div class="sub-filter-group">
        <span class="micro-label">FOCUS</span>
        <div class="pill-group" data-subgrp="focus">
          <button class="pill ${state.gpuFocus === "" ? "active" : ""}" data-focus="">All</button>
          <button class="pill ${state.gpuFocus === "performance" ? "active" : ""}" data-focus="performance">Performance</button>
          <button class="pill ${state.gpuFocus === "memory" ? "active" : ""}" data-focus="memory">Memory (16GB+ VRAM)</button>
        </div>
      </div>
    `;
  } else if (state.category === "RAM") {
    bar.innerHTML = `
      <div class="sub-filter-group">
        <span class="micro-label">FORM FACTOR</span>
        <div class="pill-group" data-subgrp="focus">
          <button class="pill ${state.gpuFocus === "" ? "active" : ""}" data-focus="">All</button>
          <button class="pill ${state.gpuFocus === "Desktop" ? "active" : ""}" data-focus="Desktop">Desktop</button>
          <button class="pill ${state.gpuFocus === "Laptop" ? "active" : ""}" data-focus="Laptop">Laptop (SO-DIMM)</button>
        </div>
      </div>
      <div class="sub-filter-group">
        <span class="micro-label">GENERATION</span>
        <div class="pill-group" data-subgrp="sub">
          <button class="pill ${state.subcategory === "" ? "active" : ""}" data-sub="">All</button>
          <button class="pill ${state.subcategory === "DDR5" ? "active" : ""}" data-sub="DDR5">DDR5</button>
          <button class="pill ${state.subcategory === "DDR4" ? "active" : ""}" data-sub="DDR4">DDR4</button>
          <button class="pill ${state.subcategory === "DDR3" ? "active" : ""}" data-sub="DDR3">DDR3</button>
        </div>
      </div>
    `;
  } else if (state.category === "SSD") {
    bar.innerHTML = `
      <div class="sub-filter-group">
        <span class="micro-label">STORAGE TYPE</span>
        <div class="pill-group" data-subgrp="sub">
          <button class="pill ${state.subcategory === "" ? "active" : ""}" data-sub="">All</button>
          <button class="pill ${state.subcategory === "NVMe" ? "active" : ""}" data-sub="NVMe">NVMe (Gen4/5)</button>
          <button class="pill ${state.subcategory === "SATA" ? "active" : ""}" data-sub="SATA">SATA SSD</button>
          <button class="pill ${state.subcategory === "Disk" ? "active" : ""}" data-sub="Disk">Disk (HDD)</button>
        </div>
      </div>
    `;
  }

  bar.querySelectorAll("[data-sub]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.subcategory = btn.dataset.sub;
      renderSubFilters();
      loadProducts();
    });
  });

  bar.querySelectorAll("[data-focus]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.gpuFocus = btn.dataset.focus;
      renderSubFilters();
      loadProducts();
    });
  });
}

async function loadStatus() {
  const data = await fetchJSON("/api/status");
  if (state.category === "GPU") {
    document.getElementById("kpiTotal").textContent = data.gpus;
    document.getElementById("kpiSplit").textContent = "Tracked GPUs";
  } else if (state.category === "RAM") {
    document.getElementById("kpiTotal").textContent = data.ram_kits;
    document.getElementById("kpiSplit").textContent = "Tracked RAM Kits";
  } else if (state.category === "SSD") {
    document.getElementById("kpiTotal").textContent = data.ssds;
    document.getElementById("kpiSplit").textContent = "NVMe • SATA • Disk";
  } else {
    document.getElementById("kpiTotal").textContent = data.products;
    document.getElementById("kpiSplit").textContent = `${data.gpus} GPUs • ${data.ram_kits} RAM • ${data.ssds} SSDs`;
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

  const prices = data.prices || [];
  const highVal = prices.length ? Math.max(...prices) : null;
  const lowVal = prices.length ? Math.min(...prices) : null;
  const baseVal = prices.length ? prices[0] : null;
  const highEl = document.getElementById("chartHighVal");
  const lowEl = document.getElementById("chartLowVal");
  const baseEl = document.getElementById("chartBaseVal");
  if (highEl) highEl.textContent = fmtPrice(highVal, data.currency);
  if (lowEl) lowEl.textContent = fmtPrice(lowVal, data.currency);
  if (baseEl) baseEl.textContent = fmtPrice(baseVal, data.currency);

  const ctx = document.getElementById("marketChart").getContext("2d");
  if (state.marketChartInstance) state.marketChartInstance.destroy();

  const theme = getChartTheme();
  const lineColor = data.change_amount <= 0 ? "#10b981" : "#ef4444";
  const grad = ctx.createLinearGradient(0, 0, 0, 240);
  grad.addColorStop(0, data.change_amount <= 0 ? "rgba(16, 185, 129, 0.28)" : "rgba(239, 68, 68, 0.24)");
  grad.addColorStop(1, "rgba(0, 0, 0, 0.0)");

  const pointRadii = prices.map((_, idx) =>
    idx === prices.length - 1 ? 4.5 : prices.length <= 10 ? 3 : 0
  );
  const baselineSeries = baseVal !== null ? prices.map(() => baseVal) : [];

  state.marketChartInstance = new Chart(ctx, {
    type: "line",
    data: {
      labels: data.dates,
      datasets: [
        {
          label: `Avg Best Price (${data.currency})`,
          data: prices,
          borderColor: lineColor,
          backgroundColor: grad,
          fill: true,
          borderWidth: 2.3,
          tension: 0.25,
          pointRadius: pointRadii,
          pointBackgroundColor: lineColor,
          pointBorderColor: "#fff",
          pointBorderWidth: 1.5,
          pointHoverRadius: 5,
        },
        {
          label: "Period Baseline",
          data: baselineSeries,
          borderColor: theme.baseline,
          borderWidth: 1.2,
          borderDash: [5, 5],
          pointRadius: 0,
          fill: false,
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
            label: (c) =>
              c.datasetIndex === 0
                ? `Index: ${fmtPrice(c.parsed.y, data.currency)}`
                : `Baseline: ${fmtPrice(c.parsed.y, data.currency)}`,
          },
        },
      },
      scales: {
        x: {
          ticks: { color: theme.tick, maxTicksLimit: 9 },
          grid: { display: false },
          border: { display: false },
        },
        y: {
          ticks: {
            color: theme.tick,
            maxTicksLimit: 6,
            callback: (v) => `${data.currency_symbol}${Number(v).toLocaleString()}`,
          },
          grid: { color: theme.grid },
          border: { display: false },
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
      <div class="deal-media">${renderProductMedia(item)}</div>
      <h3>${item.name}</h3>
      <p class="deal-specs">${item.specs}</p>
      <div class="deal-price-row">
        <div>
          <span class="price-big">${fmtPrice(item.best_price, item.currency)}</span>
          <span class="price-strike">${fmtPrice(item.msrp, item.currency)}</span>
          <div class="deal-specs">${diffText} • on <strong>${item.best_retailer || "—"}</strong></div>
        </div>
        <a href="${item.best_url || "#"}" target="_blank" rel="noopener" class="btn btn-inverse btn-sm" onclick="event.stopPropagation()">
          View <span class="deal-arrow">↗</span>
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
  if (state.subcategory) params.set("subcategory", state.subcategory);
  if (state.category === "GPU" && state.gpuFocus === "performance") params.set("perf_tier", "Performance");
  if (state.category === "GPU" && state.gpuFocus === "memory") params.set("min_vram", "16");
  if (state.category === "RAM" && state.gpuFocus) params.set("perf_tier", state.gpuFocus);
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
    tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:var(--muted);padding:28px;">No matching hardware found.</td></tr>`;
    return;
  }

  const changeKey = getChangeKeyForDays(state.marketDays);

  data.products.forEach((p) => {
    const chgObj = (p.changes && p.changes[changeKey]) || { amount: 0, pct: 0 };
    const chg = formatChange(chgObj.amount, chgObj.pct, p.currency);
    const spark = buildSparklineSVG(p.sparkline || [], chg.color);
    const isChecked = state.compareIds.includes(p.id);

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>
        <input type="checkbox" class="compare-check" data-id="${p.id}" ${isChecked ? "checked" : ""} aria-label="Compare ${p.name}" />
      </td>
      <td>
        <div class="prod-cell">
          <div class="prod-thumb">${renderProductMedia(p)}</div>
          <div>
            <div class="prod-name" data-id="${p.id}">${p.name}</div>
            <div class="prod-specs"><span class="badge badge-cat">${p.category}</span> ${p.specs}</div>
          </div>
        </div>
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
          <button class="btn btn-glass btn-sm history-btn" data-id="${p.id}">Chart</button>
          <a class="btn btn-inverse btn-sm" href="${p.best_url || "#"}" target="_blank" rel="noopener">Buy ↗</a>
          <button class="btn btn-danger btn-sm delete-btn" data-id="${p.id}" title="Remove">✕</button>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  });

  tbody.querySelectorAll(".compare-check").forEach((cb) => {
    cb.addEventListener("change", () => {
      const id = Number(cb.dataset.id);
      if (cb.checked) {
        if (state.compareIds.length >= 3) {
          cb.checked = false;
          showBanner("You can compare up to 3 products at once.");
          return;
        }
        if (!state.compareIds.includes(id)) state.compareIds.push(id);
      } else {
        state.compareIds = state.compareIds.filter((x) => x !== id);
      }
      updateCompareBar();
    });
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
  state.modalProductName = p.name;
  syncUrlParams();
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
        <button class="btn btn-glass btn-sm save-price-btn">Update (${r.local_currency})</button>
        <a href="${r.url}" target="_blank" rel="noopener" class="btn btn-inverse btn-sm">Open ↗</a>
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

// Top-level & Hero GPU / RAM Mode Switchers (switches entire UI)
document.querySelectorAll("#topModeSwitcher .mode-btn, #heroModeSwitcher .hero-switch-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    state.category = btn.dataset.mode;
    state.subcategory = "";
    state.gpuFocus = "";
    refreshAllViews();
  });
});

// Dark / Light Theme Toggle
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("sp_theme", theme);
  const sun = document.getElementById("themeSunIco");
  const moon = document.getElementById("themeMoonIco");
  if (theme === "light") {
    sun.classList.remove("hidden");
    moon.classList.add("hidden");
  } else {
    sun.classList.add("hidden");
    moon.classList.remove("hidden");
  }
}

applyTheme(localStorage.getItem("sp_theme") || "dark");
document.getElementById("themeToggleBtn").addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme") || "dark";
  applyTheme(current === "dark" ? "light" : "dark");
  loadMarketTrend();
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
document.querySelectorAll("#marketTimeGroup .time-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#marketTimeGroup .time-btn").forEach((b) => b.classList.remove("active"));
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
    if (el.dataset.close === "detailModal") clearOpenProduct();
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
  if (state.subcategory) params.set("subcategory", state.subcategory);
  if (state.category === "GPU" && state.gpuFocus === "performance") params.set("perf_tier", "Performance");
  if (state.category === "GPU" && state.gpuFocus === "memory") params.set("min_vram", "16");
  if (state.category === "RAM" && state.gpuFocus) params.set("perf_tier", state.gpuFocus);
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

function updateCompareBar() {
  const bar = document.getElementById("compareBar");
  const text = document.getElementById("compareBarText");
  const btn = document.getElementById("openCompareBtn");
  const count = state.compareIds.length;
  if (count === 0) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  text.textContent = `${count}/3 selected for comparison`;
  btn.disabled = count < 2;
  btn.textContent = count >= 2 ? `Compare (${count})` : "Select 2–3";
}

async function openCompareModal(days = state.compareDays) {
  if (state.compareIds.length < 2) return;
  state.compareDays = days;

  document.querySelectorAll("#compareTimeGroup .pill").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.days) === days);
  });

  const idsParam = state.compareIds.join(",");
  const data = await fetchJSON(`/api/compare?ids=${idsParam}&days=${days}&region=${state.region}`);
  const reg = REGION_META[state.region] || REGION_META.US;
  document.getElementById("compareSubtitle").textContent = `${reg.label} (${data.currency}) • ${RANGE_LABELS[days] || ""}`;

  const prods = data.products;
  const minPrice = Math.min(...prods.map((p) => p.best_price ?? 1e12));
  const minPerGb = Math.min(...prods.map((p) => p.price_per_gb ?? 1e12));
  const maxScore = Math.max(...prods.map((p) => p.deal_score ?? 0));
  const chgKey = getChangeKeyForDays(days);

  const table = document.getElementById("compareTable");
  table.innerHTML = `
    <thead>
      <tr>
        <th>Metric</th>
        ${prods.map((p) => `<th>${p.name}</th>`).join("")}
      </tr>
    </thead>
    <tbody>
      <tr>
        <td><strong>Specs</strong></td>
        ${prods.map((p) => `<td class="prod-specs">${p.specs}</td>`).join("")}
      </tr>
      <tr>
        <td><strong>Best Price</strong></td>
        ${prods
          .map(
            (p) =>
              `<td><strong class="${p.best_price === minPrice ? "accent-green" : ""}">${fmtPrice(p.best_price, data.currency)}</strong> <span class="prod-specs">(${p.best_retailer || "—"})</span></td>`
          )
          .join("")}
      </tr>
      <tr>
        <td><strong>$/GB Value</strong></td>
        ${prods
          .map(
            (p) =>
              `<td><strong class="${p.price_per_gb === minPerGb ? "accent-green" : ""}">${p.price_per_gb !== null ? `${fmtPrice(p.price_per_gb, data.currency)}/GB` : "—"}</strong></td>`
          )
          .join("")}
      </tr>
      <tr>
        <td><strong>30-Day Avg</strong></td>
        ${prods.map((p) => `<td>${fmtPrice(p.avg_30d, data.currency)}</td>`).join("")}
      </tr>
      <tr>
        <td><strong>All-Time Low</strong></td>
        ${prods.map((p) => `<td>${fmtPrice(p.all_time_low, data.currency)}</td>`).join("")}
      </tr>
      <tr>
        <td><strong>Period Change</strong></td>
        ${prods
          .map((p) => {
            const c = (p.changes && p.changes[chgKey]) || { amount: 0, pct: 0 };
            const fc = formatChange(c.amount, c.pct, data.currency);
            return `<td><span class="change-pill ${fc.cls}">${fc.text}</span></td>`;
          })
          .join("")}
      </tr>
      <tr>
        <td><strong>Deal Score</strong></td>
        ${prods
          .map(
            (p) =>
              `<td><strong class="${p.deal_score === maxScore ? "accent-green" : ""}">${p.deal_score}/100</strong> <span class="badge ${badgeClass(p.deal_badge)}">${p.deal_badge}</span></td>`
          )
          .join("")}
      </tr>
    </tbody>
  `;

  const ctx = document.getElementById("compareChart").getContext("2d");
  if (state.compareChartInstance) state.compareChartInstance.destroy();

  state.compareChartInstance = new Chart(ctx, {
    type: "line",
    data: {
      labels: data.dates,
      datasets: data.datasets.map((ds, idx) => ({
        label: ds.name,
        data: ds.prices,
        borderColor: RETAILER_COLORS[idx % RETAILER_COLORS.length],
        backgroundColor: "transparent",
        borderWidth: 2.2,
        tension: 0.25,
        pointRadius: data.dates.length <= 14 ? 3 : 0,
        pointHoverRadius: 5,
        spanGaps: true,
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: "#e5e7eb" } } },
      scales: {
        x: { ticks: { color: "#9ca3af", maxTicksLimit: 8 }, grid: { color: "rgba(255,255,255,0.05)" } },
        y: {
          ticks: {
            color: "#9ca3af",
            callback: (v) => `${data.currency_symbol}${Number(v).toLocaleString()}`,
          },
          grid: { color: "rgba(255,255,255,0.07)" },
        },
      },
    },
  });

  document.getElementById("compareModal").classList.remove("hidden");
}

document.getElementById("openCompareBtn").addEventListener("click", () => openCompareModal());
document.getElementById("clearCompareBtn").addEventListener("click", () => {
  state.compareIds = [];
  document.querySelectorAll(".compare-check").forEach((cb) => (cb.checked = false));
  updateCompareBar();
});
document.querySelectorAll("#compareTimeGroup .pill").forEach((btn) => {
  btn.addEventListener("click", () => openCompareModal(Number(btn.dataset.days)));
});

document.getElementById("shareProductBtn").addEventListener("click", async () => {
  if (!state.modalProductId) return;
  const shareUrl = `${window.location.origin}/?product=${state.modalProductId}&region=${state.region}`;
  try {
    await navigator.clipboard.writeText(shareUrl);
    showBanner(`Copied share link: ${shareUrl}`);
  } catch {
    showBanner(`Share link: ${shareUrl}`);
  }
});

// Keep these titles equal to app/seo.py, which writes them into the first page load.
const PAGE_TITLES = {
  "": "GPU, RAM & SSD Price Tracker and Deals | SiliconPulse",
  GPU: "Graphics Card (GPU) Prices and Deals | SiliconPulse",
  RAM: "RAM Prices and Deals: DDR5, DDR4, DDR3 | SiliconPulse",
  SSD: "SSD and Hard Drive Prices and Deals | SiliconPulse",
};

function syncPageMeta() {
  // Until the product has loaded, the server's title and canonical are already right.
  if (state.modalProductId && !state.modalProductName) return;
  const canonical = document.querySelector('link[rel="canonical"]');
  let query = "";
  if (state.modalProductId) {
    document.title = `${state.modalProductName}: Price History and Deals | SiliconPulse`;
    query = `?product=${state.modalProductId}`;
  } else {
    document.title = PAGE_TITLES[state.category];
    if (state.category) query = `?category=${state.category}`;
  }
  if (canonical) canonical.href = `${new URL(canonical.href).origin}/${query}`;
}

function clearOpenProduct() {
  state.modalProductId = null;
  state.modalProductName = "";
  syncUrlParams();
}

// Sync URL query params cleanly without reloading
function syncUrlParams() {
  const p = new URLSearchParams();
  if (state.region && state.region !== "US") p.set("region", state.region);
  if (state.category) p.set("category", state.category);
  if (state.modalProductId) p.set("product", String(state.modalProductId));
  const qs = p.toString();
  const next = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
  window.history.replaceState({}, "", next);
  syncPageMeta();
}

const _origRefresh = refreshAllViews;
refreshAllViews = async function () {
  syncUrlParams();
  await _origRefresh();
};

async function loadAlerts() {
  const data = await fetchJSON("/api/alerts");
  document.getElementById("alertsCountBadge").textContent = data.alerts.length;

  const activeList = document.getElementById("activeAlertsList");
  activeList.innerHTML = "";
  if (data.alerts.length === 0) {
    activeList.innerHTML = `<div class="retailer-row"><span class="retailer-status">No active alerts yet. Create one above!</span></div>`;
  } else {
    data.alerts.forEach((a) => {
      const row = document.createElement("div");
      row.className = "retailer-row";
      row.innerHTML = `
        <div class="retailer-meta">
          <strong>${a.product_name} (${a.region})</strong>
          <span class="retailer-status">Target: ≤ ${fmtPrice(a.target_price, a.currency)} • Channel: ${a.channel}${a.last_triggered_at ? ` • Last triggered: ${a.last_triggered_at}` : ""}</span>
        </div>
        <button class="btn btn-danger btn-sm del-alert-btn" data-id="${a.id}">Delete</button>
      `;
      row.querySelector(".del-alert-btn").addEventListener("click", async () => {
        await fetchJSON(`/api/alerts/${a.id}`, { method: "DELETE" });
        showBanner("Deleted price alert.");
        await loadAlerts();
      });
      activeList.appendChild(row);
    });
  }

  const trigList = document.getElementById("triggeredAlertsList");
  trigList.innerHTML = "";
  if (data.events.length === 0) {
    trigList.innerHTML = `<div class="retailer-row"><span class="retailer-status">No alerts triggered yet.</span></div>`;
  } else {
    data.events.forEach((ev) => {
      const row = document.createElement("div");
      row.className = "retailer-row";
      row.innerHTML = `
        <div class="retailer-meta">
          <strong>${ev.product_name} (${ev.region}) — ${fmtPrice(ev.triggered_price, ev.currency)} on ${ev.retailer}</strong>
          <span class="retailer-status">Target was ${fmtPrice(ev.target_price, ev.currency)} • ${ev.channel} (${ev.delivery_status}) • ${ev.created_at}</span>
        </div>
      `;
      trigList.appendChild(row);
    });
  }
}

async function openAlertsModal(prefillProductId = null, prefillPrice = null) {
  const prodData = await fetchJSON(`/api/products?region=${state.region}`);
  const sel = document.getElementById("alertProductSelect");
  sel.innerHTML = prodData.products
    .map((p) => `<option value="${p.id}">${p.name} (${fmtPrice(p.best_price, p.currency)})</option>`)
    .join("");

  document.getElementById("alertRegionSelect").value = state.region;
  if (prefillProductId) sel.value = String(prefillProductId);
  if (prefillPrice) {
    const suggested = Math.max(1, Math.round(prefillPrice * 0.95 * 100) / 100);
    document.getElementById("alertTargetInput").value = suggested;
  }

  await loadAlerts();
  document.getElementById("alertsModal").classList.remove("hidden");
}

document.getElementById("alertsBtn").addEventListener("click", () => openAlertsModal());
document.getElementById("detailAlertBtn").addEventListener("click", async () => {
  if (!state.modalProductId) return;
  const productId = state.modalProductId;
  const data = await fetchJSON(`/api/products/${productId}?region=${state.region}`);
  document.getElementById("detailModal").classList.add("hidden");
  clearOpenProduct();
  openAlertsModal(productId, data.product.best_price);
});

document.getElementById("alertChannelSelect").addEventListener("change", (e) => {
  const ch = e.target.value;
  const lbl = document.getElementById("alertDestLabel");
  const txt = document.getElementById("alertDestText");
  const inp = document.getElementById("alertDestInput");
  if (ch === "in_app") {
    lbl.classList.add("hidden");
    inp.required = false;
  } else {
    lbl.classList.remove("hidden");
    inp.required = true;
    if (ch === "discord") {
      txt.textContent = "Discord Webhook URL";
      inp.placeholder = "https://discord.com/api/webhooks/...";
    } else if (ch === "telegram") {
      txt.textContent = "Telegram Chat ID (uses TELEGRAM_BOT_TOKEN env var)";
      inp.placeholder = "e.g., 123456789 or @channelname";
    } else {
      txt.textContent = "Recipient Email Address (uses SMTP_* env vars)";
      inp.placeholder = "you@example.com";
    }
  }
});

document.getElementById("alertForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const payload = {
    product_id: Number(fd.get("product_id")),
    region: fd.get("region"),
    target_price: Number(fd.get("target_price")),
    channel: fd.get("channel"),
    destination: String(fd.get("destination") || ""),
  };
  await fetchJSON("/api/alerts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  showBanner("Price-drop alert created!");
  await loadAlerts();
});

document.getElementById("checkAlertsBtn").addEventListener("click", async () => {
  const res = await fetchJSON("/api/alerts/check", { method: "POST" });
  showBanner(
    res.count > 0
      ? `${res.count} price-drop alert(s) triggered.`
      : "Checked all active alerts — none below target yet."
  );
  await loadAlerts();
});

// Scroll reveal choreography (with reduced-motion & rest-state safety)
(function initReveal() {
  const els = document.querySelectorAll(".reveal");
  if (!("IntersectionObserver" in window) || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    els.forEach((el) => el.classList.add("is-visible"));
    return;
  }
  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          io.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.08 }
  );
  els.forEach((el) => io.observe(el));
})();

// Initial load
refreshAllViews().then(async () => {
  await loadAlerts();
  if (paramProduct > 0) {
    try {
      await openDetailModal(paramProduct);
    } catch (err) {
      clearOpenProduct();
      showBanner(`Could not open that product: ${err.message}`);
    }
  }
});
