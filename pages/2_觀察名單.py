import pandas as pd
import streamlit as st
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from modules.asset_classifier import is_savings_asset
from modules.chip_data import build_capital_rotation_rows, read_chip_cache
from modules.csv_manager import delete_csv_row, normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe
from modules.decision_center import build_watchlist_daily_tasks, inspect_watchlist_cache_completeness, read_watchlist_decision_log, read_watchlist_rank_cache, refresh_watchlist_rank_cache
from modules.alert_effectiveness import read_alert_effectiveness, summarize_theme_chip_alert_effectiveness
from modules.alert_rules import add_alert_rule, read_alert_rules
from modules.recommendation_performance_dashboard import (
    apply_red_light_policy_suggestions,
    build_red_light_auto_adjustment_plan,
    build_daily_recommendation_review_summary,
    build_major_holder_recommendation_crosscheck,
    build_recommendation_horizon_comparison,
    build_recommendation_performance_charts,
    build_recommendation_performance_dashboard,
    build_recommendation_performance_timeseries,
    build_red_light_policy_backtest,
    build_red_light_policy_suggestions,
    build_theme_recommendation_performance_rankings,
    filter_recommendation_performance_rows,
)
from modules.recommendation_preferences import CROSS_GROUP_DEDUPE_MODES, MODE_PROFILES, RED_LIGHT_CATEGORIES, preference_summary, read_recommendation_preferences, save_recommendation_preferences
from modules.recommendation_component_weights import COMPONENT_LABELS, COMPONENT_WEIGHT_TEMPLATES, DEFAULT_COMPONENT_WEIGHTS, apply_component_weight_template, read_component_weights, save_component_weights
from modules.recommendation_weighting import WEIGHT_TEMPLATES, apply_weight_template, read_recommendation_weight_adjustments, save_manual_weight_adjustment
from modules.stock_master import read_stock_master
from modules.ui_components import apply_theme, empty_state, fmt_number, go_to_stock_analysis_button, metric_card, render_record_card, render_hero, render_top_nav, section_header
from modules.watchlist_ranker import build_buy_price_zone, rank_watchlist_stock
from modules.watchlist_rebuild import rebuild_watchlist_recommendation_bundle
from modules.watchlist_recommendations import build_daily_recommendation_buckets, build_recommendation_data_repair_hint, build_selection_score_breakdown_chart
from modules.win_rate_gate import apply_win_rate_gate_to_recommendations, build_win_rate_gate_review
from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation
from modules.watchlist_storage import resolve_watch_stock_input, save_watch_stock_record
from modules.watchlist_recommendation_effectiveness import (
    build_watchlist_recommendation_effectiveness,
    read_recommendation_effectiveness,
    summarize_watchlist_recommendation_effectiveness,
)
from modules.watchlist_recommendation_export import export_daily_recommendations
from modules.recommendation_trade_review import build_recommendation_trade_review, summarize_red_light_recommendations
from modules.watchlist_intraday_alerts import build_chase_suppression_review, build_watchlist_buy_zone_alerts
from modules.major_holder_data import build_major_holder_backfill_queue, execute_major_holder_backfill_batch, read_major_holder_backfill_status, select_major_holder_backfill_batch, select_priority_major_holder_targets, summarize_major_holder_backfill_progress


st.set_page_config(page_title="觀察名單", layout="wide")
apply_theme()
render_top_nav("觀察名單")
render_hero("觀察名單", "未買進候選清單：把題材與輪動候選轉成買進價格區間、等待條件與不能追價原因。", "Buy candidate radar")

watchlist_path = get_data_path("watchlist.csv")
watchlist = read_csv_safe(watchlist_path)
rank_cache = read_watchlist_rank_cache()

expected_columns = ["stock_id", "stock_name", "theme", "note"]
for column in expected_columns:
    if column not in watchlist.columns:
        watchlist[column] = ""
watchlist = watchlist[expected_columns].fillna("")
rotation_rows = build_capital_rotation_rows(read_chip_cache(), read_stock_master(auto_refresh=False), watchlist=watchlist)
cache_status = inspect_watchlist_cache_completeness(watchlist, rank_cache)
daily_tasks = build_watchlist_daily_tasks(watchlist, rank_cache, cache_status)


def _gap_pct(close, stop) -> str:
    try:
        close_value = float(close)
        stop_value = float(stop)
    except Exception:
        return "資料不足"
    if close_value <= 0 or stop_value <= 0:
        return "資料不足"
    return f"{(close_value - stop_value) / close_value * 100:.2f}%"


