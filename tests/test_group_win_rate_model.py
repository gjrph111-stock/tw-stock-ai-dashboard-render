import unittest

import pandas as pd


class GroupWinRateModelTests(unittest.TestCase):
    def test_resolve_group_prefers_sub_industry_then_financial(self):
        from modules.group_win_rate_model import resolve_group_win_rate_profile

        memory = resolve_group_win_rate_profile({"stock_id": "2344", "stock_name": "華邦電", "sub_industry": "記憶體"})
        financial = resolve_group_win_rate_profile({"stock_id": "2883", "stock_name": "開發金", "industry": "金融保險"})

        self.assertEqual(memory["group"], "記憶體")
        self.assertEqual(financial["group"], "金融")
        self.assertLessEqual(financial["min_sample"], memory["min_sample"])

    def test_group_model_relaxes_memory_waiting_when_group_backtest_is_good(self):
        from modules.group_win_rate_model import apply_group_win_rate_model

        rows = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "sub_industry": "記憶體",
                    "theme_group": "記憶體",
                    "pass_level": "watch",
                    "gate_status": "等待確認",
                    "win_rate_gate_score": 8,
                    "win_rate_adjusted_score": 68,
                    "risk_light": "黃燈",
                    "block_reasons": "勝率樣本不足：2 筆",
                }
            ]
        )
        effectiveness = pd.DataFrame(
            [
                {
                    "theme_group": "記憶體",
                    "evaluated_count": 9,
                    "win_rate_3d_pct": 67,
                    "avg_3d_pct": 1.8,
                }
            ]
        )

        result = apply_group_win_rate_model(rows, effectiveness=effectiveness)

        self.assertEqual(result.iloc[0]["group_win_rate_profile"], "記憶體")
        self.assertEqual(result.iloc[0]["group_pass_level"], "push")
        self.assertIn("族群回測偏正", result.iloc[0]["group_gate_note"])

    def test_group_model_blocks_weak_pcb_red_candidate(self):
        from modules.group_win_rate_model import apply_group_win_rate_model

        rows = pd.DataFrame(
            [
                {
                    "stock_id": "4958",
                    "stock_name": "臻鼎-KY",
                    "sub_industry": "PCB / 載板",
                    "theme_group": "AI 供應鏈",
                    "pass_level": "report",
                    "gate_status": "只進報告",
                    "win_rate_gate_score": -6,
                    "win_rate_adjusted_score": 42,
                    "risk_light": "紅燈",
                    "red_light_category": "追價紅燈",
                    "block_reasons": "追價風險偏高",
                }
            ]
        )
        effectiveness = pd.DataFrame(
            [
                {
                    "theme_group": "AI 供應鏈",
                    "sub_industry": "PCB / 載板",
                    "evaluated_count": 8,
                    "win_rate_3d_pct": 25,
                    "avg_3d_pct": -2.2,
                }
            ]
        )

        result = apply_group_win_rate_model(rows, effectiveness=effectiveness)

        self.assertEqual(result.iloc[0]["group_pass_level"], "blocked")
        self.assertIn("族群回測偏弱", result.iloc[0]["group_gate_note"])

    def test_strategy_simulation_includes_group_model_columns(self):
        from modules.win_rate_strategy_simulator import build_win_rate_strategy_simulation

        result = build_win_rate_strategy_simulation(
            pd.DataFrame(
                [
                    {
                        "stock_id": "2883",
                        "stock_name": "開發金",
                        "industry": "金融保險",
                        "price_bucket": "100元以下",
                        "recommendation_type": "AI分數最高",
                        "ai_score": 60,
                        "adjusted_score": 58,
                        "quality_label": "到價觀察",
                        "risk_light": "黃燈",
                        "pass_level": "watch",
                        "gate_status": "等待確認",
                    }
                ]
            ),
            effectiveness=pd.DataFrame(
                [{"theme_group": "金融", "evaluated_count": 4, "win_rate_3d_pct": 55, "avg_3d_pct": 0.6}]
            ),
            write_cache=False,
        )

        row = result["simulation_rows"].iloc[0]
        self.assertIn("group_win_rate_profile", result["simulation_rows"].columns)
        self.assertEqual(row["group_win_rate_profile"], "金融")
        self.assertIn("分族群", row["policy_action"])


if __name__ == "__main__":
    unittest.main()
