from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from modules.data_loader import get_data_path, read_csv_safe
from modules.data_source_compare import build_data_source_comparison
from modules.finmind_derivatives import build_derivatives_summary, read_derivatives_summary, summarize_derivatives
from modules.market_chart import build_market_trend_chart, summarize_market_trend
from modules.market_overview import get_market_trend_items
from modules.market_radar import (
    build_market_radar_snapshot,
    filter_radar_by_theme,
    filter_radar_rows,
    read_market_radar_snapshot,
    summarize_market_radar,
    summarize_theme_comparison,
    theme_filter_options,
)
from modules.major_holder_data import (
    build_major_holder_backfill_dashboard,
    build_major_holder_alert_rows,
    build_major_holder_chip_cross_rows,
    build_major_holder_theme_signal_rankings,
    build_major_holder_theme_rankings,
    build_major_holder_backfill_queue,
    execute_major_holder_backfill_batch,
    read_major_holder_backfill_status,
    read_major_holder_cache,
    refresh_tdcc_major_holder_history_for_stocks,
    select_priority_major_holder_targets,
    summarize_major_holder_backfill_progress,
)
from modules.major_holder_backfill_monitor import build_major_holder_backfill_monitor
from modules.portfolio_risk import build_portfolio_risk_report
from modules.recommendation_chip_dashboard import summarize_recommendation_chip_effectiveness
from modules.stock_master import read_stock_master
from modules.theme_backtest import build_theme_backtest, read_theme_backtest, summarize_theme_backtest
from modules.ui_components import (
    apply_theme,
    empty_state,
    fmt_int,
    fmt_number,
    market_card,
    metric_card,
    render_hero,
    render_record_card,
    render_top_nav,
    section_header,
    tone_for_number,
)
from modules.watchlist_recommendations import recommendation_rows_for_ui


st.set_page_config(page_title="市場雷達", layout="wide")
apply_theme()
render_top_nav("市場雷達")
render_hero("市場雷達", "用大盤、美股、產業強弱、主題篩選與資料來源比較取代舊板塊圖；不依賴 sponsor-only 即時資料。", "Market radar")


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


@st.cache_data(ttl=300, show_spinner=False)
def load_radar_cache() -> tuple[pd.DataFrame, dict[str, Any]]:
    data = read_market_radar_snapshot()
    if not data.empty:
        return data, {"status": "cache", "source": "market_radar_snapshot.csv", "message": "使用既有市場雷達快取。"}
    return build_market_radar_snapshot(write_cache=True)


@st.cache_data(ttl=300, show_spinner=False)
def load_market_trend() -> list[dict[str, Any]]:
    return get_market_trend_items(force_refresh=False)


def _read_id_set(filename: str) -> set[str]:
    data = read_csv_safe(get_data_path(filename))
    if data.empty or "stock_id" not in data.columns:
        return set()
    return {str(item).strip() for item in data["stock_id"].dropna().astype(str) if str(item).strip()}


def _holding_ids() -> set[str]:
    try:
        report = build_portfolio_risk_report()
        return {str(row.get("stock_id", "")).strip() for row in report.get("rows", []) if str(row.get("stock_id", "")).strip()}
    except Exception:
        return set()


def _major_holder_priority_context(limit: int = 5) -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, Any]], list[dict[str, str]]]:
    master = read_stock_master(auto_refresh=False)
    status = read_major_holder_backfill_status()
    try:
        holdings = pd.DataFrame(build_portfolio_risk_report().get("rows", []))
    except Exception:
        holdings = pd.DataFrame()
    watchlist = read_csv_safe(get_data_path("watchlist.csv"))
    recommendations = recommendation_rows_for_ui(limit=3)
    targets = select_priority_major_holder_targets(
        master,
        status=status,
        holdings=holdings,
        watchlist=watchlist,
        recommendations=recommendations,
        limit=limit,
    )
    return master, status, recommendations, targets


def render_status_bar(data: pd.DataFrame, source_status: dict[str, Any]) -> None:
    summary = summarize_market_radar(data)
    cols = st.columns(5)
    with cols[0]:
        metric_card("雷達筆數", fmt_int(len(data)), "即時個股快取 / 全市場摘要 / 雷達快取", "tone-accent" if len(data) else "tone-warn")
    with cols[1]:
        metric_card("資料來源", source_status.get("source", "資料不足"), source_status.get("message", ""), "tone-accent")
    with cols[2]:
        metric_card("最強產業", summary.get("top_industry", "資料不足"), f"更新 {summary.get('updated_at', '')[:16]}", "tone-up")
    with cols[3]:
        metric_card("最弱產業", summary.get("weak_industry", "資料不足"), "用產業平均漲跌排序", "tone-down")
    with cols[4]:
        breadth = f"{summary.get('up_count', 0)} / {summary.get('down_count', 0)} / {summary.get('flat_count', 0)}"
        metric_card("漲 / 跌 / 平", breadth, "市場廣度", "tone-accent")


