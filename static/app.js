const SERIES_DESCRIPTIONS = {
  NSE: {
    ALL: "All Products",
    EQ: "Normal Equity",
    BE: "Trade-to-Trade Equity (Compulsory Delivery)",
    SM: "Small and Medium Enterprise Equity",
    ST: "Small and Medium Enterprise Trade-to-Trade",
    BZ: "Surveillance Trade-to-Trade Equity",
    SZ: "Surveillance Small and Medium Enterprise",
    GS: "Government Securities",
    GB: "Government Bonds",
    IV: "Infrastructure and Real Estate Investment Trusts",
    RR: "Rights Entitlement and Special Settlement",
    E1: "Debenture and Bond Series E1",
    N1: "Non-Convertible Debenture Series N1",
    P1: "Preference Share and Debt Series P1",
  },
  BSE: {
    ALL: "All Products",
    A: "Group A — Large and Most Liquid Equities",
    B: "Group B — Standard Rolling Equities",
    T: "Group T — Trade-to-Trade (Compulsory Delivery)",
    X: "Group X — Exchange-Exclusive Rolling Equities",
    XT: "Group XT — Exchange-Exclusive Trade-to-Trade",
    M: "Group M — Small and Medium Enterprise Equity",
    MT: "Group MT — Small and Medium Enterprise Trade-to-Trade",
    Z: "Group Z — Surveillance and Non-Compliant",
    ZP: "Group ZP — Surveillance Special Settlement",
    F: "Group F — Fixed Income and Corporate Bonds",
    G: "Group G — Government Securities",
    E: "Group E — Exchange-Traded Funds and Special",
    IF: "Group IF — Infrastructure Investment Trusts",
    MS: "Group MS — Institutional Small and Medium Enterprise",
    TS: "Group TS — Trade-to-Trade Small and Medium Enterprise",
    P: "Group P — Physical and Special Settlement",
    R: "Group R — Rights Entitlements",
  },
};

function formatSeriesLabel(exchange, seriesCode) {
  const ex = exchange === "BSE" ? "BSE" : "NSE";
  const code = String(seriesCode || "").trim().toUpperCase();
  const map = SERIES_DESCRIPTIONS[ex] || {};
  return map[code] || (code ? `Category ${code}` : "All Products");
}

const state = {
  exchange: "NSE",
  tradeDate: "",
  series: "EQ",
  search: "",
  sortBy: "total_traded_qty",
  sortDir: "desc",
  page: 1,
  pageSize: 50,
  total: 0,
  summary: null,
  activeMoverTab: "nifty50_gainers",
};

const els = {
  brandBadge: document.getElementById("brandBadge"),
  brandTitle: document.getElementById("brandTitle"),
  brandSubtitle: document.getElementById("brandSubtitle"),
  exchangeSelect: document.getElementById("exchangeSelect"),
  seriesSelect: document.getElementById("seriesSelect"),
  tableSeriesSelect: document.getElementById("tableSeriesSelect"),
  tradeDateInput: document.getElementById("tradeDateInput"),
  calendarPickerBtn: document.getElementById("calendarPickerBtn"),
  loadDateBtn: document.getElementById("loadDateBtn"),
  fetchLatestBtn: document.getElementById("fetchLatestBtn"),
  exportCsvBtn: document.getElementById("exportCsvBtn"),
  exportPdfBtn: document.getElementById("exportPdfBtn"),
  statusBanner: document.getElementById("statusBanner"),
  kpiDate: document.getElementById("kpiDate"),
  kpiCount: document.getElementById("kpiCount"),
  kpiBreadth: document.getElementById("kpiBreadth"),
  breadthAdvBar: document.getElementById("breadthAdvBar"),
  kpiTurnover: document.getElementById("kpiTurnover"),
  kpiVolume: document.getElementById("kpiVolume"),
  kpiTrades: document.getElementById("kpiTrades"),
  kpiDelivery: document.getElementById("kpiDelivery"),
  moversPanel: document.getElementById("moversPanel"),
  moverTabs: document.getElementById("moverTabs"),
  moversGrid: document.getElementById("moversGrid"),
  tableMeta: document.getElementById("tableMeta"),
  searchInput: document.getElementById("searchInput"),
  pageSizeSelect: document.getElementById("pageSizeSelect"),
  equitiesBody: document.getElementById("equitiesBody"),
  prevPageBtn: document.getElementById("prevPageBtn"),
  nextPageBtn: document.getElementById("nextPageBtn"),
  pageInfo: document.getElementById("pageInfo"),
  detailModal: document.getElementById("detailModal"),
  modalTitle: document.getElementById("modalTitle"),
  modalSub: document.getElementById("modalSub"),
  modalBody: document.getElementById("modalBody"),
  closeModalBtn: document.getElementById("closeModalBtn"),
};

