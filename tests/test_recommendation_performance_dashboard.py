import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecommendationPerformanceDashboardTests(unittest.TestCase):
    def test_build_recommendation_performance_dashboard_groups_core_dimensions(self):
        from modules.recommendation_performance_dashboard import build_recommendation_performance_dashboard

        detail = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "theme_group": "記憶體",
                    "quality_label": "量價轉強",
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                    "data_status": "ok",
                    "return_1d_pct": 1.0,
                    "return_3d_pct": 2.0,
                    "return_5d_pct": 3.0,
                    "result_3d": "命中",
                },
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "theme_group": "記憶體",
                    "quality_label": "量價轉強",
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                    "data_status": "ok",
                    "return_1d_pct": -1.0,
                    "return_3d_pct": -2.0,
                    "return_5d_pct": -3.0,
                    "result_3d": "未命中",
                },
            ]
        )

        result = build_recommendation_performance_dashboard(detail, dimensions=["price_bucket", "theme_group"])

        self.assertEqual(result["status"], "ok")
        rows = result["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows.iloc[0]["price_bucket"], "100元以下")
        self.assertEqual(rows.iloc[0]["theme_group"], "記憶體")
        self.assertEqual(int(rows.iloc[0]["event_count"]), 2)
        self.assertEqual(float(rows.iloc[0]["win_rate_3d_pct"]), 50.0)

    def test_build_major_holder_recommendation_crosscheck_marks_positive_and_negative(self):
        from modules.recommendation_performance_dashboard import build_major_holder_recommendation_crosscheck

        detail = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "theme_group": "記憶體",
                    "major_holder_status": "大戶連續增加",
                    "chip_signal_light": "綠燈",
                    "data_status": "ok",
                    "return_3d_pct": 3.5,
                    "result_3d": "命中",
                },
                {
                    "stock_id": "2408",
                    "stock_name": "南亞科",
                    "theme_group": "記憶體",
                    "major_holder_status": "大戶連續減少",
                    "chip_signal_light": "紅燈",
                    "data_status": "ok",
                    "return_3d_pct": -4.0,
                    "result_3d": "未命中",
                },
            ]
        )

        result = build_major_holder_recommendation_crosscheck(detail)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["rows"]), 2)
        self.assertIn("大戶增加後推薦表現偏強", set(result["rows"]["signal"]))
        self.assertIn("大戶減少後推薦表現偏弱", set(result["rows"]["signal"]))

    def test_build_recommendation_performance_charts_returns_plotly_figures(self):
        from modules.recommendation_performance_dashboard import build_recommendation_performance_charts

        rows = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "theme_group": "記憶體",
                    "event_count": 8,
                    "evaluated_count": 6,
                    "avg_1d_pct": 0.5,
                    "avg_3d_pct": 1.2,
                    "avg_5d_pct": 2.4,
                    "win_rate_3d_pct": 66.7,
                    "signal_quality": "相對有效",
                },
                {
                    "price_bucket": "1000元以上",
                    "recommendation_type": "進入買入區",
                    "theme_group": "晶圓代工",
                    "event_count": 7,
                    "evaluated_count": 5,
                    "avg_1d_pct": -0.3,
                    "avg_3d_pct": -1.5,
                    "avg_5d_pct": -2.0,
                    "win_rate_3d_pct": 20.0,
                    "signal_quality": "雜訊偏高",
                },
            ]
        )

        charts = build_recommendation_performance_charts(rows)

        self.assertEqual(set(charts.keys()), {"win_rate", "avg_return", "sample_count"})
        for figure in charts.values():
            self.assertTrue(hasattr(figure, "data"))
            self.assertGreater(len(figure.data), 0)

    def test_build_daily_recommendation_review_summary_lists_effective_and_noisy_conditions(self):
        from modules.recommendation_performance_dashboard import build_daily_recommendation_review_summary

        rows = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "theme_group": "記憶體",
                    "quality_label": "量價轉強",
                    "evaluated_count": 8,
                    "avg_3d_pct": 2.4,
                    "win_rate_3d_pct": 75.0,
                    "signal_quality": "相對有效",
                },
                {
                    "price_bucket": "100元～1000元",
                    "recommendation_type": "進入買入區",
                    "theme_group": "AI 伺服器",
                    "quality_label": "追價過熱",
                    "evaluated_count": 6,
                    "avg_3d_pct": -2.2,
                    "win_rate_3d_pct": 16.7,
                    "signal_quality": "雜訊偏高",
                },
            ]
        )

        result = build_daily_recommendation_review_summary(rows)

        self.assertEqual(result["status"], "ok")
        self.assertIn("相對有效", result["text"])
        self.assertIn("雜訊偏高", result["text"])
        self.assertIn("下次降權", result["text"])

    def test_filter_performance_rows_and_theme_rankings(self):
        from modules.recommendation_performance_dashboard import (
            build_theme_recommendation_performance_rankings,
            filter_recommendation_performance_rows,
        )

        rows = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "theme_group": "記憶體",
                    "evaluated_count": 8,
                    "avg_3d_pct": 2.0,
                    "win_rate_3d_pct": 75.0,
                    "signal_quality": "相對有效",
                },
                {
                    "price_bucket": "1000元以上",
                    "recommendation_type": "進入買入區",
                    "theme_group": "晶圓代工",
                    "evaluated_count": 6,
                    "avg_3d_pct": -1.5,
                    "win_rate_3d_pct": 33.3,
                    "signal_quality": "雜訊偏高",
                },
            ]
        )

        filtered = filter_recommendation_performance_rows(rows, {"price_bucket": ["100元以下"], "theme_group": ["記憶體"]})
        ranking = build_theme_recommendation_performance_rankings(rows)

        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered.iloc[0]["theme_group"], "記憶體")
        self.assertEqual(ranking.iloc[0]["theme_group"], "記憶體")
        self.assertIn("next_action", ranking.columns)

    def test_build_performance_timeseries_and_red_light_policy_suggestions(self):
        from modules.recommendation_performance_dashboard import (
            build_recommendation_performance_timeseries,
            build_red_light_policy_suggestions,
        )

        detail = pd.DataFrame(
            [
                {
                    "generated_date": "2026-07-01",
                    "theme_group": "記憶體",
                    "risk_light": "紅燈",
                    "red_light_category": "新聞紅燈",
                    "data_status": "ok",
                    "return_3d_pct": -2.0,
                    "result_3d": "未命中",
                },
                {
                    "generated_date": "2026-07-02",
                    "theme_group": "記憶體",
                    "risk_light": "紅燈",
                    "red_light_category": "新聞紅燈",
                    "data_status": "ok",
                    "return_3d_pct": -1.2,
                    "result_3d": "未命中",
                },
                {
                    "generated_date": "2026-07-02",
                    "theme_group": "PCB / 載板",
                    "risk_light": "綠燈",
                    "red_light_category": "",
                    "data_status": "ok",
                    "return_3d_pct": 3.5,
                    "result_3d": "命中",
                },
            ]
        )

        timeseries = build_recommendation_performance_timeseries(detail, dimensions=["generated_date", "theme_group"])
        suggestions = build_red_light_policy_suggestions(detail)

        self.assertEqual(len(timeseries), 3)
        self.assertIn("trend_status", timeseries.columns)
        self.assertEqual(suggestions.iloc[0]["red_light_category"], "新聞紅燈")
        self.assertEqual(suggestions.iloc[0]["suggested_policy"], "report_only")
        self.assertIn("雜訊", suggestions.iloc[0]["reason"])

    def test_timeseries_window_and_apply_red_light_policy_suggestions(self):
        from modules.recommendation_performance_dashboard import (
            apply_red_light_policy_suggestions,
            build_red_light_policy_backtest,
            build_recommendation_performance_timeseries,
            build_red_light_policy_suggestions,
        )

        detail = pd.DataFrame(
            [
                {
                    "generated_date": "2026-06-20",
                    "theme_group": "記憶體",
                    "red_light_category": "新聞紅燈",
                    "data_status": "ok",
                    "return_3d_pct": 3.0,
                    "result_3d": "命中",
                },
                {
                    "generated_date": "2026-07-01",
                    "theme_group": "記憶體",
                    "red_light_category": "新聞紅燈",
                    "data_status": "ok",
                    "return_3d_pct": -2.0,
                    "result_3d": "未命中",
                },
                {
                    "generated_date": "2026-07-04",
                    "theme_group": "PCB / 載板",
                    "red_light_category": "追價紅燈",
                    "data_status": "ok",
                    "return_3d_pct": -1.0,
                    "result_3d": "未命中",
                },
            ]
        )

        timeseries = build_recommendation_performance_timeseries(
            detail,
            dimensions=["generated_date", "theme_group"],
            window_days=7,
            today="2026-07-05",
        )
        suggestions = build_red_light_policy_suggestions(detail)
        applied = apply_red_light_policy_suggestions(
            suggestions,
            base_preferences={"mode": "積極", "red_light_category_policies": {"新聞紅燈": "push"}},
        )

        self.assertEqual(set(timeseries["window_label"]), {"近7日"})
        self.assertNotIn("2026-06-20", set(timeseries["generated_date"]))
        self.assertGreaterEqual(applied["applied_count"], 1)
        self.assertEqual(applied["preferences"]["red_light_category_policies"]["新聞紅燈"], "report_only")
        self.assertIn("新聞紅燈", applied["applied_categories"])

        backtest = build_red_light_policy_backtest(
            detail,
            preferences=applied["preferences"],
        )
        self.assertFalse(backtest.empty)
        self.assertIn("effectiveness_status", backtest.columns)
        self.assertIn("建議", backtest.iloc[0]["next_action"])


if __name__ == "__main__":
    unittest.main()
