import unittest

import pandas as pd


class WinRateModeSimulationTests(unittest.TestCase):
    def test_mode_comparison_outputs_conservative_stable_aggressive_counts(self):
        from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation

        rows = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "price_bucket": "1000元以上",
                    "recommendation_type": "AI分數最高",
                    "ai_score": 88,
                    "adjusted_score": 82,
                    "quality_label": "量價轉強",
                    "risk_light": "綠燈",
                    "chip_signal_light": "綠燈",
                    "current_price": 1200,
                    "stop_loss_zone": "1120",
                    "sub_industry": "晶圓代工",
                    "theme_group": "半導體",
                },
                {
                    "stock_id": "3711",
                    "stock_name": "日月光投控",
                    "price_bucket": "100元～1000元",
                    "recommendation_type": "AI分數最高",
                    "ai_score": 70,
                    "adjusted_score": 62,
                    "quality_label": "到價觀察",
                    "risk_light": "黃燈",
                    "current_price": 680,
                    "stop_loss_zone": "620",
                    "sub_industry": "封測",
                    "theme_group": "半導體",
                },
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "price_bucket": "100元以下",
                    "recommendation_type": "進入買入區",
                    "ai_score": 75,
                    "adjusted_score": 70,
                    "quality_label": "新聞風險未解除",
                    "risk_light": "紅燈",
                    "red_light_category": "新聞紅燈",
                    "news_summary": "重大新聞風險提示",
                    "current_price": 88,
                    "stop_loss_zone": "85",
                    "sub_industry": "記憶體",
                    "theme_group": "記憶體",
                },
            ]
        )
        effectiveness = pd.DataFrame(
            [
                {"theme_group": "半導體", "evaluated_count": 8, "win_rate_3d_pct": 65, "avg_3d_pct": 1.3},
                {"theme_group": "記憶體", "evaluated_count": 8, "win_rate_3d_pct": 25, "avg_3d_pct": -2.0},
            ]
        )

        result = build_win_rate_strategy_simulation(rows, effectiveness=effectiveness, write_cache=False)
        comparison = result["mode_comparison"]

        self.assertEqual(set(comparison["mode"]), {"保守", "穩健", "積極"})
        conservative = comparison[comparison["mode"] == "保守"].iloc[0]
        stable = comparison[comparison["mode"] == "穩健"].iloc[0]
        aggressive = comparison[comparison["mode"] == "積極"].iloc[0]
        self.assertLessEqual(conservative["push_count"], stable["push_count"])
        self.assertLessEqual(stable["push_count"], aggressive["push_count"])
        self.assertGreaterEqual(aggressive["review_count"], stable["review_count"])

    def test_mode_assignment_is_added_to_simulation_rows(self):
        from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation

        result = build_win_rate_strategy_simulation(
            pd.DataFrame(
                [
                    {
                        "stock_id": "3189",
                        "stock_name": "景碩",
                        "price_bucket": "100元～1000元",
                        "recommendation_type": "進入買入區",
                        "ai_score": 55,
                        "adjusted_score": 50,
                        "quality_label": "到價觀察",
                        "risk_light": "黃燈",
                        "current_price": 795,
                        "stop_loss_zone": "594",
                        "sub_industry": "PCB / 載板",
                        "theme_group": "AI 供應鏈",
                    }
                ]
            ),
            write_cache=False,
        )

        row = result["simulation_rows"].iloc[0]
        self.assertIn("mode_push_set", result["simulation_rows"].columns)
        self.assertIn("mode_policy_note", result["simulation_rows"].columns)
        self.assertIn("模式", row["mode_policy_note"])

    def test_format_reply_mentions_three_modes(self):
        from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation, format_win_rate_strategy_simulation_reply

        result = build_win_rate_strategy_simulation(
            pd.DataFrame(
                [
                    {
                        "stock_id": "2330",
                        "stock_name": "台積電",
                        "price_bucket": "1000元以上",
                        "recommendation_type": "AI分數最高",
                        "ai_score": 88,
                        "adjusted_score": 82,
                        "quality_label": "量價轉強",
                        "risk_light": "綠燈",
                        "chip_signal_light": "綠燈",
                        "current_price": 1200,
                        "stop_loss_zone": "1120",
                    }
                ]
            ),
            write_cache=False,
        )
        text = format_win_rate_strategy_simulation_reply(result)

        self.assertIn("三模式比較", text)
        self.assertIn("保守", text)
        self.assertIn("穩健", text)
        self.assertIn("積極", text)


if __name__ == "__main__":
    unittest.main()
