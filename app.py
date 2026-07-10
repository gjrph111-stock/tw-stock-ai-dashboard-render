import hashlib
import os

import pandas as pd
import streamlit as st

from modules.asset_classifier import filter_active_rows
from modules.data_health import build_data_health_report
from modules.data_loader import get_data_path, read_csv_safe
from modules.daily_sync import run_daily_sync
from modules.home_summary import load_home_summary_fast
from modules.market_overview import get_market_snapshot
from modules.personal_assistant import generate_assistant_brief, get_assistant_tool_registry
from modules.recommendation_chip_dashboard import build_today_chip_tasks
from modules.today_task_settings import read_today_task_settings
from modules.telegram_bridge import (
    read_telegram_push_log,
    register_telegram_schedule,
    run_existing_telegram_command,
    run_personal_assistant_reply,
)
from modules.ui_components import (
    apply_theme,
    bullet_card,
    compact_panel_title,
    empty_state,
    fmt_number,
    market_card,
    metric_card,
    rank_card,
    render_entry_card,
    render_record_card,
    render_top_nav,
    section_header,
    tone_for_number,
)


st.set_page_config(page_title="台股智能研究台", layout="wide")
apply_theme()


def _dashboard_auth_required() -> bool:
    return os.getenv("CLOUD_MODE", "").lower() in {"1", "true", "yes", "on"} or bool(os.getenv("DASHBOARD_ACCESS_PIN_HASH", ""))


def _check_dashboard_auth() -> None:
    if not _dashboard_auth_required():
        return
    expected_hash = os.getenv("DASHBOARD_ACCESS_PIN_HASH", "").strip()
    if not expected_hash:
        st.error("線上版尚未設定 DASHBOARD_ACCESS_PIN_HASH，為避免資料外洩，已停止載入。")
        st.caption("請在 Render Environment Variables 設定 PIN 的 sha256 hash。")
        st.stop()
    if st.session_state.get("dashboard_authenticated"):
        return
    st.title("台股智能研究台")
    st.caption("線上版需要 PIN 驗證後才能查看持股、風控與觀察資料。")
    pin = st.text_input("請輸入線上版 PIN", type="password")
    if st.button("登入", type="primary"):
        candidate = hashlib.sha256(str(pin or "").encode("utf-8")).hexdigest()
        if candidate == expected_hash:
            st.session_state["dashboard_authenticated"] = True
            st.rerun()
        st.warning("PIN 錯誤，請重新輸入。")
    st.stop()


_check_dashboard_auth()
render_top_nav("首頁")


def load_active_csv(filename: str, name_col: str = "stock_name") -> pd.DataFrame:
    data = read_csv_safe(get_data_path(filename))
    return filter_active_rows(data, "stock_id", name_col)


def render_data_source_status(shioaji_status: dict, finmind_status: dict | None = None) -> None:
    finmind_status = finmind_status or {}
    section_header("資料來源狀態", "永豐 Shioaji 優先；失敗時依序使用 FinMind、yfinance 與本機快取。")
    source_cols = st.columns(5)
    with source_cols[0]:
        metric_card("Shioaji 登入", "可用" if shioaji_status.get("login_ok") else "未啟用", shioaji_status.get("message", ""), "tone-accent" if shioaji_status.get("login_ok") else "tone-warn")
    with source_cols[1]:
        fallback_text = "Shioaji" if shioaji_status.get("quote_available") else "FinMind / yfinance fallback"
        metric_card("行情來源", fallback_text, "PRICE_DATA_SOURCE=auto", "tone-accent" if shioaji_status.get("quote_available") else "tone-warn")
    with source_cols[2]:
        ca_value = "啟用成功" if shioaji_status.get("ca_ok") else ("檔案已找到" if shioaji_status.get("ca_available") else "未啟用")
        metric_card("憑證狀態", ca_value, shioaji_status.get("ca_message") or "行情不需 CA；下單/帳務才需要", "tone-accent" if shioaji_status.get("ca_ok") else "tone-warn")
    with source_cols[3]:
        metric_card(
            "FinMind 備援",
            finmind_status.get("status", "未設定"),
            finmind_status.get("message", "FinMind token 未設定時只使用既有資料源。"),
            "tone-accent" if finmind_status.get("token_configured") else "tone-muted",
        )
    with source_cols[4]:
        trading_text = "實盤下單關閉" if not shioaji_status.get("real_trading_enabled") else "實盤下單開啟"
        metric_card("交易保護", trading_text, "首頁不提供下單按鈕", "tone-warn" if shioaji_status.get("real_trading_enabled") else "tone-accent")


