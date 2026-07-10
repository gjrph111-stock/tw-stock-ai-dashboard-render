import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class CapitalRotationDetailTests(unittest.TestCase):
    def test_classify_capital_rotation_theme_common_groups(self):
        from modules.chip_data import classify_capital_rotation_theme

        self.assertEqual(classify_capital_rotation_theme("2344", "華邦電", "半導體")["sub_industry"], "記憶體")
        self.assertEqual(classify_capital_rotation_theme("2408", "南亞科", "半導體")["sub_industry"], "記憶體")
        self.assertEqual(classify_capital_rotation_theme("2337", "旺宏", "半導體")["sub_industry"], "記憶體")
        self.assertEqual(classify_capital_rotation_theme("2330", "台積電", "半導體")["sub_industry"], "晶圓代工")
        self.assertEqual(classify_capital_rotation_theme("2454", "聯發科", "半導體")["sub_industry"], "IC 設計")

    def test_build_capital_rotation_rows_adds_sub_industry_and_theme_group(self):
        from modules.chip_data import build_capital_rotation_rows

        chip_cache = pd.DataFrame(
            [
                {"stock_id": "2344", "foreign_net": 100, "trust_net": 20, "dealer_net": 10},
                {"stock_id": "2408", "foreign_net": 80, "trust_net": 10, "dealer_net": 5},
                {"stock_id": "2330", "foreign_net": -50, "trust_net": 0, "dealer_net": 0},
            ]
        )
        stock_master = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "industry": "半導體"},
                {"stock_id": "2408", "stock_name": "南亞科", "industry": "半導體"},
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體"},
            ]
        )

        rows = build_capital_rotation_rows(chip_cache, stock_master)

        self.assertIn("sub_industry", rows.columns)
        self.assertIn("theme_group", rows.columns)
        self.assertIn("記憶體", set(rows["sub_industry"]))
        memory_row = rows[rows["sub_industry"] == "記憶體"].iloc[0]
        self.assertGreater(memory_row["institutional_net"], 0)


if __name__ == "__main__":
    unittest.main()