def render_recommendation_section() -> None:
    prefs = read_recommendation_preferences()
    section_header("每日推薦名單", "依現價分成 100元以下、100元～1000元、1000元以上；每區列 AI 分數最高與進入買入區名單。", "研究輔助")
    with st.container(border=True):
        st.markdown("**推薦偏好設定**")
        col_mode, col_score, col_red, col_dedupe, col_action = st.columns([1.1, 0.9, 1, 1.2, 1])
        with col_mode:
            selected_mode = st.selectbox("推薦模式", list(MODE_PROFILES.keys()), index=list(MODE_PROFILES.keys()).index(prefs.get("mode", "穩健")), key="recommendation_mode")
        selected_profile = MODE_PROFILES[selected_mode]
        with col_score:
            min_ai_score = st.number_input("AI 分數門檻", min_value=0, max_value=100, value=int(selected_profile["min_ai_score"]), step=1, key="recommendation_min_ai_score")
        with col_red:
            st.caption("紅燈推播控制")
            red_policy = st.radio(
                "紅燈盤中提醒",
                ["只進報告", "允許推播"],
                index=0 if prefs.get("red_light_intraday_policy", "report_only") == "report_only" else 1,
                horizontal=True,
                key="red_light_intraday_policy",
            )
        with col_dedupe:
            st.caption("推薦去重")
            dedupe_mode = st.radio(
                "跨群組去重模式",
                CROSS_GROUP_DEDUPE_MODES,
                index=CROSS_GROUP_DEDUPE_MODES.index(prefs.get("cross_group_dedupe_mode", CROSS_GROUP_DEDUPE_MODES[0]))
                if prefs.get("cross_group_dedupe_mode", CROSS_GROUP_DEDUPE_MODES[0]) in CROSS_GROUP_DEDUPE_MODES
                else 0,
                horizontal=False,
                key="cross_group_dedupe_mode",
            )
        with col_action:
            st.caption(selected_profile.get("description", ""))
            if st.button("儲存推薦偏好", key="save_recommendation_preferences"):
                ok, message = save_recommendation_preferences(
                    {
                        **selected_profile,
                        "min_ai_score": min_ai_score,
                        "red_light_intraday_policy": "report_only" if red_policy == "只進報告" else "push",
                        "red_light_category_policies": prefs.get("red_light_category_policies", {}),
                        "cross_group_dedupe_mode": dedupe_mode,
                    }
                )
                if ok:
                    st.success(message)
                    st.rerun()
                else:
                    st.error(message)
        st.caption(f"目前設定：{preference_summary(prefs)}")
        with st.expander("紅燈分類推播策略", expanded=False):
            st.caption("可針對不同紅燈原因個別設定；預設仍以只進報告為主，避免雜訊推播。")
            category_policies = dict(prefs.get("red_light_category_policies", {}))
            cols = st.columns(3)
            for index, category in enumerate(RED_LIGHT_CATEGORIES):
                with cols[index % 3]:
                    current = category_policies.get(category, prefs.get("red_light_intraday_policy", "report_only"))
                    selected = st.radio(
                        category,
                        ["只進報告", "允許推播"],
                        index=1 if current == "push" else 0,
                        horizontal=True,
                        key=f"red_light_category_policy_{category}",
                    )
                    category_policies[category] = "push" if selected == "允許推播" else "report_only"
            if st.button("儲存紅燈分類策略", key="save_red_light_category_policies"):
                ok, message = save_recommendation_preferences({**prefs, "red_light_category_policies": category_policies})
                (st.success if ok else st.error)(message)
                if ok:
                    st.rerun()

    with st.container(border=True):
        st.markdown("**一鍵重建推薦**")
        st.caption("一次完成：補齊觀察排行、重建推薦成效、更新調權、匯出推薦檢討報告。400 張大戶補資料可選，避免每次都跑慢流程。")
        col_backfill, col_stale = st.columns([1.4, 0.8])
        with col_backfill:
            backfill_major_holders = st.checkbox("優先補 400 張大戶（觀察名單 / 推薦候選）", value=False, key="watchlist_rebuild_backfill_major_holders")
        with col_stale:
            major_holder_stale_days = st.number_input("大戶資料過期天數", min_value=1, max_value=60, value=7, step=1, key="watchlist_rebuild_major_holder_stale_days")
        if backfill_major_holders:
            try:
                priority_targets = select_priority_major_holder_targets(
                    read_stock_master(auto_refresh=False),
                    status=read_major_holder_backfill_status(),
                    watchlist=watchlist,
                    recommendations=rank_cache.to_dict("records") if isinstance(rank_cache, pd.DataFrame) and not rank_cache.empty else [],
                    limit=8,
                    stale_days=int(major_holder_stale_days),
                )
                queue_preview = build_major_holder_backfill_queue(
                    priority_targets,
                    status=read_major_holder_backfill_status(),
                    stale_days=int(major_holder_stale_days),
                    limit=8,
                )
                st.markdown("**400 張大戶補資料佇列預覽**")
                if queue_preview.empty:
                    empty_state("目前觀察名單 / 推薦候選的 400 張大戶資料沒有需要優先補的項目。")
                else:
                    progress = summarize_major_holder_backfill_progress(queue_preview, status=read_major_holder_backfill_status())
                    prog_cols = st.columns(4)
                    with prog_cols[0]:
                        metric_card("本批總數", fmt_number(progress.get("total_count"), 0), "補資料佇列", "tone-accent")
                    with prog_cols[1]:
                        metric_card("成功", fmt_number(progress.get("success_count"), 0), "已完成或最新可用", "tone-up")
                    with prog_cols[2]:
                        metric_card("失敗", fmt_number(progress.get("failed_count"), 0), "可重跑", "tone-warn")
                    with prog_cols[3]:
                        metric_card("剩餘", fmt_number(progress.get("remaining_count"), 0), "尚待處理", "tone-muted")
                    st.progress(min(1.0, max(0.0, float(progress.get("progress_pct", 0)) / 100)), text=progress.get("message", "400 張大戶補資料進度"))
                    st.dataframe(queue_preview, width="stretch", hide_index=True)
                    failed_targets = progress.get("failed_targets", [])
                    if failed_targets:
                        st.warning("有失敗股票可重跑。")
                        st.dataframe(pd.DataFrame(failed_targets), width="stretch", hide_index=True)
                        if st.button("重跑失敗股票", key="retry_failed_major_holder_backfill"):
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
                            with st.spinner("正在重跑失敗股票的 400 張大戶資料..."):
                                retry_result = execute_major_holder_backfill_batch(retry_queue, batch_size=len(retry_queue), lookback_days=95, sleep_seconds=0.5)
                            st.info(retry_result.get("message", "失敗股票重跑完成。"))
                    st.markdown("**分批補資料目標**")
                    batch_size = st.number_input("本批處理檔數", min_value=1, max_value=20, value=5, step=1, key="major_holder_backfill_batch_size")
                    batch_targets = select_major_holder_backfill_batch(queue_preview, batch_size=int(batch_size))
                    if batch_targets:
                        st.dataframe(pd.DataFrame(batch_targets), width="stretch", hide_index=True)
                        if st.button("執行本批 400 張大戶補資料", key="execute_major_holder_backfill_batch"):
                            with st.spinner("正在補本批 400 張大戶資料..."):
                                batch_result = execute_major_holder_backfill_batch(
                                    queue_preview,
                                    batch_size=int(batch_size),
                                    lookback_days=95,
                                    sleep_seconds=0.5,
                                )
                            if batch_result.get("status") == "ok":
                                st.success(batch_result.get("message", "本批 400 張大戶補資料完成。"))
                            else:
                                st.warning(batch_result.get("message", "本批 400 張大戶補資料未完整完成。"))
                            st.dataframe(pd.DataFrame(batch_result.get("targets", [])), width="stretch", hide_index=True)
                    else:
                        empty_state("目前沒有可分批執行的 pending 目標。")
            except Exception as exc:
                st.warning(f"400 張大戶補資料佇列暫時無法建立：{type(exc).__name__}")
        if st.button("一鍵重建推薦", key="rebuild_watchlist_recommendation_bundle"):
            with st.spinner("正在重建觀察名單推薦資料..."):
                result = rebuild_watchlist_recommendation_bundle(
                    watchlist,
                    backfill_major_holders=backfill_major_holders,
                    major_holder_stale_days=int(major_holder_stale_days),
                )
            if result.get("status") == "ok":
                st.success(result.get("message", "觀察名單推薦已重建完成。"))
            else:
                st.warning(result.get("message", "觀察名單推薦部分重建完成。"))
            st.dataframe(pd.DataFrame(result.get("steps", [])), width="stretch", hide_index=True)
            st.rerun()

    recommendation = build_daily_recommendation_buckets(cache=rank_cache, limit=3, preference=prefs)
    if recommendation.get("status") != "ok":
        empty_state(recommendation.get("message") or "推薦名單資料不足，請先補齊觀察資料。")
        repair_hint = build_recommendation_data_repair_hint(recommendation)
        st.info(f"建議動作：{repair_hint.get('primary_action', '補齊觀察資料')}")
        for action in repair_hint.get("actions", []):
            st.markdown(f"- {action}")
        if st.button("一鍵修復推薦快取", key="repair_daily_recommendation_cache"):
            with st.spinner("正在重建觀察排行、推薦快取與成效快取..."):
                result = rebuild_watchlist_recommendation_bundle(watchlist, backfill_major_holders=False)
            if result.get("status") == "ok":
                st.success(result.get("message", "推薦快取已修復。"))
            else:
                st.warning(result.get("message", "推薦快取已嘗試修復，但仍有資料不足。"))
            st.dataframe(pd.DataFrame(result.get("steps", [])), width="stretch", hide_index=True)
            st.rerun()
        return
    if st.button("匯出今日推薦 Markdown / CSV", key="export_daily_recommendations"):
        result = export_daily_recommendations(payload=recommendation)
        st.success(f"已匯出 {result.get('exported_count', 0)} 筆：{result.get('markdown_path')}")

    quality = recommendation.get("candidate_pool_quality", {}) if isinstance(recommendation.get("candidate_pool_quality"), dict) else {}
    if quality:
        health_score = int(float(quality.get("health_score", 0) or 0))
        health_grade = str(quality.get("health_grade", "資料不足") or "資料不足")
        health_tone = "tone-up" if health_score >= 80 else "tone-warn" if health_score >= 60 else "tone-danger"
        q_cols = st.columns(5)
        with q_cols[0]:
            metric_card("候選池健康", f"{health_score} 分", health_grade, health_tone)
        with q_cols[1]:
            metric_card("原始候選", fmt_number(quality.get("raw_candidate_count"), 0), "觀察排行快取", "tone-accent")
        with q_cols[2]:
            metric_card("去重後", fmt_number(quality.get("deduped_candidate_count"), 0), "推薦候選池", "tone-up")
        with q_cols[3]:
            metric_card("重複快取", fmt_number(quality.get("duplicate_source_count"), 0), quality.get("status", "ok"), "tone-warn" if quality.get("duplicate_source_count") else "tone-muted")
        with q_cols[4]:
            metric_card("跨組模式", recommendation.get("cross_group_dedupe_mode", "允許同股跨組出現"), "推薦顯示規則", "tone-accent")
        st.caption(quality.get("message", "候選池狀態資料不足。"))
        health_factors = quality.get("health_factors") or []
        if health_factors:
            st.caption("候選池健康檢查：" + "；".join(str(item) for item in health_factors[:3]))
        if quality.get("health_status") == "rebuild":
            st.warning("候選池健康偏低，建議先按「補齊觀察資料」，再重建推薦匯出與成效檢討。")

    for bucket, groups in (recommendation.get("buckets") or {}).items():
        st.markdown(f"#### {bucket}")
        dedupe_summary = groups.get("dedupe_summary", {}) if isinstance(groups.get("dedupe_summary"), dict) else {}
        if dedupe_summary.get("cross_group_removed", 0):
            st.caption(f"跨群組去重已從 AI 高分清單移除 {dedupe_summary.get('cross_group_removed', 0)} 檔，優先保留於進入買入區。")
        for title, key in [("AI分數最高 3 檔", "top_ai"), ("進入買入區 3 檔", "reached_buy")]:
            st.markdown(f"**{title}**")
            rows = groups.get(key, [])
            if not rows:
                empty_state("目前沒有符合條件的候選。")
                continue
            cols = st.columns(3)
            for index, row in enumerate(rows[:3]):
                score_breakdown = row.get("selection_score_breakdown", {}) if isinstance(row.get("selection_score_breakdown"), dict) else {}
                score_text = "｜".join(
                    [
                        f"AI {fmt_number(score_breakdown.get('ai_score'), 1)}",
                        f"價格 {fmt_number(score_breakdown.get('price_score'), 1)}",
                        f"品質 {fmt_number(score_breakdown.get('quality_score'), 1)}",
                        f"籌碼 {fmt_number(score_breakdown.get('chip_score'), 1)}",
                        f"風險 {fmt_number(score_breakdown.get('risk_score'), 1)}",
                    ]
                )
                weight_text = "｜".join(
                    [
                        f"{COMPONENT_LABELS.get(key, key)} {fmt_number(score_breakdown.get(f'component_weight_{key}'), 0)}%"
                        for key in DEFAULT_COMPONENT_WEIGHTS
                        if f"component_weight_{key}" in score_breakdown
                    ]
                )
                with cols[index % 3]:
                    render_record_card(
                        f"{row.get('stock_name')} {row.get('stock_id')}",
                        row.get("status", "資料不足"),
                        {
                            "AI分數": fmt_number(row.get("ai_score"), 0),
                            "調整後分數": fmt_number(row.get("adjusted_score"), 0),
                            "風險燈號": row.get("risk_light", "資料不足"),
                            "紅燈原因": row.get("red_light_category", "無") or "無",
                            "最新價": fmt_number(row.get("current_price"), 2),
                            "買進區間": row.get("buy_zone", "資料不足"),
                            "停利區間": row.get("take_profit_zone", "資料不足"),
                            "停損區間": row.get("stop_loss_zone", "資料不足"),
                            "命中品質": row.get("quality_label", "資料不足"),
                            "調權說明": row.get("adjustment_reason", "尚無調權資料"),
                            "大戶趨勢": row.get("major_holder_status", "資料不足"),
                            "大戶加減分": fmt_number(row.get("major_holder_score_adjustment"), 0),
                            "籌碼燈號": row.get("chip_signal_light", "資料不足"),
                            "籌碼品質": row.get("chip_signal_label", "資料不足"),
                            "籌碼說明": row.get("chip_signal_note", "資料不足"),
                            "品質說明": row.get("quality_note", "資料不足"),
                            "入選理由": row.get("selection_reason_text", "資料不足"),
                            "分數拆解": score_text,
                            "權重設定": weight_text or "使用預設權重",
                            "等待條件": row.get("entry_trigger", "資料不足"),
                        },
                        badges=[
                            bucket,
                            title.replace(" 3 檔", ""),
                            row.get("risk_light", "資料不足"),
                            row.get("quality_label", "資料不足"),
                            row.get("chip_signal_light", "資料不足"),
                        ],
                        score=fmt_number(row.get("adjusted_score", row.get("ai_score")), 0),
                        score_tone="tone-warn" if row.get("risk_light") == "紅燈" else "tone-up" if key == "reached_buy" else "tone-accent",
                    )
                    if score_breakdown:
                        st.plotly_chart(
                            build_selection_score_breakdown_chart(score_breakdown),
                            width="stretch",
                            key=f"selection_score_breakdown_chart_{bucket}_{key}_{row.get('stock_id')}_{index}",
                        )
                    go_to_stock_analysis_button(row.get("stock_id"), row.get("stock_name"), key=f"go_daily_reco_{bucket}_{key}_{row.get('stock_id')}_{index}")

    all_recommendation_rows = []
    for bucket, groups in (recommendation.get("buckets") or {}).items():
        for title, key in [("AI分數最高", "top_ai"), ("進入買入區", "reached_buy")]:
            for item in groups.get(key, []):
                all_recommendation_rows.append({"price_bucket": bucket, "recommendation_type": title, **item})
    if all_recommendation_rows:
        with st.expander("勝率守門員", expanded=False):
            gate_rows = pd.DataFrame(all_recommendation_rows).fillna("")
            gate_counts = gate_rows.get("gate_status", pd.Series(dtype=str)).astype(str).replace("", "資料不足").value_counts()
            gate_cols = st.columns(4)
            for index, status in enumerate(["可提醒", "只進報告", "等待確認", "排除"]):
                with gate_cols[index]:
                    metric_card(status, fmt_number(gate_counts.get(status, 0), 0), "勝率守門分類", "tone-up" if status == "可提醒" else "tone-warn" if status in {"只進報告", "排除"} else "tone-muted")
            display_cols = [
                "price_bucket",
                "recommendation_type",
                "stock_id",
                "stock_name",
                "adjusted_score",
                "win_rate_grade",
                "gate_status",
                "win_rate_gate_score",
                "effectiveness_win_rate_3d_pct",
                "effectiveness_evaluated_count",
                "gate_block_reasons",
                "gate_boost_reasons",
            ]
            st.dataframe(gate_rows[[column for column in display_cols if column in gate_rows.columns]], width="stretch", hide_index=True)
        with st.expander("勝率策略模擬器", expanded=False):
            simulation = build_win_rate_strategy_simulation(pd.DataFrame(all_recommendation_rows), write_cache=True)
            summary = simulation.get("summary", {})
            sim_cols = st.columns(4)
            with sim_cols[0]:
                metric_card("原始候選", fmt_number(summary.get("original_count"), 0), "推薦名單總數", "tone-accent")
            with sim_cols[1]:
                metric_card("守門員後", fmt_number(summary.get("push_count"), 0), "可進入提醒候選", "tone-up")
            with sim_cols[2]:
                metric_card("降級 / 排除", fmt_number(summary.get("blocked_count"), 0), "只進報告或排除", "tone-warn")
            with sim_cols[3]:
                metric_card("可能錯殺", fmt_number(summary.get("possible_missed_count"), 0), "後續表現偏正但被擋", "tone-muted")
            st.caption("分族群勝率模型：記憶體、AI 伺服器、PCB / 載板、光通訊、晶圓代工、IC 設計、金融股會套用不同樣本門檻與勝率門檻。模擬器只比較策略差異，不會自動下單，也不會直接推播。")
            mode_comparison = simulation.get("mode_comparison")
            if isinstance(mode_comparison, pd.DataFrame) and not mode_comparison.empty:
                st.markdown("**三模式比較**")
                st.dataframe(
                    mode_comparison[[column for column in ["mode", "push_count", "review_count", "watch_count", "blocked_count", "note"] if column in mode_comparison.columns]],
                    width="stretch",
                    hide_index=True,
                )
            push_candidates = simulation.get("push_candidates")
            blocked_candidates = simulation.get("blocked_candidates")
            possible_missed = simulation.get("possible_missed")
            if isinstance(push_candidates, pd.DataFrame) and not push_candidates.empty:
                st.markdown("**守門員後保留**")
                keep_cols = ["stock_id", "stock_name", "price_bucket", "recommendation_type", "mode_push_set", "mode_policy_note", "group_win_rate_profile", "group_win_rate_3d_pct", "group_gate_note", "strategy_score", "gate_status", "win_rate_grade", "boost_reasons", "policy_action"]
                st.dataframe(push_candidates[[column for column in keep_cols if column in push_candidates.columns]], width="stretch", hide_index=True)
            else:
                empty_state("目前沒有通過守門員、可進入主動提醒候選的股票。")
            if isinstance(blocked_candidates, pd.DataFrame) and not blocked_candidates.empty:
                st.markdown("**被守門員降級 / 擋下**")
                block_cols = ["stock_id", "stock_name", "price_bucket", "recommendation_type", "mode_push_set", "mode_policy_note", "group_win_rate_profile", "group_win_rate_3d_pct", "group_gate_note", "simulation_label", "gate_status", "win_rate_grade", "block_reasons", "policy_action"]
                st.dataframe(blocked_candidates[[column for column in block_cols if column in blocked_candidates.columns]], width="stretch", hide_index=True)
            if isinstance(possible_missed, pd.DataFrame) and not possible_missed.empty:
                st.warning("有候選被守門員擋下，但後續 3 日表現偏正，建議列入週檢討，避免濾網過嚴。")
                missed_cols = ["stock_id", "stock_name", "mode_push_set", "mode_policy_note", "group_win_rate_profile", "return_3d_pct", "block_reasons", "policy_action"]
                st.dataframe(possible_missed[[column for column in missed_cols if column in possible_missed.columns]], width="stretch", hide_index=True)