def render_market_cards_from_snapshot(snapshot: dict) -> None:
    items = snapshot.get("items", [])
    if not items:
        empty_state("目前沒有市場報價資料。")
        return
    query_time = snapshot.get("updated_at", "")
    market_cols = st.columns(4)
    for index, item in enumerate(items[:4]):
        with market_cols[index]:
            market_card(
                item.get("name", "--"),
                item.get("value", "--"),
                item.get("delta", "資料不足"),
                f"{item.get('source', '')}｜{item.get('status', '')}",
                tone_for_number(item.get("change")),
                query_time=query_time,
                quote_time=item.get("date", "--"),
            )


@st.fragment(run_every="15s")
def render_live_market_cards() -> None:
    render_market_cards_from_snapshot(get_market_snapshot(prefer_cache=True, max_cache_age_seconds=60, include_history=False))


home_summary = load_home_summary_fast()
holdings_source = home_summary.get("holdings_source", {})
portfolio_risk = home_summary.get("portfolio_risk", {})
portfolio_summary = home_summary.get("portfolio_summary", {})
watch_count = home_summary.get("watch_count", 0)
assistant_summary = home_summary.get("assistant_summary", {})
priority_rows = home_summary.get("priority_actions", [])
assistant_dont_do = home_summary.get("dont_do", [])
watch_focus = home_summary.get("watch_focus", [])
data_health_rows = home_summary.get("data_health_rows", [])
shioaji_status = home_summary.get("shioaji_status", {})
finmind_status = home_summary.get("finmind_status", {})
intraday_status = home_summary.get("intraday_status", {})
market_snapshot_summary = home_summary.get("market_snapshot", {})
market_radar_summary = home_summary.get("market_radar", {})
today_task_settings = read_today_task_settings()
today_task_order = today_task_settings.get("custom_order", [])
if "籌碼燈號建議" not in today_task_order:
    today_task_order = [*today_task_order, "籌碼燈號建議"]

section_header("每日決策入口", "首頁只保留今天最該先看的資訊；完整資料請進各功能頁。", "Home")
decision_cols = st.columns(4)
with decision_cols[0]:
    metric_card("助理判斷", assistant_summary.get("status", "資料不足"), assistant_summary.get("headline", ""), "tone-warn" if assistant_summary.get("status") in {"風控優先", "需更新", "先補資料"} else "tone-accent")
with decision_cols[1]:
    metric_card("風控持股", str(portfolio_summary.get("risk_count", 0)), "只看目前實際持股", "tone-warn" if portfolio_summary.get("risk_count", 0) else "tone-accent")
with decision_cols[2]:
    metric_card("資料健康", assistant_summary.get("data_health", "資料不足"), f"摘要 {str(assistant_summary.get('generated_at', ''))[:16]}", "tone-warn" if assistant_summary.get("data_health") != "正常" else "tone-accent")
with decision_cols[3]:
    metric_card("觀察名單", str(watch_count), "候選，不是買進訊號", "tone-accent")

price_quality_row = next((row for row in data_health_rows if row.get("name") in {"價格快取摘要", "價格快取 OHLC 品質"}), {})
holdings_consistency_row = next((row for row in data_health_rows if row.get("name") in {"實際持股來源", "實際持股一致性"}), {})
if price_quality_row:
    st.caption(
        f"價格快取摘要：{price_quality_row.get('status', '資料不足')}｜"
        f"{price_quality_row.get('detail', '')}"
    )
if holdings_consistency_row:
    st.caption(
        f"持股來源：{holdings_source.get('source', '資料不足')}｜"
        f"同步 {str(holdings_source.get('synced_at', '') or '時間不明')[:16]}｜"
        f"{holdings_consistency_row.get('status', '資料不足')}｜{holdings_consistency_row.get('detail', '')}"
    )