function fmtNum(v, d = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
  return Number(v).toLocaleString("en-IN", {
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });
}

function fmtInt(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
  return Math.round(Number(v)).toLocaleString("en-IN");
}

function showBanner(msg, isError = false) {
  if (!msg) {
    els.statusBanner.classList.add("hidden");
    return;
  }
  els.statusBanner.textContent = msg;
  els.statusBanner.className = `notice ${isError ? "error" : ""}`;
}

async function adminFetch(url, options = {}) {
  const pin = sessionStorage.getItem("nse_admin_pin") || "";
  const headers = { ...(options.headers || {}) };
  if (pin) headers["X-Admin-Pin"] = pin;
  let res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    const entered = window.prompt("Enter Admin PIN to load exchange EOD data for this date:");
    if (!entered) throw new Error("Cancelled");
    sessionStorage.setItem("nse_admin_pin", entered);
    headers["X-Admin-Pin"] = entered;
    res = await fetch(url, { ...options, headers });
  }
  return res;
}

function updateExchangeBranding() {
  const ex = state.exchange;
  const prod = String(state.series || "").toUpperCase();
  els.exchangeSelect.value = ex;
  els.brandBadge.textContent = ex;
  els.brandTitle.textContent = "Indian Exchanges Monitor";
  els.brandSubtitle.textContent = "All data on Indian exchanges";

  let labels;
  if (ex === "NSE" && (prod === "EQ" || prod === "ALL")) {
    labels = {
      nifty50_gainers: "Nifty 50 Gainers",
      nifty50_losers: "Nifty 50 Losers",
      most_active_turnover: "Most Active (All NSE)",
      most_active_volume: "Most Active (Volume — All NSE)",
      highest_delivery: "Highest Delivery % (All NSE)",
    };
  } else if (ex === "BSE" && prod === "ALL") {
    labels = {
      nifty50_gainers: "BSE Top Gainers (Group A)",
      nifty50_losers: "BSE Top Losers (Group A)",
      most_active_turnover: "Most Active (All BSE)",
      most_active_volume: "Most Active (Volume — All BSE)",
      highest_delivery: "Highest Delivery % (All BSE)",
    };
  } else {
    const prodLabel = formatSeriesLabel(ex, prod);
    labels = {
      nifty50_gainers: `Top Gainers (${prodLabel})`,
      nifty50_losers: `Top Losers (${prodLabel})`,
      most_active_turnover: `Most Active (${prodLabel})`,
      most_active_volume: `Most Active Volume (${prodLabel})`,
      highest_delivery: `Highest Delivery % (${prodLabel})`,
    };
  }

  els.moverTabs.querySelectorAll(".tab").forEach((btn) => {
    const key = btn.dataset.tab;
    if (labels[key]) btn.textContent = labels[key];
  });
}

function populateExchangeProductsDropdown(exchange, breakdown = []) {
  const ex = exchange === "BSE" ? "BSE" : "NSE";
  const mappedCodes = SERIES_DESCRIPTIONS[ex] || {};
  const counts = new Map();
  breakdown.forEach((item) => {
    const code = String(item.series || "").trim().toUpperCase();
    if (code && Object.prototype.hasOwnProperty.call(mappedCodes, code)) {
      counts.set(code, item.count);
    }
  });

  const prev = state.series;
  els.seriesSelect.innerHTML = `<option value="ALL">${mappedCodes.ALL || "All Products"}</option>`;

  if (counts.size > 0) {
    const items = breakdown.filter((item) => {
      const code = String(item.series || "").trim().toUpperCase();
      return counts.has(code);
    });
    if (ex === "BSE") {
      items.sort((a, b) =>
        String(a.series || "").localeCompare(String(b.series || ""))
      );
    }
    items.forEach((item) => {
      const code = String(item.series || "").trim().toUpperCase();
      const opt = document.createElement("option");
      opt.value = code;
      opt.textContent = `${formatSeriesLabel(ex, code)} (${fmtInt(item.count)})`;
      els.seriesSelect.appendChild(opt);
    });
  } else {
    const entries = Object.entries(mappedCodes).filter(([code]) => code !== "ALL");
    if (ex === "BSE") {
      entries.sort(([a], [b]) => a.localeCompare(b));
    }
    entries.forEach(([code, label]) => {
      const opt = document.createElement("option");
      opt.value = code;
      opt.textContent = label;
      els.seriesSelect.appendChild(opt);
    });
  }

  const valid = prev === "ALL" || counts.has(prev) || (counts.size === 0 && Object.prototype.hasOwnProperty.call(mappedCodes, prev));
  state.series = valid ? prev : ex === "NSE" ? "EQ" : "ALL";
  els.seriesSelect.value = state.series;
  if (els.tableSeriesSelect) {
    els.tableSeriesSelect.innerHTML = els.seriesSelect.innerHTML;
    els.tableSeriesSelect.value = state.series;
  }
}