def render_recommendation_review_section() -> None:
    section_header("推薦成效儀表板", "回看每日推薦名單後 1 / 3 / 5 個可用交易點，並依價格區間、品質、族群檢討。", "成效追蹤")
    if st.button("重建推薦成效檢討", key="rebuild_recommendation_effectiveness"):
        with st.spinner("正在依推薦快照回看 1 / 3 / 5 日表現..."):
            detail, status = build_watchlist_recommendation_effectiveness(write_cache=True)
        if status.get("status") == "empty":
            st.info(status.get("message", "尚無推薦快照可檢討。"))
        else:
            st.success(f"已重建推薦成效檢討：可評估 {status.get('evaluated_count', 0)} / {status.get('row_count', 0)} 筆。")

    detail = read_recommendation_effectiveness()
    if detail.empty:
        empty_state("尚無推薦成效快取。每日執行 recommend、pre 或 after 後會累積推薦快照，再按上方按鈕重建。")
        return

    summary = summarize_watchlist_recommendation_effectiveness(detail)
    if summary.empty:
        status_counts = detail["data_status"].astype(str).replace("", "資料不足").value_counts() if "data_status" in detail.columns else pd.Series(dtype=int)
        status_text = status_counts.index[0] if not status_counts.empty else "資料不足"
        st.info(f"已累積推薦快照 {len(detail)} 筆，但目前還沒有足夠推薦後交易資料可彙總。主要狀態：{status_text}。")
        return

    metric_cols = st.columns(4)
    evaluated_total = int(pd.to_numeric(summary["evaluated_count"], errors="coerce").fillna(0).sum())
    event_total = int(pd.to_numeric(summary["event_count"], errors="coerce").fillna(0).sum())
    best_row = summary.iloc[0].fillna("")
    with metric_cols[0]:
        metric_card("可評估樣本", f"{evaluated_total}/{event_total}", "推薦快照已回看筆數", "tone-accent")
    with metric_cols[1]:
        metric_card("目前最佳組合", f"{best_row.get('price_bucket')} / {best_row.get('recommendation_type')}", best_row.get("signal_quality", "資料不足"), "tone-up" if best_row.get("signal_quality") == "相對有效" else "tone-muted")
    with metric_cols[2]:
        metric_card("3日命中率", f"{fmt_number(best_row.get('win_rate_3d_pct'), 2)}%", "最佳組合的樣本命中率", "tone-accent")
    with metric_cols[3]:
        metric_card("品質 / 族群", f"{best_row.get('quality_label', '未分類')} / {best_row.get('theme_group', '未分類')}", best_row.get("risk_light", "未分類"), "tone-accent")

    st.dataframe(summary, width="stretch", hide_index=True)
    with st.expander("推薦成效儀表板：分維度檢討", expanded=False):
        dimension_options = ["price_bucket", "recommendation_type", "theme_group", "quality_label", "chip_signal_light", "chip_signal_label"]
        selected_dimensions = st.multiselect("分組維度", dimension_options, default=["price_bucket", "theme_group"], key="recommendation_dashboard_dimensions")
        dashboard = build_recommendation_performance_dashboard(detail, dimensions=selected_dimensions or ["price_bucket"])
        st.caption(dashboard.get("message", "尚無推薦成效資料。"))
        dashboard_rows = dashboard.get("rows")
        if isinstance(dashboard_rows, pd.DataFrame) and not dashboard_rows.empty:
            filter_cols = st.columns(4)
            filters = {}
            for col_index, column in enumerate(["price_bucket", "theme_group", "signal_quality", "chip_signal_light"]):
                if column in dashboard_rows.columns:
                    options = sorted([item for item in dashboard_rows[column].astype(str).unique().tolist() if item])
                    with filter_cols[col_index]:
                        selected = st.multiselect(column, options, default=[], key=f"recommendation_dashboard_filter_{column}")
                    if selected:
                        filters[column] = selected
            dashboard_rows = filter_recommendation_performance_rows(dashboard_rows, filters)
            review_summary = build_daily_recommendation_review_summary(dashboard_rows)
            st.markdown("**每日推薦檢討摘要**")
            st.text(review_summary.get("text", "目前沒有可用的推薦檢討摘要。"))
            charts = build_recommendation_performance_charts(dashboard_rows)
            if charts:
                chart_a, chart_b = st.columns(2)
                with chart_a:
                    st.plotly_chart(charts["win_rate"], width="stretch", key="recommendation_win_rate_chart")
                with chart_b:
                    st.plotly_chart(charts["avg_return"], width="stretch", key="recommendation_avg_return_chart")
                st.plotly_chart(charts["sample_count"], width="stretch", key="recommendation_sample_count_chart")
            theme_rankings = build_theme_recommendation_performance_rankings(dashboard_rows)
            st.markdown("**族群推薦成效排行**")
            if theme_rankings.empty:
                empty_state("目前沒有可顯示的族群推薦成效排行。")
            else:
                st.dataframe(theme_rankings, width="stretch", hide_index=True)
            st.dataframe(dashboard_rows, width="stretch", hide_index=True)
            window_label = st.radio("推薦成效時間視窗", ["近7日", "近14日", "近30日"], horizontal=True, key="recommendation_timeseries_window")
            window_days = int(window_label.replace("近", "").replace("日", ""))
            timeseries = build_recommendation_performance_timeseries(
                detail,
                dimensions=["generated_date", "theme_group"],
                window_days=window_days,
            )
            st.markdown("**推薦成效時間序列**")
            if timeseries.empty:
                empty_state("目前沒有可顯示的時間序列資料。")
            else:
                chart_data = timeseries.copy()
                if {"generated_date", "theme_group", "avg_3d_pct"}.issubset(chart_data.columns):
                    chart_data["generated_date"] = pd.to_datetime(chart_data["generated_date"], errors="coerce")
                    chart_data["avg_3d_pct"] = pd.to_numeric(chart_data["avg_3d_pct"], errors="coerce").fillna(0)
                    pivot = chart_data.pivot_table(index="generated_date", columns="theme_group", values="avg_3d_pct", aggfunc="mean").sort_index()
                    if not pivot.empty:
                        st.line_chart(pivot, height=260)
                st.dataframe(timeseries.tail(60).iloc[::-1], width="stretch", hide_index=True)
            red_suggestions = build_red_light_policy_suggestions(detail)
            st.markdown("**紅燈策略自動建議**")
            if red_suggestions.empty:
                empty_state("目前沒有足夠紅燈成效資料可提出策略建議。")
            else:
                st.dataframe(red_suggestions, width="stretch", hide_index=True)
                auto_plan = build_red_light_auto_adjustment_plan(detail)
                st.markdown("**紅燈推播與降權計畫**")
                if auto_plan.empty:
                    empty_state("目前沒有可套用的紅燈自動調整計畫。")
                else:
                    st.dataframe(auto_plan, width="stretch", hide_index=True)
                if st.button("一鍵套用紅燈策略建議", key="apply_red_light_policy_suggestions"):
                    applied = apply_red_light_policy_suggestions(red_suggestions, base_preferences=read_recommendation_preferences())
                    ok, message = save_recommendation_preferences(applied["preferences"])
                    if ok:
                        st.success(f"{message} {applied.get('message', '')}")
                        st.rerun()
                    else:
                        st.error(message)
                st.markdown("**紅燈策略回測成效**")
                red_backtest = build_red_light_policy_backtest(detail, preferences=read_recommendation_preferences())
                if red_backtest.empty:
                    empty_state("目前沒有紅燈策略可回測。")
                else:
                    st.dataframe(red_backtest, width="stretch", hide_index=True)
            st.markdown("**1 / 3 / 5 日成效比較**")
            horizon_rows = build_recommendation_horizon_comparison(
                detail,
                dimensions=["price_bucket", "theme_group", "red_light_category", "quality_label"],
            )
            if horizon_rows.empty:
                empty_state("目前沒有可比較的 1 / 3 / 5 日推薦成效。")
            else:
                st.dataframe(horizon_rows.head(80), width="stretch", hide_index=True)
        else:
            empty_state("目前沒有可顯示的分維度成效。")
    with st.expander("追價過熱檢討", expanded=False):
        preview_result = build_watchlist_buy_zone_alerts(cache=rank_cache, record_alerts=False, use_realtime=False, preference=read_recommendation_preferences())
        chase_review = build_chase_suppression_review(preview_result)
        st.text(chase_review.get("text", "目前沒有追價過熱檢討資料。"))
        rows = chase_review.get("rows", [])
        if rows:
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        else:
            empty_state("目前沒有被抑制的追價過熱提醒。")
    with st.expander("400 張大戶 × 推薦成效", expanded=False):
        crosscheck = build_major_holder_recommendation_crosscheck(detail)
        st.caption(crosscheck.get("message", "尚無 400 張大戶交叉分析。"))
        cross_rows = crosscheck.get("rows")
        if isinstance(cross_rows, pd.DataFrame) and not cross_rows.empty:
            st.dataframe(cross_rows, width="stretch", hide_index=True)
        else:
            empty_state("目前沒有足夠資料可交叉分析 400 張大戶與推薦表現。")
    red_review = summarize_red_light_recommendations()
    with st.expander("紅燈推薦檢討", expanded=False):
        st.markdown("**紅燈細分**")
        st.caption("新聞紅燈、籌碼紅燈、追價紅燈、停損紅燈會分開顯示；盤中推播預設抑制紅燈，只進報告。")
        st.caption(red_review.get("message", "尚無紅燈推薦可檢討。"))
        if red_review.get("status") == "ok":
            col_a, col_b, col_c = st.columns(3)
            top_reason = (red_review.get("top_reasons") or [{}])[0]
            top_chip = (red_review.get("top_chip_labels") or [{}])[0]
            with col_a:
                metric_card("紅燈推薦", f"{red_review.get('red_count', 0)}/{red_review.get('total_count', 0)}", "推薦快照紅燈占比", "tone-warn")
            with col_b:
                metric_card("主要紅燈原因", top_reason.get("reason", "資料不足"), f"{top_reason.get('count', 0)} 筆", "tone-warn")
            with col_c:
                metric_card("主要籌碼狀態", top_chip.get("label", "資料不足"), f"{top_chip.get('count', 0)} 筆", "tone-warn")
            st.dataframe(
                pd.DataFrame(red_review.get("top_reasons", [])),
                width="stretch",
                hide_index=True,
            )
        else:
            empty_state(red_review.get("message", "目前沒有紅燈推薦。"))
    weights = read_recommendation_weight_adjustments()
    with st.expander("個人化權重設定", expanded=False):
        component_payload = read_component_weights()
        st.markdown("**推薦分數拆解權重**")
        st.caption("調整 AI、價格、品質、籌碼、風險各自占比；系統會自動正規化為 100%。")
        template_cols = st.columns([2, 1])
        with template_cols[0]:
            component_template = st.selectbox("分數拆解模板", list(COMPONENT_WEIGHT_TEMPLATES.keys()), key="component_weight_template")
        with template_cols[1]:
            st.caption("模板會套用到推薦排序與盤中提醒。")
            if st.button("套用分數模板", key="apply_component_weight_template"):
                result = apply_component_weight_template(component_template)
                st.success(result.get("message", "分數拆解模板已套用。"))
                st.rerun()
        component_cols = st.columns(5)
        component_values = {}
        for index, key in enumerate(DEFAULT_COMPONENT_WEIGHTS.keys()):
            with component_cols[index]:
                component_values[key] = st.slider(
                    COMPONENT_LABELS.get(key, key),
                    min_value=0,
                    max_value=100,
                    value=int(float(component_payload.get("weights", {}).get(key, DEFAULT_COMPONENT_WEIGHTS[key]))),
                    step=1,
                    key=f"component_weight_{key}",
                )
        if st.button("儲存分數拆解權重", key="save_component_recommendation_weights"):
            result = save_component_weights(component_values)
            st.success(result.get("message", "推薦分數拆解權重已儲存。"))
            st.rerun()
        st.divider()
        st.caption("手動權重會優先於自動調權；範圍限制在 -20 到 +20 分，避免單一條件過度影響排序。")
        col_template, col_template_action = st.columns([2, 1])
        with col_template:
            template_name = st.selectbox("快速套用權重模板", list(WEIGHT_TEMPLATES.keys()), key="manual_weight_template")
        with col_template_action:
            st.caption("模板會寫入手動權重，可再微調。")
            if st.button("套用模板", key="apply_manual_weight_template"):
                result = apply_weight_template(template_name)
                st.success(result.get("message", f"已套用 {template_name}。"))
                st.rerun()
        col_a, col_b, col_c, col_d = st.columns([1, 1, 1, 1])
        with col_a:
            price_bucket = st.selectbox("價格區間", ["全部", "100元以下", "100元～1000元", "1000元以上"], key="manual_weight_bucket")
        with col_b:
            reco_type = st.selectbox("推薦類型", ["全部", "AI分數最高", "進入買入區"], key="manual_weight_type")
        with col_c:
            quality_label = st.selectbox("品質條件", ["全部", "量價轉強", "剛進買進區", "到價觀察", "接近停損", "追價過熱", "新聞風險未解除"], key="manual_weight_quality")
        with col_d:
            score_delta = st.number_input("調整分數", min_value=-20, max_value=20, value=0, step=1, key="manual_weight_delta")
        reason = st.text_input("調整原因", placeholder="例如：近期記憶體到價訊號雜訊偏高", key="manual_weight_reason")
        if st.button("儲存手動權重", key="save_manual_recommendation_weight"):
            save_manual_weight_adjustment(price_bucket, reco_type, quality_label, score_delta, reason)
            st.success("手動權重已儲存，下一次推薦排序會套用。")
            st.rerun()
        manual = weights.get("manual_adjustments", {}) if isinstance(weights, dict) else {}
        if manual:
            st.dataframe(pd.DataFrame([{"條件": key, **value} for key, value in manual.items()]), width="stretch", hide_index=True)
        else:
            empty_state("目前沒有手動權重設定。")

    with st.expander("族群籌碼訂閱提醒", expanded=False):
        st.caption("新增後由既有 alerts 流程檢查；只有明確執行 alerts --telegram 或排程時才推播。")
        topic = st.selectbox("訂閱族群", ["記憶體", "AI 伺服器", "PCB / 載板", "光通訊", "晶圓代工", "IC 設計", "金融", "ETF"], key="theme_chip_alert_topic")
        rule_type = st.selectbox("提醒類型", ["族群籌碼轉強", "族群籌碼轉弱"], key="theme_chip_alert_type")
        if st.button("新增族群籌碼提醒", key="add_theme_chip_alert_rule"):
            ok, message = add_alert_rule(
                {
                    "stock_id": f"THEME:{topic}",
                    "stock_name": topic,
                    "rule_type": rule_type,
                    "target_value": "",
                    "note": "由觀察名單頁新增的族群籌碼訂閱。",
                }
            )
            (st.success if ok else st.error)(message)
        rules = read_alert_rules()
        theme_rules = rules[rules["rule_key"].astype(str).isin(["theme_chip_green", "theme_chip_red"])] if not rules.empty else pd.DataFrame()
        if theme_rules.empty:
            empty_state("目前沒有族群籌碼訂閱規則。")
        else:
            st.dataframe(theme_rules.tail(20).iloc[::-1], width="stretch", hide_index=True)
        st.markdown("**族群籌碼提醒成效檢討**")
        theme_effectiveness = summarize_theme_chip_alert_effectiveness(alerts=read_alert_effectiveness())
        if theme_effectiveness.empty:
            empty_state("目前沒有足夠的族群籌碼提醒與族群回測資料。")
        else:
            st.dataframe(theme_effectiveness, width="stretch", hide_index=True)

    trade_review = build_recommendation_trade_review()
    with st.expander("推薦與實際交易檢討", expanded=False):
        st.caption(trade_review.get("message", "推薦交易檢討資料不足。"))
        rows = trade_review.get("rows")
        if isinstance(rows, pd.DataFrame) and not rows.empty:
            status_counts = rows["followup_status"].astype(str).replace("", "未進場").value_counts() if "followup_status" in rows.columns else pd.Series(dtype=int)
            col_a, col_b, col_c = st.columns(3)
            with col_a:
                metric_card("推薦後進場", f"{trade_review.get('matched_count', 0)}/{len(rows)}", "交易紀錄串接", "tone-accent")
            with col_b:
                metric_card("達停利", fmt_number(status_counts.get("達停利", 0), 0), "推薦命中後追蹤", "tone-up")
            with col_c:
                metric_card("跌破停損", fmt_number(status_counts.get("跌破停損", 0), 0), "需檢討的訊號", "tone-down")
            st.dataframe(rows.tail(80).iloc[::-1], width="stretch", hide_index=True)
        else:
            empty_state("目前沒有足夠推薦或交易紀錄可串接。")
    with st.expander("推薦明細回看", expanded=False):
        st.dataframe(detail.tail(80).iloc[::-1], width="stretch", hide_index=True)