priority_cols = st.columns([1.15, 0.85])
with priority_cols[0]:
    compact_panel_title("今日優先處理", "風控與資料缺口優先")
    if not priority_rows:
        empty_state("目前沒有需要優先處理的持股風控。")
    for index, item in enumerate(priority_rows, start=1):
        tone = "tone-warn" if item.get("status") in {"風控優先", "減碼觀察"} else "tone-accent"
        meta = f"{item.get('source', '')}｜{item.get('reason', '')}｜{item.get('next_step', '')}"
        rank_card(index, item.get("stock_name", ""), item.get("stock_id", ""), meta, item.get("status", "處理"), tone)
with priority_cols[1]:
    compact_panel_title("今日不要做", "避免衝動交易")
    discipline_items = ["沒有停損價不進場", "技術分未更新不追價", "新聞題材不當買點", "風控持股先處理"]
    for index, item in enumerate(discipline_items, start=1):
        rank_card(index, item, "紀律", "違反條件就不出手", "避開", "tone-warn")

section_header("今日任務中心", "先補資料、控風險，再看買進區；助理只做研究排序，不做下單指令。")
st.caption(f"任務排序：{today_task_settings.get('preset', '持股優先')}｜可到持股管理後台調整。")
task_cols = st.columns(2)
task_card_index = 0
for section_name in today_task_order:
    with task_cols[task_card_index % 2]:
        if section_name == "持股風控":
            compact_panel_title("持股風控", "資料缺口與持股風險優先")
            if not priority_rows:
                empty_state("目前沒有需要優先處理的持股風控。")
            for index, item in enumerate(priority_rows[:4], start=1):
                status = str(item.get("status", "需確認"))
                tone = "tone-warn" if status not in {"正常", "無重大急件", "可追蹤"} else "tone-accent"
                rank_card(index, item.get("title", "任務"), status, f"{item.get('reason', '')}｜{item.get('next_step', '')}", "持股", tone)
        elif section_name == "重大新聞":
            compact_panel_title("重大新聞", "只顯示快取摘要")
            news_row = next((row for row in data_health_rows if row.get("name") == "重大新聞雷達"), {})
            rank_card(1, news_row.get("name", "重大新聞雷達"), news_row.get("status", "資料不足"), news_row.get("detail", "請到操盤雷達查看來源與受影響股票。"), "新聞", "tone-warn" if news_row.get("status") != "ok" else "tone-accent")
        elif section_name == "市場背景":
            compact_panel_title("市場背景", "大盤與市場雷達摘要")
            rank_card(1, "市場快照", market_snapshot_summary.get("status", "資料不足"), f"{market_snapshot_summary.get('updated_at') or market_snapshot_summary.get('last_modified', '時間不明')}", "市場", "tone-accent" if market_snapshot_summary.get("status") == "已建立" else "tone-warn")
            rank_card(2, "市場雷達", market_radar_summary.get("status", "資料不足"), market_radar_summary.get("detail", "到市場雷達頁更新。"), "市場", "tone-accent" if market_radar_summary.get("status") == "已建立" else "tone-warn")
        elif section_name == "族群回測":
            compact_panel_title("族群回測", "新聞 × 資金 × 股價反應")
            rank_card(1, "族群回測", "快取摘要", "完整事件數、勝率與 1/3/5 日反應請到市場雷達查看。", "回測", "tone-muted")
        elif section_name == "籌碼燈號建議":
            compact_panel_title("籌碼燈號建議", "推薦調權與推播抑制依據")
            for index, item in enumerate(build_today_chip_tasks(limit=3), start=1):
                tone = "tone-warn" if item.get("status") == "風控優先" else "tone-accent" if item.get("status") == "追蹤候選" else "tone-muted"
                rank_card(index, item.get("title", "籌碼任務"), item.get("status", "資料不足"), f"{item.get('reason', '')}｜{item.get('next_step', '')}", "籌碼", tone)
        elif section_name == "觀察名單":
            compact_panel_title("觀察名單", "候選不是買進訊號")
            if not watch_focus:
                empty_state("目前沒有可顯示的觀察候選。")
            for index, item in enumerate(watch_focus[:3], start=1):
                rank_card(index, f"{item.get('stock_name')} {item.get('stock_id')}", item.get("status", "資料不足"), f"買進區 {item.get('buy_zone', '資料不足')}｜不能買：{item.get('missing', '')}", "觀察", "tone-accent" if item.get("status") == "可列入買進準備" else "tone-warn")
        elif section_name == "資料健康":
            compact_panel_title("資料健康", "首頁只讀快取摘要")
            for index, row in enumerate(data_health_rows[:3], start=1):
                tone = "tone-accent" if row.get("status") in {"正常", "ok", "已建立"} else "tone-warn"
                rank_card(index, row.get("name", "資料"), row.get("status", "資料不足"), f"{row.get('freshness', '')}｜{row.get('detail', '')}", row.get("source", ""), tone)
        elif section_name == "交易紀律":
            compact_panel_title("交易紀律", "不符合條件不出手")
            discipline_items = ["沒有停損價不進場", "技術分未更新不追價", "新聞題材不當買點"]
            for index, item in enumerate(discipline_items, start=1):
                rank_card(index, item, "紀律", "違反條件就不出手", "風控", "tone-warn")
        elif section_name == "今日不要做":
            compact_panel_title("今日不要做", "避免衝動交易")
            for index, item in enumerate(assistant_dont_do[:4], start=1):
                rank_card(index, item, "禁止", "違反條件就不出手", "風控", "tone-warn")
    task_card_index += 1