function updateExportHref() {
  const params = new URLSearchParams({
    exchange: state.exchange,
  });
  if (state.tradeDate) params.set("trade_date", state.tradeDate);
  if (state.series) params.set("series", state.series);
  if (state.search) params.set("search", state.search);
  params.set("sort_by", state.sortBy);
  params.set("sort_dir", state.sortDir);
  els.exportCsvBtn.href = `/api/eod/export/csv?${params.toString()}`;
  els.exportPdfBtn.href = `/api/eod/export/pdf?${params.toString()}`;
}

function renderSummary() {
  const s = state.summary;
  if (!s) return;

  state.tradeDate = s.trade_date;
  els.tradeDateInput.value = s.trade_date;

  els.kpiDate.textContent = s.trade_date;
  els.kpiCount.textContent = `${fmtInt(s.total_stocks)} securities (${s.exchange} · ${formatSeriesLabel(s.exchange, s.series)})`;
  els.kpiBreadth.textContent = `${fmtInt(s.advances)} / ${fmtInt(s.declines)} / ${fmtInt(s.unchanged)}`;
  const advDec = (s.advances || 0) + (s.declines || 0);
  const advPct = advDec > 0 ? Math.round((s.advances / advDec) * 100) : 50;
  els.breadthAdvBar.style.width = `${advPct}%`;

  els.kpiTurnover.textContent = `₹${fmtNum(s.total_turnover_crores)} Cr`;
  els.kpiVolume.textContent = `${fmtInt(s.total_volume)} shares traded`;
  els.kpiTrades.textContent = `${fmtInt(s.total_trades)} trades`;
  els.kpiDelivery.textContent = `Avg Delivery: ${fmtNum(s.avg_delivery_pct)}%`;

  const breakdown = s.series_breakdown || [];
  populateExchangeProductsDropdown(s.exchange, breakdown);
  updateExchangeBranding();
  renderMovers();
}

function renderMovers() {
  const s = state.summary;
  if (!s) return;

  const tabButtons = Array.from(els.moverTabs.querySelectorAll(".tab"));
  const nonEmptyTabs = [];
  tabButtons.forEach((btn) => {
    const key = btn.dataset.tab;
    const hasRows = (s[key] || []).length > 0;
    btn.classList.toggle("hidden", !hasRows);
    if (hasRows) nonEmptyTabs.push(key);
  });

  if (nonEmptyTabs.length === 0) {
    els.moversPanel.classList.add("hidden");
    els.moversGrid.innerHTML = "";
    return;
  }

  els.moversPanel.classList.remove("hidden");
  if (!nonEmptyTabs.includes(state.activeMoverTab)) {
    state.activeMoverTab = nonEmptyTabs[0];
  }
  tabButtons.forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === state.activeMoverTab);
  });

  const rows = s[state.activeMoverTab] || [];
  els.moversGrid.innerHTML = "";

  rows.forEach((r) => {
    const card = document.createElement("div");
    card.className = "mover-card";
    card.onclick = () => openStockModal(r.symbol, r.series);
    const chgClass = r.pct_change > 0 ? "pos" : r.pct_change < 0 ? "neg" : "";
    const sign = r.pct_change > 0 ? "+" : "";
    card.innerHTML = `
      <div class="mover-top">
        <strong>${r.symbol}</strong>
        <span class="${chgClass}">${sign}${fmtNum(r.pct_change)}%</span>
      </div>
      <div class="mover-name" title="${r.security_name}">${r.security_name} · ${formatSeriesLabel(r.exchange || state.exchange, r.series)}</div>
      <div class="mover-sub">
        <span>Close ₹${fmtNum(r.close_price)}</span>
        <span>₹${fmtNum(r.turnover_lacs / 100, 1)} Cr</span>
      </div>
      <div class="mover-sub">
        <span>Vol ${fmtInt(r.total_traded_qty)}</span>
        <span>Deliv ${fmtNum(r.delivery_pct, 1)}%</span>
      </div>
    `;
    els.moversGrid.appendChild(card);
  });
}

