import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecommendationPreferenceTests(unittest.TestCase):
    def test_default_preferences_are_stable_mode(self):
        from modules.recommendation_preferences import default_recommendation_preferences, normalize_recommendation_preferences

        prefs = normalize_recommendation_preferences({})
        defaults = default_recommendation_preferences()

        self.assertEqual(prefs["mode"], "穩健")
        self.assertEqual(prefs["min_ai_score"], defaults["min_ai_score"])
        self.assertIn("量價轉強", prefs["allowed_quality_labels"])
        self.assertEqual(prefs["red_light_intraday_policy"], "report_only")

    def test_save_and_read_preferences_normalizes_invalid_values(self):
        from modules.recommendation_preferences import read_recommendation_preferences, save_recommendation_preferences

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recommendation_preferences.json"
            ok, message = save_recommendation_preferences(
                {
                    "mode": "未知模式",
                    "min_ai_score": "not-number",
                    "allowed_quality_labels": ["不存在", "量價轉強"],
                    "intraday_allowed_quality_labels": ["剛進買進區"],
                    "red_light_intraday_policy": "push",
                },
                path=path,
            )
            prefs = read_recommendation_preferences(path=path)

        self.assertTrue(ok, message)
        self.assertEqual(prefs["mode"], "穩健")
        self.assertEqual(prefs["min_ai_score"], 45)
        self.assertEqual(prefs["allowed_quality_labels"], ["量價轉強"])
        self.assertEqual(prefs["intraday_allowed_quality_labels"], ["剛進買進區"])
        self.assertEqual(prefs["red_light_intraday_policy"], "push")

    def test_red_light_category_policy_is_normalized(self):
        from modules.recommendation_preferences import normalize_recommendation_preferences, red_light_policy_for_category

        prefs = normalize_recommendation_preferences(
            {
                "mode": "積極",
                "red_light_intraday_policy": "report_only",
                "red_light_category_policies": {
                    "新聞紅燈": "report_only",
                    "籌碼紅燈": "push",
                    "追價紅燈": "invalid",
                },
            }
        )

        self.assertEqual(red_light_policy_for_category(prefs, "新聞紅燈"), "report_only")
        self.assertEqual(red_light_policy_for_category(prefs, "籌碼紅燈"), "push")
        self.assertEqual(red_light_policy_for_category(prefs, "追價紅燈"), "report_only")

    def test_conservative_mode_filters_recommendations_by_score_and_quality(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "close": 2420,
                    "readiness_score": 91,
                    "aggressive_buy_zone": "2400 ～ 2450",
                    "stable_buy_zone": "2400 ～ 2450",
                    "low_buy_zone": "2300 ～ 2350",
                    "preferred_buy_zone": "2400 ～ 2450",
                    "buy_price_zone": "2400 ～ 2450",
                    "news_risk_status": "重大新聞風險未解除",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "error": "",
                },
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 86,
                    "aggressive_buy_zone": "80 ～ 85",
                    "stable_buy_zone": "80 ～ 85",
                    "low_buy_zone": "70 ～ 72",
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "volume_ratio": 1.6,
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
                {
                    "stock_id": "2303",
                    "stock_name": "聯電",
                    "close": 165.5,
                    "readiness_score": 30,
                    "aggressive_buy_zone": "165.4 ～ 165.9",
                    "stable_buy_zone": "160 ～ 162",
                    "low_buy_zone": "150 ～ 152",
                    "preferred_buy_zone": "165.4 ～ 165.9",
                    "buy_price_zone": "165.4 ～ 165.9",
                    "resistance": 185.5,
                    "short_stop": 116.5,
                    "error": "",
                },
            ]
        )

        with (
            patch("modules.watchlist_recommendations.get_major_holder_history", return_value=pd.DataFrame()),
            patch("modules.watchlist_recommendations.major_holder_recommendation_adjustment", return_value={"score_delta": 0, "status": "資料不足", "message": "測試固定資料"}),
            patch(
                "modules.watchlist_recommendations.major_holder_composite_chip_signal",
                return_value={"risk_light": "黃燈", "quality_label": "籌碼資料不足", "score_delta": 0, "message": "測試固定資料"},
            ),
        ):
            result = build_daily_recommendation_buckets(
                cache=cache,
                limit=3,
                preference=profile_for_mode("保守"),
                weight_adjustments={"adjustments": {}},
            )
        low = result["buckets"]["100元以下"]
        mid = result["buckets"]["100元～1000元"]
        high = result["buckets"]["1000元以上"]

        self.assertEqual([row["stock_id"] for row in high["top_ai"]], [])
        self.assertEqual([row["stock_id"] for row in high["reached_buy"]], [])
        self.assertEqual([row["stock_id"] for row in low["top_ai"]], ["2344"])
        self.assertEqual([row["stock_id"] for row in low["reached_buy"]], ["2344"])
        self.assertEqual(low["reached_buy"][0]["quality_label"], "量價轉強")
        self.assertEqual(mid["top_ai"], [])

    def test_aggressive_mode_keeps_lower_score_buy_zone_hits(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2303",
                    "stock_name": "聯電",
                    "close": 165.5,
                    "readiness_score": 30,
                    "aggressive_buy_zone": "165.4 ～ 165.9",
                    "stable_buy_zone": "160 ～ 162",
                    "low_buy_zone": "150 ～ 152",
                    "preferred_buy_zone": "165.4 ～ 165.9",
                    "buy_price_zone": "165.4 ～ 165.9",
                    "resistance": 185.5,
                    "short_stop": 116.5,
                    "error": "",
                }
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"))

        self.assertEqual(result["buckets"]["100元～1000元"]["reached_buy"][0]["stock_id"], "2303")


if __name__ == "__main__":
    unittest.main()
