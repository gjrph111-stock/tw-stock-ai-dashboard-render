import unittest

import pandas as pd


class NextUpgradeRecommendationDashboardTests(unittest.TestCase):
    def test_horizon_comparison_keeps_price_theme_red_and_quality_dimensions(self):
        from modules.recommendation_performance_dashboard import build_recommendation_horizon_comparison

        detail = pd.DataFrame(
            [
                {
                    "price_bucket": "100元～1000元",
                    "theme_group": "記憶體",
                    "red_light_category": "追價紅燈",
                    "quality_label": "追價過熱",
                    "data_status": "ok",
                    "result_1d": "未命中",
                    "result_3d": "未命中",
                    "result_5d": "命中",
                    "return_1d_pct": -1,
                    "return_3d_pct": -2,
                    "return_5d_pct": 3,
                }
            ]
        )
        rows = build_recommendation_horizon_comparison(detail, dimensions=["price_bucket", "theme_group", "red_light_category", "quality_label"])
        self.assertEqual(rows.iloc[0]["theme_group"], "記憶體")
        self.assertEqual(float(rows.iloc[0]["avg_5d_pct"]), 3.0)
        self.assertEqual(float(rows.iloc[0]["win_rate_3d_pct"]), 0.0)

    def test_red_light_auto_adjustment_plan_combines_policy_and_weight(self):
        from modules.recommendation_performance_dashboard import build_red_light_auto_adjustment_plan

        detail = pd.DataFrame(
            [
                {
                    "red_light_category": "追價紅燈",
                    "data_status": "ok",
                    "result_3d": "未命中",
                    "return_3d_pct": -2.0,
                }
                for _ in range(6)
            ]
        )
        plan = build_red_light_auto_adjustment_plan(detail)
        self.assertEqual(plan.iloc[0]["suggested_policy"], "report_only")
        self.assertLess(float(plan.iloc[0]["suggested_score_adjustment"]), 0)
        self.assertEqual(plan.iloc[0]["auto_action"], "降權並只進報告")


if __name__ == "__main__":
    unittest.main()
