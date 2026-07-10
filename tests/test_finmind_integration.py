import unittest
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules.data_loader import _apply_ohlc_quality_checks, normalize_data_source


class FinMindIntegrationTests(unittest.TestCase):
    def test_normalize_data_source_accepts_finmind(self):
        self.assertEqual(normalize_data_source("finmind"), "finmind")

    def test_finmind_client_handles_quota_limit_without_token_leak(self):
        from modules.finmind_client import fetch_finmind_dataset

        class Response:
            status_code = 402

            def json(self):
                return {"status": 402, "msg": "Requests reach the upper limit. https://finmindtrade.com/"}

        class Session:
            def get(self, *args, **kwargs):
                return Response()

        data, status = fetch_finmind_dataset("TaiwanStockPrice", data_id="2330", session=Session())

        self.assertTrue(data.empty)
        self.assertEqual(status["status"], "quota_limited")
        self.assertNotIn("Bearer", status["message"])
        self.assertNotIn("token", status["message"].lower())

    def test_normalize_finmind_price_maps_ohlcv_columns(self):
        from modules.finmind_client import normalize_finmind_price

        raw = pd.DataFrame(
            [
                {
                    "date": "2026-06-26",
                    "stock_id": "2330",
                    "open": 1000,
                    "max": 1010,
                    "min": 995,
                    "close": 1005,
                    "Trading_Volume": 123456,
                }
            ]
        )

        data = normalize_finmind_price(raw)

        self.assertEqual(list(data.columns), ["date", "open", "high", "low", "close", "volume"])
        self.assertEqual(data.iloc[0]["high"], 1010)
        self.assertEqual(data.iloc[0]["low"], 995)
        self.assertEqual(data.iloc[0]["volume"], 123456)
        self.assertEqual(data.attrs["source"], "finmind")

    def test_ohlc_quality_can_warn_instead_of_dropping_open_outside_range(self):
        raw = pd.DataFrame(
            [
                {"date": "2026-06-26", "open": 98, "high": 105, "low": 100, "close": 102, "volume": 1000},
            ]
        )
        raw.attrs["allow_open_outside_range"] = True

        checked = _apply_ohlc_quality_checks(raw)

        self.assertEqual(len(checked), 1)
        self.assertIn("開盤價不在 high-low 區間", checked.attrs.get("quality_warning", ""))

    def test_normalize_finmind_revenue_rows_matches_existing_cache_shape(self):
        from modules.fundamentals import _normalize_finmind_revenue_rows

        raw = pd.DataFrame(
            [
                {
                    "date": "2026-05-01",
                    "stock_id": "2330",
                    "revenue": 320000000000,
                    "revenue_month": 5,
                    "revenue_year": 2026,
                }
            ]
        )

        rows = _normalize_finmind_revenue_rows(raw, stock_name="台積電", market="上市", status="ok")

        self.assertEqual(rows[0]["stock_id"], "2330")
        self.assertEqual(rows[0]["stock_name"], "台積電")
        self.assertEqual(rows[0]["revenue_month"], "2026-05")
        self.assertEqual(rows[0]["revenue"], 320000000000)
        self.assertEqual(rows[0]["source"], "FinMind TaiwanStockMonthRevenue")

    def test_apply_finmind_per_metrics_fills_relative_valuation_fields(self):
        from modules.financial_metrics import _apply_finmind_per_metrics

        row = {
            "dividend_yield_pct": "",
            "source": "yfinance TW",
            "source_status": "yfinance info 無主要財報欄位",
        }
        updated = _apply_finmind_per_metrics(
            row,
            {
                "per": 18.5,
                "pbr": 4.2,
                "dividend_yield_pct": 2.3,
                "valuation_date": "2026-06-26",
            },
            "ok",
        )

        self.assertEqual(updated["per"], 18.5)
        self.assertEqual(updated["pbr"], 4.2)
        self.assertEqual(updated["dividend_yield_pct"], 2.3)
        self.assertIn("FinMind TaiwanStockPER", updated["source"])

    def test_normalize_finmind_chip_rows_aggregates_institutional_and_margin(self):
        from modules.chip_data import normalize_finmind_chip_rows

        institutional = pd.DataFrame(
            [
                {"date": "2026-06-26", "stock_id": "2330", "name": "Foreign_Investor", "buy": 3000, "sell": 1000},
                {"date": "2026-06-26", "stock_id": "2330", "name": "Investment_Trust", "buy": 700, "sell": 200},
                {"date": "2026-06-26", "stock_id": "2330", "name": "Dealer_self", "buy": 100, "sell": 300},
            ]
        )
        margin = pd.DataFrame(
            [
                {
                    "date": "2026-06-26",
                    "stock_id": "2330",
                    "MarginPurchaseTodayBalance": 12000,
                    "MarginPurchaseYesterdayBalance": 11000,
                    "ShortSaleTodayBalance": 300,
                    "ShortSaleYesterdayBalance": 400,
                }
            ]
        )

        data = normalize_finmind_chip_rows(institutional, margin, stock_id="2330", stock_name="台積電", market="上市")

        self.assertEqual(len(data), 1)
        row = data.iloc[0].to_dict()
        self.assertEqual(row["foreign_net"], 2000)
        self.assertEqual(row["trust_net"], 500)
        self.assertEqual(row["dealer_net"], -200)
        self.assertEqual(row["institutional_net"], 2300)
        self.assertEqual(row["margin_change"], 1000)
        self.assertEqual(row["short_change"], -100)
        self.assertEqual(row["source"], "FinMind chip fallback")

    def test_technical_indicators_preserve_price_source_attrs(self):
        from modules.technical_indicators import add_technical_indicators

        price = pd.DataFrame(
            [
                {"date": "2026-06-25", "open": 100, "high": 105, "low": 99, "close": 103, "volume": 1000},
                {"date": "2026-06-26", "open": 103, "high": 106, "low": 101, "close": 104, "volume": 1200},
            ]
        )
        price.attrs["source"] = "finmind"
        price.attrs["source_status"] = "FinMind TaiwanStockPrice"

        data = add_technical_indicators(price)

        self.assertEqual(data.attrs["source"], "finmind")
        self.assertEqual(data.attrs["source_status"], "FinMind TaiwanStockPrice")


if __name__ == "__main__":
    unittest.main()