section_header("觀察名單操作", "可直接在這裡新增、修改或刪除 watchlist.csv。", "CSV 管理")
tab_add, tab_edit, tab_delete = st.tabs(["新增觀察股", "修改觀察股", "刪除觀察股"])

with tab_add:
    with st.form("add_watch_form"):
        col1, col2, col3 = st.columns(3)
        with col1:
            new_stock_query = st.text_input("股票代號或名稱", placeholder="例如：2330 或 台積電")
        with col2:
            new_theme = st.text_input("主題", placeholder="例如：半導體")
        with col3:
            new_note = st.text_area("備註", placeholder="例如：權值股觀察")
        add_submitted = st.form_submit_button("新增 / 更新觀察股")

    if add_submitted:
        stock = resolve_watch_stock_input(new_stock_query)
        if not stock.get("ok"):
            st.error(stock.get("message", "找不到這檔股票，請確認代號或名稱，或先更新股票主檔。"))
        else:
            result = save_watch_stock_record(watchlist_path, stock, new_theme, new_note)
            if result.get("ok"):
                st.success(result.get("message", f"已新增或更新 {stock['stock_id']} {stock['stock_name']}。"))
                st.rerun()
            else:
                st.error(result.get("message", "儲存失敗，請確認 watchlist.csv 沒有被 Excel 或其他程式鎖住。"))