async function loadSummaryAndTable(targetDate = state.tradeDate) {
  showBanner("");
  updateExchangeBranding();
  const params = new URLSearchParams({
    exchange: state.exchange,
    series: state.series,
  });
  if (targetDate) params.set("trade_date", targetDate);

  const sumRes = await fetch(`/api/eod/summary?${params.toString()}`);

  if (sumRes.status === 404 && targetDate) {
    await fetchFromExchange(targetDate);
    return;
  }

  if (!sumRes.ok) {
    const err = await sumRes.json().catch(() => ({}));
    showBanner(err.detail || `Unable to load ${state.exchange} EOD data. Click 'Load Latest EOD'.`, true);
    return;
  }

  state.summary = await sumRes.json();
  renderSummary();
  await loadTable();
}

async function loadTable() {
  updateExportHref();
  const params = new URLSearchParams({
    exchange: state.exchange,
    series: state.series,
    search: state.search,
    sort_by: state.sortBy,
    sort_dir: state.sortDir,
    page: String(state.page),
    page_size: String(state.pageSize),
  });
  if (state.tradeDate) params.set("trade_date", state.tradeDate);

  const res = await fetch(`/api/eod/equities?${params.toString()}`);
  const data = await res.json();
  state.total = data.total || 0;

  const totalPages = Math.max(1, Math.ceil(state.total / state.pageSize));
  els.pageInfo.textContent = `Page ${state.page} of ${totalPages} (${fmtInt(state.total)} securities)`;
  els.prevPageBtn.disabled = state.page <= 1;
  els.nextPageBtn.disabled = state.page >= totalPages;
  els.tableMeta.textContent = `${fmtInt(state.total)} ${state.exchange} records for ${data.trade_date || "--"} · ${formatSeriesLabel(state.exchange, state.series)}`;

  const rows = data.rows || [];
  if (rows.length === 0) {
    els.equitiesBody.innerHTML = `<tr><td colspan="14" style="text-align:center;color:#8d9db8;padding:24px;">No matching records found for ${data.trade_date || "selected date"}.</td></tr>`;
    return;
  }

  els.equitiesBody.innerHTML = rows
    .map((r) => {
      const chgClass = r.pct_change > 0 ? "pos" : r.pct_change < 0 ? "neg" : "";
      const sign = r.pct_change > 0 ? "+" : "";
      return `
        <tr onclick="window.__openStock('${r.symbol}', '${r.series}')">
          <td><strong>${r.symbol}</strong></td>
          <td class="name-col" title="${r.security_name}">${r.security_name}</td>
          <td class="num">${fmtNum(r.open_price)}</td>
          <td class="num">${fmtNum(r.high_price)}</td>
          <td class="num">${fmtNum(r.low_price)}</td>
          <td class="num">${fmtNum(r.prev_close)}</td>
          <td class="num"><strong>${fmtNum(r.close_price)}</strong></td>
          <td class="num ${chgClass}">${sign}${fmtNum(r.pct_change)}%</td>
          <td class="num">${fmtNum(r.avg_price)}</td>
          <td class="num">${fmtInt(r.total_traded_qty)}</td>
          <td class="num">${fmtNum(r.turnover_lacs)}</td>
          <td class="num">${fmtInt(r.no_of_trades)}</td>
          <td class="num">${fmtInt(r.delivery_qty)}</td>
          <td class="num">${fmtNum(r.delivery_pct, 1)}%</td>
        </tr>
      `;
    })
    .join("");
}

