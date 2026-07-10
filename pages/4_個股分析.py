import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from modules.asset_classifier import classify_asset
from modules.chart_engine import build_trading_chart
from modules.chip_data import build_capital_rotation_rows, chip_bias, classify_capital_rotation_theme, get_chip_summary, read_chip_cache, refresh_chip_cache
from modules.data_loader import fetch_stock_price, get_data_path, read_csv_safe
from modules.financial_metrics import financial_summary_for_stock, refresh_financial_metrics_for_stocks
from modules.market_radar import stock_industry_radar
from modules.major_holder_data import (
    build_major_holder_history_chart,
    get_major_holder_history,
    get_major_holder_summary,
    major_holder_chip_cross_signal,
    major_holder_composite_chip_signal,
    major_holder_price_reaction_signal,
    major_holder_streak,
)
from modules.news_analyzer import read_news_impact_events
from modules.portfolio_ledger import analyze_trade_quality, build_holdings_from_trades, read_trades
from modules.shioaji_client import get_snapshot
from modules.stock_analyzer import analyze_single_stock, build_operation_suggestion
from modules.stock_master import lookup_stock, read_stock_master, resolve_stock_name
from modules.stock_price_source_compare import compare_stock_price_sources, describe_price_source
from modules.stock_research_report import build_financial_health_summary, build_stock_research_report
from modules.technical_indicators import add_technical_indicators
from modules.technical_strategy_report import generate_technical_strategy_cards
from modules.ui_components import apply_theme, badge, bullet_card, dark_plotly_layout, empty_state, fmt_int, fmt_number, metric_card, render_hero, render_record_card, render_top_nav, section_header
from modules.valuation import calculate_dcf_valuation
from modules.win_rate_gate import build_win_rate_gate
from modules.win_rate_filter import analyze_win_rate_filters
from modules.watchlist_ranker import build_buy_price_zone, build_buy_readiness, rank_watchlist_stock


st.set_page_config(page_title="個股分析", layout="wide")
apply_theme()
render_top_nav("個股分析")
render_hero("個股分析", "StockIntelli 類型的本機個股詳情頁：行情、主訊號、走勢圖、技術分與風險區間。", "Stock detail")


def lookup_stock_name(stock_id: str) -> str:
    master_name = resolve_stock_name(stock_id, "")
    if master_name and master_name != stock_id:
        return master_name
    for filename in ["watchlist.csv", "holdings.csv", "news_event_radar.csv"]:
        df = read_csv_safe(get_data_path(filename))
        if df.empty or "stock_id" not in df.columns or "stock_name" not in df.columns:
            continue
        matched = df[df["stock_id"].astype(str) == str(stock_id)]
        if not matched.empty:
            return str(matched.iloc[0]["stock_name"])
    return stock_id


def money_amount(price, volume) -> str:
    try:
        amount = float(price) * float(volume)
    except Exception:
        return "--"
    if amount >= 100_000_000:
        return f"{amount / 100_000_000:.1f}億"
    return f"{amount / 10_000:.0f}萬"


def _safe_float(value, default=None):
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _safe_text(value, default: str = "--") -> str:
    text = str(value or "").strip()
    return text if text else default


def _query_param_text(name: str) -> str:
    value = st.query_params.get(name, "")
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").strip()


def _write_realtime_stock_cache(stock_id: str, quote: dict) -> None:
    try:
        import json

        clean_id = str(stock_id or "").strip().replace("/", "_").replace("\\", "_")
        if not clean_id:
            return
        path = get_data_path(f"realtime_stock_snapshot_{clean_id}.json")
        payload = {key: value for key, value in quote.items() if key not in {"raw"}}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        return


def _format_realtime_time(value) -> str:
    if not value:
        return "--"
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return str(value)
    try:
        if parsed.tzinfo is not None:
            parsed = parsed.tz_convert("Asia/Taipei")
    except Exception:
        pass
    return parsed.strftime("%H:%M:%S")


def _realtime_quote(stock_id: str) -> dict:
    quote = get_snapshot(stock_id)
    if quote.get("status") == "ok":
        _write_realtime_stock_cache(stock_id, quote)
    return quote


def _realtime_tone(quote: dict) -> str:
    change = _safe_float(quote.get("change"), 0) or 0
    if change > 0:
        return "tone-up"
    if change < 0:
        return "tone-down"
    return "tone-muted"


def render_realtime_quote_panel(stock_id: str, stock_name: str, result: dict | None = None) -> None:
    section_header("即時報價", f"{stock_name} {stock_id}｜只更新行情數字；收盤後會停在最後成交。", "每秒檢查 Shioaji")
    render_realtime_quote_cards(stock_id, result)


@st.fragment(run_every="1s")
def render_realtime_quote_cards(stock_id: str, result: dict | None = None) -> None:
    quote = _realtime_quote(stock_id)
    status_ok = quote.get("status") == "ok"
    tone = _realtime_tone(quote)
    close = _safe_float(quote.get("close"))
    fallback_close = _safe_float((result or {}).get("close"))
    price_value = close if close is not None else fallback_close
    change = _safe_float(quote.get("change"))
    change_pct = _safe_float(quote.get("change_pct"))
    timestamp = _format_realtime_time(quote.get("date"))
    checked_at = _format_realtime_time(quote.get("checked_at"))
    source_status = quote.get("message", "Shioaji snapshot") if status_ok else quote.get("message", "Shioaji 無回應")

    cols = st.columns(6)
    with cols[0]:
        metric_card("即時價", fmt_number(price_value, 2), f"行情 {timestamp}", tone if status_ok else "tone-warn")
    with cols[1]:
        delta_text = "--" if change is None else f"{change:+.2f}"
        pct_text = "--" if change_pct is None else f"{change_pct:+.2f}%"
        metric_card("漲跌", delta_text, pct_text, tone if status_ok else "tone-warn")
    with cols[2]:
        metric_card("買一", fmt_number(quote.get("buy_price"), 2), f"量 {_safe_text(quote.get('buy_volume'))}", "tone-accent")
    with cols[3]:
        metric_card("賣一", fmt_number(quote.get("sell_price"), 2), f"量 {_safe_text(quote.get('sell_volume'))}", "tone-warn")
    with cols[4]:
        metric_card("總量", fmt_int(quote.get("total_volume") or quote.get("volume")), f"查詢 {checked_at}", "tone-accent")
    with cols[5]:
        metric_card("均價", fmt_number(quote.get("average_price"), 2), source_status, "tone-muted" if status_ok else "tone-warn")

    if not status_ok:
        st.caption(f"即時資料暫時不可用：{quote.get('message', 'Shioaji 無回應')}")


def _price_gap_pct(close, target) -> str:
    close_value = _safe_float(close)
    target_value = _safe_float(target)
    if close_value is None or target_value is None or target_value == 0:
        return "--"
    return f"{(close_value - target_value) / target_value * 100:+.2f}%"


def _gate_tone(value) -> str:
    text = str(value or "")
    if "風控" in text or "暫緩" in text:
        return "tone-warn"
    if "優先" in text:
        return "tone-accent"
    return "tone-muted"


def _score_ratio(score, cap) -> float:
    score_value = _safe_float(score, 0) or 0
    cap_value = _safe_float(cap, 1) or 1
    return max(0, min(score_value / cap_value * 100, 100))


def render_stock_dashboard(result: dict, indicator_df: pd.DataFrame) -> None:
    section_header("個股儀表板", "用雷達圖與分數占比快速確認結構。")
    categories = ["趨勢", "動能", "量價", "波動", "籌碼", "基本面", "資料品質"]
    score_values = [
        _score_ratio(result.get("trend_score"), 25),
        _score_ratio(result.get("momentum_score"), 20),
        _score_ratio(result.get("volume_score"), 15),
        _score_ratio(result.get("volatility_score"), 15),
        _score_ratio(result.get("chip_score"), 10),
        _score_ratio(result.get("fundamental_score"), 10),
        _score_ratio(result.get("data_quality_score"), 5),
    ]
    raw_labels = [
        f"{result.get('trend_score', 0)} / 25",
        f"{result.get('momentum_score', 0)} / 20",
        f"{result.get('volume_score', 0)} / 15",
        f"{result.get('volatility_score', 0)} / 15",
        f"{result.get('chip_score', 0)} / 10",
        f"{result.get('fundamental_score', 0)} / 10",
        f"{result.get('data_quality_score', 0)} / 5",
    ]

    chart_cols = st.columns([1.15, 1])
    with chart_cols[0]:
        radar = go.Figure()
        radar.add_trace(
            go.Scatterpolar(
                r=score_values + [score_values[0]],
                theta=categories + [categories[0]],
                fill="toself",
                name="分項達成率",
                line=dict(color="#2563eb", width=3),
                fillcolor="rgba(37, 99, 235, 0.14)",
                customdata=raw_labels + [raw_labels[0]],
                hovertemplate="%{theta}<br>達成率 %{r:.1f}%<br>得分 %{customdata}<extra></extra>",
            )
        )
        radar.update_layout(title="七大分項雷達圖", polar=dict(radialaxis=dict(visible=True, range=[0, 100], gridcolor="rgba(148,163,184,0.18)")))
        st.plotly_chart(dark_plotly_layout(radar, height=420), width="stretch")

    with chart_cols[1]:
        positive = _safe_float(result.get("positive_score"), 0) or 0
        penalty = _safe_float(result.get("risk_penalty"), 0) or 0
        total = _safe_float(result.get("total_score"), 0) or 0
        donut = go.Figure(
            data=[
                go.Pie(
                    labels=["正向分數", "風控扣分", "扣分後總分缺口"],
                    values=[max(positive, 0), max(penalty, 0), max(100 - total, 0)],
                    hole=0.54,
                    marker=dict(colors=["#2563eb", "#f472b6", "rgba(148,163,184,0.18)"]),
                    textinfo="label+value",
                    hovertemplate="%{label}<br>%{value:.1f}<extra></extra>",
                )
            ]
        )
        donut.update_layout(title="分數結構")
        st.plotly_chart(dark_plotly_layout(donut, height=420), width="stretch")


def _next_step_for_gate(result: dict) -> str:
    gate = str(result.get("action_gate") or "")
    if gate == "風控優先":
        return "先處理停損與部位，不加碼。"
    if gate == "優先觀察":
        return "列入優先觀察，等量價確認後再評估。"
    if gate == "等待確認":
        return "等待技術分、量價與籌碼同步改善。"
    return "暫緩追價，等待結構轉強。"