def render_stock_table(data: pd.DataFrame, title: str, subtitle: str = "") -> None:
    section_header(title, subtitle)
    if data.empty:
        empty_state("目前資料不足，請先重建市場雷達摘要或補齊全市場資料。")
        return
    display = data.copy()
    for column in ["price", "change_pct", "volume", "amount", "volume_ratio"]:
        if column in display.columns:
            display[column] = pd.to_numeric(display[column], errors="coerce").fillna(0)
    display = display.rename(
        columns={
            "stock_id": "代號",
            "stock_name": "名稱",
            "market": "市場",
            "industry": "產業",
            "sub_industry": "產業類股",
            "theme_group": "題材族群",
            "price": "價格",
            "change_pct": "漲跌%",
            "volume": "成交量",
            "amount": "估計成交額",
            "volume_ratio": "量比",
            "snapshot_time": "資料時間",
            "source": "來源",
        }
    )
    columns = ["代號", "名稱", "市場", "產業", "產業類股", "題材族群", "價格", "漲跌%", "成交量", "估計成交額", "量比", "資料時間", "來源"]
    st.dataframe(display[[column for column in columns if column in display.columns]], width="stretch", hide_index=True)


def render_market_overview_tab(items: list[dict[str, Any]], radar_summary: dict[str, Any]) -> None:
    section_header("市場總覽", "台股與美股指數放在同一頁，先看背景再看個股。")
    if not items:
        empty_state("目前沒有大盤走勢資料。")
        return
    cols = st.columns(4)
    for index, item in enumerate(items):
        with cols[index % 4]:
            market_card(
                item.get("name", ""),
                item.get("value", "--"),
                item.get("delta", "等待更新"),
                f"{item.get('source', '')}｜{item.get('status', '')}",
                tone_for_number(item.get("change_pct")),
                quote_time=str(item.get("updated_at", "")),
            )

    mode = st.radio("市場走勢模式", ["近 60 日漲跌幅 %", "指數收盤價"], horizontal=True, key="market_radar_trend_mode")
    st.plotly_chart(build_market_trend_chart(items, mode=mode, height=470), width="stretch", config={"displayModeBar": False, "responsive": True})
    trend = summarize_market_trend(items)
    render_record_card(
        "大盤與美股背景",
        trend.get("market_status", "資料不足"),
        {
            "追價提醒": trend.get("chase_advice", "資料不足"),
            "美股科技": f"{trend.get('us_tech_status', '資料不足')}｜{trend.get('us_tech_detail', '')}",
            "台股強勢產業": radar_summary.get("top_industry", "資料不足"),
            "台股弱勢產業": radar_summary.get("weak_industry", "資料不足"),
        },
        badges=[trend.get("market_status", ""), trend.get("us_tech_status", "")],
    )


def render_industry_tab(data: pd.DataFrame) -> None:
    summary = summarize_market_radar(data)
    rows = pd.DataFrame(summary.get("industry_rows", []))
    theme_rows = pd.DataFrame(summary.get("theme_rows", []))
    section_header("產業強弱", "用本機雷達快取計算細產業與大產業平均漲跌、估計成交額。")
    if rows.empty:
        empty_state("尚無產業資料。")
        return
    if not theme_rows.empty:
        theme_rows["weighted_change"] = pd.to_numeric(theme_rows["weighted_change"], errors="coerce").fillna(0)
        theme_rows["total_amount"] = pd.to_numeric(theme_rows["total_amount"], errors="coerce").fillna(0)
        section_header("細產業 / 題材族群排行", "先看資金與漲跌集中在哪些類股。")
        st.dataframe(
            theme_rows.head(20).rename(
                columns={
                    "sub_industry": "產業類股",
                    "theme_group": "題材族群",
                    "weighted_change": "平均漲跌%",
                    "total_amount": "估計成交額",
                    "count": "檔數",
                }
            ),
            width="stretch",
            hide_index=True,
        )
    rows["weighted_change"] = pd.to_numeric(rows["weighted_change"], errors="coerce").fillna(0)
    rows["amount"] = pd.to_numeric(rows["amount"], errors="coerce").fillna(0)
    strong = rows.sort_values(["weighted_change", "amount"], ascending=[False, False]).head(10)
    weak = rows.sort_values(["weighted_change", "amount"], ascending=[True, False]).head(10)
    table_columns = {"industry": "產業", "weighted_change": "平均漲跌%", "amount": "估計成交額", "count": "檔數"}
    col_a, col_b = st.columns(2)
    with col_a:
        section_header("強勢產業排行", "平均漲跌由高到低")
        st.dataframe(strong.rename(columns=table_columns), width="stretch", hide_index=True)
    with col_b:
        section_header("弱勢產業排行", "平均漲跌由低到高")
        st.dataframe(weak.rename(columns=table_columns), width="stretch", hide_index=True)
    st.dataframe(
        rows.rename(columns=table_columns),
        width="stretch",
        hide_index=True,
    )