async function openStockModal(symbol, series) {
  const res = await fetch(
    `/api/eod/symbol/${encodeURIComponent(symbol)}?exchange=${encodeURIComponent(state.exchange)}&series=${encodeURIComponent(series)}&limit=30`
  );
  if (!res.ok) return;
  const data = await res.json();
  const history = data.history || [];
  const selected = history.find((h) => h.trade_date === state.tradeDate) || history[0];
  if (!selected) return;

  const chgClass = selected.pct_change > 0 ? "pos" : selected.pct_change < 0 ? "neg" : "";
  const sign = selected.pct_change > 0 ? "+" : "";
  const avgTradeSize = selected.no_of_trades > 0 ? selected.total_traded_qty / selected.no_of_trades : 0;

  const span = Math.max(0.01, selected.high_price - selected.low_price);
  const closePosPct = Math.max(0, Math.min(100, ((selected.close_price - selected.low_price) / span) * 100));

  const pivots = selected.pivot_levels || { pivot: 0, supports: [], resistances: [] };
  const supportsHtml = (pivots.supports || [])
    .map(
      (lv, idx) => `
        <div class="sr-row">
          <span class="sr-tag sup">${lv.label}${idx === 0 ? " (Immediate)" : ""}</span>
          <span class="mono"><strong>₹${fmtNum(lv.price)}</strong> <span class="muted">(${lv.pct_from_close >= 0 ? "+" : ""}${fmtNum(lv.pct_from_close)}%)</span></span>
        </div>
      `
    )
    .join("");
  const resistancesHtml = (pivots.resistances || [])
    .map(
      (lv, idx) => `
        <div class="sr-row">
          <span class="sr-tag res">${lv.label}${idx === 0 ? " (Immediate)" : ""}</span>
          <span class="mono"><strong>₹${fmtNum(lv.price)}</strong> <span class="muted">(${lv.pct_from_close >= 0 ? "+" : ""}${fmtNum(lv.pct_from_close)}%)</span></span>
        </div>
      `
    )
    .join("");

  els.modalTitle.textContent = `${selected.exchange} · ${selected.symbol} — ₹${fmtNum(selected.close_price)}`;
  els.modalSub.textContent = `${selected.security_name} | ${formatSeriesLabel(selected.exchange, selected.series)} | ISIN: ${selected.isin || "N/A"} | Trade Date: ${selected.trade_date}`;

  els.modalBody.innerHTML = `
    <div class="range-box">
      <div class="range-labels">
        <span>Day Low: ₹${fmtNum(selected.low_price)}</span>
        <span class="${chgClass}">${sign}${fmtNum(selected.change)} (${sign}${fmtNum(selected.pct_change)}%)</span>
        <span>Day High: ₹${fmtNum(selected.high_price)}</span>
      </div>
      <div class="range-track">
        <div class="range-marker" style="left:${closePosPct}%" title="Close ₹${fmtNum(selected.close_price)}"></div>
      </div>
    </div>

    <div class="detail-grid">
      <div class="detail-box"><span>Prev Close</span><strong>₹${fmtNum(selected.prev_close)}</strong></div>
      <div class="detail-box"><span>Open</span><strong>₹${fmtNum(selected.open_price)}</strong></div>
      <div class="detail-box"><span>VWAP / Avg</span><strong>₹${fmtNum(selected.avg_price)}</strong></div>
      <div class="detail-box"><span>Traded Volume</span><strong>${fmtInt(selected.total_traded_qty)}</strong></div>
      <div class="detail-box"><span>Turnover</span><strong>₹${fmtNum(selected.turnover_lacs)} L</strong></div>
      <div class="detail-box"><span>Total Trades</span><strong>${fmtInt(selected.no_of_trades)}</strong></div>
      <div class="detail-box"><span>Avg Qty / Trade</span><strong>${fmtInt(avgTradeSize)}</strong></div>
      <div class="detail-box"><span>Delivery</span><strong>${fmtInt(selected.delivery_qty)} (${fmtNum(selected.delivery_pct)}%)</strong></div>
    </div>

    <div class="sr-section">
      <div class="sr-head">
        <h4>Next Upcoming Session — Supports &amp; Resistances</h4>
        <span class="pivot-pill">Pivot (PP): ₹${fmtNum(pivots.pivot)}</span>
      </div>
      <div class="sr-columns">
        <div>
          <div class="sr-col-title sup">3 Immediate Supports</div>
          ${supportsHtml || '<p class="muted">Unavailable</p>'}
        </div>
        <div>
          <div class="sr-col-title res">3 Immediate Resistances</div>
          ${resistancesHtml || '<p class="muted">Unavailable</p>'}
        </div>
      </div>
    </div>

    <div class="fund-section" id="fundamentalsContainer">
      <div class="fund-head">
        <h4>Company Fundamentals</h4>
        <span class="muted">Loading fundamentals from Screener.in...</span>
      </div>
    </div>
  `;
  els.detailModal.classList.remove("hidden");
  loadModalFundamentals(selected);
}

