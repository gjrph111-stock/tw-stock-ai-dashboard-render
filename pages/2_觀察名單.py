import pandas as pd
import streamlit as st
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from modules.asset_classifier import classify_asset, is_savings_asset
from modules.chip_data import build_capital_rotation_rows, read_chip_cache
from modules.csv_manager import delete_csv_row, normalize_stock_id, upsert_csv_row
from modules.data_loader import get_data_path, read_csv_safe
from modules.decision_center import build_watchlist_daily_tasks, inspect_watchlist_cache_completeness, read_watchlist_decision_log, read_watchlist_rank_cache, refresh_watchlist_rank_cache
from modules.stock_analyzer import analyze_single_stock
from modules.stock_master import lookup_stock, read_stock_master
from modules.ui_components import apply_theme, empty_state, fmt_number, go_to_stock_analysis_button, metric_card, render_record_card, render_hero, render_top_nav, section_header
from modules.watchlist_ranker import build_buy_price_zone, rank_watchlist_stock
try:
    from stock_bot.watchlist_recommender import build_recommendation_buckets
except ModuleNotFoundError:
    def build_recommendation_buckets(limit: int = 3) -> dict:
        return {
            "status": "missing_dependency",
            "data_date": "資料不足",
            "buckets": {},
            "message": "線上版未包含 stock_bot 推薦模組，請以觀察排行快取為主。",
        }


st.set_page_config(page_title="觀察名單", layout="wide")
apply_theme()
render_top_nav("觀察名單")
render_hero("觀察名單", "未買進候選清單：把題材與輪動候選轉成買進價格區間、等待條件與不能追價原因。", "Buy candidate radar")

watchlist_path = get_data_path("watchlist.csv")
watchlist = read_csv_safe(watchlist_path)
rank_cache = read_watchlist_rank_cache()
neutral_scores = pd.DataFrame()

expected_columns = ["stock_id", "stock_name", "theme", "note"]
for column in expected_columns:
    if column not in watchlist.columns:
        watchlist[column] = ""
watchlist = watchlist[expected_columns].fillna("")
rotation_rows = build_capital_rotation_rows(read_chip_cache(), read_stock_master(auto_refresh=False), watchlist=watchlist)
cache_status = inspect_watchlist_cache_completeness(watchlist, rank_cache)
daily_tasks = build_watchlist_daily_tasks(watchlist, rank_cache, cache_status)


def resolve_watch_stock(query: str) -> dict[str, str] | None:
    clean_query = str(query or "").strip()
    found = lookup_stock(clean_query)
    if not found and " " in clean_query:
        parts = [part.strip() for part in clean_query.split(" ") if part.strip()]
        for part in parts:
            found = lookup_stock(part)
            if found:
                break
    if not found:
        return None
    stock_id = normalize_stock_id(found.get("stock_id", ""))
    stock_name = str(found.get("stock_name", "")).strip() or stock_id
    if not stock_id:
        return None
    return {
        "stock_id": stock_id,
        "stock_name": stock_name,
        "market": str(found.get("market", "")).strip(),
        "industry": str(found.get("industry", "")).strip(),
    }


def save_watch_stock(stock: dict[str, str], theme: str, note: str) -> bool:
    return upsert_csv_row(
        watchlist_path,
        "stock_id",
        stock["stock_id"],
        {
            "stock_id": stock["stock_id"],
            "stock_name": stock["stock_name"],
            "theme": theme.strip(),
            "note": note.strip(),
        },
    )


def _gap_pct(close, stop) -> str:
    try:
        close_value = float(close)
        stop_value = float(stop)
    except Exception:
        return "資料不足"
    if close_value <= 0 or stop_value <= 0:
        return "資料不足"
    return f"{(close_value - stop_value) / close_value * 100:.2f}%"


def _recommendation_technical_fields(row: dict) -> dict[str, str]:
    try:
        result = analyze_single_stock(row.get("code", ""), row.get("name", ""), neutral_scores, period="3mo")
    except Exception as exc:
        return {"技術確認": f"資料不足：{str(exc).splitlines()[0]}"}
    if "error" in result:
        return {"技術確認": "資料不足", "缺口": result.get("error", "")}
    zone = build_buy_price_zone(result)
    return {
        "技術分": fmt_number(result.get("technical_score"), 0),
        "總分": fmt_number(result.get("total_score"), 0),
        "操作閘門": result.get("action_gate", "資料不足"),
        "買進區間": zone.get("preferred_buy_zone", "資料不足"),
        "等待條件": zone.get("entry_trigger", "等待量價確認"),
    }