def render_theme_tab(data: pd.DataFrame) -> None:
    section_header("主題篩選", "快速看記憶體、晶圓代工、IC 設計、AI 伺服器、散熱、光通訊、PCB 等族群；不顯示成本或券商帳務。")
    if data.empty:
        empty_state("尚無市場雷達資料。")
        return
    col_a, col_b, col_c = st.columns([1, 1, 1])
    with col_a:
        theme = st.selectbox("主題", ["全部", *theme_filter_options()], key="market_radar_theme")
    with col_b:
        scope = st.selectbox("市場", ["全市場", "上市", "上櫃", "ETF"], key="market_radar_scope")
    with col_c:
        sort_by = st.selectbox("排序", ["漲跌%", "量比", "估計成交額"], key="market_radar_sort")

    ids = None
    if theme == "持股":
        ids = _holding_ids()
    elif theme == "觀察名單":
        ids = _read_id_set("watchlist.csv")
    themed = filter_radar_by_theme(data, theme, ids=ids)
    filtered = filter_radar_rows(themed, scope=scope, exclude_etf=(scope != "ETF"))
    sort_map = {"漲跌%": "change_pct", "量比": "volume_ratio", "估計成交額": "amount"}
    filtered = filtered.sort_values(sort_map.get(sort_by, "change_pct"), ascending=False).head(80)
    render_stock_table(filtered, "主題個股清單", f"{theme}｜{scope}｜{sort_by}")


def render_theme_comparison_tab(data: pd.DataFrame) -> None:
    section_header("同族群比較", "同一產業類股內比較漲跌、成交額、量比與代表股；只用公開市場快取，不含持股成本與券商資料。")
    if data.empty:
        empty_state("尚無市場雷達資料。")
        return
    themes = [item for item in theme_filter_options() if item not in {"持股", "觀察名單", "ETF"}]
    topic = st.selectbox("選擇族群", themes, key="market_radar_peer_theme")
    summary = summarize_theme_comparison(data, topic)
    cols = st.columns(5)
    with cols[0]:
        metric_card("族群", summary.get("topic", topic), "比較範圍", "tone-accent")
    with cols[1]:
        metric_card("檔數", fmt_int(summary.get("stock_count", 0)), "雷達快取涵蓋", "tone-accent")
    with cols[2]:
        metric_card("平均漲跌", f"{float(summary.get('avg_change_pct', 0) or 0):+.2f}%", "族群平均", tone_for_number(summary.get("avg_change_pct")))
    with cols[3]:
        metric_card("平均量比", fmt_number(summary.get("avg_volume_ratio"), 2), "量能熱度", "tone-accent")
    with cols[4]:
        metric_card("代表股", summary.get("representative", "資料不足"), "估計成交額最大", "tone-accent")

    table_tabs = st.tabs(["強弱排行", "放量排行", "完整同族群"])
    with table_tabs[0]:
        col_a, col_b = st.columns(2)
        with col_a:
            st.caption("強勢排行")
            st.dataframe(pd.DataFrame(summary.get("strong_rows", [])).rename(columns={"stock_id": "代號", "stock_name": "名稱", "change_pct": "漲跌%", "amount": "估計成交額", "volume_ratio": "量比"}), width="stretch", hide_index=True)
        with col_b:
            st.caption("弱勢排行")
            st.dataframe(pd.DataFrame(summary.get("weak_rows", [])).rename(columns={"stock_id": "代號", "stock_name": "名稱", "change_pct": "漲跌%", "amount": "估計成交額", "volume_ratio": "量比"}), width="stretch", hide_index=True)
    with table_tabs[1]:
        st.dataframe(pd.DataFrame(summary.get("volume_rows", [])).rename(columns={"stock_id": "代號", "stock_name": "名稱", "change_pct": "漲跌%", "amount": "估計成交額", "volume_ratio": "量比"}), width="stretch", hide_index=True)
    with table_tabs[2]:
        st.dataframe(pd.DataFrame(summary.get("peer_rows", [])).rename(columns={"stock_id": "代號", "stock_name": "名稱", "market": "市場", "industry": "產業", "sub_industry": "產業類股", "theme_group": "題材族群", "price": "價格", "change_pct": "漲跌%", "amount": "估計成交額", "volume_ratio": "量比", "source": "來源"}), width="stretch", hide_index=True)


