import unittest

import pandas as pd


class WinRateGateTests(unittest.TestCase):
    def test_green_quality_good_backtest_can_be_alert_candidate(self):
        from modules.win_rate_gate import build_win_rate_gate

        row = {
            "stock_id": "2330",
            "stock_name": "台積電",
            "price_bucket": "1000元以上",
            "recommendation_type": "進入買入區",
            "theme_group": "晶圓代工",
            "quality_label": "量價轉強",
            "risk_light": "綠燈",
            "chip_signal_light": "綠燈",
            "current_price": 1000,
            "stop_loss_zone": "930",
        }
        effectiveness = pd.DataFrame(
            [
                {
                    "price_bucket": "1000元以上",
                    "recommendation_type": "進入買入區",
                    "theme_group": "晶圓代工",
                    "quality_label": "量價轉強",
                    "evaluated_count": 8,
                    "win_rate_3d_pct": 75,
                    "avg_3d_pct": 2.2,
                    "data_status": "ok",
                    "result_3d": "命中",
                }
            ]
        )

        gate = build_win_rate_gate(row, effectiveness=effectiveness)

        self.assertEqual(gate["gate_status"], "可提醒")
        self.assertEqual(gate["pass_level"], "push")
        self.assertGreater(gate["win_rate_gate_score"], 0)
        self.assertTrue(any("回測" in item for item in gate["boost_reasons"]))

    def test_news_and_chase_risk_are_report_only_or_excluded(self):
        from modules.win_rate_gate import build_win_rate_gate

        row = {
            "stock_id": "2344",
            "stock_name": "華邦電",
            "quality_label": "新聞風險未解除",
            "risk_light": "紅燈",
            "red_light_category": "新聞紅燈",
            "chase_heat": "追價過熱",
            "current_price": 90,
            "stop_loss_zone": "88",
            "news_summary": "重大新聞風險提示",
        }

        gate = build_win_rate_gate(row, effectiveness=pd.DataFrame())

        self.assertIn(gate["gate_status"], {"只進報告", "排除"})
        self.assertIn(gate["pass_level"], {"report", "blocked"})
        self.assertLess(gate["win_rate_gate_score"], 0)
        self.assertTrue(any("新聞" in item or "追價" in item for item in gate["block_reasons"]))

    def test_major_holder_consecutive_increase_adds_boost(self):
        from modules.win_rate_gate import build_win_rate_gate

        history = pd.DataFrame(
            [
                {"date": "2026-06-19", "holders_400_lot_change": 2},
                {"date": "2026-06-26", "holders_400_lot_change": 3},
                {"date": "2026-07-03", "holders_400_lot_change": 4},
            ]
        )
        row = {"quality_label": "量價轉強", "risk_light": "綠燈", "chip_signal_light": "黃燈", "current_price": 100, "stop_loss_zone": "92"}

        gate = build_win_rate_gate(row, effectiveness=pd.DataFrame(), major_holder_history=history)

        self.assertGreaterEqual(gate["win_rate_gate_score"], 0)
        self.assertTrue(any("400 張大戶" in item for item in gate["boost_reasons"]))

    def test_sample_insufficient_is_waiting_not_hard_judgement(self):
        from modules.win_rate_gate import build_win_rate_gate

        effectiveness = pd.DataFrame(
            [
                {
                    "quality_label": "量價轉強",
                    "evaluated_count": 2,
                    "win_rate_3d_pct": 100,
                    "avg_3d_pct": 5,
                }
            ]
        )
        row = {"quality_label": "量價轉強", "risk_light": "綠燈", "chip_signal_light": "黃燈", "current_price": 100, "stop_loss_zone": "92"}

        gate = build_win_rate_gate(row, effectiveness=effectiveness)

        self.assertEqual(gate["gate_status"], "等待確認")
        self.assertEqual(gate["pass_level"], "watch")
        self.assertTrue(any("樣本不足" in item for item in gate["block_reasons"]))

    def test_apply_gate_to_recommendations_adds_sort_score(self):
        from modules.win_rate_gate import apply_win_rate_gate_to_recommendations

        rows = pd.DataFrame(
            [
                {"stock_id": "2330", "adjusted_score": 60, "quality_label": "量價轉強", "risk_light": "綠燈", "chip_signal_light": "綠燈", "current_price": 1000, "stop_loss_zone": "930"},
                {"stock_id": "2344", "adjusted_score": 70, "quality_label": "新聞風險未解除", "risk_light": "紅燈", "red_light_category": "新聞紅燈", "current_price": 90, "stop_loss_zone": "88"},
            ]
        )

        result = apply_win_rate_gate_to_recommendations(rows, effectiveness=pd.DataFrame())

        self.assertIn("win_rate_gate_score", result.columns)
        self.assertIn("win_rate_adjusted_score", result.columns)
        self.assertLess(float(result.loc[result["stock_id"] == "2344", "win_rate_gate_score"].iloc[0]), 0)

    def test_daily_recommendation_rows_include_gate_status(self):
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "latest_price": 1200,
                    "readiness_score": 80,
                    "preferred_buy_zone": "1180 ～ 1220",
                    "stop_loss_zone": "930",
                    "target_price": "1100",
                    "quality_label": "量價轉強",
                    "risk_light": "綠燈",
                    "chip_signal_light": "綠燈",
                    "error": "",
                }
            ]
        )

        result = build_daily_recommendation_buckets(cache=cache, limit=1, preference={"mode": "積極", "min_ai_score": 0})
        row = result["buckets"]["1000元以上"]["top_ai"][0]

        self.assertIn("win_rate_grade", row)
        self.assertIn("gate_status", row)
        self.assertIn("win_rate_adjusted_score", row)

    def test_intraday_red_gate_candidate_is_suppressed(self):
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "latest_price": 90,
                    "readiness_score": 80,
                    "preferred_buy_zone": "85 ～ 95",
                    "stop_loss_zone": "88",
                    "target_price": "110",
                    "news_summary": "重大新聞風險提示",
                    "risk_light": "紅燈",
                    "red_light_category": "新聞紅燈",
                    "error": "",
                }
            ]
        )

        result = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=True, use_realtime=False, preference={"mode": "積極", "min_ai_score": 0})

        self.assertEqual(result["created"], 0)
        self.assertGreaterEqual(result.get("win_rate_suppressed", 0), 1)
        self.assertEqual(result["suppressed_alerts"][0]["gate_status"], "排除")


if __name__ == "__main__":
    unittest.main()