with tab_edit:
    if watchlist.empty:
        empty_state("目前沒有可修改的觀察股，請先新增一筆。")
    else:
        options = [f"{row.stock_id} {row.stock_name}" for row in watchlist.itertuples()]
        selected = st.selectbox("選擇要修改的觀察股", options, key="edit_watch_select")
        selected_id = selected.split(" ", 1)[0]
        current = watchlist.loc[watchlist["stock_id"].astype(str) == selected_id].iloc[0]

        with st.form("edit_watch_form"):
            col1, col2, col3 = st.columns(3)
            with col1:
                edit_stock_query = st.text_input("股票代號或名稱", value=f"{current.get('stock_id', '')} {current.get('stock_name', '')}".strip())
            with col2:
                edit_theme = st.text_input("主題", value=str(current.get("theme", "")))
            with col3:
                edit_note = st.text_area("備註", value=str(current.get("note", "")))
            edit_submitted = st.form_submit_button("儲存修改")

        if edit_submitted:
            stock = resolve_watch_stock_input(edit_stock_query)
            if not stock.get("ok"):
                st.error(stock.get("message", "找不到這檔股票，請確認代號或名稱，或先更新股票主檔。"))
            else:
                if stock["stock_id"] != selected_id:
                    delete_csv_row(watchlist_path, "stock_id", selected_id)
                result = save_watch_stock_record(watchlist_path, stock, edit_theme, edit_note)
                if result.get("ok"):
                    st.success(result.get("message", f"已更新 {stock['stock_id']} {stock['stock_name']}。"))
                    st.rerun()
                else:
                    st.error(result.get("message", "儲存失敗，請確認 watchlist.csv 沒有被鎖住。"))