def render_today_operation_panel(result: dict, latest: pd.Series) -> None:
    section_header("今日操作面板", "先看位置與風險，再看分數；不是買進指令。")
    cols = st.columns(4)
    with cols[0]:
        metric_card("現價", fmt_number(result.get("close"), 2), "本機日 K 最新收盤", "tone-accent")
    with cols[1]:
        metric_card("距支撐", _price_gap_pct(result.get("close"), result.get("support")), f"支撐 {fmt_number(result.get('support'), 2)}", "tone-accent")
    with cols[2]:
        metric_card("距壓力", _price_gap_pct(result.get("resistance"), result.get("close")), f"壓力 {fmt_number(result.get('resistance'), 2)}", "tone-warn")
    with cols[3]:
        metric_card("距短線停損", _price_gap_pct(result.get("close"), result.get("short_stop")), f"停損 {result.get('short_stop', '--')}", "tone-warn")
    cols = st.columns(4)
    with cols[0]:
        metric_card("距 ATR 停損", _price_gap_pct(result.get("close"), latest.get("atr_stop")), f"ATR {fmt_number(latest.get('atr_stop'), 2)}", "tone-warn")
    with cols[1]:
        metric_card("技術分", fmt_number(result.get("technical_score"), 0), "低於 55 只能觀察", "tone-accent" if float(result.get("technical_score", 0) or 0) >= 55 else "tone-warn")
    with cols[2]:
        metric_card("操作閘門", result.get("action_gate", "--"), "停損優先於分數", _gate_tone(result.get("action_gate")))
    with cols[3]:
        metric_card("下一步", _next_step_for_gate(result), "本機規則摘要", _gate_tone(result.get("action_gate")))


def render_industry_radar_panel(stock_id: str) -> None:
    radar = stock_industry_radar(stock_id)
    section_header("所屬產業雷達", "讀取市場雷達快取，不在個股頁即時重抓全市場。")
    if radar.get("status") != "ok":
        empty_state(f"{radar.get('message', '尚無市場雷達快取。')} 可到「市場雷達」頁更新。")
        return
    change = float(radar.get("stock_change_pct", 0) or 0)
    industry_avg = float(radar.get("industry_avg_change_pct", 0) or 0)
    theme_avg = float(radar.get("theme_avg_change_pct", 0) or 0)
    cols = st.columns(4)
    with cols[0]:
        metric_card("產業類股", radar.get("sub_industry", radar.get("industry", "未分類")), f"{radar.get('industry', '未分類')}｜{radar.get('theme_group', '未分類')}", "tone-accent")
    with cols[1]:
        metric_card("個股漲跌", f"{change:+.2f}%", f"快取 {str(radar.get('snapshot_time', ''))[:16]}", "tone-up" if change > 0 else "tone-down" if change < 0 else "tone-muted")
    with cols[2]:
        metric_card("同族群平均", f"{theme_avg:+.2f}%", f"大產業 {industry_avg:+.2f}%", "tone-up" if theme_avg > 0 else "tone-down" if theme_avg < 0 else "tone-muted")
    with cols[3]:
        metric_card("同族群排名", f"{radar.get('theme_rank', '--')}/{radar.get('theme_count', '--')}", f"同業 {radar.get('industry_rank', '--')}/{radar.get('industry_count', '--')}", "tone-accent")
    st.caption("完整市場背景請到上方導覽的「市場雷達」頁；此處只做產業相對強弱提示。")


def render_news_hit_panel(stock_id: str, stock_name: str) -> None:
    section_header("新聞命中狀態", "重大新聞只做風險與研究優先序，不直接產生買賣指令。")
    impacts = read_news_impact_events()
    if impacts.empty:
        empty_state("目前沒有重大新聞快取。可到「操盤雷達」更新新聞事件。")
        return
    sid = str(stock_id).strip()
    matched = impacts[
        impacts["affected_stock_ids"].astype(str).str.contains(rf"(^|、){sid}(、|$)", regex=True, na=False)
        | impacts["affected_stocks"].astype(str).str.contains(str(stock_name), regex=False, na=False)
    ].copy()
    if matched.empty:
        metric_card("重大新聞", "未命中", "目前沒有直接關聯事件", "tone-muted")
        st.caption("若新聞只屬於大盤或產業背景，會顯示在操盤雷達，不會硬套到單一股票。")
        return
    matched["impact_score"] = pd.to_numeric(matched["impact_score"], errors="coerce").fillna(0)
    matched = matched.sort_values(["impact_score", "published"], ascending=[False, False]).head(3)
    cols = st.columns(min(3, len(matched)))
    for index, row in enumerate(matched.to_dict("records")):
        with cols[index % len(cols)]:
            render_record_card(
                row.get("title", "重大新聞"),
                f"{row.get('impact_level')}｜{row.get('source_name')}｜{str(row.get('published', ''))[:16]}",
                {
                    "主題": row.get("theme_keywords", "未偵測"),
                    "風險": row.get("risk_keywords", "未偵測"),
                    "下一步": row.get("next_check", "回個股頁確認量價與風控。"),
                },
                badges=[row.get("confidence", ""), "不當買賣指令"],
                score=row.get("impact_score", ""),
                score_tone="tone-warn" if row.get("impact_level") in {"重大", "高"} else "tone-accent",
            )


def render_stockintelli_overview(result: dict, stock_id: str, stock_name: str, latest: pd.Series) -> None:
    section_header("StockIntelli 風格總覽", "以本機資料重建資訊架構；缺資料時保留資料不足，不複製外站專有內容。")
    financial = financial_summary_for_stock(stock_id)
    revenue = financial.get("revenue", {}) or {}
    chip = get_chip_summary(stock_id, allow_refresh=False)
    major_holder = get_major_holder_summary(stock_id)
    decision = _next_step_for_gate(result)
    cards = [
        (
            "AI 智慧綜合分析",
            f"{stock_name} {stock_id}",
            {
                "結論": f"{result.get('status', '資料不足')}｜{result.get('action_gate', '資料不足')}",
                "總分 / 技術分": f"{result.get('total_score', '--')} / {result.get('technical_score', '--')}",
                "風控扣分": fmt_number(result.get("risk_penalty"), 0),
                "下一步": decision,
            },
            [result.get("action_gate", ""), "不是買進建議"],
            result.get("action_gate", ""),
            _gate_tone(result.get("action_gate")),
        ),
        (
            "財務健康評級",
            financial.get("source_status", "本機財報快取"),
            {
                "狀態": financial.get("status", "資料不足"),
                "月營收": revenue.get("status", "資料不足"),
                "YoY / MoM": f"{revenue.get('yoy_pct', '--')}% / {revenue.get('mom_pct', '--')}%",
                "EPS TTM": fmt_number(financial.get("eps_ttm"), 2),
            },
            [financial.get("status", "資料不足"), revenue.get("status", "")],
            financial.get("status", ""),
            financial.get("tone", "tone-warn"),
        ),
        (
            "法人籌碼動向",
            chip.get("source", "本機籌碼快取"),
            {
                "判讀": chip_bias(chip) if chip.get("status") == "ok" else chip.get("message", "資料不足"),
                "外資": fmt_number(chip.get("foreign_net"), 0),
                "投信": fmt_number(chip.get("trust_net"), 0),
                "法人合計": fmt_number(chip.get("institutional_net"), 0),
            },
            [chip.get("market", ""), chip.get("status", "資料不足")],
            chip_bias(chip) if chip.get("status") == "ok" else "資料不足",
            "tone-accent" if chip.get("status") == "ok" else "tone-warn",
        ),
        (
            "400 張大戶增減",
            major_holder.get("source", "major_holder_cache.csv"),
            {
                "判讀": major_holder.get("trend_label", "資料不足"),
                "大戶人數": fmt_number(major_holder.get("holders_400_lot"), 0),
                "近一期增減": fmt_number(major_holder.get("holders_400_lot_change"), 0),
                "資料日期": major_holder.get("date", "資料不足"),
            },
            [major_holder.get("status", "資料不足"), "400張大戶"],
            major_holder.get("trend_label", "資料不足"),
            "tone-accent" if major_holder.get("trend_label") == "大戶增加" else "tone-warn" if major_holder.get("trend_label") == "大戶減少" else "tone-muted",
        ),
        (
            "營收成長動能",
            revenue.get("revenue_month", "資料不足"),
            {
                "狀態": revenue.get("status", "資料不足"),
                "摘要": revenue.get("message", "資料不足"),
                "YoY": f"{revenue.get('yoy_pct', '--')}%",
                "MoM": f"{revenue.get('mom_pct', '--')}%",
            },
            [revenue.get("status", ""), "基本面輔助"],
            revenue.get("status", ""),
            revenue.get("tone", "tone-warn"),
        ),
        (
            "行情資料狀態",
            str(latest.get("date", result.get("date", "資料不足"))),
            {
                "收盤價": fmt_number(latest.get("close"), 2),
                "最高 / 最低": f"{fmt_number(latest.get('high'), 2)} / {fmt_number(latest.get('low'), 2)}",
                "成交量": fmt_int(latest.get("volume")),
                "資料來源": "本機日 K / 快取",
            },
            ["非即時", "不下單"],
            fmt_number(latest.get("close"), 2),
            "tone-accent",
        ),
    ]
    cols = st.columns(3)
    for index, (title, subtitle, fields, badges, score, tone) in enumerate(cards, start=1):
        with cols[(index - 1) % 3]:
            render_record_card(title, subtitle, fields, badges=badges, score=score, score_tone=tone)


def _filter_related_rows(data: pd.DataFrame, stock_id: str, stock_name: str) -> pd.DataFrame:
    if data.empty:
        return data
    keywords = [str(stock_id or "").strip(), str(stock_name or "").strip()]
    keywords = [keyword for keyword in keywords if keyword]
    if not keywords:
        return data.iloc[0:0].copy()
    combined = data.fillna("").astype(str).agg(" ".join, axis=1)
    mask = pd.Series(False, index=data.index)
    for keyword in keywords:
        mask = mask | combined.str.contains(keyword, regex=False, na=False)
    return data[mask].copy()


def _first_value(row: dict, keys: list[str], default: str = "") -> str:
    for key in keys:
        value = row.get(key)
        if pd.notna(value) and str(value).strip():
            return str(value).strip()
    return default


def render_related_news(stock_id: str, stock_name: str) -> None:
    section_header("個股新聞", "中性背景快訊，不參與分數，也不當成買進理由。")
    data = read_csv_safe(get_data_path("news_analysis_results.csv"))
    related = _filter_related_rows(data, stock_id, stock_name)
    if related.empty:
        related = _filter_related_rows(read_csv_safe(get_data_path("news_items.csv")), stock_id, stock_name)
    if related.empty:
        empty_state("目前沒有此股相關新聞快取；請先 refresh 新聞資料，或改看技術與籌碼分頁。")
        return
    related = related.head(8)
    for index in range(0, len(related), 2):
        cols = st.columns(2)
        for col, (_, item) in zip(cols, related.iloc[index : index + 2].iterrows()):
            row = item.to_dict()
            with col:
                render_record_card(
                    _first_value(row, ["title"], "未命名新聞"),
                    _first_value(row, ["published", "fetched_at", "analyzed_at"], "時間未提供"),
                    {
                        "來源": _first_value(row, ["source_name"], "資料不足"),
                        "摘要": _first_value(row, ["summary", "analysis_note"], "沒有摘要"),
                        "關聯股票": _first_value(row, ["mentioned_stocks", "mentioned_stock_ids"], f"{stock_id} {stock_name}"),
                        "題材": _first_value(row, ["theme_keywords"], "未偵測"),
                        "風險詞": _first_value(row, ["risk_keywords"], "未偵測"),
                        "連結": _first_value(row, ["url"], "未提供"),
                    },
                    badges=["新聞快取", "不參與分數"],
                    score=_first_value(row, ["source_name"], ""),
                    score_tone="tone-muted",
                )


