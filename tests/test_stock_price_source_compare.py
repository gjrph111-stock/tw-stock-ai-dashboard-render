import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class StockPriceSourceCompareTests(unittest.TestCase):
    def test_describe_price_source_keeps_source_quality_and_snapshot_status(self):
        from modules.stock_price_source_compare import describe_price_source

        data = pd.DataFrame(
            [
                {"date": "2026-07-01", "open": 10, "high": 11, "low": 9, "close": 10.5, "volume": 1000},
                {"date": "2026-07-02", "open": 11, "high": 12, "low": 10, "close": 11.5, "volume": 2000},
            ]
        )
        data.attrs["source"] = "finmind"
        data.attrs["source_status"] = "FinMind fallback；含 Shioaji snapshot 2026-07-02 09:05:00"
        data.attrs["quality_warning"] = "open 不在 high-low 區間"

        row = describe_price_source("finmind", data)

        self.assertEqual(row["來源"], "FinMind")
        self.assertEqual(row["最新日期"], "2026-07-02")
        self.assertEqual(row["資料筆數"], 2)
        self.assertEqual(row["最後收盤"], 11.5)
        self.assertEqual(row["即時合併"], "有")
        self.assertIn("open", row["品質提醒"])

    def test_compare_stock_price_sources_uses_fetcher_and_cache_reader(self):
        from modules.stock_price_source_compare import compare_stock_price_sources

        def fake_fetcher(stock_id, period="3mo", source="auto"):
            if source == "shioaji":
                frame = pd.DataFrame()
                frame.attrs["source"] = "shioaji"
                frame.attrs["source_status"] = "Shioaji 無資料"
                return frame
            frame = pd.DataFrame([{"date": "2026-07-01", "close": 30, "volume": 100}])
            frame.attrs["source"] = source
            frame.attrs["source_status"] = f"{source} ok"
            return frame

        cache = pd.DataFrame([{"date": "2026-06-30", "close": 29, "volume": 90}])

        with patch("modules.stock_price_source_compare._read_cache_frame", return_value=cache):
            rows = compare_stock_price_sources("2330", period="3mo", fetcher=fake_fetcher)

        labels = [row["來源"] for row in rows]
        self.assertEqual(labels, ["Shioaji", "FinMind", "yfinance", "本機快取"])
        self.assertEqual(rows[0]["狀態"], "無資料")
        self.assertEqual(rows[-1]["最新日期"], "2026-06-30")


if __name__ == "__main__":
    unittest.main()