def render_recommendation_section() -> None:
    section_header("系統推薦名單", "依本機市場快取分成 100 以下、100~1000、1000 以上；電子半導體相關優先。", "不是買進建議")
    recommendation = build_recommendation_buckets(limit=3)
    if recommendation.get("status") != "ok":
        empty_state("推薦名單資料不足，請先執行 refresh 更新本機市場快取。")
        return

    for bucket, rows in (recommendation.get("buckets") or {}).items():
        st.markdown(f"#### {bucket}")
        if not rows:
            empty_state("這個區間暫無符合條件的電子半導體候選。")
            continue
        cols = st.columns(3)
        for index, row in enumerate(rows[:3]):
            with cols[index % 3]:
                technical_fields = _recommendation_technical_fields(row)
                render_record_card(
                    f"{row.get('name')} {row.get('code')}",
                    f"資料日：{row.get('data_date', '資料不足')}",
                    {
                        "收盤價": fmt_number(row.get("close"), 2),
                        "成交金額": f"{float(row.get('amount', 0) or 0) / 100_000_000:.1f} 億",
                        **technical_fields,
                        "推薦理由": row.get("reason", "系統推薦候選"),
                    },
                    badges=["系統推薦", bucket],
                    score=fmt_number(row.get("score"), 0),
                    score_tone="tone-accent",
                )
                if st.button("加入觀察名單", key=f"add_reco_{bucket}_{row.get('code')}", width="stretch"):
                    stock = {"stock_id": row["code"], "stock_name": row["name"]}
                    if save_watch_stock(stock, "系統推薦", row.get("reason", "系統推薦候選")):
                        st.success(f"已加入 {row['code']} {row['name']}。")
                        st.rerun()
                    st.error("加入失敗，請確認 watchlist.csv 沒有被 Excel 或其他程式鎖住。")
                go_to_stock_analysis_button(row.get("code"), row.get("name"), key=f"go_reco_{bucket}_{row.get('code')}")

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
        stock = resolve_watch_stock(new_stock_query)
        if not stock:
            st.error("找不到這檔股票，請確認代號或名稱，或先更新股票主檔。")
        elif classify_asset(stock["stock_id"], stock["stock_name"]).get("is_savings"):
            st.error("這檔已歸類為 ETF / 金融等儲蓄資產，不納入操作觀察名單。")
        else:
            ok = save_watch_stock(stock, new_theme, new_note)
            if ok:
                st.success(f"已新增或更新 {stock['stock_id']} {stock['stock_name']}。")
                st.rerun()
            else:
                st.error("儲存失敗，請確認 watchlist.csv 沒有被 Excel 或其他程式鎖住。")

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
            stock = resolve_watch_stock(edit_stock_query)
            if not stock:
                st.error("找不到這檔股票，請確認代號或名稱，或先更新股票主檔。")
            elif classify_asset(stock["stock_id"], stock["stock_name"]).get("is_savings"):
                st.error("這檔已歸類為 ETF / 金融等儲蓄資產，不納入操作觀察名單。")
            else:
                if stock["stock_id"] != selected_id:
                    delete_csv_row(watchlist_path, "stock_id", selected_id)
                ok = save_watch_stock(stock, edit_theme, edit_note)
                if ok:
                    st.success(f"已更新 {stock['stock_id']} {stock['stock_name']}。")
                    st.rerun()
                else:
                    st.error("儲存失敗，請確認 watchlist.csv 沒有被鎖住。")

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

with st.expander("後台管理：系統推薦名單", expanded=False):
    if st.button("更新系統推薦名單", width="stretch"):
        st.session_state["watchlist_show_recommendations"] = True
    if st.session_state.get("watchlist_show_recommendations"):
        render_recommendation_section()
    else:
        empty_state("系統推薦會讀取市場快取並做技術確認，預設收合以加快頁面載入。")

if watchlist.empty:
    section_header("觀察總覽", "目前還沒有觀察名單。")
    empty_state("請先在上方新增觀察股，或從系統推薦名單加入候選股。新增後可手動更新排行與買進價格區間。")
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

section_header("資金輪動", "先看觀察名單所在產業是否有法人流入；資金流入不是買進理由，仍要確認買進區與買進後防守。")
if rotation_rows.empty:
    empty_state("目前沒有足夠籌碼資料可產生產業輪動；請先更新籌碼快取。")
else:
    rotation_cols = st.columns(3)
    for index, row in enumerate(rotation_rows.head(6).to_dict("records"), start=1):
        status = str(row.get("rotation_status", "資料不足"))
        tone = "tone-up" if status in {"法人同步流入", "投信主導", "外資回補"} else "tone-warn" if status == "資金流出" else "tone-accent"
        with rotation_cols[(index - 1) % 3]:
            render_record_card(
                f"#{index} {row.get('industry', '未分類')}",
                status,
                {
                    "輪動分": fmt_number(row.get("rotation_score"), 0),
                    "三大法人": fmt_number(row.get("institutional_net"), 0),
                    "外資 / 投信": f"{fmt_number(row.get('foreign_net'), 0)} / {fmt_number(row.get('trust_net'), 0)}",
                    "觀察命中": f"{row.get('watch_count', 0)} 檔",
                    "代表股": row.get("top_stocks", "資料不足"),
                    "提醒": row.get("risk_note", ""),
                },
                badges=[status],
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
