import unittest

import pandas as pd


class TradeReviewTests(unittest.TestCase):
    def test_build_trade_review_summary_returns_actionable_cards(self):
        from modules.trade_review import build_trade_review_summary

        trades = pd.DataFrame(
            [
                {"date": "2026-04-01", "stock_id": "2330", "stock_name": "台積電", "side": "買進", "shares": 1000, "price": 1000},
                {"date": "2026-04-10", "stock_id": "2330", "stock_name": "台積電", "side": "賣出", "shares": 1000, "price": 1100},
                {"date": "2026-05-01", "stock_id": "2344", "stock_name": "華邦電", "side": "買進", "shares": 1000, "price": 200},
                {"date": "2026-05-10", "stock_id": "2344", "stock_name": "華邦電", "side": "賣出", "shares": 1000, "price": 180},
            ]
        )

        result = build_trade_review_summary(trades)

        self.assertEqual(result["trade_count"], 4)
        self.assertIn("勝率", result)
        self.assertTrue(result["cards"])
        self.assertTrue(result["next_actions"])


if __name__ == "__main__":
    unittest.main()