def render_related_articles(stock_id: str, stock_name: str) -> None:
    section_header("文章 / 影音觀察", "整理本機快取的分析師影音與文章線索；只作背景閱讀，不產生交易訊號。")
    sources = [
        read_csv_safe(get_data_path("video_analysis_results.csv")),
        read_csv_safe(get_data_path("analyst_latest_items.csv")),
    ]
    related_frames = [_filter_related_rows(data, stock_id, stock_name) for data in sources if not data.empty]
    related = pd.concat(related_frames, ignore_index=True) if related_frames else pd.DataFrame()
    if related.empty:
        empty_state("目前沒有此股相關文章或影音快取；請先 refresh，或以新聞、籌碼與技術分頁交叉確認。")
        return
    related = related.head(8)
    for index in range(0, len(related), 2):
        cols = st.columns(2)
        for col, (_, item) in zip(cols, related.iloc[index : index + 2].iterrows()):
            row = item.to_dict()
            with col:
                render_record_card(
                    _first_value(row, ["video_title", "title"], "未命名內容"),
                    _first_value(row, ["published", "fetched_at", "analyzed_at"], "時間未提供"),
                    {
                        "作者 / 分析師": _first_value(row, ["analyst", "source_name"], "資料不足"),
                        "來源": _first_value(row, ["source_name", "source_type"], "資料不足"),
                        "摘要": _first_value(row, ["summary", "fetch_status"], "沒有摘要"),
                        "關聯股票": _first_value(row, ["mentioned_stocks", "mentioned_stock_ids"], f"{stock_id} {stock_name}"),
                        "題材": _first_value(row, ["theme_keywords"], "未偵測"),
                        "連結": _first_value(row, ["video_url", "source_url", "url"], "未提供"),
                    },
                    badges=["文章影音", "不參與分數"],
                    score=_first_value(row, ["analyst", "source_name"], ""),
                    score_tone="tone-muted",
                )


def _looks_foreign_report_symbol(query: str, stock_lookup: dict | None = None) -> bool:
    text = str(query or "").strip()
    if not text or stock_lookup:
        return False
    return any("A" <= char.upper() <= "Z" for char in text)


def _report_pct(value) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "--"
    return f"{float(number):+.2f}%"


def _report_change_text(change, change_pct) -> str:
    change_number = pd.to_numeric(change, errors="coerce")
    pct_number = pd.to_numeric(change_pct, errors="coerce")
    if pd.isna(change_number) or pd.isna(pct_number):
        return "漲跌資料不足"
    return f"{float(change_number):+.2f}｜{float(pct_number):+.2f}%"


def _report_tone_from_number(value) -> str:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return "tone-muted"
    return "tone-up" if float(number) >= 0 else "tone-down"


def _financial_chart_frame(financial: dict) -> pd.DataFrame:
    rows = [
        {"metric": "EPS TTM", "value": pd.to_numeric(financial.get("eps_ttm"), errors="coerce"), "unit": "元"},
        {"metric": "毛利率", "value": pd.to_numeric(financial.get("gross_margin_pct"), errors="coerce"), "unit": "%"},
        {"metric": "營益率", "value": pd.to_numeric(financial.get("operating_margin_pct"), errors="coerce"), "unit": "%"},
        {"metric": "股利殖利率", "value": pd.to_numeric(financial.get("dividend_yield_pct"), errors="coerce"), "unit": "%"},
    ]
    data = pd.DataFrame(rows)
    return data.dropna(subset=["value"]).copy()


def render_stock_research_report(report: dict) -> None:
    if not report.get("ok"):
        st.error(report.get("message", "研究報告資料暫時無法取得。"))
        return

    overview = report.get("overview", {}) or {}
    financial = report.get("financial", {}) or {}
    revenue = report.get("revenue", {}) or {}
    ai = report.get("ai_analysis", {}) or {}
    charts = report.get("charts", {}) or {}
    stock_id = overview.get("stock_id") or report.get("stock_id") or ""
    stock_name = overview.get("stock_name") or report.get("stock_name") or stock_id

    section_header(
        "AI 股票研究報告",
        f"{stock_name} {stock_id}｜研究參考，不構成投資建議。",
        f"生成 {report.get('generated_at', '')}",
    )
    st.caption(report.get("disclaimer", "本報告僅供研究參考，不構成投資建議。"))

    top_cols = st.columns(4)
    with top_cols[0]:
        metric_card("現價", fmt_number(overview.get("current_price"), 2), overview.get("latest_date", "資料不足"), "tone-accent")
    with top_cols[1]:
        metric_card("漲跌", _report_change_text(overview.get("change"), overview.get("change_pct")), "最近一筆行情", _report_tone_from_number(overview.get("change")))
    with top_cols[2]:
        metric_card("研究分數", f"{ai.get('overall_score', '--')}/100", "非買賣建議", "tone-accent")
    with top_cols[3]:
        metric_card("月營收", revenue.get("status", "資料不足"), revenue.get("message", "資料暫時無法取得"), revenue.get("tone", "tone-warn"))

    render_record_card(
        "公司總覽",
        overview.get("data_scope", "資料來源以本機快取與公開資料為主。"),
        {
            "名稱 / 代號": f"{stock_name} {stock_id}",
            "交易所": overview.get("exchange") or overview.get("market") or "資料暫時無法取得",
            "產業": overview.get("industry", "資料暫時無法取得"),
            "市值": fmt_number(overview.get("market_cap"), 0) if overview.get("market_cap") not in ("", None) else "資料暫時無法取得",
            "公司簡介": overview.get("company_profile", "資料暫時無法取得"),
        },
        badges=[overview.get("market", ""), overview.get("industry", ""), report.get("asset_type", "")],
        score=f"{ai.get('overall_score', '--')}",
        score_tone="tone-accent",
    )

    section_header("財務體質", "拆成獲利、成長、安全性三個角度；缺資料不硬推論。")
    health_rows = report.get("financial_health") or build_financial_health_summary(report)
    health_cols = st.columns(3)
    for col, item in zip(health_cols, health_rows):
        with col:
            bullet_card(
                item.get("title", "財務體質"),
                item.get("status", "資料不足"),
                item.get("bullets", {}),
                badges=[item.get("status", "")],
                score=f"{item.get('score', '--')}",
                tone=item.get("tone", "tone-accent"),
            )

    section_header("圖表與指標", "第一版優先提供價格、營收與財務快照；缺口會明確標示。")
    chart_cols = st.columns(2)
    price_chart = charts.get("price")
    with chart_cols[0]:
        if isinstance(price_chart, pd.DataFrame) and not price_chart.empty and {"date", "close"}.issubset(price_chart.columns):
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=price_chart["date"], y=price_chart["close"], mode="lines", name="收盤價", line=dict(color="#2563eb", width=2.4)))
            fig.update_layout(title="股價走勢", xaxis_title="", yaxis_title="價格")
            st.plotly_chart(dark_plotly_layout(fig, height=360), width="stretch")
        else:
            empty_state("股價走勢資料暫時無法取得。")
    with chart_cols[1]:
        revenue_chart = charts.get("revenue")
        if isinstance(revenue_chart, pd.DataFrame) and not revenue_chart.empty and "revenue" in revenue_chart.columns:
            fig = go.Figure()
            fig.add_trace(go.Bar(x=revenue_chart.get("revenue_month", revenue_chart.index), y=pd.to_numeric(revenue_chart["revenue"], errors="coerce"), name="月營收", marker_color="#14b8a6"))
            if "yoy_pct" in revenue_chart.columns:
                fig.add_trace(go.Scatter(x=revenue_chart.get("revenue_month", revenue_chart.index), y=pd.to_numeric(revenue_chart["yoy_pct"], errors="coerce"), name="YoY %", yaxis="y2", mode="lines+markers", line=dict(color="#f43f5e")))
                fig.update_layout(yaxis2=dict(title="YoY %", overlaying="y", side="right", showgrid=False))
            fig.update_layout(title="月營收快照", xaxis_title="", yaxis_title="營收")
            st.plotly_chart(dark_plotly_layout(fig, height=360), width="stretch")
        else:
            empty_state("月營收圖表暫時無法取得。海外股票第一版不支援台灣月營收。")

    finance_chart = _financial_chart_frame(financial)
    if finance_chart.empty:
        empty_state("EPS、毛利率、現金流或淨利資料暫時不足；畫面保留缺口，不硬編財務數字。")
    else:
        fig = go.Figure()
        fig.add_trace(go.Bar(x=finance_chart["metric"], y=finance_chart["value"], marker_color=["#93c5fd", "#5eead4", "#fbcfe8", "#fde68a"][: len(finance_chart)]))
        fig.update_layout(title="財務指標快照", xaxis_title="", yaxis_title="數值")
        st.plotly_chart(dark_plotly_layout(fig, height=320), width="stretch")

    section_header("AI 分析摘要", "規則式研究摘要，不使用外部 AI 金鑰，也不產生買賣指令。")
    score_cols = st.columns(5)
    for col, (label, value) in zip(score_cols, (ai.get("score_items", {}) or {}).items()):
        with col:
            metric_card(label, f"{value}/100", "研究分項", "tone-accent" if float(value or 0) >= 60 else "tone-warn")
    analysis_cols = st.columns(2)
    with analysis_cols[0]:
        bullet_card(
            "公司摘要",
            f"{stock_name} {stock_id}",
            {
                "定位": ai.get("company_summary", "資料暫時無法取得"),
                "亮點": "；".join((ai.get("highlights", []) or [])[:3]) or "資料不足",
                "限制": "本摘要只整理研究線索，不代表未來股價方向。",
            },
            badges=["研究摘要", "非投資建議"],
            score=f"{ai.get('overall_score', '--')}",
            tone="tone-accent",
        )
    with analysis_cols[1]:
        risks = ai.get("risks", {}) or {}
        bullet_card(
            "短中長期風險",
            "先風控，再談成長與題材。",
            {
                "短期": "；".join(risks.get("短期", [])[:2]) or "資料不足",
                "中期": "；".join(risks.get("中期", [])[:2]) or "資料不足",
                "長期": "；".join(risks.get("長期", [])[:2]) or "資料不足",
            },
            badges=["風險控管"],
            score="Risk",
            tone="tone-warn",
        )
    render_record_card(
        "客觀結論",
        "避免保證獲利或方向性斷言。",
        {
            "結論": ai.get("objective_conclusion", "資料暫時無法取得"),
            "使用方式": "拿來做研究排序與查核清單，不直接取代交易紀律。",
            "免責": ai.get("disclaimer", report.get("disclaimer", "")),
        },
        badges=["研究參考", "不構成投資建議"],
        score=f"{ai.get('overall_score', '--')}/100",
        score_tone="tone-accent",
    )

    section_header("競爭對手", "第一版以同產業主檔與本機財務快取比較，缺資料會保留空值。")
    competitors = report.get("competitors")
    if isinstance(competitors, pd.DataFrame) and not competitors.empty:
        display_competitors = competitors.rename(
            columns={
                "stock_id": "代號",
                "stock_name": "公司",
                "market": "市場",
                "industry": "產業",
                "eps_ttm": "EPS TTM",
                "gross_margin_pct": "毛利率",
                "operating_margin_pct": "營益率",
                "dividend_yield_pct": "股利殖利率",
                "free_cashflow": "自由現金流",
                "position_note": "比較說明",
            }
        ).fillna("").astype(str)
        st.dataframe(display_competitors, width="stretch", hide_index=True)
        render_record_card(
            "競爭位置摘要",
            "第一版不做排名，只提醒要橫向比較。",
            {
                "比較基準": f"{overview.get('industry', '同產業')} 同產業公司",
                "資料口徑": "本機股票主檔與財務快取",
                "下一步": "補看毛利率、營益率、資本支出與產能利用率差異。",
            },
            badges=["同產業", "研究比較"],
        )
    else:
        empty_state("目前沒有足夠的同產業競爭對手快取；台股可先刷新股票主檔與財務快取。")

    section_header("新聞摘要", "只整理近期關聯新聞與可能影響，不把新聞當作買賣訊號。")
    news_rows = report.get("news") or []
    if not news_rows:
        empty_state("近期新聞暫時無法取得，或本機新聞快取尚未辨識此股票。")
    for index in range(0, len(news_rows), 2):
        cols = st.columns(2)
        for col, item in zip(cols, news_rows[index : index + 2]):
            with col:
                render_record_card(
                    item.get("title", "未命名新聞"),
                    f"{item.get('source', '資料不足')}｜{item.get('date', '')}",
                    {
                        "摘要": item.get("summary", "資料不足"),
                        "可能影響": item.get("impact", "資料不足"),
                        "情緒標籤": item.get("sentiment", "中性"),
                        "來源連結": item.get("url", "未提供"),
                    },
                    badges=["新聞", item.get("sentiment", "中性")],
                    score=item.get("sentiment", "中性"),
                    score_tone="tone-warn" if "風險" in str(item.get("sentiment", "")) else "tone-accent",
                )

    st.caption(report.get("disclaimer", "本報告僅供研究參考，不構成投資建議。"))