with tab_delete:
    if watchlist.empty:
        empty_state("目前沒有可刪除的觀察股。")
    else:
        options = [f"{row.stock_id} {row.stock_name}" for row in watchlist.itertuples()]
        selected = st.selectbox("選擇要刪除的觀察股", options, key="delete_watch_select")
        selected_id = selected.split(" ", 1)[0]
        confirm = st.checkbox(f"我確認要刪除 {selected}", key="delete_watch_confirm")
        if st.button("刪除觀察股", disabled=not confirm, type="primary"):
            if delete_csv_row(watchlist_path, "stock_id", selected_id):
                st.success("已刪除觀察股。")
                st.rerun()
            else:
                st.error("刪除失敗，請確認 watchlist.csv 沒有被鎖住。")

with st.expander("每日推薦名單", expanded=False):
    render_recommendation_section()

with st.expander("推薦成效檢討", expanded=False):
    render_recommendation_review_section()

if watchlist.empty:
    section_header("觀察總覽", "目前還沒有觀察名單。")
    empty_state("請先在上方新增觀察股；補齊觀察資料後，每日推薦名單會依買進區間與 AI 分數產生。")
    st.stop()

updated_at = "尚未更新"
try:
    updated_at = pd.to_datetime(Path(watchlist_path).stat().st_mtime, unit="s").strftime("%Y-%m-%d %H:%M")
