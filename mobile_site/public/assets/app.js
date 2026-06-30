const state = {
  pin: "",
  data: null,
  marketRows: [],
};

const $ = (id) => document.getElementById(id);

function money(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number) || number === 0) return "--";
  return number.toLocaleString("zh-TW", { maximumFractionDigits: 0 });
}

function price(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number) || number === 0) return "--";
  return number.toLocaleString("zh-TW", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function pct(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return "--";
  return `${number.toFixed(1)}%`;
}

function setMessage(text) {
  $("loginMessage").textContent = text || "";
}

async function loadDashboard(pin) {
  setMessage("資料讀取中...");
  const response = await fetch("/api/dashboard-data", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ pin }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok || !payload.ok) {
    throw new Error(payload.message || "資料讀取失敗");
  }
  return payload.data;
}

function listItem(title, detail) {
  const item = document.createElement("div");
  item.className = "list-item";
  item.innerHTML = `<strong>${title || "資料不足"}</strong><br><span>${detail || ""}</span>`;
  return item;
}

function stockCard(title, pill, pairs, note = "") {
  const card = document.createElement("article");
  card.className = "stock-card";
  const kv = pairs.map(([key, value]) => `<span>${key}<br><b>${value || "--"}</b></span>`).join("");
  card.innerHTML = `
    <div class="stock-title">
      <strong>${title}</strong>
      <span class="pill">${pill || "資料不足"}</span>
    </div>
    <div class="kv">${kv}</div>
    ${note ? `<p class="muted">${note}</p>` : ""}
  `;
  return card;
}

function renderOverview(data) {
  const summary = data.summary || {};
  const portfolio = data.portfolio || {};
  const coverage = data.coverage || {};
  const health = data.data_health || {};
  $("generatedAt").textContent = `資料時間：${data.generated_at || "資料不足"}`;
  $("summaryStatus").textContent = summary.status || "--";
  $("portfolioValue").textContent = money(portfolio.summary?.total_value);
  $("coveragePct").textContent = pct(coverage.complete_pct);
  $("healthStatus").textContent = health.status || "--";

  const priority = $("priorityList");
  priority.replaceChildren();
  (data.priority_actions || []).slice(0, 6).forEach((item) => {
    priority.appendChild(listItem(`${item.title || "任務"}：${item.status || ""}`, item.next_step || item.reason || ""));
  });

  const dontDo = $("dontDoList");
  dontDo.replaceChildren();
  (data.dont_do || []).slice(0, 6).forEach((text) => dontDo.appendChild(listItem(text, "")));
}

function renderPortfolio(data) {
  const portfolio = data.portfolio || {};
  const source = portfolio.source || {};
  $("portfolioSource").textContent = `持股來源：${source.source || "資料不足"}｜同步 ${String(source.synced_at || "時間不明").slice(0, 16)}｜儲蓄資產排除 ${portfolio.savings_summary?.count || 0} 檔`;
  const container = $("portfolioRows");
  container.replaceChildren();
  const rows = portfolio.rows || [];
  if (!rows.length) {
    container.appendChild(listItem("目前沒有主動操作普通股持股", "ETF / 儲蓄資產可能已由風控摘要隱藏。"));
    return;
  }
  rows.forEach((row) => {
    container.appendChild(
      stockCard(
        `${row.stock_id} ${row.stock_name}`,
        row.risk_status,
        [
          ["現價", price(row.current_price)],
          ["市值", money(row.market_value)],
          ["損益", money(row.pnl)],
          ["損益率", pct(row.pnl_pct)],
          ["部位", pct(row.value_ratio)],
          ["距停損", pct(row.stop_gap_pct)],
        ],
        row.action
      )
    );
  });
}

