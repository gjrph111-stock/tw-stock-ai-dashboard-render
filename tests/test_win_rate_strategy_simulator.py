import unittest

import pandas as pd


class WinRateStrategySimulatorTests(unittest.TestCase):
    def test_simulation_compares_original_and_gated_candidates(self):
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
                },
            ]
        )
        effectiveness = pd.DataFrame(
            [
                {
                    "price_bucket": "1000元以上",
                    "recommendation_type": "AI分數最高",
                    "quality_label": "量價轉強",
                    "risk_light": "綠燈",
                    "evaluated_count": 8,
                    "win_rate_3d_pct": 75,
                    "avg_3d_pct": 2.1,
                },
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "進入買入區",
                    "quality_label": "新聞風險未解除",
                    "risk_light": "紅燈",
                    "evaluated_count": 8,
                    "win_rate_3d_pct": 25,
                    "avg_3d_pct": -2.4,
                },
            ]
        )

        result = build_win_rate_strategy_simulation(rows, effectiveness=effectiveness, write_cache=False)

        self.assertEqual(result["summary"]["original_count"], 2)
        self.assertEqual(result["summary"]["push_count"], 1)
        self.assertEqual(result["summary"]["blocked_count"], 1)
        self.assertEqual(result["push_candidates"].iloc[0]["stock_id"], "2330")
        self.assertEqual(result["blocked_candidates"].iloc[0]["stock_id"], "2344")
        self.assertIn("新聞", result["blocked_candidates"].iloc[0]["block_reasons"])

    def test_simulation_marks_possible_missed_candidate_from_later_returns(self):
        from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation

        rows = pd.DataFrame(
            [
                {
                    "stock_id": "3711",
                    "stock_name": "日月光投控",
                    "price_bucket": "100元～1000元",
                    "recommendation_type": "AI分數最高",
                    "ai_score": 65,
                    "adjusted_score": 60,
                    "quality_label": "追價過熱",
                    "risk_light": "紅燈",
                    "red_light_category": "追價紅燈",
                    "current_price": 690,
                    "stop_loss_zone": "640",
                    "return_3d_pct": 4.2,
                }
            ]
        )

        result = build_win_rate_strategy_simulation(rows, write_cache=False)

        self.assertEqual(result["summary"]["possible_missed_count"], 1)
        self.assertEqual(result["simulation_rows"].iloc[0]["simulation_label"], "可能錯殺")

    def test_format_simulation_reply_is_readable_and_research_only(self):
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

        self.assertIn("勝率策略模擬器", text)
        self.assertIn("原始候選", text)
        self.assertIn("守門員後", text)
        self.assertIn("研究輔助", text)


if __name__ == "__main__":
    unittest.main()