function renderFinancialTableHtml(title, tableObj) {
  const cols = (tableObj && tableObj.columns) || [];
  const rows = (tableObj && tableObj.rows) || [];
  if (cols.length === 0 || rows.length === 0) {
    return `<div class="detailed-block"><h5>${title}</h5><p class="muted">No data available.</p></div>`;
  }
  return `
    <div class="detailed-block">
      <h5>${title}</h5>
      <div class="fin-table-wrap">
        <table class="fin-table">
          <thead>
            <tr>
              <th>Metric (₹ Cr)</th>
              ${cols.map((c) => `<th class="num">${c}</th>`).join("")}
            </tr>
          </thead>
          <tbody>
            ${rows
              .map(
                (row) => `
                  <tr>
                    <td>${row.label}</td>
                    ${row.values.map((v) => `<td class="num">${v || "--"}</td>`).join("")}
                  </tr>
                `
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderFundamentalsView(container, data, viewMode) {
  const r = data.ratios || {};
  const sectorText = [data.sector, data.industry].filter(Boolean).join(" · ");
  const modalBox = els.detailModal.querySelector(".modal");
  if (modalBox) {
    modalBox.classList.toggle("modal-wide", viewMode === "detailed");
  }

  let bodyHtml = "";
  if (viewMode === "short") {
    const ratioItems = [
      ["Market Cap", r["Market Cap"]],
      ["Stock P/E", r["Stock P/E"]],
      ["Book Value", r["Book Value"]],
      ["Price / Book", data.price_to_book ? `${fmtNum(data.price_to_book)}x` : null],
      ["52W High / Low", r["High / Low"]],
      ["ROE", r["ROE"]],
      ["ROCE", r["ROCE"]],
      ["Dividend Yield", r["Dividend Yield"]],
      ["Face Value", r["Face Value"]],
    ].filter(([, val]) => Boolean(val));

    const ratiosHtml = ratioItems
      .map(([label, val]) => `<div class="fund-box"><span>${label}</span><strong>${val}</strong></div>`)
      .join("");

    const shEntries = Object.entries(data.shareholding || {});
    const shHtml =
      shEntries.length > 0
        ? `
          <div class="muted" style="margin-bottom:5px;">Shareholding (${data.shareholding_quarter || "Latest"})</div>
          <div class="sh-pills">
            ${shEntries.map(([k, v]) => `<span class="sh-pill"><strong>${k}:</strong> ${v}</span>`).join("")}
          </div>
        `
        : "";

    const prosHtml = (data.pros || []).length
      ? `<div class="pc-box"><strong class="pos">Strengths</strong><ul>${data.pros.map((p) => `<li>${p}</li>`).join("")}</ul></div>`
      : "";
    const consHtml = (data.cons || []).length
      ? `<div class="pc-box"><strong class="neg">Watchpoints</strong><ul>${data.cons.map((c) => `<li>${c}</li>`).join("")}</ul></div>`
      : "";
    const pcBlock = prosHtml || consHtml ? `<div class="pros-cons">${prosHtml}${consHtml}</div>` : "";

    bodyHtml = `
      <div class="fund-grid">${ratiosHtml}</div>
      ${shHtml}
      ${data.about ? `<p class="fund-about">${data.about}</p>` : ""}
      ${pcBlock}
    `;
  } else {
    const det = data.detailed || {};
    const m = det.metrics || {};
    const detailedCards = [
      ["CMP", m.cmp !== null && m.cmp !== undefined ? `₹${fmtNum(m.cmp)}` : "--"],
      ["P/E", m.pe !== null && m.pe !== undefined ? fmtNum(m.pe) : "--"],
      ["Market Cap", m.market_cap || "--"],
      ["ROE (3 Years)", m.roe_3y || "--"],
      ["EPS (TTM)", m.eps_ttm !== null && m.eps_ttm !== undefined ? `₹${fmtNum(m.eps_ttm)}` : "--"],
      ["Trailing P/E", m.trailing_pe !== null && m.trailing_pe !== undefined ? fmtNum(m.trailing_pe) : "--"],
      [
        `1Y Fwd P/E${m.fwd_pe_growth_basis ? ` (${m.fwd_pe_growth_basis})` : ""}`,
        m.fwd_pe_1y !== null && m.fwd_pe_1y !== undefined ? fmtNum(m.fwd_pe_1y) : "N/A",
      ],
      ["PEG Ratio", m.peg !== null && m.peg !== undefined ? fmtNum(m.peg) : "N/A"],
      ["MCap / Sales", m.mcap_to_sales !== null && m.mcap_to_sales !== undefined ? `${fmtNum(m.mcap_to_sales)}x` : "--"],
    ]
      .map(([label, val]) => `<div class="fund-box"><span>${label}</span><strong>${val}</strong></div>`)
      .join("");

    const filings = data.nse_filings || [];
    const filingsHtml =
      filings.length > 0
        ? `
          <div class="detailed-block">
            <h5>5. Official NSE Quarterly Filings</h5>
            <div class="fin-table-wrap">
              <table class="fin-table">
                <thead>
                  <tr>
                    <th>Filing Date</th>
                    <th>Period</th>
                    <th>Quarter</th>
                    <th>Basis</th>
                    <th>XBRL</th>
                  </tr>
                </thead>
                <tbody>
                  ${filings
                    .map(
                      (f) => `
                        <tr>
                          <td class="mono">${f.filing_date || "--"}</td>
                          <td>${f.period || "--"}</td>
                          <td>${f.quarter || "--"}</td>
                          <td>${f.basis || "--"}</td>
                          <td>${f.xbrl_url ? `<a class="fund-link" href="${f.xbrl_url}" target="_blank" rel="noopener noreferrer">XML ↗</a>` : "--"}</td>
                        </tr>
                      `
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
          </div>
        `
        : "";

    bodyHtml = `
      <div class="detailed-block">
        <h5>1. Detailed Fundamentals</h5>
        <div class="fund-grid" style="margin-bottom:0;">${detailedCards}</div>
      </div>
      ${renderFinancialTableHtml("2. Quarterly Results (Last 8 Quarters)", det.quarterly_results)}
      ${renderFinancialTableHtml("3. Profit & Loss (Last 5 Years)", det.profit_loss)}
      ${renderFinancialTableHtml("4. Balance Sheet (Last 5 Years)", det.balance_sheet)}
      ${filingsHtml}
    `;
  }

  const exLabel = data.exchange || state.exchange;
  const exLinkHtml = data.exchange_url
    ? `<a class="fund-link" href="${data.exchange_url}" target="_blank" rel="noopener noreferrer">${exLabel} ↗</a>`
    : "";
  const screenerLinkUrl = data.screener_url !== undefined ? data.screener_url : data.source_url;
  const screenerLinkHtml =
    screenerLinkUrl && screenerLinkUrl.includes("screener.in")
      ? `<a class="fund-link" href="${screenerLinkUrl}" target="_blank" rel="noopener noreferrer">Screener.in ↗</a>`
      : "";
  const metaLine = [sectorText, data.source ? `Source: ${data.source}` : ""].filter(Boolean).join(" · ");

  container.innerHTML = `
    <div class="fund-head">
      <div>
        <h4>Company Fundamentals</h4>
        ${metaLine ? `<span class="muted">${metaLine}</span>` : ""}
      </div>
      <div class="fund-actions">
        <div class="seg-toggle">
          <button type="button" class="seg-btn ${viewMode === "short" ? "active" : ""}" data-fmode="short">In Short</button>
          <button type="button" class="seg-btn ${viewMode === "detailed" ? "active" : ""}" data-fmode="detailed">Detailed</button>
        </div>
        ${exLinkHtml}
        ${screenerLinkHtml}
      </div>
    </div>
    ${bodyHtml}
  `;

  container.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.onclick = () => renderFundamentalsView(container, data, btn.dataset.fmode);
  });
}

async function loadModalFundamentals(selected) {
  const container = document.getElementById("fundamentalsContainer");
  if (!container) return;
  const modalBox = els.detailModal.querySelector(".modal");
  if (modalBox) modalBox.classList.remove("modal-wide");

  try {
    const params = new URLSearchParams({
      exchange: selected.exchange || state.exchange,
      series: selected.series || state.series || "EQ",
      security_name: selected.security_name || "",
      close_price: String(selected.close_price || 0),
    });
    const res = await fetch(
      `/api/eod/fundamentals/${encodeURIComponent(selected.symbol)}?${params.toString()}`
    );
    const data = await res.json();

    if (!document.getElementById("fundamentalsContainer")) return;

    if (!res.ok || !data.available) {
      container.innerHTML = `
        <div class="fund-head">
          <h4>Company Fundamentals</h4>
        </div>
        <p class="muted">${data.message || "Fundamentals unavailable for this security."}</p>
      `;
      return;
    }

    renderFundamentalsView(container, data, "short");
  } catch {
    container.innerHTML = `
      <div class="fund-head"><h4>Company Fundamentals</h4></div>
      <p class="muted">Unable to fetch fundamentals right now.</p>
    `;
  }
}

window.__openStock = openStockModal;

async function fetchFromExchange(tradeDateOrNull) {
  els.fetchLatestBtn.disabled = true;
  els.loadDateBtn.disabled = true;
  els.exchangeSelect.disabled = true;
  showBanner(
    tradeDateOrNull
      ? `Loading ${state.exchange} EOD statistics for ${tradeDateOrNull}...`
      : `Loading latest ${state.exchange} EOD statistics...`
  );
  try {
    const res = await adminFetch("/api/eod/fetch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ exchange: state.exchange, trade_date: tradeDateOrNull }),
    });
    const data = await res.json();
    if (!res.ok) {
      showBanner(data.detail || `No ${state.exchange} EOD report available for that date.`, true);
      if (state.tradeDate) {
        els.tradeDateInput.value = state.tradeDate;
      }
      return;
    }
    state.tradeDate = data.trade_date;
    state.page = 1;
    await loadSummaryAndTable(state.tradeDate);
    showBanner(`Showing ${fmtInt(data.row_count)} ${state.exchange} EOD securities for ${data.trade_date}.`);
  } catch (err) {
    if (err.message !== "Cancelled") {
      showBanner(`Unable to load date: ${err.message}`, true);
    }
  } finally {
    els.fetchLatestBtn.disabled = false;
    els.loadDateBtn.disabled = false;
    els.exchangeSelect.disabled = false;
  }
}

els.exchangeSelect.onchange = async () => {
  state.exchange = els.exchangeSelect.value === "BSE" ? "BSE" : "NSE";
  state.series = state.exchange === "NSE" ? "EQ" : "ALL";
  populateExchangeProductsDropdown(state.exchange, []);
  state.page = 1;
  await loadSummaryAndTable("");
};

els.calendarPickerBtn.onclick = () => {
  if (typeof els.tradeDateInput.showPicker === "function") {
    els.tradeDateInput.showPicker();
  } else {
    els.tradeDateInput.focus();
    els.tradeDateInput.click();
  }
};

els.fetchLatestBtn.onclick = () => fetchFromExchange(null);
els.loadDateBtn.onclick = () => {
  const val = els.tradeDateInput.value;
  if (!val) {
    showBanner("Please pick a trading date first.", true);
    return;
  }
  state.page = 1;
  loadSummaryAndTable(val);
};

els.tradeDateInput.onchange = () => {
  const val = els.tradeDateInput.value;
  if (val) {
    state.page = 1;
    loadSummaryAndTable(val);
  }
};

els.seriesSelect.onchange = async () => {
  state.series = els.seriesSelect.value;
  if (els.tableSeriesSelect) els.tableSeriesSelect.value = state.series;
  state.page = 1;
  await loadSummaryAndTable(state.tradeDate);
};

if (els.tableSeriesSelect) {
  els.tableSeriesSelect.onchange = async () => {
    state.series = els.tableSeriesSelect.value;
    els.seriesSelect.value = state.series;
    state.page = 1;
    await loadSummaryAndTable(state.tradeDate);
  };
}

let searchTimer = null;
els.searchInput.oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.search = els.searchInput.value.trim();
    state.page = 1;
    loadTable();
  }, 180);
};

els.pageSizeSelect.onchange = () => {
  state.pageSize = Number(els.pageSizeSelect.value) || 50;
  state.page = 1;
  loadTable();
};

els.prevPageBtn.onclick = () => {
  if (state.page > 1) {
    state.page -= 1;
    loadTable();
  }
};

els.nextPageBtn.onclick = () => {
  const totalPages = Math.max(1, Math.ceil(state.total / state.pageSize));
  if (state.page < totalPages) {
    state.page += 1;
    loadTable();
  }
};

els.moverTabs.querySelectorAll(".tab").forEach((btn) => {
  btn.onclick = () => {
    els.moverTabs.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeMoverTab = btn.dataset.tab;
    renderMovers();
  };
});

document.querySelectorAll("th.sortable").forEach((th) => {
  th.onclick = () => {
    const col = th.dataset.sort;
    if (state.sortBy === col) {
      state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
    } else {
      state.sortBy = col;
      state.sortDir = col === "symbol" ? "asc" : "desc";
    }
    document.querySelectorAll("th.sortable").forEach((h) => h.classList.remove("active-sort"));
    th.classList.add("active-sort");
    state.page = 1;
    loadTable();
  };
});

els.closeModalBtn.onclick = () => {
  els.detailModal.classList.add("hidden");
  const modalBox = els.detailModal.querySelector(".modal");
  if (modalBox) modalBox.classList.remove("modal-wide");
};
els.detailModal.onclick = (e) => {
  if (e.target === els.detailModal) {
    els.detailModal.classList.add("hidden");
    const modalBox = els.detailModal.querySelector(".modal");
    if (modalBox) modalBox.classList.remove("modal-wide");
  }
};

// Always start on NSE on page load/refresh
loadSummaryAndTable("");