function renderWatchlist(data) {
  const container = $("watchRows");
  container.replaceChildren();
  const rows = data.watchlist || [];
  if (!rows.length) {
    container.appendChild(listItem("觀察名單尚未補齊", "請先在本機執行觀察排行或全市場補資料。"));
    return;
  }
  rows.forEach((row) => {
    container.appendChild(
      stockCard(
        `${row.stock_id} ${row.stock_name}`,
        row.status,
        [
          ["分數", row.score],
          ["技術分", row.technical_score],
          ["買進區", row.buy_zone],
          ["R/R", row.risk_reward],
        ],
        row.next_step || row.research_checklist || row.missing
      )
    );
  });
}

function renderMarketRows() {
  const container = $("marketRows");
  container.replaceChildren();
  const keyword = $("marketSearch").value.trim().toLowerCase();
  const rows = state.marketRows.filter((row) => {
    if (!keyword) return true;
    return `${row.stock_id} ${row.stock_name} ${row.industry} ${row.market}`.toLowerCase().includes(keyword);
  });
  if (!rows.length) {
    container.appendChild(listItem("沒有符合條件的股票", "請換一個關鍵字，或先執行全市場補資料。"));
    return;
  }
  rows.slice(0, 80).forEach((row) => {
    container.appendChild(
      stockCard(
        `${row.stock_id} ${row.stock_name}`,
        row.action_gate || row.profile_message,
        [
          ["收盤", price(row.close)],
          ["資料日", row.price_date],
          ["技術分", row.technical_score],
          ["總分", row.total_score],
          ["DCF", row.dcf_status],
          ["營收", row.revenue_status],
        ],
        `${row.market || ""} ${row.industry || ""}｜${row.data_quality_status || ""}`
      )
    );
  });
}

function renderHealth(data) {
  const coverage = data.coverage || {};
  const coverageRows = $("coverageRows");
  coverageRows.replaceChildren();
  [
    ["股票總數", coverage.total],
    ["已完成", `${coverage.complete_count || 0} / ${coverage.total || 0}（${pct(coverage.complete_pct)}）`],
    ["價格", `${coverage.price_count || 0}（${pct(coverage.price_pct)}）`],
    ["財務", `${coverage.financial_count || 0}（${pct(coverage.financial_pct)}）`],
    ["月營收", `${coverage.revenue_count || 0}（${pct(coverage.revenue_pct)}）`],
    ["籌碼", `${coverage.chip_count || 0}（${pct(coverage.chip_pct)}）`],
    ["個股摘要", `${coverage.profile_count || 0}（${pct(coverage.profile_pct)}）`],
  ].forEach(([title, detail]) => coverageRows.appendChild(listItem(title, detail)));

  const healthRows = $("healthRows");
  healthRows.replaceChildren();
  (data.data_health?.rows || []).forEach((row) => {
    healthRows.appendChild(listItem(`${row.name}：${row.status}`, `${row.freshness || ""}｜${row.detail || ""}`));
  });
}

function renderDashboard(data) {
  state.data = data;
  state.marketRows = data.market_profiles || [];
  renderOverview(data);
  renderPortfolio(data);
  renderWatchlist(data);
  renderMarketRows();
  renderHealth(data);
  $("loginCard").classList.add("hidden");
  $("dashboard").classList.remove("hidden");
}

async function unlock(pin) {
  state.pin = pin;
  const data = await loadDashboard(pin);
  sessionStorage.setItem("mobileDashboardPin", pin);
  renderDashboard(data);
  setMessage("");
}

$("pinForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await unlock($("pinInput").value);
  } catch (error) {
    setMessage(error.message || "登入失敗");
  }
});

$("refreshButton").addEventListener("click", async () => {
  if (!state.pin) return;
  const data = await loadDashboard(state.pin);
  renderDashboard(data);
});

$("marketSearch").addEventListener("input", renderMarketRows);

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((item) => item.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((item) => item.classList.remove("active-panel"));
    tab.classList.add("active");
    $(tab.dataset.target).classList.add("active-panel");
  });
});

const savedPin = sessionStorage.getItem("mobileDashboardPin");
if (savedPin) {
  $("pinInput").value = savedPin;
}