section_header("買前候選快覽", "直接讀取已補齊的觀察排行：買進區、風險報酬、等待條件與不能買原因。")
if not watch_focus:
    empty_state("目前沒有可顯示的觀察候選，請到觀察名單補齊觀察資料。")
else:
    watch_cols = st.columns(2)
    for index, item in enumerate(watch_focus[:4], start=1):
        with watch_cols[(index - 1) % 2]:
            bullet_card(
                f"{item.get('stock_name')} {item.get('stock_id')}",
                item.get("status", "資料不足"),
                {
                    "買進區": item.get("buy_zone", "資料不足"),
                    "風險": f"{item.get('reward_status', '資料不足')}｜R/R {item.get('risk_reward', '--')}｜{item.get('missing', '')}",
                    "下一步": item.get("entry_trigger") or item.get("next_step", "等待條件補齊。"),
                },
                badges=[item.get("rotation_status", ""), item.get("candidate_expires_at", "")],
                score=fmt_number(item.get("score"), 0),
                tone="tone-accent" if item.get("status") == "可列入買進準備" else "tone-warn",
            )

with st.expander("助理問答指令", expanded=False):
    command_cols = st.columns(3)
    examples = [
        ("今日任務", "/todo"),
        ("觀察候選", "/watch"),
        ("買進區間", "/buyzone 3189"),
        ("不能買原因", "/why 3189"),
        ("過期清理", "/cleanup"),
        ("持股風控", "/risk"),
    ]
    for index, (label, command) in enumerate(examples):
        with command_cols[index % 3]:
            render_record_card(label, command, {"用途": "可在 Telegram 助理或後台預覽中使用。"}, badges=["Assistant"])
    section_header("GitHub 借鏡工具箱", "只借鏡功能語言與資料結構，不直接複製外部程式碼。")
    tool_cols = st.columns(3)
    for index, tool in enumerate(get_assistant_tool_registry(), start=1):
        with tool_cols[(index - 1) % 3]:
            render_record_card(
                tool.get("name", "工具"),
                tool.get("source", ""),
                {
                    "用途": tool.get("use_case", ""),
                    "狀態": tool.get("status", ""),
                },
                badges=["GitHub 借鏡"],
            )

section_header("市場總覽", "首頁只顯示即時快取摘要；完整大盤走勢圖已移到市場雷達頁。")
market_actions = st.columns([1, 2])
with market_actions[0]:
    refresh_quotes = st.button("刷新即時報價", width="stretch")
