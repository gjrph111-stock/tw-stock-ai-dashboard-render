import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WatchlistRecommendationTests(unittest.TestCase):
    def test_parse_price_zone_accepts_common_range_text(self):
        from modules.watchlist_recommendations import parse_price_zone

        self.assertEqual(parse_price_zone("2380.00 ～ 2428.00"), (2380.0, 2428.0))
        self.assertEqual(parse_price_zone("2,380-2,428"), (2380.0, 2428.0))
        self.assertIsNone(parse_price_zone("資料不足"))

    def test_build_daily_recommendation_buckets_groups_by_current_price_ranges(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2454",
                    "stock_name": "聯發科",
                    "close": 1450,
                    "readiness_score": 95,
                    "rank_score": 90,
                    "preferred_buy_zone": "1400 ～ 1500",
                    "buy_price_zone": "1400 ～ 1500",
                    "entry_trigger": "等美股半導體確認",
                    "resistance": 1600,
                    "short_stop": 1360,
                    "error": "",
                },
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "close": 2420,
                    "readiness_score": 91,
                    "rank_score": 88,
                    "aggressive_buy_zone": "2400 ～ 2450",
                    "stable_buy_zone": "2300 ～ 2350",
                    "low_buy_zone": "2200 ～ 2250",
                    "preferred_buy_zone": "2400 ～ 2450",
                    "buy_price_zone": "2400 ～ 2450",
                    "entry_trigger": "等量價確認",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "error": "",
                },
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 86,
                    "rank_score": 80,
                    "aggressive_buy_zone": "80 ～ 85",
                    "stable_buy_zone": "75 ～ 78",
                    "low_buy_zone": "70 ～ 72",
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "entry_trigger": "等回測",
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
                {
                    "stock_id": "2408",
                    "stock_name": "南亞科",
                    "close": 73,
                    "readiness_score": 78,
                    "rank_score": 79,
                    "aggressive_buy_zone": "76 ～ 80",
                    "stable_buy_zone": "72 ～ 75",
                    "low_buy_zone": "68 ～ 70",
                    "preferred_buy_zone": "72 ～ 75",
                    "buy_price_zone": "72 ～ 75",
                    "entry_trigger": "等量縮",
                    "resistance": 88,
                    "short_stop": 69,
                    "error": "",
                },
                {
                    "stock_id": "2317",
                    "stock_name": "鴻海",
                    "close": 210,
                    "readiness_score": "",
                    "rank_score": 81,
                    "total_score": 76,
                    "aggressive_buy_zone": "205 ～ 215",
                    "stable_buy_zone": "195 ～ 200",
                    "low_buy_zone": "185 ～ 190",
                    "preferred_buy_zone": "205 ～ 215",
                    "buy_price_zone": "205 ～ 215",
                    "entry_trigger": "等突破回測",
                    "resistance": 230,
                    "short_stop": 198,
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
                preference=profile_for_mode("積極"),
                weight_adjustments={"adjustments": {}},
            )

        self.assertEqual(result["status"], "ok")
        low = result["buckets"]["100元以下"]
        mid = result["buckets"]["100元～1000元"]
        high = result["buckets"]["1000元以上"]
        self.assertEqual([row["stock_id"] for row in low["top_ai"]], ["2344", "2408"])
        self.assertEqual([row["stock_id"] for row in low["reached_buy"]], ["2344", "2408"])
        self.assertEqual([row["stock_id"] for row in mid["top_ai"]], ["2317"])
        self.assertEqual([row["stock_id"] for row in mid["reached_buy"]], ["2317"])
        self.assertEqual([row["stock_id"] for row in high["top_ai"]], ["2454", "2330"])
        self.assertEqual([row["stock_id"] for row in high["reached_buy"]], ["2454", "2330"])
        self.assertIn("quality_label", high["reached_buy"][0])
        self.assertIn("quality_note", high["reached_buy"][0])
        self.assertIn("chip_signal_light", high["reached_buy"][0])
        self.assertIn("selection_reasons", high["reached_buy"][0])
        self.assertIn("selection_reason_text", high["reached_buy"][0])
        self.assertIn("selection_score_breakdown", high["reached_buy"][0])
        self.assertIn("price_score", high["reached_buy"][0]["selection_score_breakdown"])
        self.assertIn("chip_score", high["reached_buy"][0]["selection_score_breakdown"])
        self.assertIn("risk_score", high["reached_buy"][0]["selection_score_breakdown"])
        self.assertGreaterEqual(len(high["reached_buy"][0]["selection_reasons"]), 3)

    def test_selection_score_breakdown_chart_and_repair_hint(self):
        from modules.watchlist_recommendations import build_recommendation_data_repair_hint, build_selection_score_breakdown_chart

        figure = build_selection_score_breakdown_chart(
            {
                "ai_score": 40,
                "price_score": 12,
                "quality_score": 10,
                "chip_score": 4,
                "risk_score": -8,
            }
        )
        hint = build_recommendation_data_repair_hint({"status": "empty", "message": "觀察排行快取不足"})

        self.assertTrue(hasattr(figure, "data"))
        self.assertGreater(len(figure.data), 0)
        self.assertEqual(hint["status"], "needs_rebuild")
        self.assertIn("補齊觀察資料", hint["primary_action"])
        self.assertTrue(hint["actions"])

    def test_recommendation_rows_include_composite_chip_signal(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 86,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "major_holder_direction": "increase",
                    "major_holder_streak_count": 2,
                    "institutional_net": 1200,
                    "margin_change": -30,
                    "short_change": -5,
                    "error": "",
                }
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"))
        item = result["buckets"]["100元以下"]["reached_buy"][0]

        self.assertEqual(item["chip_signal_light"], "綠燈")
        self.assertEqual(item["chip_signal_label"], "大戶法人同步")
        self.assertGreater(item["adjusted_score"], item["ai_score"])

    def test_duplicate_source_rows_keep_one_stock_per_recommendation_group(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "3189",
                    "stock_name": "景碩",
                    "close": 82,
                    "readiness_score": 80,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
                {
                    "stock_id": "3189",
                    "stock_name": "景碩",
                    "close": 82,
                    "readiness_score": 75,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"))
        bucket = result["buckets"]["100元以下"]

        self.assertEqual([row["stock_id"] for row in bucket["top_ai"]], ["3189"])
        self.assertEqual([row["stock_id"] for row in bucket["reached_buy"]], ["3189"])

    def test_cross_group_dedupe_mode_keeps_reached_buy_before_top_ai(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 95,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
                {
                    "stock_id": "2408",
                    "stock_name": "南亞科",
                    "close": 73,
                    "readiness_score": 90,
                    "preferred_buy_zone": "72 ～ 75",
                    "buy_price_zone": "72 ～ 75",
                    "resistance": 85,
                    "short_stop": 69,
                    "error": "",
                },
                {
                    "stock_id": "2337",
                    "stock_name": "旺宏",
                    "close": 40,
                    "readiness_score": 85,
                    "preferred_buy_zone": "38 ～ 42",
                    "buy_price_zone": "38 ～ 42",
                    "resistance": 48,
                    "short_stop": 35,
                    "error": "",
                },
            ]
        )

        result = build_daily_recommendation_buckets(
            cache=cache,
            limit=3,
            preference={**profile_for_mode("積極"), "cross_group_dedupe_mode": "同一檔只出現一次"},
            weight_adjustments={"adjustments": {}},
        )

        bucket = result["buckets"]["100元以下"]
        self.assertCountEqual([row["stock_id"] for row in bucket["reached_buy"]], ["2344", "2408", "2337"])
        self.assertEqual(bucket["top_ai"], [])
        self.assertEqual(bucket["dedupe_summary"]["mode"], "同一檔只出現一次")
        self.assertEqual(bucket["dedupe_summary"]["cross_group_removed"], 3)

    def test_default_cross_group_mode_allows_same_stock_in_two_groups(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 95,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                }
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"), weight_adjustments={"adjustments": {}})
        bucket = result["buckets"]["100元以下"]

        self.assertEqual([row["stock_id"] for row in bucket["top_ai"]], ["2344"])
        self.assertEqual([row["stock_id"] for row in bucket["reached_buy"]], ["2344"])
        self.assertEqual(result["cross_group_dedupe_mode"], "允許同股跨組出現")

    def test_candidate_pool_quality_reports_duplicate_source_rows(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {"stock_id": "3189", "stock_name": "景碩", "close": 82, "readiness_score": 80, "preferred_buy_zone": "80 ～ 85", "buy_price_zone": "80 ～ 85", "resistance": 92, "short_stop": 77, "error": ""},
                {"stock_id": "3189", "stock_name": "景碩", "close": 82, "readiness_score": 75, "preferred_buy_zone": "80 ～ 85", "buy_price_zone": "80 ～ 85", "resistance": 92, "short_stop": 77, "error": ""},
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"), weight_adjustments={"adjustments": {}})
        quality = result["candidate_pool_quality"]

        self.assertEqual(quality["raw_candidate_count"], 2)
        self.assertEqual(quality["duplicate_source_count"], 1)
        self.assertEqual(quality["deduped_candidate_count"], 1)
        self.assertIn("候選池", quality["message"])

    def test_candidate_pool_quality_has_health_score_for_healthy_pool(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "close": 82, "readiness_score": 95, "preferred_buy_zone": "80 ～ 85", "buy_price_zone": "80 ～ 85", "resistance": 92, "short_stop": 77, "error": ""},
                {"stock_id": "2408", "stock_name": "南亞科", "close": 73, "readiness_score": 90, "preferred_buy_zone": "72 ～ 75", "buy_price_zone": "72 ～ 75", "resistance": 85, "short_stop": 69, "error": ""},
                {"stock_id": "2317", "stock_name": "鴻海", "close": 210, "readiness_score": 88, "preferred_buy_zone": "205 ～ 215", "buy_price_zone": "205 ～ 215", "resistance": 230, "short_stop": 198, "error": ""},
                {"stock_id": "4958", "stock_name": "臻鼎-KY", "close": 591, "readiness_score": 87, "preferred_buy_zone": "575 ～ 602", "buy_price_zone": "575 ～ 602", "resistance": 659, "short_stop": 450, "error": ""},
                {"stock_id": "2330", "stock_name": "台積電", "close": 2420, "readiness_score": 92, "preferred_buy_zone": "2400 ～ 2450", "buy_price_zone": "2400 ～ 2450", "resistance": 2500, "short_stop": 2360, "error": ""},
                {"stock_id": "2454", "stock_name": "聯發科", "close": 1450, "readiness_score": 91, "preferred_buy_zone": "1400 ～ 1500", "buy_price_zone": "1400 ～ 1500", "resistance": 1600, "short_stop": 1360, "error": ""},
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"), weight_adjustments={"adjustments": {}})
        quality = result["candidate_pool_quality"]

        self.assertGreaterEqual(quality["health_score"], 80)
        self.assertEqual(quality["health_grade"], "良好")
        self.assertEqual(quality["health_status"], "ok")
        self.assertIsInstance(quality["health_factors"], list)

    def test_candidate_pool_quality_penalizes_duplicates_and_missing_buckets(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {"stock_id": "3189", "stock_name": "景碩", "close": 82, "readiness_score": 80, "preferred_buy_zone": "80 ～ 85", "buy_price_zone": "80 ～ 85", "resistance": 92, "short_stop": 77, "error": ""},
                {"stock_id": "3189", "stock_name": "景碩", "close": 82, "readiness_score": 75, "preferred_buy_zone": "80 ～ 85", "buy_price_zone": "80 ～ 85", "resistance": 92, "short_stop": 77, "error": ""},
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"), weight_adjustments={"adjustments": {}})
        quality = result["candidate_pool_quality"]

        self.assertLess(quality["health_score"], 70)
        self.assertIn(quality["health_grade"], {"需檢查", "需重建"})
        self.assertTrue(any("重複" in item or "價格區間" in item for item in quality["health_factors"]))

    def test_format_daily_recommendation_reply_mentions_research_only(self):
        from modules.watchlist_recommendations import build_daily_recommendation_buckets, format_daily_recommendation_reply

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "close": 2420,
                    "readiness_score": 91,
                    "aggressive_buy_zone": "2400 ～ 2450",
                    "stable_buy_zone": "2300 ～ 2350",
                    "low_buy_zone": "2200 ～ 2250",
                    "preferred_buy_zone": "2400 ～ 2450",
                    "buy_price_zone": "2400 ～ 2450",
                    "entry_trigger": "等量價確認",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "error": "",
                }
            ]
        )
        text = format_daily_recommendation_reply(build_daily_recommendation_buckets(cache=cache))

        self.assertIn("每日推薦名單", text)
        self.assertIn("1000元以上", text)
        self.assertIn("AI分數最高", text)
        self.assertIn("進入買入區", text)
        self.assertIn("命中品質", text)
        self.assertIn("研究輔助", text)

    def test_format_daily_recommendation_reply_mentions_candidate_pool_health(self):
        from modules.watchlist_recommendations import build_daily_recommendation_buckets, format_daily_recommendation_reply

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "close": 2420,
                    "readiness_score": 91,
                    "preferred_buy_zone": "2400 ～ 2450",
                    "buy_price_zone": "2400 ～ 2450",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "error": "",
                }
            ]
        )
        text = format_daily_recommendation_reply(build_daily_recommendation_buckets(cache=cache, weight_adjustments={"adjustments": {}}))

        self.assertIn("候選池健康", text)
        self.assertIn("分", text)

    def test_format_daily_recommendation_reply_mentions_chip_signal(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_recommendations import build_daily_recommendation_buckets, format_daily_recommendation_reply

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 86,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "major_holder_direction": "increase",
                    "major_holder_streak_count": 2,
                    "institutional_net": 1200,
                    "margin_change": -30,
                    "short_change": -5,
                    "error": "",
                }
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=3, preference=profile_for_mode("積極"))
        text = format_daily_recommendation_reply(result)

        self.assertIn("籌碼 綠燈/大戶法人同步", text)
        self.assertIn("入選理由", text)


if __name__ == "__main__":
    unittest.main()