except Exception:
    pass

section_header("觀察總覽", "這裡是未買進候選清單；先看買進區間與等待條件，不主動追價。")
quick_rows = []
for _, item in watchlist.iterrows():
    stock_id = normalize_stock_id(item.get("stock_id", ""))
    stock_name = item.get("stock_name", stock_id)
    if stock_id and not is_savings_asset(stock_id, stock_name):
        quick_rows.append({"stock_id": stock_id, "stock_name": stock_name, "theme": item.get("theme", ""), "note": item.get("note", "")})

cols = st.columns(4)
with cols[0]:
    metric_card("觀察檔數", str(len(quick_rows)), "目前觀察股票", "tone-accent")
with cols[1]:
    metric_card("補齊狀態", cache_status.get("status", "待更新"), cache_status.get("message", "按下按鈕才重算技術分"), "tone-accent" if cache_status.get("is_complete") else "tone-warn")
with cols[2]:
    metric_card("資料時間", updated_at, "watchlist.csv", "tone-accent")
with cols[3]:
    if st.button("補齊觀察資料", type="primary", width="stretch"):
        with st.spinner("正在補齊觀察資料、買進區間、輪動與風險報酬比..."):
            rank_cache = refresh_watchlist_rank_cache(watchlist)
        st.rerun()

if not cache_status.get("is_complete"):
    st.info(f"觀察名單資料需補齊：{cache_status.get('message', '')}")

if rank_cache.empty:
    section_header("觀察清單", "輕量模式不重算技術分，因此開頁會比較快。")
    card_cols = st.columns(2)
    for index, row in enumerate(quick_rows, start=1):
        with card_cols[(index - 1) % 2]:
            render_record_card(
                f"#{index} {row.get('stock_name')} {row.get('stock_id')}",
                row.get("theme", "本機觀察"),
                {"備註": row.get("note", ""), "狀態": "尚未補齊", "下一步": "需要買進區間、等待條件與排序時，按「補齊觀察資料」。"},
                badges=["快取摘要"],
                score="待更新",
                score_tone="tone-muted",
            )
            go_to_stock_analysis_button(row.get("stock_id"), row.get("stock_name"), key=f"quick_watch_go_{row.get('stock_id')}_{index}")
    st.stop()

rows = rank_cache.fillna("").to_dict("records")

valid_rows = [row for row in rows if not str(row.get("error", "")).strip()]
quality_warning_rows = [
    row for row in valid_rows
    if str(row.get("data_health_status", "")).strip() not in {"", "可判讀", "資料可用", "備援資料"}
]
buy_watch_rows = [row for row in valid_rows if "優先" in str(row.get("watch_status", ""))]
wait_rows = [
    row for row in valid_rows
    if "離買點" in str(row.get("watch_missing", "")) or "過熱" in str(row.get("watch_missing", ""))
]
actionable_rows = [
    row for row in valid_rows
    if str(row.get("buy_readiness_status", "")) == "可列入買進準備"
    and "偏空" not in str(row.get("chip_status", ""))
]
pullback_rows = [row for row in valid_rows if str(row.get("buy_readiness_status", "")) == "等待回測"]
observe_rows = [row for row in valid_rows if str(row.get("buy_readiness_status", "")) == "只觀察不追價"]
blocked_rows = [row for row in valid_rows if str(row.get("buy_readiness_status", "")) == "風控不適合"]

section_header("每日任務台", "先處理資料補齊，再複查可行動候選與等待回測名單。")
task_cols = st.columns(3)
for index, task in enumerate(daily_tasks or [{"title": "今日無優先任務", "status": "正常", "reason": "觀察資料目前可判讀。", "next_step": "照既定買進區與等待條件追蹤。"}], start=1):
    with task_cols[(index - 1) % 3]:
        render_record_card(
            task.get("title", f"任務 {index}"),
            task.get("status", ""),
            {
                "原因": task.get("reason", ""),
                "下一步": task.get("next_step", ""),
            },
            badges=[task.get("status", "")],
            score=task.get("status", ""),
            score_tone="tone-warn" if "需" in str(task.get("status", "")) or "尚未" in str(task.get("status", "")) else "tone-accent",
        )

section_header("觀察排行結果", "這裡是手動更新後的技術分、買進區間、輪動與不能買原因。")
cols = st.columns(4)
with cols[0]:
    metric_card("觀察檔數", str(len(rows)), "目前觀察股票", "tone-accent")
with cols[1]:
    metric_card("可行動候選", str(len(actionable_rows)), "需回個股頁複查", "tone-up" if actionable_rows else "tone-muted")
with cols[2]:
    metric_card("等待回測", str(len(pullback_rows)), "不追價，只等價格", "tone-accent" if pullback_rows else "tone-muted")
with cols[3]:
    cache_time = str(valid_rows[0].get("refreshed_at", ""))[:16] if valid_rows else updated_at
    metric_card("排行快取", cache_time or "尚未更新", "watchlist_rank_cache.csv", "tone-accent")
if quality_warning_rows:
    names = "、".join(f"{row.get('stock_name')} {row.get('stock_id')}" for row in quality_warning_rows[:5])
    st.warning(f"資料品質提醒：{len(quality_warning_rows)} 檔觀察股有資料品質提醒，請複查後再判斷。{names}")