def render_theme_backtest_tab() -> None:
    section_header("族群回測", "把重大新聞事件後 1 / 3 / 5 日股價反應整理成族群統計；資料不足時不硬編績效。")
    if st.button("重建族群回測", key="market_radar_theme_backtest_refresh", width="stretch"):
        detail, status = build_theme_backtest(write_cache=True)
        if detail.empty:
            st.warning(status.get("message", "族群回測沒有可用資料。"))
        else:
            st.success(f"族群回測已重建：{len(detail)} 筆，狀態 {status.get('status', '資料不足')}。")
    detail = read_theme_backtest()
    if detail.empty:
        detail, status = build_theme_backtest(write_cache=False)
        if detail.empty:
            empty_state(status.get("message", "目前沒有可用的重大新聞與股價反應資料。"))
            return
    summary = summarize_theme_backtest(detail)
    if summary.empty:
        empty_state("族群回測摘要不足；請先更新新聞雷達、價格快取與市場雷達。")
        return
    cols = st.columns(4)
    ok_rows = detail[detail["data_status"].astype(str).eq("ok")] if "data_status" in detail.columns else pd.DataFrame()
    with cols[0]:
        metric_card("回測事件", fmt_int(summary["event_count"].sum()), "重大新聞事件數", "tone-accent")
    with cols[1]:
        metric_card("涵蓋族群", fmt_int(len(summary)), "已支援主題", "tone-accent")
    with cols[2]:
        metric_card("有效樣本", fmt_int(len(ok_rows)), "1/3/5 日都有價格", "tone-accent" if len(ok_rows) else "tone-warn")
    with cols[3]:
        metric_card("資料狀態", "ok" if len(ok_rows) else "資料不足", "缺未來價格會降級", "tone-accent" if len(ok_rows) else "tone-warn")

    st.dataframe(
        summary.rename(
            columns={
                "topic": "族群",
                "event_count": "事件數",
                "stock_count": "股票數",
                "avg_1d_pct": "1日平均%",
                "avg_3d_pct": "3日平均%",
                "avg_5d_pct": "5日平均%",
                "win_rate_1d_pct": "1日勝率%",
                "win_rate_3d_pct": "3日勝率%",
                "win_rate_5d_pct": "5日勝率%",
                "latest_event": "最近事件",
                "status": "狀態",
                "source_updated_at": "價格資料日",
            }
        ),
        width="stretch",
        hide_index=True,
    )
    with st.expander("查看個股事件明細", expanded=False):
        st.dataframe(
            detail.rename(
                columns={
                    "event_date": "事件日",
                    "topic": "族群",
                    "title": "新聞標題",
                    "impact_level": "影響等級",
                    "capital_status": "新聞資金狀態",
                    "rotation_status": "輪動狀態",
                    "stock_id": "代號",
                    "stock_name": "名稱",
                    "base_close": "事件基準價",
                    "return_1d_pct": "1日%",
                    "return_3d_pct": "3日%",
                    "return_5d_pct": "5日%",
                    "volume_change_pct": "5日量變化%",
                    "data_status": "資料狀態",
                    "source_updated_at": "價格資料日",
                }
            ),
            width="stretch",
            hide_index=True,
        )


