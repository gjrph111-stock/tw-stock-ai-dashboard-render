import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ThemeBacktestTests(unittest.TestCase):
    def test_build_theme_backtest_calculates_1_3_5_day_reactions(self):
        from modules.theme_backtest import build_theme_backtest, summarize_theme_backtest

        news = pd.DataFrame(
            [
                {
                    "event_id": "evt-memory",
                    "published": "2026-06-01 09:00",
                    "title": "記憶體風險提示",
                    "theme_keywords": "記憶體",
                    "affected_stocks": "2344 華邦電",
                    "affected_stock_ids": "2344",
                    "impact_level": "高",
                    "impact_score": 80,
                }
            ]
        )
        prices = pd.DataFrame(
            {
                "date": pd.to_datetime(["2026-06-01", "2026-06-02", "2026-06-04", "2026-06-08"]),
                "open": [100, 101, 102, 103],
                "high": [101, 103, 104, 106],
                "low": [99, 100, 101, 102],
                "close": [100, 102, 105, 95],
                "volume": [1000, 1200, 1300, 1600],
            }
        )
        crosscheck = pd.DataFrame(
            [{"topic": "記憶體", "capital_status": "風險新聞且資金流出", "rotation_status": "族群轉弱"}]
        )

        with patch("modules.theme_backtest.fetch_stock_price", return_value=prices), patch(
            "modules.theme_backtest.build_news_rotation_crosscheck", return_value=crosscheck
        ):
            detail, status = build_theme_backtest(news_events=news, write_cache=False)
            summary = summarize_theme_backtest(detail)

        self.assertEqual(status["status"], "ok")
        self.assertEqual(detail.iloc[0]["topic"], "記憶體")
        self.assertEqual(detail.iloc[0]["stock_id"], "2344")
        self.assertAlmostEqual(float(detail.iloc[0]["return_1d_pct"]), 2.0)
        self.assertAlmostEqual(float(detail.iloc[0]["return_3d_pct"]), 5.0)
        self.assertAlmostEqual(float(detail.iloc[0]["return_5d_pct"]), -5.0)
        self.assertEqual(detail.iloc[0]["data_status"], "ok")
        self.assertEqual(summary.iloc[0]["event_count"], 1)
        self.assertAlmostEqual(float(summary.iloc[0]["avg_3d_pct"]), 5.0)

    def test_missing_future_price_marks_data_insufficient(self):
        from modules.theme_backtest import build_theme_backtest

        news = pd.DataFrame(
            [
                {
                    "event_id": "evt-ai",
                    "published": "2026-06-01",
                    "title": "AI 伺服器需求",
                    "theme_keywords": "AI 伺服器",
                    "affected_stock_ids": "2382",
                    "affected_stocks": "2382 廣達",
                }
            ]
        )
        prices = pd.DataFrame(
            {
                "date": pd.to_datetime(["2026-06-01", "2026-06-02"]),
                "open": [100, 101],
                "high": [102, 103],
                "low": [99, 100],
                "close": [100, 102],
                "volume": [1000, 1100],
            }
        )

        with patch("modules.theme_backtest.fetch_stock_price", return_value=prices):
            detail, status = build_theme_backtest(news_events=news, write_cache=False)

        self.assertEqual(status["status"], "partial")
        self.assertEqual(detail.iloc[0]["data_status"], "資料不足")
        self.assertEqual(detail.iloc[0]["return_5d_pct"], "")


if __name__ == "__main__":
    unittest.main()
