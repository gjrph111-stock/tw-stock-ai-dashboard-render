import tempfile
import unittest
from pathlib import Path

import pandas as pd


class RecommendationComponentWeightsTest(unittest.TestCase):
    def test_component_weights_can_be_saved_and_applied(self):
        from modules.recommendation_component_weights import (
            apply_component_weights,
            read_component_weights,
            save_component_weights,
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "weights.json"
            payload = save_component_weights(
                {
                    "ai_score": 50,
                    "price_score": 20,
                    "quality_score": 15,
                    "chip_score": 10,
                    "risk_score": 5,
                },
                path=path,
            )
            self.assertEqual(payload["status"], "ok")
            loaded = read_component_weights(path)
            self.assertEqual(loaded["weights"]["ai_score"], 50.0)

            weighted = apply_component_weights(
                {
                    "ai_score": 40,
                    "price_score": 10,
                    "quality_score": 10,
                    "chip_score": 10,
                    "risk_score": -10,
                    "backtest_score": -4,
                },
                loaded,
            )
            self.assertIn("component_weight_ai_score", weighted)
            self.assertEqual(weighted["backtest_score"], -4)
            self.assertGreater(weighted["ai_score"], weighted["chip_score"])

    def test_red_light_categories_create_auto_downgrade_adjustment(self):
        from modules.recommendation_weighting import build_recommendation_weight_adjustments, score_adjustment_for

        detail = pd.DataFrame(
            [
                {
                    "price_bucket": "100元～1000元",
                    "recommendation_type": "進入買入區",
                    "quality_label": "追價過熱",
                    "red_light_category": "追價紅燈",
                    "data_status": "ok",
                    "result_3d": "未命中",
                    "return_3d_pct": -2.5,
                }
                for _ in range(6)
            ]
        )
        payload = build_recommendation_weight_adjustments(detail, write_cache=False, min_evaluated=5)
        adjustment = score_adjustment_for(
            payload,
            price_bucket="全部",
            recommendation_type="全部",
            quality_label="紅燈:追價紅燈",
        )
        self.assertLess(adjustment["score_adjustment"], 0)
        self.assertEqual(adjustment["source"], "auto")


if __name__ == "__main__":
    unittest.main()