def render_recommendation_chip_tab() -> None:
    section_header("推薦籌碼成效", "統計每日推薦中不同籌碼燈號後 1 / 3 / 5 日表現，作為調權與推播抑制依據。")
    summary = summarize_recommendation_chip_effectiveness()
    if summary.empty:
        empty_state("目前沒有足夠推薦快照可檢討籌碼燈號；每日推薦累積後會自動出現。")
        return
    cols = st.columns(4)
    with cols[0]:
        metric_card("籌碼組合", fmt_int(len(summary)), "燈號 / 品質", "tone-accent")
    with cols[1]:
        green = int((summary["chip_signal_light"].astype(str) == "綠燈").sum())
        metric_card("綠燈組合", fmt_int(green), "可觀察加權", "tone-up")
    with cols[2]:
        red = int((summary["chip_signal_light"].astype(str) == "紅燈").sum())
        metric_card("紅燈組合", fmt_int(red), "推播抑制檢查", "tone-down")
    with cols[3]:
        evaluated = int(pd.to_numeric(summary["evaluated_count"], errors="coerce").fillna(0).sum())
        metric_card("可評估樣本", fmt_int(evaluated), "推薦後 1/3/5 日", "tone-accent" if evaluated else "tone-warn")
    st.dataframe(
        summary.rename(
            columns={
                "chip_signal_light": "籌碼燈號",
                "chip_signal_label": "籌碼品質",
                "event_count": "事件數",
                "evaluated_count": "可評估",
                "avg_1d_pct": "1日平均%",
                "avg_3d_pct": "3日平均%",
                "avg_5d_pct": "5日平均%",
                "win_rate_3d_pct": "3日命中率%",
                "signal_quality": "成效狀態",
                "next_action": "下次調整建議",
            }
        ),
        width="stretch",
        hide_index=True,
    )


