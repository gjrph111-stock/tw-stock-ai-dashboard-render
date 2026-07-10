const WATCH_KEY = "tw_stock_picker_watchlist_v1";
const SETTINGS_KEY = "tw_stock_picker_settings_v1";
const ROUTES = ["overview", "analysis", "watchlist", "recommendations", "aiwatch", "telegram", "help"];

const state = {
  snapshot: null,
  stocks: [],
  recommendations: [],
  watchlist: [],
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function nowIso() {
  return new Date().toISOString();
}

function loadLocalJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function saveLocalJson(key, value) {
  localStorage.setItem(key, JSON.stringify(value));
}

function text(value, fallback = "—") {
  const cleaned = String(value ?? "").trim();
  return cleaned || fallback;
}

function numberText(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return text(value);
  return num.toLocaleString("zh-TW", { maximumFractionDigits: 2 });
}

function currentRoute() {
  const route = location.hash.replace("#", "").trim();
  return ROUTES.includes(route) ? route : "overview";
}

function renderRoute() {
  const route = currentRoute();
  $$("[data-page]").forEach((page) => {
    page.classList.toggle("active", page.dataset.page === route);
  });
  $$("[data-route]").forEach((link) => {
    link.classList.toggle("active", link.dataset.route === route);
  });
}

async function loadSnapshot() {
  const response = await fetch("/data/market-public.json", { cache: "no-store" });
  if (!response.ok) throw new Error(`公開資料讀取失敗：${response.status}`);
  const snapshot = await response.json();
  state.snapshot = snapshot;
  state.stocks = Array.isArray(snapshot.stocks) ? snapshot.stocks : [];
  state.recommendations = Array.isArray(snapshot.recommendations) ? snapshot.recommendations : [];
}

function loadWatchlist() {
  state.watchlist = loadLocalJson(WATCH_KEY, []);
}

function saveWatchlist() {
  saveLocalJson(WATCH_KEY, state.watchlist);
  renderWatchlist();
  renderOverview();
}

function findStock(query) {
  const keyword = String(query || "").trim().toLowerCase();
  if (!keyword) return null;
  return state.stocks.find((stock) => {
    const id = String(stock.stock_id || "").toLowerCase();
    const name = String(stock.stock_name || "").toLowerCase();
    return id === keyword || name.includes(keyword);
  });
}

function renderOverview() {
  const metadata = state.snapshot?.metadata || {};
  const summary = state.snapshot?.market_summary || {};
  $("#stockCount").textContent = numberText(metadata.profile_count || state.stocks.length);
  $("#recommendationCount").textContent = numberText(state.recommendations.length);
  $("#latestPriceDate").textContent = text(summary.latest_price_date);
  $("#localWatchCount").textContent = numberText(state.watchlist.length);
  $("#dataStatus").textContent = metadata.generated_at
    ? `快照 ${metadata.generated_at.slice(0, 10)}`
    : "公開快照";
}

function stockCard(stock) {
  return `
    <article class="stock-card">
      <h3>${text(stock.stock_id)} ${text(stock.stock_name, "")}</h3>
      <p><span class="badge">${text(stock.action_gate, "研究觀察")}</span></p>
      <div class="info-grid">
        <div><small>最新價</small><strong>${numberText(stock.close)}</strong></div>
        <div><small>價格日期</small><strong>${text(stock.price_date)}</strong></div>
        <div><small>技術分</small><strong>${numberText(stock.technical_score)}</strong></div>
        <div><small>總分</small><strong>${numberText(stock.total_score)}</strong></div>
        <div><small>財務</small><strong>${text(stock.financial_status)}</strong></div>
        <div><small>籌碼</small><strong>${text(stock.chip_status)}</strong></div>
      </div>
      <p><strong>資料品質：</strong>${text(stock.data_quality_status)}</p>
      <p><strong>營收狀態：</strong>${text(stock.revenue_status)}</p>
      <p><strong>估值輔助：</strong>${text(stock.dcf_status)}。${text(stock.dcf_message, "")}</p>
      <p><strong>研究提示：</strong>${text(stock.profile_message, "請搭配自己的交易紀律判斷。")}</p>
      <div class="card-actions">
        <button type="button" data-add="${text(stock.stock_id)}">加入自選清單</button>
      </div>
    </article>
  `;
}

function renderStockResult(stock) {
  const target = $("#stockResult");
  if (!stock) {
    target.className = "result-panel empty-state";
    target.textContent = "找不到股票，請確認代號或名稱。";
    return;
  }
  target.className = "result-panel";
  target.innerHTML = stockCard(stock);
}

function recommendationCard(item) {
  return `
    <article class="recommendation-card">
      <h3>${text(item.stock_id)} ${text(item.stock_name, "")}</h3>
      <p><span class="badge">${text(item.watch_status, "等待確認")}</span></p>
      <p><strong>分數：</strong>${numberText(item.rank_score)}｜<strong>技術：</strong>${numberText(item.technical_score)}</p>
      <p><strong>買進區：</strong>${text(item.preferred_buy_zone)}</p>
      <p><strong>訊號：</strong>${text(item.watch_reason)}</p>
      <p><strong>不能買原因：</strong>${text(item.avoid_reason)}</p>
      <p><strong>下一步：</strong>${text(item.next_step)}</p>
      <div class="card-actions">
        <button type="button" data-add="${text(item.stock_id)}">加入自選清單</button>
      </div>
    </article>
  `;
}

function renderRecommendations() {
  const target = $("#recommendationList");
  const rows = state.recommendations.slice(0, 15);
  if (!rows.length) {
    target.className = "card-grid empty-state";
    target.textContent = "尚無推薦快照，請先在本機重建公開資料。";
    return;
  }
  target.className = "card-grid";
  target.innerHTML = rows.map(recommendationCard).join("");
}

function normalizeWatchItem(input) {
  const stock = findStock(input.stock_id);
  const existing = state.watchlist.find((item) => item.stock_id === input.stock_id);
  const timestamp = nowIso();
  return {
    stock_id: text(input.stock_id, "").trim(),
    stock_name: text(input.stock_name || stock?.stock_name, "").trim(),
    reason: text(input.reason, "").trim(),
    buy_zone: text(input.buy_zone, "").trim(),
    stop_loss: text(input.stop_loss, "").trim(),
    target_price: text(input.target_price, "").trim(),
    tags: text(input.tags, "").trim(),
    note: text(input.note, "").trim(),
    created_at: existing?.created_at || timestamp,
    updated_at: timestamp,
  };
}

function upsertWatchItem(item) {
  const normalized = normalizeWatchItem(item);
  if (!normalized.stock_id) return;
  const index = state.watchlist.findIndex((current) => current.stock_id === normalized.stock_id);
  if (index >= 0) {
    state.watchlist[index] = normalized;
  } else {
    state.watchlist.unshift(normalized);
  }
  saveWatchlist();
}

function renderWatchlist() {
  const target = $("#watchList");
  if (!state.watchlist.length) {
    target.className = "card-grid empty-state";
    target.textContent = "目前沒有自選股。";
    return;
  }
  target.className = "card-grid";
  target.innerHTML = state.watchlist
    .map((item) => {
      const stock = findStock(item.stock_id) || {};
      return `
        <article class="watch-card">
          <h3>${text(item.stock_id)} ${text(item.stock_name, stock.stock_name || "")}</h3>
          <p><span class="badge">${text(item.tags, "本機觀察")}</span></p>
          <p><strong>最新價：</strong>${numberText(stock.close)}｜<strong>日期：</strong>${text(stock.price_date)}</p>
          <p><strong>買進區：</strong>${text(item.buy_zone)}</p>
          <p><strong>停損：</strong>${text(item.stop_loss)}｜<strong>目標：</strong>${text(item.target_price)}</p>
          <p><strong>理由：</strong>${text(item.reason)}</p>
          <p><strong>筆記：</strong>${text(item.note)}</p>
          <div class="card-actions">
            <button type="button" data-edit="${text(item.stock_id)}">編輯</button>
            <button class="ghost-danger" type="button" data-remove="${text(item.stock_id)}">刪除</button>
          </div>
        </article>
      `;
    })
    .join("");
}

function fillWatchForm(item) {
  const form = $("#watchForm");
  Object.entries(item).forEach(([key, value]) => {
    if (form.elements[key]) form.elements[key].value = value || "";
  });
  location.hash = "#watchlist";
}

function clearWatchForm() {
  $("#watchForm").reset();
}

function readFormItem() {
  const data = new FormData($("#watchForm"));
  return Object.fromEntries(data.entries());
}

function exportWatchlist() {
  const payload = {
    version: 1,
    exported_at: nowIso(),
    watchlist: state.watchlist,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `tw-stock-picker-watchlist-${new Date().toISOString().slice(0, 10)}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

async function importWatchlist(file) {
  const raw = await file.text();
  const payload = JSON.parse(raw);
  const rows = Array.isArray(payload.watchlist) ? payload.watchlist : [];
  rows.forEach((row) => upsertWatchItem(row));
}

function loadSettings() {
  const settings = loadLocalJson(SETTINGS_KEY, {});
  $("#watchMode").value = settings.watchMode || "balanced";
  $("#cooldownMinutes").value = settings.cooldownMinutes || "30";
  $("#dropAlertPct").value = settings.dropAlertPct || "3";
  $("#explainDepth").value = settings.explainDepth || "medium";
}

function saveSettings() {
  const settings = {
    watchMode: $("#watchMode").value,
    cooldownMinutes: $("#cooldownMinutes").value,
    dropAlertPct: $("#dropAlertPct").value,
    explainDepth: $("#explainDepth").value,
    updated_at: nowIso(),
  };
  saveLocalJson(SETTINGS_KEY, settings);
  $("#settingsStatus").textContent = "已儲存到這台裝置。";
}

function bindEvents() {
  window.addEventListener("hashchange", renderRoute);
  $("#searchButton").addEventListener("click", () => renderStockResult(findStock($("#stockSearch").value)));
  $("#stockSearch").addEventListener("keydown", (event) => {
    if (event.key === "Enter") renderStockResult(findStock($("#stockSearch").value));
  });
  $("#watchForm").addEventListener("submit", (event) => {
    event.preventDefault();
    upsertWatchItem(readFormItem());
    clearWatchForm();
  });
  $("#watchList").addEventListener("click", (event) => {
    const editId = event.target?.dataset?.edit;
    const removeId = event.target?.dataset?.remove;
    if (editId) {
      const item = state.watchlist.find((row) => row.stock_id === editId);
      if (item) fillWatchForm(item);
    }
    if (removeId) {
      state.watchlist = state.watchlist.filter((row) => row.stock_id !== removeId);
      saveWatchlist();
    }
  });
  document.body.addEventListener("click", (event) => {
    const stockId = event.target?.dataset?.add;
    if (!stockId) return;
    const stock = findStock(stockId);
    upsertWatchItem({
      stock_id: stockId,
      stock_name: stock?.stock_name || "",
      reason: "從公開資料加入觀察",
    });
    location.hash = "#watchlist";
  });
  $("#exportButton").addEventListener("click", exportWatchlist);
  $("#importInput").addEventListener("change", async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    await importWatchlist(file);
    event.target.value = "";
  });
  $("#clearButton").addEventListener("click", () => {
    if (!confirm("確定要清空這台裝置的自選清單嗎？")) return;
    state.watchlist = [];
    saveWatchlist();
  });
  $("#saveSettingsButton").addEventListener("click", saveSettings);
}

async function init() {
  bindEvents();
  renderRoute();
  loadWatchlist();
  loadSettings();
  try {
    await loadSnapshot();
    renderOverview();
    renderRecommendations();
    renderWatchlist();
    const defaultStock = findStock("2330") || state.stocks[0];
    if (defaultStock) renderStockResult(defaultStock);
  } catch (error) {
    $("#dataStatus").textContent = "資料讀取失敗";
    $("#stockResult").textContent = error.message || "公開資料讀取失敗。";
  }
}

init();