def render_buy_readiness_panel(result: dict, stock_id: str, stock_name: str) -> None:
    section_header("買進價格區間與檢查表", "先看可觀察買進區，再看趨勢、量價、籌碼與輪動；研究參考，不構成投資建議。")
    stock_info = lookup_stock(stock_id) or {}
    industry = str(stock_info.get("industry", "") or stock_info.get("market", "") or "未分類")
    theme_info = classify_capital_rotation_theme(stock_id, stock_name, industry)
    chip = get_chip_summary(stock_id, allow_refresh=False)
    rotation_rows = build_capital_rotation_rows(read_chip_cache(), read_stock_master(auto_refresh=False))
    rotation_records = rotation_rows.fillna("").to_dict("records")
    rotation_lookup = {str(row.get("industry", "")): row for row in rotation_records}
    theme_rotation = next((row for row in rotation_records if str(row.get("sub_industry", "")) == theme_info.get("sub_industry")), None)
    rank_info = rank_watchlist_stock(result)
    zone = build_buy_price_zone(result)
    readiness = build_buy_readiness(
        {
            **result,
            **rank_info,
            "stock_id": stock_id,
            "stock_name": stock_name,
            "industry": industry,
            "chip_status": chip_bias(chip),
            "rotation_status": (theme_rotation or rotation_lookup.get(industry) or {}).get("rotation_status", "資料不足"),
        },
        rotation_lookup=rotation_lookup,
    )
    readiness_cols = st.columns(4)
    with readiness_cols[0]:
        metric_card("偏好買進區", zone.get("preferred_buy_zone", "資料不足"), readiness.get("buy_readiness_status", "資料不足"), "tone-accent" if readiness.get("buy_readiness_status") == "可列入買進準備" else "tone-warn")
    with readiness_cols[1]:
        metric_card("積極買進區", zone.get("aggressive_buy_zone", "資料不足"), "強勢回測參考", "tone-accent")
    with readiness_cols[2]:
        metric_card("穩健買進區", zone.get("stable_buy_zone", "資料不足"), "波段回測參考", "tone-accent")
    with readiness_cols[3]:
        metric_card("低接區", zone.get("low_buy_zone", "資料不足"), "支撐附近才評估", "tone-accent")
    detail_cols = st.columns(3)
    with detail_cols[0]:
        metric_card("買進準備度", readiness.get("buy_readiness_status", "資料不足"), f"{fmt_number(readiness.get('readiness_score'), 0)} 分", "tone-accent" if readiness.get("buy_readiness_status") == "可列入買進準備" else "tone-warn")
    with detail_cols[1]:
        metric_card("籌碼", chip_bias(chip), "外資 / 投信 / 自營", "tone-warn" if "偏空" in chip_bias(chip) else "tone-accent")
    with detail_cols[2]:
        metric_card(
            "輪動族群",
            readiness.get("rotation_status", "資料不足"),
            f"{theme_info.get('sub_industry', industry)}｜{theme_info.get('theme_group', industry)}",
            "tone-accent" if readiness.get("rotation_status") in {"法人同步流入", "投信主導", "外資回補"} else "tone-warn",
        )
    rr_cols = st.columns(2)
    with rr_cols[0]:
        metric_card("風險報酬", readiness.get("reward_risk_status", "資料不足"), f"R/R {readiness.get('risk_reward_ratio') or '--'}", "tone-accent" if readiness.get("reward_risk_status") in {"風險報酬佳", "風險報酬可接受"} else "tone-warn")
    with rr_cols[1]:
        metric_card("買進後防守", readiness.get("buy_after_defense", "資料不足"), "買進後才執行風控", "tone-warn")
    render_record_card(
        f"{stock_name} {stock_id} 買進檢查",
        readiness.get("buy_readiness_status", "資料不足"),
        {
            "買進區間": zone.get("preferred_buy_zone", "資料不足"),
            "風險報酬": readiness.get("risk_reward_note", "資料不足"),
            "通過條件": readiness.get("passed_checks", "尚無通過條件"),
            "不能買原因": readiness.get("avoid_reason") or readiness.get("failed_checks", "主要條件相對完整"),
            "等待條件": readiness.get("entry_trigger") or readiness.get("next_step", "照既定風控流程追蹤。"),
            "買進後防守": readiness.get("buy_after_defense", f"買進後再依短線停損 {result.get('short_stop', '資料不足')} 與部位控管風險。"),
            "風險提醒": readiness.get("risk_note", "研究參考，不構成投資建議。"),
        },
        badges=[readiness.get("buy_readiness_status", ""), readiness.get("rotation_status", ""), chip_bias(chip)],
        score=fmt_number(readiness.get("readiness_score"), 0),
        score_tone="tone-accent" if readiness.get("buy_readiness_status") == "可列入買進準備" else "tone-warn",
    )


def render_valuation_panel(result: dict, financial: dict, stock_id: str, stock_name: str) -> None:
    quality = result.get("data_quality", {}) or {}
    valuation = calculate_dcf_valuation(
        current_price=result.get("close"),
        eps_ttm=financial.get("eps_ttm"),
        operating_margin_pct=financial.get("operating_margin_pct"),
        free_cashflow=financial.get("free_cashflow"),
        source_updated_at=financial.get("updated_at"),
        price_date=quality.get("latest_date") or result.get("date"),
        price_source=quality.get("quality_status") or "本機價格快取",
        eps_source=financial.get("source"),
        source_status=financial.get("source_status"),
    )
    section_header("估值輔助", "簡化二階段 EPS DCF；顯示資料日期與品質，僅供研究輔助，不構成投資建議。")
    meta = valuation.get("data_meta", {}) or {}
    value_cols = st.columns(4)
    with value_cols[0]:
        metric_card("DCF 基準合理價", valuation.get("fair_value_text", "資料不足"), valuation.get("status", "資料不足"), valuation.get("tone", "tone-warn"))
    with value_cols[1]:
        metric_card("基準潛在空間", valuation.get("upside_text", "資料不足"), f"現價 {fmt_number(result.get('close'), 2)}", valuation.get("tone", "tone-warn"))
    with value_cols[2]:
        metric_card("EPS TTM", fmt_number(financial.get("eps_ttm"), 2), f"{financial.get('source', '財報快取')}｜{financial.get('updated_at', '時間不明')}", "tone-accent")
    with value_cols[3]:
        metric_card("財報品質", valuation.get("status", "資料不足"), financial.get("source_status", "資料不足"), valuation.get("tone", "tone-warn"))
    assumptions = valuation.get("assumptions", {}) or {}
    scenarios = valuation.get("scenarios", []) or []
    scenario_fields = {
        item.get("name", "情境"): f"{item.get('fair_value_text', '資料不足')}｜{item.get('upside_text', '資料不足')}"
        for item in scenarios
    } or {"情境敏感度": "財報品質不足或 EPS 不適用，暫不產生 DCF 情境。"}
    render_record_card(
        f"{stock_name} {stock_id} DCF 估值檢查",
        valuation.get("status", "資料不足"),
        {
            "估值摘要": valuation.get("message", "資料不足"),
            "價格日期 / 來源": f"{meta.get('price_date', '資料不足')}｜{meta.get('price_source', '資料不足')}",
            "EPS 更新 / 來源": f"{meta.get('eps_updated_at', '資料不足')}｜{meta.get('eps_source', '資料不足')}",
            "1-5 年成長": assumptions.get("1-5 年 EPS 成長率", "資料不足"),
            "6-10 年成長": assumptions.get("6-10 年 EPS 成長率", "資料不足"),
            "折現 / 永續": f"{assumptions.get('折現率', '資料不足')} / {assumptions.get('永續成長率', '資料不足')}",
            **scenario_fields,
            "風險提醒": valuation.get("risk_note", "研究參考，不構成投資建議。"),
        },
        badges=[valuation.get("status", ""), "DCF 估值輔助", "不構成投資建議"],
        score=valuation.get("upside_text", "資料不足"),
        score_tone=valuation.get("tone", "tone-warn"),
    )


