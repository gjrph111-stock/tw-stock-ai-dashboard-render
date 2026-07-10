from __future__ import annotations

from typing import Any

import pandas as pd

from modules.decision_center import refresh_watchlist_rank_cache
from modules.major_holder_data import refresh_tdcc_major_holder_history_for_stocks, select_priority_major_holder_targets
from modules.recommendation_weighting import build_recommendation_weight_adjustments
from modules.stock_master import read_stock_master
from modules.watchlist_recommendation_effectiveness import build_watchlist_recommendation_effectiveness
from modules.watchlist_recommendation_export import export_daily_recommendations


def rebuild_watchlist_recommendation_bundle(
    watchlist: pd.DataFrame | None = None,
    *,
    backfill_major_holders: bool = False,
    major_holder_limit: int = 8,
    major_holder_stale_days: int = 7,
) -> dict[str, Any]:
    """一鍵重建觀察排行、推薦成效、調權與推薦檢討報告。"""

    result: dict[str, Any] = {
        "status": "ok",
        "steps": [],
        "rank_count": 0,
        "major_holder_backfill_count": 0,
        "effectiveness_count": 0,
        "adjustment_count": 0,
        "exported_count": 0,
    }
    try:
        rank_cache = refresh_watchlist_rank_cache(watchlist)
        result["rank_count"] = int(len(rank_cache)) if isinstance(rank_cache, pd.DataFrame) else 0
        result["steps"].append({"name": "補齊觀察資料", "status": "ok", "count": result["rank_count"]})
    except Exception as exc:
        result["status"] = "partial"
        result["steps"].append({"name": "補齊觀察資料", "status": "failed", "message": type(exc).__name__})
        rank_cache = pd.DataFrame()

    if backfill_major_holders:
        try:
            stock_master = read_stock_master(auto_refresh=False)
            recommendations = rank_cache.to_dict("records") if isinstance(rank_cache, pd.DataFrame) and not rank_cache.empty else []
            targets = select_priority_major_holder_targets(
                stock_master,
                watchlist=watchlist,
                recommendations=recommendations,
                limit=major_holder_limit,
                stale_days=major_holder_stale_days,
            )
            stock_ids = [str(item.get("stock_id", "")).strip() for item in targets if str(item.get("stock_id", "")).strip()]
            stock_names = {str(item.get("stock_id", "")): str(item.get("stock_name", "")) for item in targets}
            if stock_ids:
                _, holder_status = refresh_tdcc_major_holder_history_for_stocks(
                    stock_ids,
                    stock_names=stock_names,
                    write_cache=True,
                    sleep_seconds=0.2,
                )
                result["major_holder_backfill_count"] = int(holder_status.get("updated_count", 0))
                result["steps"].append(
                    {
                        "name": "優先補 400 張大戶",
                        "status": holder_status.get("status", "ok"),
                        "count": result["major_holder_backfill_count"],
                    }
                )
            else:
                result["steps"].append({"name": "優先補 400 張大戶", "status": "empty", "count": 0, "message": "沒有需要優先補資料的股票。"})
        except Exception as exc:
            result["status"] = "partial"
            result["steps"].append({"name": "優先補 400 張大戶", "status": "failed", "message": type(exc).__name__})

    try:
        detail, status = build_watchlist_recommendation_effectiveness(write_cache=True)
        result["effectiveness_count"] = int(len(detail)) if isinstance(detail, pd.DataFrame) else 0
        result["steps"].append({"name": "重建推薦成效", "status": status.get("status", "ok"), "count": result["effectiveness_count"]})
    except Exception as exc:
        result["status"] = "partial"
        result["steps"].append({"name": "重建推薦成效", "status": "failed", "message": type(exc).__name__})

    try:
        weights = build_recommendation_weight_adjustments(write_cache=True)
        adjustments = weights.get("adjustments", {}) if isinstance(weights, dict) else {}
        result["adjustment_count"] = int(len(adjustments))
        result["steps"].append({"name": "重建推薦調權", "status": weights.get("status", "ok"), "count": result["adjustment_count"]})
    except Exception as exc:
        result["status"] = "partial"
        result["steps"].append({"name": "重建推薦調權", "status": "failed", "message": type(exc).__name__})

    try:
        export_result = export_daily_recommendations()
        result["exported_count"] = int(export_result.get("exported_count", 0))
        result["latest_review_markdown_path"] = export_result.get("latest_review_markdown_path", "")
        result["steps"].append({"name": "匯出推薦檢討", "status": export_result.get("status", "ok"), "count": result["exported_count"]})
    except Exception as exc:
        result["status"] = "partial"
        result["steps"].append({"name": "匯出推薦檢討", "status": "failed", "message": type(exc).__name__})

    if result["status"] == "ok":
        result["message"] = "觀察名單推薦已一鍵重建完成。"
    else:
        result["message"] = "觀察名單推薦部分重建完成，請查看失敗步驟。"
    return result