with market_actions[1]:
    st.caption(
        f"市場快照：{market_snapshot_summary.get('status', '資料不足')}｜"
        f"{market_snapshot_summary.get('updated_at') or market_snapshot_summary.get('last_modified', '時間不明')}｜"
        f"市場雷達：{market_radar_summary.get('detail', '尚未建立')}｜"
        "市場資料只做風控背景。"
    )

if refresh_quotes:
    render_market_cards_from_snapshot(get_market_snapshot(prefer_cache=False, include_history=False))
else:
    render_live_market_cards()

section_header("即時看盤狀態", "行情快照與盤中監控分開顯示；非盤中顯示待命，不代表功能失敗。")
live_cols = st.columns(5)
with live_cols[0]:
    metric_card(
        "Shioaji",
        "可用" if shioaji_status.get("login_ok") or shioaji_status.get("quote_available") else "未登入",
        shioaji_status.get("message", "auto 模式"),
        "tone-accent" if shioaji_status.get("login_ok") or shioaji_status.get("quote_available") else "tone-warn",
    )
with live_cols[1]:
    metric_card(
        "市場快照",
        market_snapshot_summary.get("status", "資料不足"),
        f"{market_snapshot_summary.get('item_count', 0)} 項｜{market_snapshot_summary.get('updated_at') or market_snapshot_summary.get('last_modified', '')}",
        "tone-accent" if market_snapshot_summary.get("status") == "已建立" else "tone-warn",
    )
with live_cols[2]:
    metric_card(
        "盤中監控",
        intraday_status.get("state", "資料不足"),
        intraday_status.get("detail", ""),
        "tone-accent" if intraday_status.get("state") == "已排程" else "tone-warn",
    )
with live_cols[3]:
    metric_card(
        "市場雷達",
        market_radar_summary.get("status", "資料不足"),
        market_radar_summary.get("detail", "到市場雷達頁更新"),
        "tone-accent" if market_radar_summary.get("status") == "已建立" else "tone-warn",
    )
with live_cols[4]:
    metric_card(
        "下次排程",
        intraday_status.get("next_run") or "未設定",
        f"查詢 {str(intraday_status.get('checked_at', ''))[:16]}",
        "tone-accent" if intraday_status.get("task_exists") else "tone-warn",
    )

section_header("持股風控摘要", "首頁採用券商 / portfolio 優先的實際持股；ETF 與儲蓄資產會從主動風控摘要排除。")
risk_cols = st.columns(4)
with risk_cols[0]:
    metric_card("持股總值", fmt_number(portfolio_summary.get("total_value", 0), 0), "目前主動持股估算", "tone-accent")
with risk_cols[1]:
    metric_card("風控持股", str(portfolio_summary.get("risk_count", 0)), portfolio_risk.get("status", "資料不足"), "tone-warn" if portfolio_summary.get("risk_count", 0) else "tone-accent")
with risk_cols[2]:
    metric_card("最大單檔占比", f"{portfolio_summary.get('top_ratio', 0)}%", "超過 35% 留意集中", "tone-warn" if float(portfolio_summary.get("top_ratio", 0) or 0) >= 35 else "tone-accent")
with risk_cols[3]:
    metric_card("停損曝險", fmt_number(portfolio_summary.get("max_loss_at_stop", 0), 0), "跌到短線停損估算", "tone-warn")

savings_summary = portfolio_risk.get("savings_summary", {}) or {}
st.caption(
    f"實際持股來源：{holdings_source.get('source', '資料不足')}；"
    f"主動風控持股 {len(portfolio_risk.get('rows', []))} 檔，"
    f"ETF / 金融儲蓄資產排除 {savings_summary.get('count', 0)} 檔。"
)