def render_major_holder_tab() -> None:
    section_header("400 張大戶補資料控制台", "優先補實際持股、觀察名單與每日推薦，讓常看的股票先有近三個月連續柱狀圖。")
    dashboard = build_major_holder_backfill_dashboard()
    progress_cols = st.columns(5)
    with progress_cols[0]:
        metric_card("股票主檔", fmt_int(dashboard.get("stock_total", 0)), "stock_master.csv", "tone-accent")
    with progress_cols[1]:
        metric_card("近三個月完成", fmt_int(dashboard.get("history_done", 0)), f"{fmt_number(dashboard.get('history_done_pct'), 2)}%", "tone-accent")
    with progress_cols[2]:
        metric_card("最新一期已補", fmt_int(dashboard.get("latest_only", 0)), f"最新覆蓋 {fmt_number(dashboard.get('latest_coverage_pct'), 2)}%", "tone-accent")
    with progress_cols[3]:
        metric_card("待補歷史", fmt_int(dashboard.get("history_pending", 0)), "TDCC 單檔查詢較慢", "tone-warn")
    with progress_cols[4]:
        metric_card("完整補完預估", f"{fmt_number(dashboard.get('estimated_remaining_hours'), 2)} 小時", f"最新快取日 {dashboard.get('latest_cache_date') or '資料不足'}", "tone-warn")
    st.caption(f"目前快取 {fmt_int(dashboard.get('cache_rows', 0))} 列；預估以每檔 {dashboard.get('estimated_seconds_per_stock', 30)} 秒計算，實際速度會受 TDCC 回應影響。")

    section_header("背景補齊任務", "監控完整補齊程序是否仍在背景執行；只顯示任務狀態與 log 摘要，不輸出任何機密。")
    monitor = build_major_holder_backfill_monitor()
    stdout_name = Path(str(monitor.get("latest_stdout_log") or "")).name or "資料不足"
    stderr_name = Path(str(monitor.get("latest_stderr_log") or "")).name or "資料不足"
    task_cols = st.columns(4)
    with task_cols[0]:
        metric_card(
            "任務狀態",
            monitor.get("status_label", "未執行"),
            f"PID {monitor.get('pid') or '--'}",
            "tone-accent" if monitor.get("status") == "running" else "tone-muted",
        )
    with task_cols[1]:
        metric_card(
            "stdout log",
            stdout_name,
            f"{fmt_int(monitor.get('latest_stdout_size', 0))} bytes",
            "tone-accent",
        )
    with task_cols[2]:
        stderr_size = int(monitor.get("latest_stderr_size", 0) or 0)
        metric_card(
            "stderr log",
            stderr_name,
            f"{fmt_int(stderr_size)} bytes",
            "tone-warn" if stderr_size else "tone-muted",
        )
    with task_cols[3]:
        metric_card(
            "Log 更新",
            monitor.get("latest_stdout_updated_at") or monitor.get("latest_stderr_updated_at") or "資料不足",
            "背景任務輸出時間",
            "tone-accent",
        )
    if monitor.get("status") == "running":
        st.caption("完整補齊任務正在執行；完成一檔就會寫入 major_holder_cache.csv，若中斷可用原指令續跑。")
    else:
        st.caption("目前沒有偵測到完整補齊背景任務；仍可用下方優先補資料按鈕分批補常看股票。")

    section_header("400 張大戶連續變化警示", "找出 400 張大戶連續 2 期以上增加或減少的股票，作為今日任務與個股檢查的候選。")
    alert_rows = build_major_holder_alert_rows()
    if alert_rows.empty:
        empty_state("目前沒有連續增加或連續減少的大戶警示；可能是資料仍在補齊或樣本不足。")
    else:
        alert_cols = st.columns(4)
        with alert_cols[0]:
            metric_card("警示檔數", fmt_int(len(alert_rows)), "連續 2 期以上", "tone-accent")
        with alert_cols[1]:
            metric_card("連續增加", fmt_int((alert_rows["direction"] == "increase").sum()), "偏多候選", "tone-up")
        with alert_cols[2]:
            metric_card("連續減少", fmt_int((alert_rows["direction"] == "decrease").sum()), "偏弱候選", "tone-down")
        with alert_cols[3]:
            metric_card("最新日期", str(alert_rows["latest_date"].max() or "資料不足"), "major_holder_cache.csv", "tone-accent")
        st.dataframe(
            alert_rows.head(40).rename(
                columns={
                    "stock_id": "代號",
                    "stock_name": "名稱",
                    "industry": "產業",
                    "sub_industry": "產業類股",
                    "theme_group": "題材族群",
                    "holder_status": "大戶狀態",
                    "streak_count": "連續期數",
                    "latest_change": "近一期增減",
                    "latest_date": "最新日期",
                    "message": "提醒",
                }
            ),
            width="stretch",
            hide_index=True,
        )

    limit = int(st.number_input("本次優先補資料檔數", min_value=1, max_value=5, value=2, step=1, key="major_holder_priority_limit"))
    master, _status, _recommendations, priority_targets = _major_holder_priority_context(limit=limit)
    priority_queue = build_major_holder_backfill_queue(priority_targets, status=_status, limit=limit)
    progress = summarize_major_holder_backfill_progress(priority_queue, status=_status)
    progress_cols = st.columns(4)
    with progress_cols[0]:
        metric_card("本批目標", fmt_int(progress.get("total_count", 0)), "優先補資料", "tone-accent")
    with progress_cols[1]:
        metric_card("成功", fmt_int(progress.get("success_count", 0)), "已完成", "tone-up")
    with progress_cols[2]:
        metric_card("失敗", fmt_int(progress.get("failed_count", 0)), "可一鍵重跑", "tone-warn")
    with progress_cols[3]:
        metric_card("剩餘", fmt_int(progress.get("remaining_count", 0)), "pending", "tone-muted")
    st.progress(min(1.0, max(0.0, float(progress.get("progress_pct", 0)) / 100)), text=progress.get("message", "400 張大戶本批進度"))
    if priority_targets:
        st.dataframe(
            pd.DataFrame(priority_targets).rename(
                columns={
                    "stock_id": "代號",
                    "stock_name": "名稱",
                    "market": "市場",
                    "industry": "產業",
                    "priority_source": "優先來源",
                }
            ),
            width="stretch",
            hide_index=True,
        )
    else:
        empty_state("目前沒有待補的優先標的。")
    failed_targets = progress.get("failed_targets", [])
    if failed_targets:
        st.warning("本批有失敗股票，可直接重跑。")
        st.dataframe(pd.DataFrame(failed_targets), width="stretch", hide_index=True)
        if st.button("重跑本批失敗股票", key="major_holder_retry_failed_batch", width="stretch"):
            retry_queue = pd.DataFrame(
                [
                    {
                        "priority_rank": index + 1,
                        "stock_id": item.get("stock_id", ""),
                        "stock_name": item.get("stock_name", ""),
                        "queue_status": "pending",
                    }
                    for index, item in enumerate(failed_targets)
                ]
            )
            with st.spinner("正在重跑失敗股票..."):
                retry_result = execute_major_holder_backfill_batch(retry_queue, batch_size=len(retry_queue), lookback_days=95, sleep_seconds=0.5)
            st.info(retry_result.get("message", "失敗股票重跑完成。"))
            st.rerun()

    if st.button("優先補資料", key="major_holder_priority_backfill", width="stretch", disabled=not bool(priority_targets)):
        with st.spinner("正在補 TDCC 近三個月歷史資料；單檔可能需要數十秒，完成一檔就會落盤。"):
            stock_names = {item["stock_id"]: item.get("stock_name", item["stock_id"]) for item in priority_targets}
            _data, result = refresh_tdcc_major_holder_history_for_stocks(
                [item["stock_id"] for item in priority_targets],
                stock_names=stock_names,
                write_cache=True,
                lookback_days=95,
                sleep_seconds=0.5,
            )
        if result.get("updated_count", 0):
            st.success(result.get("message", "優先補資料完成。"))
            st.rerun()
        else:
            st.warning(result.get("message", "本次沒有補到資料。"))

    section_header("400 張大戶族群排行", "用集保 400 張以上持有人變化看大戶籌碼往哪些產業類股集中；資料不足時不硬編。")
    ranking = build_major_holder_theme_rankings()
    if ranking.empty:
        empty_state("目前沒有 400 張大戶快取。請先執行盤後同步或個股資料補齊，系統會保留資料不足狀態。")
        return
    cols = st.columns(4)
    with cols[0]:
        metric_card("涵蓋族群", fmt_int(len(ranking)), "依細產業 / 題材族群彙總", "tone-accent")
    with cols[1]:
        metric_card("增加最多", ranking.iloc[0].get("sub_industry", "資料不足"), f"合計 {fmt_number(ranking.iloc[0].get('total_holder_change'), 0)} 人", "tone-up")
    with cols[2]:
        weak = ranking.sort_values("total_holder_change", ascending=True).iloc[0]
        metric_card("減少最多", weak.get("sub_industry", "資料不足"), f"合計 {fmt_number(weak.get('total_holder_change'), 0)} 人", "tone-down")
    with cols[3]:
        metric_card("最新日期", str(ranking["latest_date"].max() or "資料不足"), "major_holder_cache.csv", "tone-accent")
    display = ranking.rename(
        columns={
            "sub_industry": "產業類股",
            "theme_group": "題材族群",
            "stock_count": "檔數",
            "increasing_count": "大戶增加檔數",
            "decreasing_count": "大戶減少檔數",
            "total_holder_change": "大戶人數合計增減",
            "avg_holder_change": "平均增減",
            "avg_holder_change_pct": "平均占比變化",
            "top_increase_stock": "增加代表股",
            "top_decrease_stock": "減少代表股",
            "latest_date": "最新日期",
            "status": "狀態",
        }
    )
    st.dataframe(display, width="stretch", hide_index=True)

    section_header("400 張大戶族群燈號", "整合 400 張大戶、法人與融資融券，觀察哪些細產業籌碼偏綠燈或紅燈。")
    signal_ranking = build_major_holder_theme_signal_rankings()
    if signal_ranking.empty:
        empty_state("目前沒有足夠的大戶、法人與信用籌碼資料可建立族群燈號。")
    else:
        signal_cols = st.columns(4)
        with signal_cols[0]:
            metric_card("涵蓋族群", fmt_int(len(signal_ranking)), "依細產業彙總", "tone-accent")
        with signal_cols[1]:
            metric_card("綠燈最多", signal_ranking.iloc[0].get("sub_industry", "資料不足"), f"{fmt_int(signal_ranking.iloc[0].get('green_count', 0))} 檔", "tone-up")
        with signal_cols[2]:
            red_top = signal_ranking.sort_values("red_count", ascending=False).iloc[0]
            metric_card("紅燈最多", red_top.get("sub_industry", "資料不足"), f"{fmt_int(red_top.get('red_count', 0))} 檔", "tone-down")
        with signal_cols[3]:
            metric_card("最新日期", str(signal_ranking["latest_date"].max() or "資料不足"), "大戶 × 法人 × 信用", "tone-accent")
        st.dataframe(
            signal_ranking.rename(
                columns={
                    "sub_industry": "產業類股",
                    "theme_group": "題材族群",
                    "stock_count": "檔數",
                    "green_count": "綠燈",
                    "yellow_count": "黃燈",
                    "red_count": "紅燈",
                    "avg_score_delta": "平均加減權",
                    "representative_green": "綠燈代表股",
                    "representative_red": "紅燈代表股",
                    "latest_date": "最新日期",
                }
            ),
            width="stretch",
            hide_index=True,
        )

    section_header("大戶 × 法人交叉判讀", "找出 400 張大戶與三大法人同步轉強、同步偏弱或分歧的股票；只作研究輔助。")
    cross_rows = build_major_holder_chip_cross_rows()
    if cross_rows.empty:
        empty_state("目前沒有足夠的大戶與法人快取可交叉判讀。")
    else:
        display_cross = cross_rows.head(80).rename(
            columns={
                "stock_id": "代號",
                "stock_name": "名稱",
                "industry": "產業",
                "sub_industry": "產業類股",
                "theme_group": "題材族群",
                "cross_status": "交叉狀態",
                "holder_status": "大戶狀態",
                "holders_400_lot_change": "大戶近一期增減",
                "institutional_net": "法人合計",
                "trust_net": "投信",
                "message": "判讀",
                "latest_holder_date": "大戶日期",
                "chip_trade_date": "法人日期",
            }
        )
        st.dataframe(display_cross, width="stretch", hide_index=True)