def render_stock_header(result: dict, price_df: pd.DataFrame, stock_name: str) -> None:
    latest = price_df.iloc[-1]
    previous = price_df.iloc[-2] if len(price_df) > 1 else latest
    close = float(latest.get("close", 0) or 0)
    prev_close = float(previous.get("close", close) or close)
    change = close - prev_close
    change_pct = change / prev_close * 100 if prev_close else 0
    volume = float(latest.get("volume", 0) or 0)
    volume_ma5 = float(latest.get("volume_ma5", 0) or 0)
    volume_ratio = volume / volume_ma5 if volume_ma5 else 0
    tone = "tone-up" if change >= 0 else "tone-down"
    quality = result.get("data_quality", {}) or {}
    source_name = price_df.attrs.get("source")
    chart_source = "永豐 K 線" if source_name == "shioaji" else "FinMind 備援" if source_name == "finmind" else ("本機快取" if source_name == "cache" else "備援行情")

    st.markdown(
        f"""
<div class="si-card">
  <div style="display:flex; justify-content:space-between; gap:1rem; flex-wrap:wrap;">
    <div>
      <div class="si-label">twse/tpex · {chart_source}</div>
      <h1 style="margin:0.2rem 0 0; font-size:2rem;">{stock_name} <span class="si-label">{result.get('stock_id')}</span></h1>
      <div style="margin-top:0.45rem;">{badge('收盤')} {badge(result.get('status'))} {badge(result.get('risk_notes'))} {badge(quality.get('quality_status', ''))}</div>
    </div>
    <div style="text-align:right;">
      <div class="si-label">最新收盤</div>
      <div class="si-value {tone}">{fmt_number(close, 2)}</div>
      <div class="{tone}">{change:+.2f} ｜ {change_pct:+.2f}%</div>
    </div>
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )

    cols = st.columns(6)
    with cols[0]:
        metric_card("總量", fmt_int(volume), "成交量", "tone-accent")
    with cols[1]:
        metric_card("成交額", money_amount(close, volume), "收盤價估算", "tone-accent")
    with cols[2]:
        metric_card("資金動能", f"{change * volume / 100_000_000:+.1f}億", "估算值", tone)
    with cols[3]:
        metric_card("均價", fmt_number(latest.get("vwap"), 2), "VWAP", "tone-accent")
    with cols[4]:
        metric_card("昨量", fmt_int(previous.get("volume")), "前一交易日", "tone-muted")
    with cols[5]:
        metric_card("資料品質", quality.get("quality_status", "--"), f"{quality.get('latest_date', '')}｜{quality.get('bar_count', 0)} 根", quality.get("quality_tone", "tone-warn"))
    if quality.get("quality_warning"):
        st.warning(f"資料品質提醒：{quality.get('quality_warning')}")
    st.caption(f"行情資料來源：{chart_source}｜{price_df.attrs.get('source_status', result.get('price_source_status', '來源狀態不明'))}")


def render_chart_source_status(price_df: pd.DataFrame, stock_id: str, period: str) -> None:
    source_key = str(price_df.attrs.get("source", "auto") or "auto")
    current = describe_price_source(source_key, price_df)
    section_header(
        f"三竹風格走勢圖（目前資料源：{current.get('來源', source_key)}）",
        "本頁只顯示一張主走勢圖；Shioaji、FinMind、yfinance 與本機快取的差異用表格比較。",
    )
    cols = st.columns(5)
    with cols[0]:
        metric_card("目前資料源", current.get("來源", "資料不足"), current.get("說明", ""), "tone-accent" if current.get("狀態") == "可用" else "tone-warn")
    with cols[1]:
        metric_card("最新日期", current.get("最新日期", "資料不足"), f"{current.get('資料筆數', 0)} 筆", "tone-accent")
    with cols[2]:
        metric_card("最後收盤", fmt_number(current.get("最後收盤"), 2) if current.get("最後收盤") != "--" else "--", "主圖 OHLCV", "tone-accent")
    with cols[3]:
        metric_card("即時合併", current.get("即時合併", "無"), "Shioaji snapshot", "tone-accent" if current.get("即時合併") == "有" else "tone-muted")
    with cols[4]:
        warning = current.get("品質提醒", "無")
        metric_card("OHLC 品質", "需確認" if warning != "無" else "正常", warning, "tone-warn" if warning != "無" else "tone-accent")

    with st.expander("比較 Shioaji / FinMind / yfinance / 本機快取", expanded=False):
        st.caption("比較表只在按下按鈕後讀取，避免個股頁每次開啟都重抓多個來源。")
        if st.button("讀取資料源比較", key=f"price_source_compare_{stock_id}_{period}", width="stretch"):
            st.session_state[f"price_source_compare_rows_{stock_id}_{period}"] = compare_stock_price_sources(stock_id, period=period)
        rows = st.session_state.get(f"price_source_compare_rows_{stock_id}_{period}", [])
        if rows:
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        else:
            empty_state("尚未讀取資料源比較。按上方按鈕後會列出每個來源的最新日期、筆數、最後收盤與品質提醒。")


def build_stock_chart(indicator_df: pd.DataFrame, overlays: list[str], sub_indicator: str, result: dict):
    height = 900
    return build_trading_chart(indicator_df, result=result, overlays=overlays, sub_indicator=sub_indicator, height=height, chart_mode="三竹看盤")


@st.cache_data(ttl=60, show_spinner=False)
def load_daily_stock_analysis(stock_id: str, stock_name: str, period: str):
    price_df = fetch_stock_price(stock_id, period=period, source="auto")
    if price_df.empty:
        return price_df, pd.DataFrame(), {"stock_id": stock_id, "stock_name": stock_name, "error": "抓不到股價資料，請確認股票代號是否正確，或稍後再試。"}
    indicator_df = add_technical_indicators(price_df)
    indicator_df.attrs.update(price_df.attrs)
    result = analyze_single_stock(stock_id, stock_name, neutral_scores, period=period, price_data=price_df)
    return price_df, indicator_df, result


neutral_scores = pd.DataFrame()
query_stock_id = _query_param_text("stock_id")
pending_stock_id = str(st.session_state.get("pending_stock_analysis_id", "") or "").strip()
initial_stock_query = query_stock_id or pending_stock_id
if initial_stock_query and st.session_state.get("stock_analysis_query_source") != initial_stock_query:
    st.session_state["stock_analysis_input"] = initial_stock_query
    st.session_state["stock_analysis_query_source"] = initial_stock_query
elif "stock_analysis_input" not in st.session_state:
    st.session_state["stock_analysis_input"] = initial_stock_query

with st.form("stock_analysis_search"):
    search_cols = st.columns([1, 1, 1, 2])
    with search_cols[0]:
        raw_stock_input = st.text_input("股票代號 / 名稱", placeholder="例如 2344 / 華邦電", key="stock_analysis_input").strip()
    with search_cols[1]:
        period = st.selectbox("範圍", ["3mo", "6mo", "1y", "2y"], index=1)
    with search_cols[2]:
        sub_indicator = st.selectbox("副圖", ["MACD", "KDJ", "RSI", "ADX", "成交量"], index=0)
    with search_cols[3]:
        submitted = st.form_submit_button("查詢個股分析", width="stretch")

if submitted and raw_stock_input:
    st.query_params["stock_id"] = raw_stock_input

raw_stock_query = raw_stock_input if submitted and raw_stock_input else (_query_param_text("stock_id") or pending_stock_id)
if not raw_stock_query:
    empty_state("請先輸入股票代號或名稱，按下「查詢個股分析」後才會載入 K 線、評分、財報與籌碼資料。")
    st.stop()

stock_lookup = lookup_stock(raw_stock_query)
stock_id = str(stock_lookup.get("stock_id", raw_stock_query)).strip() if stock_lookup else str(raw_stock_query).strip()
if _looks_foreign_report_symbol(stock_id, stock_lookup):
    stock_id = stock_id.upper()
stock_name = lookup_stock_name(stock_id)
if _query_param_text("stock_id") != stock_id:
    st.query_params["stock_id"] = stock_id
    st.rerun()
if st.session_state.get("pending_stock_analysis_id") == stock_id:
    st.session_state.pop("pending_stock_analysis_id", None)
    st.session_state.pop("pending_stock_analysis_name", None)
st.session_state["stock_analysis_query_source"] = stock_id

if not stock_lookup and _looks_foreign_report_symbol(stock_id, stock_lookup):
    report = build_stock_research_report(stock_id)
    if not report.get("ok"):
        st.error(report.get("message", "找不到股票資料，請改用股票代號或公司名稱查詢。"))
        st.stop()
    render_stock_research_report(report)
    st.stop()

if not stock_lookup and not str(stock_id).isdigit():
    st.error(f"找不到「{raw_stock_query}」對應的股票，請改用股票代號或公司全名查詢。")
    st.stop()

asset_info = classify_asset(stock_id, stock_name)
if asset_info.get("is_savings"):
    render_record_card(
        "儲蓄資產",
        "此商品已歸類為儲蓄資產，不產生操作建議。",
        {
            "商品": f"{asset_info.get('stock_name') or stock_name} {asset_info.get('stock_id') or stock_id}",
            "分類": asset_info.get("reason", "儲蓄資產"),
            "處理方式": "不顯示技術分、買點、停損、風控建議與交易策略。",
            "備註": "若要看價量資料，建議使用券商或 ETF 專用頁；本系統只針對主動操作普通股給策略建議。",
        },
        badges=["儲蓄資產", "不納入建議"],
        score="不操作",
        score_tone="tone-muted",
    )
    render_realtime_quote_panel(stock_id, stock_name)
    st.stop()

section_header("個股功能分頁", "新增研究報告模式；既有看盤、技術、財報、籌碼與新聞功能保留。")
primary_tab = st.radio("主要分頁", ["研究報告", "概覽", "技術分析", "財報", "籌碼", "新聞", "文章"], horizontal=True)
if primary_tab == "研究報告":
    report = build_stock_research_report(stock_id)
    render_stock_research_report(report)
    st.stop()

price_df, indicator_df, result = load_daily_stock_analysis(stock_id, stock_name, period)
if price_df.empty:
    st.error(result.get("error", "抓不到股價資料，請確認股票代號是否正確，或稍後再試。"))
    st.stop()

if "error" in result:
    st.error(result["error"])
    st.stop()

render_stock_header(result, indicator_df, stock_name)
render_realtime_quote_panel(stock_id, stock_name, result)

if primary_tab == "概覽":
    feature_tab = st.radio("概覽分頁", ["概覽", "AI分析"], horizontal=True, label_visibility="collapsed")
elif primary_tab == "技術分析":
    feature_tab = st.radio("技術分頁", ["技術策略", "指標", "持股分級", "當沖"], horizontal=True, label_visibility="collapsed")
elif primary_tab == "財報":
    feature_tab = "基本面"
elif primary_tab == "籌碼":
    feature_tab = "籌碼"
else:
    feature_tab = primary_tab
latest = indicator_df.iloc[-1]
operation = build_operation_suggestion(result)
result["operation"] = operation

if feature_tab == "概覽":
    section_header("主訊號", "訊號只做研究排序，風險與停損優先。")
    signal_cols = st.columns([2, 1, 1])
    with signal_cols[0]:
        main_signal = f"主訊號：{result.get('status')}，操作閘門 {result.get('action_gate')}"
        st.markdown(f'<div class="si-card"><strong>{main_signal}</strong><div class="si-rank-meta">技術分 {result.get("technical_score")}｜總分 {fmt_number(result.get("total_score"), 0)}</div></div>', unsafe_allow_html=True)
    with signal_cols[1]:
        metric_card("技術排名", f"{fmt_number(result.get('technical_score'), 0)} 分", "低於 55 只能觀察", "tone-accent")
    with signal_cols[2]:
        metric_card("操作建議", operation, "完全依操作閘門產生", _gate_tone(result.get("action_gate")))

    render_stock_dashboard(result, indicator_df)
    render_today_operation_panel(result, latest)
    render_buy_readiness_panel(result, stock_id, stock_name)
    render_industry_radar_panel(stock_id)
    render_news_hit_panel(stock_id, stock_name)
    render_stockintelli_overview(result, stock_id, stock_name, latest)

    render_chart_source_status(indicator_df, stock_id, period)
    chart_template = st.radio("圖表模板", ["波段追蹤", "短線交易", "風控檢查"], horizontal=True, key="chart_template")
    template_defaults = {
        "波段追蹤": ["MA5", "MA10", "MA20", "MA60", "VWAP", "支撐壓力", "買點停損"],
        "短線交易": ["MA5", "MA10", "VWAP", "支撐壓力"],
        "風控檢查": ["MA20", "MA60", "支撐壓力", "買點停損"],
    }
    template_defaults["波段追蹤"] = ["MA5", "MA10", "MA20", "MA60", "支撐壓力", "買點停損"]
    overlays = st.multiselect(
        "主圖疊加",
        ["MA5", "MA10", "MA20", "MA60", "MA120", "MA240", "VWAP", "Bollinger", "支撐壓力", "買點停損"],
        default=template_defaults.get(chart_template, template_defaults["波段追蹤"]),
        key=f"overlays_{chart_template}",
    )
    chart_col, insight_col = st.columns([3.25, 1])
    with chart_col:
        fig = build_stock_chart(indicator_df, overlays, sub_indicator, result)
        st.plotly_chart(
            fig,
            width="stretch",
            config={
                "displayModeBar": True,
                "responsive": True,
                "scrollZoom": True,
                "modeBarButtonsToAdd": ["drawline", "drawrect", "eraseshape"],
            },
        )
    with insight_col:
        metric_card("精準總分", fmt_number(result.get("total_score"), 0), f"正向 {fmt_number(result.get('positive_score'), 1)}｜{result.get('precision_status', '')}", "tone-accent" if float(result.get("total_score", 0) or 0) >= 65 else "tone-warn")
        metric_card("操作閘門", result.get("action_gate", "--"), "停損優先於分數", _gate_tone(result.get("action_gate")))
        render_record_card(
            "關鍵價位",
            "支撐 / 壓力 / 停損",
            {
                "現價": fmt_number(result.get("close"), 2),
                "支撐": fmt_number(result.get("support"), 2),
                "壓力": fmt_number(result.get("resistance"), 2),
                "短線停損": result.get("short_stop", "--"),
                "ATR停損": fmt_number(latest.get("atr_stop"), 2),
                "距支撐": _price_gap_pct(result.get("close"), result.get("support")),
                "距壓力": _price_gap_pct(result.get("resistance"), result.get("close")),
                "距停損": _price_gap_pct(result.get("close"), result.get("short_stop")),
            },
            badges=["價位", "風控"],
        )
        render_record_card(
            "分數拆解",
            "七大正向分項 + 風控扣分",
            {key: value for key, value in (result.get("score_breakdown", {}) or {}).items()},
            badges=[result.get("precision_status", ""), result.get("data_quality", {}).get("quality_status", "")],
        )
        render_record_card(
            "扣分原因",
            "用來避免追高與忽略停損",
            {f"#{idx + 1}": item for idx, item in enumerate(result.get("risk_deductions", [])[:4])},
            badges=["風控"],
            score=fmt_number(result.get("risk_penalty"), 0),
            score_tone="tone-warn",
        )

    section_header("買點與停損", "買點是觀察區，不是保證成交或獲利。")
    zone_cols = st.columns(3)
    with zone_cols[0]:
        metric_card("積極買點", result["aggressive_zone"], "強勢股回測 5MA～10MA", "tone-accent")
    with zone_cols[1]:
        metric_card("穩健買點", result["stable_zone"], "波段股回測 10MA～20MA", "tone-accent")
    with zone_cols[2]:
        metric_card("低接買點", result["low_buy_zone"], "20MA、60MA、前低附近", "tone-accent")
    stop_cols = st.columns(3)
    with stop_cols[0]:
        metric_card("短線停損", result["short_stop"], "MA10", "tone-warn")
    with stop_cols[1]:
        metric_card("波段停損", result["swing_stop"], "MA20", "tone-warn")
    with stop_cols[2]:
        metric_card("最終停損", result["hard_stop"], "recent low", "tone-warn")

elif feature_tab == "AI分析":
    section_header("AI 投資決策卡", "本機規則式摘要，不使用外部 AI 金鑰；重點是結論、理由、風險與下一步。")
    analysis_cols = st.columns(3)
    with analysis_cols[0]:
        metric_card("技術分", fmt_number(result.get("technical_score"), 0), "低於 55 只能觀察", "tone-accent")
    with analysis_cols[1]:
        metric_card("總分", fmt_number(result.get("total_score"), 0), result.get("status", ""), "tone-accent")
    with analysis_cols[2]:
        metric_card("操作建議", operation, "停損優先", _gate_tone(result.get("action_gate")))
    decision_tone = _gate_tone(result.get("action_gate"))
    next_step = "先處理停損與部位，不加碼。" if result.get("action_gate") == "風控優先" else "等待量價與技術分同步確認。" if result.get("action_gate") == "等待確認" else "只列入優先觀察，進場前仍需確認停損。" if result.get("action_gate") == "優先觀察" else "暫緩追價，等待結構改善。"
    render_record_card(
        f"{stock_name} {stock_id} 決策摘要",
        f"操作閘門：{result.get('action_gate', '資料不足')}",
        {
            "目前狀態": result.get("status", ""),
            "主要理由": "；".join((result.get("score_reasons", []) or [])[:3]) or "資料不足",
            "風險摘要": result.get("risk_notes", "") or "目前沒有主要風控訊號",
            "扣分原因": "；".join((result.get("risk_deductions", []) or [])[:3]),
            "下一步": next_step,
            "不能做": "技術分低於 55、跌破停損或資料不足時，不追價、不加碼、不把新聞當買點。",
        },
        badges=[result.get("status", ""), result.get("risk_notes", "")],
        score=result.get("action_gate", ""),
        score_tone=decision_tone,
    )

elif feature_tab == "基本面":
    section_header("基本面", "整合月營收、EPS、毛利率、營益率、股利與現金流；缺資料時不硬編。")
    if st.button("更新此股基本面", width="stretch"):
        _, statuses = refresh_financial_metrics_for_stocks([stock_id])
        st.success(statuses.get(stock_id, "已更新。"))
    financial = financial_summary_for_stock(stock_id)
    revenue = financial.get("revenue", {}) or {}
    basic_cols = st.columns(5)
    with basic_cols[0]:
        metric_card("基本面狀態", financial.get("status", "資料不足"), financial.get("message", ""), financial.get("tone", "tone-warn"))
    with basic_cols[1]:
        metric_card("月營收 YoY", f"{revenue.get('yoy_pct')}%" if revenue.get("yoy_pct") != "" else "--", revenue.get("status", "資料不足"), revenue.get("tone", "tone-warn"))
    with basic_cols[2]:
        metric_card("EPS TTM", fmt_number(financial.get("eps_ttm"), 2), "近 12 個月每股盈餘", "tone-accent")
    with basic_cols[3]:
        metric_card("股利殖利率", f"{fmt_number(financial.get('dividend_yield_pct'), 2)}%", "可得則顯示", "tone-accent")
    with basic_cols[4]:
        metric_card("PER / PBR", f"{fmt_number(financial.get('per'), 2)} / {fmt_number(financial.get('pbr'), 2)}", financial.get("valuation_date", "相對估值日期不足"), "tone-accent")
    render_record_card(
        f"{stock_name} {stock_id} 基本面摘要",
        financial.get("source_status", "資料不足"),
        {
            "營收趨勢": revenue.get("message", "資料不足"),
            "毛利率": f"{fmt_number(financial.get('gross_margin_pct'), 2)}%",
            "營益率": f"{fmt_number(financial.get('operating_margin_pct'), 2)}%",
            "PER / PBR": f"{fmt_number(financial.get('per'), 2)} / {fmt_number(financial.get('pbr'), 2)}",
            "相對估值日期": financial.get("valuation_date", "資料不足"),
            "股利支付率": f"{fmt_number(financial.get('payout_ratio_pct'), 2)}%",
            "自由現金流": fmt_number(financial.get("free_cashflow"), 0),
            "資料來源": financial.get("source", "資料不足"),
            "判讀限制": "基本面只輔助排序，不覆蓋技術分與停損規則。",
        },
        badges=[financial.get("status", ""), revenue.get("status", "")],
        score=financial.get("status", ""),
        score_tone=financial.get("tone", "tone-warn"),
    )
    render_valuation_panel(result, financial, stock_id, stock_name)

elif feature_tab == "技術策略":
    section_header("技術策略", "整合 IG 常見交易指標與 K 線量價邏輯；使用目前資料來源 OHLCV、籌碼與交易紀錄。")
    strategy_chip = get_chip_summary(stock_id, allow_refresh=False)
    strategy_trades = read_trades()
    cards = generate_technical_strategy_cards(
        stock_id=stock_id,
        stock_name=stock_name,
        indicator_df=indicator_df,
        result=result,
        chip=strategy_chip,
        news_radar=None,
        trades=strategy_trades,
    )
    win_rate = analyze_win_rate_filters(stock_id, stock_name, indicator_df, result)
    render_record_card(
        f"{stock_name} {stock_id} 技術策略總覽",
        "技術指標是過濾器，K 線與量價是確認工具，停損才是安全帶。",
        {
            "分析框架": "MA / EMA / Stochastic / MACD / Bollinger / RSI / Fibonacci / Ichimoku / Std / ADX",
            "行情狀態": "永豐 K 線已接上" if indicator_df.attrs.get("source") == "shioaji" else "使用備援行情",
            "勝率狀態": win_rate.get("summary_status", "👀 等待確認"),
            "勝率分數": win_rate.get("score", 0),
            "風險扣分": win_rate.get("risk_count", 0),
            "K線方向": str(latest.get("candle_type", "資料不足")),
            "量價狀態": str(latest.get("price_volume_status", "資料不足")),
            "規則提醒": "不因單一指標、短線消息或題材直接產生買進訊號。",
        },
        badges=["技術策略", win_rate.get("summary_status", ""), result.get("risk_notes", "")],
        score=fmt_number(result.get("technical_score"), 0),
        score_tone="tone-warn" if float(result.get("technical_score", 0) or 0) < 55 else "tone-accent",
    )
    section_header("勝率過濾器", "參考 OANDA 的假訊號與多指標搭配觀念、證基會的均線/道氏/KD/RSI 風控觀念。")
    win_cols = st.columns(3)
    with win_cols[0]:
        metric_card("勝率狀態", win_rate.get("summary_status", "👀 等待確認"), "只提高或降低觀察優先度", "tone-warn" if "風控" in str(win_rate.get("summary_status")) or "風險" in str(win_rate.get("summary_status")) else "tone-accent")
    with win_cols[1]:
        metric_card("勝率分數", str(win_rate.get("score", 0)), "正分代表條件較完整", "tone-accent" if float(win_rate.get("score", 0) or 0) > 0 else "tone-warn")
    with win_cols[2]:
        metric_card("扣分項目", str(win_rate.get("risk_count", 0)), "負分規則數", "tone-warn" if int(win_rate.get("risk_count", 0) or 0) else "tone-accent")
    filters = win_rate.get("filters", [])
    for index in range(0, len(filters), 2):
        cols = st.columns(2)
        for col, item in zip(cols, filters[index : index + 2]):
            with col:
                render_record_card(
                    item.get("signal_name", "勝率過濾"),
                    item.get("status", ""),
                    {
                        "分數影響": item.get("score_delta", 0),
                        "依據": item.get("evidence", "資料不足"),
                        "風險": item.get("risk", "資料不足"),
                        "操作過濾": item.get("action_filter", "資料不足"),
                    },
                    badges=[item.get("status", "")],
                    score=item.get("score_delta", ""),
                    score_tone=item.get("tone", "tone-accent"),
                )
    holder_history_for_gate = get_major_holder_history(stock_id)
    gate_row = {
        "stock_id": stock_id,
        "stock_name": stock_name,
        "current_price": latest.get("close"),
        "stop_loss_zone": result.get("short_stop") or result.get("swing_stop") or result.get("hard_stop"),
        "quality_label": "量價轉強" if str(latest.get("price_volume_status", "")) == "放量上漲" else "到價觀察",
        "risk_light": "紅燈" if "風控" in str(win_rate.get("summary_status", "")) or "風險" in str(win_rate.get("summary_status", "")) else "黃燈",
        "chip_signal_light": "黃燈",
        "theme_group": classify_capital_rotation_theme(stock_id, stock_name, lookup_stock(stock_id).get("industry", "") if lookup_stock(stock_id) else "").get("theme_group", ""),
    }
    gate = build_win_rate_gate(gate_row, major_holder_history=holder_history_for_gate)
    section_header("勝率守門員", "把技術、風控、400 張大戶、新聞與推薦回測整合成進場前濾網；只作研究輔助。")
    gate_cols = st.columns(4)
    with gate_cols[0]:
        metric_card("守門狀態", gate.get("gate_status", "等待確認"), f"等級 {gate.get('win_rate_grade', 'C')}", "tone-up" if gate.get("gate_status") == "可提醒" else "tone-warn")
    with gate_cols[1]:
        metric_card("守門分數", fmt_number(gate.get("win_rate_gate_score"), 0), "正分提高排序，負分降權", "tone-accent" if float(gate.get("win_rate_gate_score", 0) or 0) >= 0 else "tone-warn")
    with gate_cols[2]:
        metric_card("3日勝率", f"{fmt_number(gate.get('effectiveness_win_rate_3d_pct'), 1)}%", f"樣本 {gate.get('effectiveness_evaluated_count', 0)}", "tone-accent")
    with gate_cols[3]:
        metric_card("是否可推播", "可" if gate.get("pass_level") == "push" else "否", gate.get("pass_level", "watch"), "tone-up" if gate.get("pass_level") == "push" else "tone-muted")
    render_record_card(
        "勝率守門摘要",
        gate.get("gate_status", "等待確認"),
        {
            "主要加分": gate.get("boost_reason_text", "資料不足"),
            "主要阻擋": gate.get("block_reason_text", "資料不足"),
            "樣本狀態": gate.get("sample_status", "資料不足"),
            "提醒": "守門員只影響推薦排序與提醒分級，不構成買賣建議。",
        },
        badges=[gate.get("win_rate_grade", "C"), gate.get("gate_status", "等待確認")],
        score=gate.get("win_rate_gate_score", 0),
        score_tone="tone-accent" if float(gate.get("win_rate_gate_score", 0) or 0) >= 0 else "tone-warn",
    )
    section_header("技術策略說明", "以下仍是研究排序，不是買進訊號。")
    for index in range(0, len(cards), 2):
        cols = st.columns(2)
        for col, card in zip(cols, cards[index : index + 2]):
            with col:
                render_record_card(
                    card.get("title", "技術策略"),
                    card.get("status", ""),
                    {
                        "結論": card.get("conclusion", "資料不足"),
                        "依據": card.get("evidence", "資料不足"),
                        "風險": card.get("risk", "資料不足"),
                        "下一步觀察": card.get("next_step", "資料不足"),
                    },
                    badges=[card.get("status", "")],
                    score=card.get("score", ""),
                    score_tone=card.get("tone", "tone-accent"),
                )

elif feature_tab == "指標":
    section_header("技術指標", "所有數值以目前資料來源 OHLCV 推算。")
    indicator_cols = st.columns(4)
    with indicator_cols[0]:
        metric_card("RSI", fmt_number(latest.get("rsi"), 2), "動能強弱", "tone-accent")
    with indicator_cols[1]:
        metric_card("MACD", fmt_number(latest.get("macd"), 2), f"Signal {fmt_number(latest.get('macd_signal'), 2)}", "tone-accent")
    with indicator_cols[2]:
        metric_card("支撐", fmt_number(latest.get("support"), 2), "20 日低點", "tone-warn")
    with indicator_cols[3]:
        metric_card("壓力", fmt_number(latest.get("resistance"), 2), "20 日高點", "tone-accent")
    render_record_card(
        "詳細指標",
        "MA、VWAP、KDJ、支撐壓力",
        {
            "收盤": fmt_number(latest.get("close"), 2),
            "MA5": fmt_number(latest.get("ma5"), 2),
            "MA10": fmt_number(latest.get("ma10"), 2),
            "MA20": fmt_number(latest.get("ma20"), 2),
            "MA60": fmt_number(latest.get("ma60"), 2),
            "MA120": fmt_number(latest.get("ma120"), 2),
            "MA240": fmt_number(latest.get("ma240"), 2),
            "EMA12": fmt_number(latest.get("ema12"), 2),
            "EMA26": fmt_number(latest.get("ema26"), 2),
            "EMA50": fmt_number(latest.get("ema50"), 2),
            "EMA200": fmt_number(latest.get("ema200"), 2),
            "VWAP": fmt_number(latest.get("vwap"), 2),
            "布林位置": fmt_number(latest.get("bb_position"), 2),
            "布林寬度": fmt_number(latest.get("bb_width"), 2),
            "20日標準差": fmt_number(latest.get("std20"), 2),
            "K": fmt_number(latest.get("kdj_k"), 2),
            "D": fmt_number(latest.get("kdj_d"), 2),
            "J": fmt_number(latest.get("kdj_j"), 2),
            "Stoch K": fmt_number(latest.get("stoch_k"), 2),
            "Stoch D": fmt_number(latest.get("stoch_d"), 2),
            "ADX": fmt_number(latest.get("adx"), 2),
            "+DI": fmt_number(latest.get("plus_di"), 2),
            "-DI": fmt_number(latest.get("minus_di"), 2),
            "ATR14": fmt_number(latest.get("atr14"), 2),
            "ATR%": fmt_number(latest.get("atr_pct"), 2),
            "ATR停損": fmt_number(latest.get("atr_stop"), 2),
            "量能百分位": fmt_number(latest.get("volume_percentile"), 1),
            "BIAS20": fmt_number(latest.get("bias20"), 2),
            "BIAS60": fmt_number(latest.get("bias60"), 2),
            "Fib 38.2%": fmt_number(latest.get("fib_38_2"), 2),
            "Fib 50%": fmt_number(latest.get("fib_50_0"), 2),
            "Fib 61.8%": fmt_number(latest.get("fib_61_8"), 2),
            "K線型態": latest.get("candle_type", "資料不足"),
            "量價狀態": latest.get("price_volume_status", "資料不足"),
        },
    )

elif feature_tab == "籌碼":
    section_header("籌碼", "官方公開資料：TWSE/TPEX 三大法人與融資融券；抓不到時保留資料不足狀態。")
    if st.button("更新籌碼快取"):
        _, statuses = refresh_chip_cache()
        st.success("籌碼快取已更新：" + "；".join(f"{key}={value}" for key, value in statuses.items()))
    chip = get_chip_summary(stock_id, allow_refresh=True)
    if chip.get("status") != "ok":
        empty_state(chip.get("message", "目前沒有籌碼資料。"))
        status_text = "；".join(f"{key}={value}" for key, value in chip.get("source_status", {}).items()) or "尚無來源狀態"
        render_record_card(
            f"{stock_name} {stock_id} 籌碼資料",
            "資料不足",
            {"市場": chip.get("market", ""), "來源狀態": status_text},
            badges=["資料不足"],
            score="--",
            score_tone="tone-warn",
        )
    else:
        chip_cols = st.columns(4)
        with chip_cols[0]:
            metric_card("外資買賣超", fmt_number(chip.get("foreign_net"), 0), "股", "tone-up" if float(chip.get("foreign_net", 0) or 0) > 0 else "tone-down")
        with chip_cols[1]:
            metric_card("投信買賣超", fmt_number(chip.get("trust_net"), 0), "股", "tone-up" if float(chip.get("trust_net", 0) or 0) > 0 else "tone-down")
        with chip_cols[2]:
            metric_card("自營商買賣超", fmt_number(chip.get("dealer_net"), 0), "股", "tone-up" if float(chip.get("dealer_net", 0) or 0) > 0 else "tone-down")
        with chip_cols[3]:
            metric_card("法人合計", fmt_number(chip.get("institutional_net"), 0), "股", "tone-up" if float(chip.get("institutional_net", 0) or 0) > 0 else "tone-down")
        margin_cols = st.columns(4)
        with margin_cols[0]:
            metric_card("融資餘額", fmt_number(chip.get("margin_balance"), 0), "股", "tone-accent")
        with margin_cols[1]:
            metric_card("融資增減", fmt_number(chip.get("margin_change"), 0), "股", "tone-warn" if float(chip.get("margin_change", 0) or 0) > 0 else "tone-accent")
        with margin_cols[2]:
            metric_card("融券餘額", fmt_number(chip.get("short_balance"), 0), "股", "tone-accent")
        with margin_cols[3]:
            metric_card("融券增減", fmt_number(chip.get("short_change"), 0), "股", "tone-warn" if float(chip.get("short_change", 0) or 0) > 0 else "tone-accent")
        render_record_card(
            f"{stock_name} {stock_id} 籌碼摘要",
            f"資料日期 {chip.get('trade_date') or '未提供'}｜{chip.get('source')}",
            {
                "籌碼判讀": chip_bias(chip),
                "市場": chip.get("market", ""),
                "更新時間": chip.get("updated_at", ""),
                "規則提醒": "籌碼只作為輔助，不覆蓋技術分與停損規則。",
            },
            badges=[chip_bias(chip), chip.get("market", "")],
        )
    major_holder = get_major_holder_summary(stock_id)
    section_header("400 張大戶連續柱狀圖", "讀取本機 major_holder_cache.csv；有兩期以上資料會顯示連續柱狀圖，資料不足時不硬編數值。")
    holder_cols = st.columns(4)
    with holder_cols[0]:
        metric_card("大戶判讀", major_holder.get("trend_label", "資料不足"), major_holder.get("date", "尚無日期"), "tone-accent" if major_holder.get("trend_label") == "大戶增加" else "tone-warn" if major_holder.get("trend_label") == "大戶減少" else "tone-muted")
    with holder_cols[1]:
        metric_card("400張以上人數", fmt_number(major_holder.get("holders_400_lot"), 0), major_holder.get("source", "major_holder_cache.csv"), "tone-accent")
    with holder_cols[2]:
        metric_card("近一期增減", fmt_number(major_holder.get("holders_400_lot_change"), 0), f"{fmt_number(major_holder.get('holders_400_lot_change_pct'), 2)}%", "tone-up" if float(major_holder.get("holders_400_lot_change") or 0) > 0 else "tone-down" if float(major_holder.get("holders_400_lot_change") or 0) < 0 else "tone-muted")
    with holder_cols[3]:
        status_tone = "tone-muted" if major_holder.get("status") in {"ok", "latest_only"} else "tone-warn"
        metric_card("資料狀態", major_holder.get("status", "資料不足"), major_holder.get("updated_at", ""), status_tone)
    if major_holder.get("status") not in {"ok", "latest_only"}:
        st.info(major_holder.get("message", "目前沒有 400 張大戶資料。"))
    holder_history = get_major_holder_history(stock_id)
    holder_streak = major_holder_streak(holder_history)
    st.info(holder_streak.get("message", "400 張大戶連續增減狀態資料不足。"))
    holder_price_reaction = major_holder_price_reaction_signal(holder_history, price_df)
    render_record_card(
        "大戶 × 股價反應",
        holder_price_reaction.get("status", "資料不足"),
        {
            "400張大戶": holder_price_reaction.get("holder_status", holder_streak.get("status", "資料不足")),
            "區間收盤價變化": f"{holder_price_reaction.get('price_change_pct')}%" if holder_price_reaction.get("price_change_pct") != "" else "資料不足",
            "判讀": holder_price_reaction.get("message", "資料不足"),
            "提醒": "股價跟進只代表籌碼與價格同向，仍需檢查買進區、新聞風險與停損。",
        },
        badges=[holder_price_reaction.get("status", "資料不足")],
        score=holder_price_reaction.get("status", "資料不足"),
        score_tone=holder_price_reaction.get("tone", "tone-muted"),
    )
    holder_chip_cross = major_holder_chip_cross_signal(holder_history, chip)
    composite_chip = major_holder_composite_chip_signal(holder_history, chip)
    render_record_card(
        "綜合籌碼燈號",
        composite_chip.get("risk_light", "黃燈"),
        {
            "品質標籤": composite_chip.get("quality_label", "籌碼資料不足"),
            "400張大戶": composite_chip.get("holder_status", "資料不足"),
            "法人合計": fmt_number(composite_chip.get("institutional_net"), 0),
            "融資增減": fmt_number(composite_chip.get("margin_change"), 0),
            "融券增減": fmt_number(composite_chip.get("short_change"), 0),
            "判讀": composite_chip.get("message", "資料不足"),
        },
        badges=[composite_chip.get("risk_light", "黃燈"), composite_chip.get("quality_label", "籌碼資料不足")],
        score=composite_chip.get("risk_light", "黃燈"),
        score_tone=composite_chip.get("tone", "tone-muted"),
    )
    render_record_card(
        "大戶 × 法人交叉判讀",
        holder_chip_cross.get("status", "資料不足"),
        {
            "400張大戶": holder_chip_cross.get("holder_status", "資料不足"),
            "法人合計": fmt_number(holder_chip_cross.get("institutional_net"), 0),
            "判讀": holder_chip_cross.get("message", "資料不足"),
            "提醒": "籌碼同步只提高研究優先序，不構成買賣建議。",
        },
        badges=[holder_chip_cross.get("status", "資料不足"), chip.get("status", "資料不足")],
        score=holder_chip_cross.get("status", "資料不足"),
        score_tone=holder_chip_cross.get("tone", "tone-muted"),
    )
    holder_fig, holder_chart_status = build_major_holder_history_chart(holder_history, price_data=price_df)
    if holder_fig is not None:
        st.plotly_chart(dark_plotly_layout(holder_fig, height=430), width="stretch", config={"displayModeBar": False, "responsive": True})
        latest_source = holder_history.iloc[-1].get("source", "major_holder_cache.csv") if not holder_history.empty else "major_holder_cache.csv"
        price_note = "已覆疊收盤價" if holder_chart_status.get("price_overlay") == "ok" else "收盤價資料不足，僅顯示大戶資料"
        st.caption(
            f"資料來源：{latest_source}｜資料期間：{holder_history.iloc[0].get('date')} ～ {holder_history.iloc[-1].get('date')}｜"
            f"{price_note}｜藍色主柱代表 400 張以上大戶人數，紅/綠副柱代表近一期增減；僅供研究輔助，不構成投資建議。"
        )
        with st.expander("查看 400 張大戶歷史資料", expanded=False):
            st.dataframe(
                holder_history.rename(
                    columns={
                        "date": "日期",
                        "holders_400_lot": "400張以上大戶人數",
                        "holders_400_lot_change": "近一期增減",
                        "holders_400_lot_change_pct": "占比變化",
                        "source": "來源",
                        "status": "狀態",
                    }
                ),
                width="stretch",
                hide_index=True,
            )
    else:
        st.info(holder_chart_status.get("message", "400 張大戶資料點不足，暫無趨勢圖。"))

elif feature_tab == "新聞":
    render_related_news(stock_id, stock_name)

elif feature_tab == "文章":
    render_related_articles(stock_id, stock_name)

elif feature_tab == "持股分級":
    section_header("持股分級", "若這檔股票存在交易紀錄，會顯示成本、股數、損益與買賣優缺點。")
    trades = read_trades()
    holdings = build_holdings_from_trades(trades)
    matched = holdings[holdings["stock_id"].astype(str) == str(stock_id)] if not holdings.empty else pd.DataFrame()
    if matched.empty:
        empty_state("這檔股票目前不在你的交易紀錄推算持股內。")
    else:
        item = matched.iloc[0]
        unrealized = (float(latest.get("close", 0) or 0) - float(item.get("cost_price", 0) or 0)) * float(item.get("shares", 0) or 0)
        render_record_card(
            f"{stock_name} 持股分級",
            "由交易紀錄自動推算",
            {
                "目前股數": f"{int(item.get('shares', 0)):,}",
                "平均成本": fmt_number(item.get("cost_price"), 2),
                "現價": fmt_number(latest.get("close"), 2),
                "未實現損益": fmt_number(unrealized, 0),
                "已實現損益": fmt_number(item.get("realized_pl"), 0),
                "分級建議": operation,
            },
            badges=[result.get("status", ""), operation],
            score=fmt_number(unrealized, 0),
            score_tone="tone-up" if unrealized >= 0 else "tone-down",
        )
    quality = analyze_trade_quality(trades)
    quality = quality[quality["stock_id"].astype(str) == str(stock_id)] if not quality.empty else quality
    if not quality.empty:
        for row in quality.to_dict("records"):
            render_record_card(
                f"{row.get('side')} {row.get('stock_name')}",
                str(row.get("date", "")),
                {"股數": row.get("shares", 0), "價格": fmt_number(row.get("price"), 2), "優缺點": row.get("analysis", "")},
                badges=[row.get("side", "")],
            )

elif feature_tab == "當沖":
    section_header("當沖風險", "本機第一版用量能、波動與 VWAP 位置提示風險，不做下單建議。")
    previous = indicator_df.iloc[-2] if len(indicator_df) > 1 else latest
    volume_ratio = float(latest.get("volume", 0) or 0) / float(latest.get("volume_ma5", 0) or 1)
    day_range = float(latest.get("high", 0) or 0) - float(latest.get("low", 0) or 0)
    range_pct = day_range / float(latest.get("close", 1) or 1) * 100
    vwap_gap = (float(latest.get("close", 0) or 0) - float(latest.get("vwap", 0) or 0)) / float(latest.get("vwap", 1) or 1) * 100
    day_cols = st.columns(4)
    with day_cols[0]:
        metric_card("量比", fmt_number(volume_ratio, 2), "相對 5 日均量", "tone-warn" if volume_ratio > 1.5 else "tone-accent")
    with day_cols[1]:
        metric_card("日內波動", f"{range_pct:.2f}%", "高低價區間", "tone-warn" if range_pct > 4 else "tone-accent")
    with day_cols[2]:
        metric_card("VWAP 位置", f"{vwap_gap:+.2f}%", "收盤相對均價", "tone-up" if vwap_gap > 0 else "tone-down")
    with day_cols[3]:
        metric_card("昨收參考", fmt_number(previous.get("close"), 2), "前一交易日", "tone-muted")
    render_record_card(
        "當沖提醒",
        "只做風險檢查，不建議短線頻繁交易。",
        {
            "追價風險": "量比過高且遠離 VWAP 時，容易遇到拉回。",
            "停損紀律": "若跌破 VWAP 且成交量放大，需優先控風險。",
            "資料限制": "目前無即時逐筆與五檔資料，不能判斷真正盤中強弱。",
        },
        badges=["風險提醒", result.get("risk_notes", "")],
    )