risk_rank_cols = st.columns(2)
for index, row in enumerate(portfolio_risk.get("rows", [])[:4], start=1):
    with risk_rank_cols[(index - 1) % 2]:
        bullet_card(
            f"{row.get('stock_name', '')} {row.get('stock_id', '')}",
            row.get("risk_status", "觀察"),
            {
                "原因": f"占比 {row.get('value_ratio', 0)}%，距停損 {fmt_number(row.get('stop_gap_pct'), 2)}%。",
                "風險": f"停損可能損失 {fmt_number(row.get('max_loss_at_stop'), 0)}。",
                "下一步": row.get("action", "照既定停損與部位紀律追蹤。"),
            },
            badges=[row.get("industry", ""), row.get("risk_status", "")],
            score=fmt_number(row.get("market_value"), 0),
            tone="tone-warn" if row.get("risk_status") in {"風控優先", "減碼觀察"} else "tone-accent",
        )

section_header("主要功能入口", "首頁只保留主流程入口；資料來源、提醒規則與交易檢討已整併到對應頁面。")
flow_cols = st.columns(3)
with flow_cols[0]:
    render_entry_card("持股管理", "實際持股、提醒規則、交易檢討、帳務同步與交易維護。", "上方導覽：持股管理", "Portfolio")
with flow_cols[1]:
    render_entry_card("觀察名單", "觀察排行、買進觀察、缺少確認條件。", "上方導覽：觀察名單", "Watchlist")
with flow_cols[2]:
    render_entry_card("個股分析", "完整走勢圖、技術策略、基本面與籌碼。", "上方導覽：個股分析", "Stock")

ops_cols = st.columns(2)
with ops_cols[0]:
    render_entry_card("市場雷達", "大盤走勢、產業強弱、主題篩選、資料來源與期權背景。", "上方導覽：市場雷達", "Radar")
with ops_cols[1]:
    render_entry_card("操盤雷達", "重大新聞、事件影響、題材優先序與漏抓檢查。", "上方導覽：操盤雷達", "Radar")

