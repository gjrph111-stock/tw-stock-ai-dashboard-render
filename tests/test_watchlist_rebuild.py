import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WatchlistRebuildTests(unittest.TestCase):
    def test_rebuild_watchlist_recommendation_bundle_runs_steps_in_order(self):
        from modules.watchlist_rebuild import rebuild_watchlist_recommendation_bundle

        watchlist = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電"}])
        with patch("modules.watchlist_rebuild.refresh_watchlist_rank_cache") as mocked_rank, patch(
            "modules.watchlist_rebuild.build_watchlist_recommendation_effectiveness"
        ) as mocked_effectiveness, patch(
            "modules.watchlist_rebuild.build_recommendation_weight_adjustments"
        ) as mocked_weights, patch(
            "modules.watchlist_rebuild.export_daily_recommendations"
        ) as mocked_export:
            mocked_rank.return_value = pd.DataFrame([{"stock_id": "2330", "readiness_score": 90}])
            mocked_effectiveness.return_value = (pd.DataFrame([{"stock_id": "2330"}]), {"status": "ok", "evaluated_count": 1})
            mocked_weights.return_value = {"status": "ok", "adjustments": {"k": {"score_adjustment": 1}}}
            mocked_export.return_value = {"status": "ok", "exported_count": 1}

            result = rebuild_watchlist_recommendation_bundle(watchlist)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["rank_count"], 1)
        self.assertEqual(result["effectiveness_count"], 1)
        self.assertEqual(result["adjustment_count"], 1)
        self.assertEqual(result["exported_count"], 1)
        mocked_rank.assert_called_once()
        mocked_effectiveness.assert_called_once()
        mocked_weights.assert_called_once()
        mocked_export.assert_called_once()

    def test_rebuild_watchlist_recommendation_bundle_can_backfill_major_holders_first(self):
        from modules.watchlist_rebuild import rebuild_watchlist_recommendation_bundle

        watchlist = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電"}])
        with patch("modules.watchlist_rebuild.refresh_watchlist_rank_cache") as mocked_rank, patch(
            "modules.watchlist_rebuild.select_priority_major_holder_targets"
        ) as mocked_select_targets, patch(
            "modules.watchlist_rebuild.refresh_tdcc_major_holder_history_for_stocks"
        ) as mocked_backfill, patch(
            "modules.watchlist_rebuild.build_watchlist_recommendation_effectiveness"
        ) as mocked_effectiveness, patch(
            "modules.watchlist_rebuild.build_recommendation_weight_adjustments"
        ) as mocked_weights, patch(
            "modules.watchlist_rebuild.export_daily_recommendations"
        ) as mocked_export:
            mocked_rank.return_value = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "adjusted_score": 90}])
            mocked_select_targets.return_value = [{"stock_id": "2330", "stock_name": "台積電"}]
            mocked_backfill.return_value = (pd.DataFrame([{"stock_id": "2330"}]), {"status": "ok", "updated_count": 1})
            mocked_effectiveness.return_value = (pd.DataFrame([{"stock_id": "2330"}]), {"status": "ok"})
            mocked_weights.return_value = {"status": "ok", "adjustments": {}}
            mocked_export.return_value = {"status": "ok", "exported_count": 1}

            result = rebuild_watchlist_recommendation_bundle(
                watchlist,
                backfill_major_holders=True,
                major_holder_limit=3,
                major_holder_stale_days=14,
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["major_holder_backfill_count"], 1)
        self.assertIn("優先補 400 張大戶", [step["name"] for step in result["steps"]])
        mocked_select_targets.assert_called_once()
        self.assertEqual(mocked_select_targets.call_args.kwargs["stale_days"], 14)
        mocked_backfill.assert_called_once()


if __name__ == "__main__":
    unittest.main()