def render_source_tab() -> None:
    section_header("資料來源比較", "看每個資料源的最新日期、狀態與快取時間。")
    comparison = build_data_source_comparison()
    rows = pd.DataFrame(comparison.get("rows", []))
    if rows.empty:
        empty_state("尚無資料來源比較。")
        return
    st.dataframe(
        rows.rename(columns={"source": "來源", "status": "狀態", "latest_date": "最新日期", "detail": "說明", "cache_file": "快取檔", "cache_updated_at": "快取時間"}),
        width="stretch",
        hide_index=True,
    )


def render_derivatives_tab() -> None:
    section_header("衍生性商品", "期貨、選擇權與 VIX 只作市場背景，不產生買賣訊號。")
    if st.button("更新衍生性商品摘要", key="market_radar_derivatives_refresh", width="stretch"):
        data, status = build_derivatives_summary(write_cache=True)
        if data.empty:
            st.warning(status.get("message", "衍生性商品資料不可用。"))
        else:
            st.success(status.get("message", f"已更新 {len(data)} 筆。"))
    data = read_derivatives_summary()
    summary = summarize_derivatives(data)
    cols = st.columns(4)
    with cols[0]:
        metric_card("狀態", summary.get("status", "資料不足"), f"{summary.get('row_count', 0)} 筆", "tone-accent" if summary.get("status") == "ok" else "tone-warn")
    with cols[1]:
        metric_card("最新日期", summary.get("latest_date", "資料不足"), "FinMind 快取", "tone-accent")
    with cols[2]:
        metric_card("VIX", fmt_number((summary.get("vix") or {}).get("vix"), 2), "選擇權波動率", "tone-warn")
    with cols[3]:
        metric_card("法人期權淨額", fmt_number((summary.get("institutional") or {}).get("net"), 0), "只看方向背景", tone_for_number((summary.get("institutional") or {}).get("net")))
    if data.empty:
        empty_state("衍生性商品資料不可用；FinMind token、配額或權限不足時會保留此狀態。")
    else:
        st.dataframe(data.head(80), width="stretch", hide_index=True)


