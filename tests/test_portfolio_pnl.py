import tempfile
import unittest
from pathlib import Path

import pandas as pd


class PortfolioPnlTests(unittest.TestCase):
    def test_period_pnl_summary_defaults_to_april_start_and_rolling_end(self):
        from modules.portfolio_pnl import PNL_START_DATE, build_period_pnl_summary

        trades = pd.DataFrame(
            [
                {"date": "2026-04-01", "stock_id": "2330", "stock_name": "台積電", "side": "買進", "shares": 100, "price": 1000, "fee": 0, "tax": 0},
                {"date": "2026-04-10", "stock_id": "2330", "stock_name": "台積電", "side": "賣出", "shares": 50, "price": 1100, "fee": 0, "tax": 0},
                {"date": "2026-07-02", "stock_id": "2883", "stock_name": "開發金", "side": "買進", "shares": 1000, "price": 20, "fee": 0, "tax": 0},
            ]
        )
        holdings = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "shares": 50, "cost_price": 1000},
                {"stock_id": "2883", "stock_name": "開發金", "shares": 1000, "cost_price": 20},
            ]
        )

        summary = build_period_pnl_summary(
            trades,
            holdings,
            end_date="2026-07-10",
            price_provider=lambda stock_id, fallback=0: {"2330": 1200, "2883": 22}.get(stock_id, fallback),
        )

        self.assertEqual(PNL_START_DATE, "2026-04-01")
        self.assertIn("2026-07", set(summary["month"]))
        total = summary[summary["month"] == "合計"].iloc[0]
        self.assertGreater(total["total_pnl"], 0)
        self.assertGreater(total["capital_base"], 0)

    def test_refresh_portfolio_daily_pnl_writes_current_snapshot(self):
        from modules.portfolio_pnl import refresh_portfolio_daily_pnl

        trades = pd.DataFrame(
            [
                {"date": "2026-04-01", "stock_id": "2883", "stock_name": "開發金", "side": "買進", "shares": 1000, "price": 20, "fee": 0, "tax": 0},
            ]
        )
        holdings = pd.DataFrame(
            [
                {"stock_id": "2883", "stock_name": "開發金", "shares": 1000, "cost_price": 20},
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            output_path = Path(tmp) / "portfolio_daily_pnl.csv"
            result = refresh_portfolio_daily_pnl(
                trades=trades,
                holdings=holdings,
                as_of_date="2026-07-10",
                output_path=output_path,
                price_provider=lambda stock_id, fallback=0: 25,
            )

            self.assertEqual(result["status"], "ok")
            self.assertTrue(output_path.exists())
            data = pd.read_csv(output_path, encoding="utf-8-sig")
            self.assertEqual(len(data), 1)
            self.assertEqual(str(data.iloc[0]["start_date"]), "2026-04-01")
            self.assertEqual(str(data.iloc[0]["as_of_date"]), "2026-07-10")
            self.assertEqual(float(data.iloc[0]["unrealized_pnl"]), 5000.0)


if __name__ == "__main__":
    unittest.main()
