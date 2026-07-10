import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class DataSourceCompareTests(unittest.TestCase):
    def test_build_data_source_comparison_returns_core_sources(self):
        from modules.data_source_compare import build_data_source_comparison

        with patch("modules.data_source_compare.finmind_status", return_value={"status": "已設定", "message": "FinMind token 已設定"}), patch(
            "modules.data_source_compare.get_shioaji_status", return_value={"login": "未檢查", "quote_available": False, "message": "本機未登入"}
        ), patch("modules.data_source_compare.read_csv_safe", return_value=pd.DataFrame([{"date": "2026-07-01"}])), patch(
            "modules.data_source_compare.get_data_path", return_value=Path("dummy.csv")
        ):
            result = build_data_source_comparison()

        names = [row["source"] for row in result["rows"]]
        self.assertEqual(names, ["Shioaji", "FinMind", "yfinance", "cache"])
        self.assertIn("generated_at", result)
        self.assertNotIn("token", str(result).lower())


if __name__ == "__main__":
    unittest.main()