if st.button("重建市場雷達摘要", key="market_radar_rebuild", width="stretch"):
    with st.spinner("正在重建市場雷達摘要；來源依序使用既有快取、即時個股快取與全市場摘要。"):
        radar_data, radar_status = build_market_radar_snapshot(write_cache=True)
    load_radar_cache.clear()
    if not radar_data.empty:
        st.success(f"市場雷達摘要已重建：{len(radar_data)} 筆，來源 {radar_status.get('source', '本機快取')}。")
    else:
        st.warning(f"沒有可用資料可重建市場雷達：{radar_status.get('message', '原因不明')}。")
else:
    radar_data, radar_status = load_radar_cache()

radar_summary = summarize_market_radar(radar_data)
render_status_bar(radar_data, radar_status)

tabs = st.tabs(["市場總覽", "產業強弱", "主題篩選", "同族群比較", "族群回測", "推薦籌碼成效", "400張大戶", "資料來源", "衍生性商品"])
with tabs[0]:
    render_market_overview_tab(load_market_trend(), radar_summary)
with tabs[1]:
    render_industry_tab(radar_data)
with tabs[2]:
    render_theme_tab(radar_data)
with tabs[3]:
    render_theme_comparison_tab(radar_data)
with tabs[4]:
    render_theme_backtest_tab()
with tabs[5]:
    render_recommendation_chip_tab()
with tabs[6]:
    render_major_holder_tab()
with tabs[7]:
    render_source_tab()
with tabs[8]:
    render_derivatives_tab()

st.caption("提醒：市場雷達、大盤走勢、產業排行與期權背景都只供研究輔助，不構成投資建議。")
