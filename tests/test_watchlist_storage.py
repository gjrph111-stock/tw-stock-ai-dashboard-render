import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WatchlistStorageTests(unittest.TestCase):
    def test_resolve_watch_stock_uses_stock_master_when_available(self):
        from modules.watchlist_storage import resolve_watch_stock_input

        with patch(
            "modules.watchlist_storage.lookup_stock",
            return_value={"stock_id": "2330", "stock_name": "台積電", "market": "上市", "industry": "半導體"},
        ):
            stock = resolve_watch_stock_input("2330")

        self.assertTrue(stock["ok"])
        self.assertEqual(stock["stock_id"], "2330")
        self.assertEqual(stock["stock_name"], "台積電")
        self.assertEqual(stock["source_status"], "stock_master")

    def test_resolve_watch_stock_allows_manual_code_fallback(self):
        from modules.watchlist_storage import resolve_watch_stock_input

        with patch("modules.watchlist_storage.lookup_stock", return_value=None):
            stock = resolve_watch_stock_input("9999 測試股")

        self.assertTrue(stock["ok"])
        self.assertEqual(stock["stock_id"], "9999")
        self.assertEqual(stock["stock_name"], "測試股")
        self.assertEqual(stock["source_status"], "manual_fallback")
        self.assertIn("主檔待補", stock["message"])

    def test_save_watch_stock_allows_savings_assets_but_marks_warning(self):
        from modules.watchlist_storage import save_watch_stock_record

        stock = {
            "stock_id": "0050",
            "stock_name": "元大台灣50",
            "source_status": "manual_fallback",
            "message": "主檔待補",
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watchlist.csv"
            result = save_watch_stock_record(path, stock, "ETF觀察", "先放入觀察，不做盤中買點")

        self.assertTrue(result["ok"], result.get("message"))
        self.assertIn("已新增或更新", result["message"])