section_header("買進決策漏斗", "資料新鮮度 → 產業輪動 → 技術結構 → 買進區間 → 籌碼 → 過熱風險 → 最終狀態。")
funnel_cols = st.columns(4)
funnel_items = [
    ("可行動", actionable_rows, "回個股頁複查量價與防守價", "tone-up"),
    ("等待回測", pullback_rows, "只等價格回到買進區", "tone-accent"),
    ("只觀察", observe_rows, "條件未同步，不追價", "tone-muted"),
    ("排除/風控", blocked_rows, "籌碼偏空或過熱先排除", "tone-warn"),
]
for index, (label, bucket_rows, note, tone) in enumerate(funnel_items):
    with funnel_cols[index]:
        metric_card(label, str(len(bucket_rows)), note, tone)

section_header("細產業資金輪動", "先看觀察名單所在產業類股是否有法人流入；資金流入不是買進理由，仍要確認買進區與買進後防守。")
if rotation_rows.empty:
    empty_state("目前沒有足夠籌碼資料可產生產業輪動；請先更新籌碼快取。")
else:
    rotation_cols = st.columns(3)
    for index, row in enumerate(rotation_rows.head(6).to_dict("records"), start=1):
        status = str(row.get("rotation_status", "資料不足"))
        tone = "tone-up" if status in {"法人同步流入", "投信主導", "外資回補"} else "tone-warn" if status == "資金流出" else "tone-accent"
        with rotation_cols[(index - 1) % 3]:
            render_record_card(
                f"#{index} {row.get('sub_industry') or row.get('industry', '未分類')}",
                status,
                {
                    "大產業 / 題材": f"{row.get('industry', '未分類')} / {row.get('theme_group', '未分類')}",
                    "輪動分": fmt_number(row.get("rotation_score"), 0),
                    "三大法人": fmt_number(row.get("institutional_net"), 0),
                    "外資 / 投信": f"{fmt_number(row.get('foreign_net'), 0)} / {fmt_number(row.get('trust_net'), 0)}",
                    "觀察命中": f"{row.get('watch_count', 0)} 檔",
                    "代表股": row.get("top_stocks", "資料不足"),
                    "提醒": row.get("risk_note", ""),
                },
                badges=[status, row.get("theme_group", "未分類")],
                score=fmt_number(row.get("rotation_score"), 0),
                score_tone=tone,
            )

section_header("今日可行動候選", "快篩但嚴控：只看接近買進區、籌碼不偏空且不過熱的未買進候選。")
if not actionable_rows:
    empty_state("目前沒有完全符合買進準備條件的候選；請看下方不能買原因與等待回測名單。")
else:
    action_cols = st.columns(2)
    for index, row in enumerate(actionable_rows[:6], start=1):
        with action_cols[(index - 1) % 2]:
            render_record_card(
                f"#{index} {row.get('stock_name')} {row.get('stock_id')}",
                row.get("buy_readiness_status", ""),
                {
                    "準備度": fmt_number(row.get("readiness_score"), 0),
                    "買進區間": row.get("buy_price_zone", "資料不足"),
                    "風險報酬": f"{row.get('reward_risk_status', '資料不足')}｜R/R {row.get('risk_reward_ratio', '')}",
                    "通過": row.get("passed_checks", ""),
                    "不能買原因": row.get("avoid_reason") or row.get("failed_checks", ""),
                    "等待條件": row.get("entry_trigger") or row.get("next_step", ""),
                    "研究檢查": row.get("research_checklist", "資料不足"),
                    "角色摘要": row.get("research_role_summary", "資料不足"),
                    "買進後防守": row.get("buy_after_defense", "買進後才設定防守價"),
                    "輪動": row.get("rotation_status", "資料不足"),
                },
                badges=[row.get("buy_readiness_status", ""), row.get("rotation_status", "")],
                score=fmt_number(row.get("readiness_score"), 0),
                score_tone="tone-accent",
            )
            go_to_stock_analysis_button(row.get("stock_id"), row.get("stock_name"), key=f"action_watch_go_{row.get('stock_id')}_{index}")

section_header("觀察名單排行", "依技術分、月營收、籌碼、買進區間、輪動與過熱風險排序；不使用新聞好壞分數。")
ranked_rows = sorted(valid_rows, key=lambda item: item.get("rank_score", item.get("total_score", 0)), reverse=True)
if ranked_rows:
    card_cols = st.columns(2)
    for index, row in enumerate(ranked_rows, start=1):
        with card_cols[(index - 1) % 2]:
            render_record_card(
                f"#{index} {row.get('stock_name')} {row.get('stock_id')}",
                row.get("watch_status", ""),
                {
                    "現價": fmt_number(row.get("close"), 2),
                    "排序分": fmt_number(row.get("rank_score"), 0),
                    "技術分": fmt_number(row.get("technical_score"), 0),
                    "買進區間": row.get("buy_price_zone", "資料不足"),
                    "積極 / 穩健": f"{row.get('aggressive_buy_zone', '資料不足')} / {row.get('stable_buy_zone', '資料不足')}",
                    "離買進區": f"{row.get('buy_distance_pct')}%" if str(row.get("buy_distance_pct", "")).strip() else "資料不足",
                    "買進準備": row.get("buy_readiness_status", "尚未更新準備度"),
                    "輪動族群": row.get("rotation_status", "資料不足"),
                    "風險報酬": f"{row.get('reward_risk_status', '資料不足')}｜R/R {row.get('risk_reward_ratio', '')}",
                    "決策漏斗": row.get("decision_funnel_status", "尚未補齊"),
                    "研究檢查": row.get("research_checklist", "資料不足"),
                    "角色摘要": row.get("research_role_summary", "資料不足"),
                    "不能買原因": row.get("avoid_reason") or row.get("failed_checks", row.get("watch_missing", "")),
                    "等待條件": row.get("entry_trigger") or row.get("next_step", row.get("watch_reason", "")),
                    "追蹤期限": str(row.get("candidate_expires_at", "資料不足"))[:10],
                },
                badges=[row.get("watch_status", ""), row.get("buy_readiness_status", ""), row.get("rotation_status", "")],
                score=fmt_number(row.get("readiness_score") or row.get("rank_score"), 0),
                score_tone="tone-warn" if "不適合" in str(row.get("buy_readiness_status", "")) or "暫緩" in str(row.get("watch_status", "")) else "tone-accent",
            )
            go_to_stock_analysis_button(row.get("stock_id"), row.get("stock_name"), key=f"watch_go_{row.get('stock_id')}_{index}")

with st.expander("後台管理：觀察決策紀錄", expanded=False):
    decision_log = read_watchlist_decision_log()
    if decision_log.empty:
        empty_state("尚未建立觀察決策紀錄。按「補齊觀察資料」後會自動留下最近 500 筆狀態。")
    else:
        st.dataframe(decision_log.tail(80).iloc[::-1], width="stretch", hide_index=True)

error_rows = [row for row in rows if str(row.get("error", "")).strip()]
if error_rows:
    section_header("資料不足", "以下股票暫時抓不到行情，頁面會保留可用狀態。")
    for index, row in enumerate(error_rows, start=1):
        render_record_card(
            f"{row.get('stock_name')} {row.get('stock_id')}",
            row.get("theme", ""),
            {"狀態": "資料不足", "原因": row.get("error", "")},
            badges=["資料不足"],
            score="--",
            score_tone="tone-warn",
        )