with st.expander("後台管理：資料、推播、同步與助理預覽", expanded=False):
    render_data_source_status(shioaji_status, finmind_status)

    section_header("資料新鮮度", f"快取摘要 {home_summary.get('generated_at', '--')}")
    for index, row in enumerate(home_summary.get("freshness_rows", [])[:8], start=1):
        tone = "tone-accent" if row.get("status") == "正常" else "tone-warn"
        rank_card(index, row.get("name", ""), row.get("status", ""), f"{row.get('filename')}｜{row.get('last_updated')}｜{row.get('next_step')}", row.get("age_hours", "--"), tone)

    health_cols = st.columns([1, 2])
    with health_cols[0]:
        if st.button("重新檢查完整資料健康", width="stretch", key="home_full_health_check"):
            full_health = build_data_health_report(check_shioaji=False)
            st.session_state["home_full_health"] = full_health
    with health_cols[1]:
        st.caption("完整檢查會掃描價格快取與 OHLC 品質，資料多時會花比較久；首頁預設不自動執行。")
    if "home_full_health" in st.session_state:
        full_health = st.session_state["home_full_health"]
        st.caption(f"完整資料健康：{full_health.get('status', '資料不足')}｜檢查 {full_health.get('checked_at', '')}")
        for index, row in enumerate(full_health.get("rows", [])[:10], start=1):
            tone = "tone-accent" if row.get("status") in {"正常", "未授權"} else "tone-warn"
            rank_card(index, row.get("name", ""), row.get("status", ""), f"{row.get('freshness')}｜{row.get('detail')}", row.get("source", ""), tone)

    section_header("同步按鈕", "同步會更新本機資料快取；不會顯示或寫入任何 token。")
    sync_cols = st.columns(3)
    for col, label, mode in zip(sync_cols, ["盤前同步", "盤後同步", "完整手動同步"], ["pre_open", "after_close", "manual"]):
        with col:
            if st.button(label, width="stretch", key=f"home_sync_{mode}"):
                result = run_daily_sync(mode=mode)
                (st.success if result.get("ok") else st.warning)(result.get("message", "同步完成"))

    section_header("盤中監控控制", "預覽不發送 Telegram；啟用排程會建立或更新既有 Windows 工作排程。")
    intraday_cols = st.columns(3)
    with intraday_cols[0]:
        if st.button("預覽盤中監控", width="stretch", key="home_intraday_preview"):
            result = run_existing_telegram_command("intraday", timeout=300, send=False)
            (st.success if result.get("ok") else st.warning)(result.get("message", "完成"))
            st.text_area("盤中監控預覽", "\n".join(result.get("output", [])), height=180, key="home_intraday_preview_output")
    with intraday_cols[1]:
        if st.button("啟用 / 更新盤中排程", width="stretch", key="home_register_intraday"):
            result = register_telegram_schedule()
            (st.success if result.get("ok") else st.warning)(result.get("message", "完成"))
            if result.get("output"):
                st.text_area("排程註冊摘要", "\n".join(result.get("output", [])), height=160, key="home_register_intraday_output")
    with intraday_cols[2]:
        metric_card("目前狀態", intraday_status.get("state", "資料不足"), intraday_status.get("next_run") or intraday_status.get("detail", ""), "tone-accent" if intraday_status.get("task_exists") else "tone-warn")

    section_header("推播健康與預覽", "預覽只產生內容，不發送 Telegram。")
    push_logs = read_telegram_push_log()

    def latest_push(command: str) -> dict:
        for item in push_logs:
            if str(item.get("command")) == command:
                return item
        return {}

    push_cols = st.columns(3)
    for col, command, title in zip(push_cols, ["pre", "after", "intraday"], ["盤前 08:30", "盤後 15:30", "盤中風險"]):
        latest = latest_push(command)
        with col:
            status = latest.get("status", "尚無紀錄")
            tone = "tone-accent" if status == "ok" else "tone-warn" if status else "tone-muted"
            metric_card(title, status, f"{latest.get('created_at', '--')}｜{latest.get('delivery', '--')}", tone)

    preview_cols = st.columns(4)
    preview_items = [
        ("預覽 /todo", "todo"),
        ("預覽 /risk", "risk"),
        ("預覽 /watch", "watch"),
        ("預覽 /buyzone", "buyzone 3189"),
        ("預覽 /why", "why 3189"),
        ("預覽 /cleanup", "cleanup"),
        ("預覽 /status", "status"),
        ("預覽 /discipline", "discipline"),
    ]
    for index, (label, command) in enumerate(preview_items):
        col = preview_cols[index % 4]
        with col:
            if st.button(label, width="stretch", key=f"home_preview_{command}"):
                reply = run_personal_assistant_reply(command)
                (st.success if reply.get("ok") else st.warning)(reply.get("message", "完成"))
                st.text_area(label, "\n".join(reply.get("output", [])), height=180, key=f"home_preview_output_{command}")

    section_header("今日助理報告", "本機規則摘要；AI 不可用時也能產出。")
    if st.button("產生今日助理報告", type="primary", width="stretch"):
        assistant_brief = generate_assistant_brief(mode="daily")
        st.text_area("今日助理報告", assistant_brief.get("telegram_short_text", ""), height=260)

    with st.expander("進階：既有 Telegram 指令預覽", expanded=False):
        tg_cols = st.columns(3)
        for col, label, command in zip(tg_cols, ["預覽盤前", "預覽盤後", "預覽盤中"], ["pre", "after", "intraday"]):
            with col:
                if st.button(label, width="stretch", key=f"home_tg_{command}"):
                    result = run_existing_telegram_command(command, timeout=300, send=False)
                    (st.success if result.get("ok") else st.warning)(result.get("message", "完成"))
                    st.text_area(f"{label}輸出", "\n".join(result.get("output", [])), height=180, key=f"home_tg_output_{command}")

    section_header("後台入口說明", "首頁只提供入口；完整流程在對應頁面操作。")
    doc_cols = st.columns(3)
    with doc_cols[0]:
        render_record_card("持股完整資料", "請到持股管理", {"內容": "交易維護、損益、提醒規則、交易檢討"}, badges=["Portfolio"])
    with doc_cols[1]:
        render_record_card("觀察與新聞", "請到觀察名單 / 操盤雷達", {"內容": "觀察排行、題材優先序、新聞關聯"}, badges=["Research"])
    with doc_cols[2]:
        render_record_card("資料與推播", "請到市場雷達 / 首頁後台", {"內容": "資料來源比較、同步、Telegram 預覽"}, badges=["Ops"])
