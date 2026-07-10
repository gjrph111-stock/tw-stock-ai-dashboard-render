import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecommendationWeightingTests(unittest.TestCase):
    def test_build_weight_adjustments_marks_noisy_condition(self):
        from modules.recommendation_weighting import build_recommendation_weight_adjustments

        effectiveness = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "quality_label": "量價轉強",
                    "data_status": "ok",
                    "return_3d_pct": -3.0,
                    "result_3d": "未命中",
                }
                for _ in range(6)
            ]
        )

        with tempfile.TemporaryDirectory() as tmp:
            result = build_recommendation_weight_adjustments(
                effectiveness=effectiveness,
                output_path=Path(tmp) / "weights.json",
                write_cache=True,
            )

        key = "100元以下|AI分數最高|量價轉強"
        self.assertIn(key, result["adjustments"])
        self.assertLess(result["adjustments"][key]["score_adjustment"], 0)
        self.assertEqual(result["adjustments"][key]["signal_quality"], "雜訊偏高")

    def test_recommendations_use_adjusted_score_and_risk_light(self):
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "1111",
                    "stock_name": "高分雜訊",
                    "close": 80,
                    "readiness_score": 90,
                    "preferred_buy_zone": "78 ～ 82",
                    "resistance": 95,
                    "short_stop": 75,
                    "volume_ratio": 1.5,
                    "error": "",
                },
                {
                    "stock_id": "2222",
                    "stock_name": "穩定候選",
                    "close": 70,
                    "readiness_score": 86,
                    "preferred_buy_zone": "68 ～ 72",
                    "resistance": 82,
                    "short_stop": 66,
                    "volume_ratio": 0,
                    "error": "",
                },
            ]
        )
        weights = {
            "adjustments": {
                "100元以下|AI分數最高|量價轉強": {
                    "score_adjustment": -8,
                    "signal_quality": "雜訊偏高",
                }
            }
        }

        result = build_daily_recommendation_buckets(
            cache=cache,
            limit=3,
            preference={"mode": "積極", "min_ai_score": 0},
            weight_adjustments=weights,
        )

        rows = result["buckets"]["100元以下"]["top_ai"]
        self.assertIn("adjusted_score", rows[0])
        self.assertIn("risk_light", rows[0])
        self.assertEqual(rows[0]["stock_id"], "2222")
        self.assertEqual(rows[1]["risk_light"], "紅燈")

    def test_build_weight_adjustments_adds_chip_signal_adjustment(self):
        from modules.recommendation_weighting import build_recommendation_weight_adjustments

        effectiveness = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "quality_label": "到價觀察",
                    "chip_signal_light": "紅燈",
                    "chip_signal_label": "籌碼同步偏弱",
                    "data_status": "ok",
                    "return_3d_pct": -2.0,
                    "result_3d": "未命中",
                }
                for _ in range(6)
            ]
        )

        result = build_recommendation_weight_adjustments(effectiveness=effectiveness, write_cache=False)

        key = "全部|全部|籌碼:紅燈/籌碼同步偏弱"
        self.assertIn(key, result["adjustments"])
        self.assertLess(result["adjustments"][key]["score_adjustment"], 0)


if __name__ == "__main__":
    unittest.main()
