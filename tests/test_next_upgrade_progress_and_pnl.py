import unittest

import pandas as pd


class NextUpgradeProgressAndPnlTest(unittest.TestCase):
    def test_major_holder_backfill_progress_counts_success_failure_remaining(self):
        from modules.major_holder_data import summarize_major_holder_backfill_progress

        queue = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "queue_status": "pending"},
                {"stock_id": "2344", "stock_name": "華邦電", "queue_status": "pending"},
                {"stock_id": "2883", "stock_name": "開發金", "queue_status": "pending"},
            ]
        )
        status = pd.DataFrame(
            [
                {"stock_id": "2330", "status": "ok", "updated_at": "2026-07-10 10:00:00", "message": ""},
                {"stock_id": "2344", "status": "error", "updated_at": "2026-07-10 10:01:00", "message": "timeout"},
            ]
        )
        summary = summarize_major_holder_backfill_progress(queue, status=status)
        self.assertEqual(summary["total_count"], 3)
        self.assertEqual(summary["success_count"], 1)
        self.assertEqual(summary["failed_count"], 1)
        self.assertEqual(summary["remaining_count"], 1)
        self.assertEqual(summary["failed_targets"][0]["stock_id"], "2344")

    def test_portfolio_pnl_trend_chart_uses_daily_cache_rows(self):
        from modules.portfolio_pnl import build_portfolio_pnl_trend_chart

        data = pd.DataFrame(
            [
                {
                    "as_of_date": "2026-04-01",
                    "realized_pnl": 100,
                    "unrealized_pnl": 50,
                    "total_pnl": 150,
                    "total_pnl_pct": 1.5,
                },
                {
                    "as_of_date": "2026-04-02",
                    "realized_pnl": 100,
                    "unrealized_pnl": -20,
                    "total_pnl": 80,
                    "total_pnl_pct": 0.8,
                },
            ]
        )
        fig, status = build_portfolio_pnl_trend_chart(data)
        self.assertEqual(status["status"], "ok")
        self.assertEqual(len(fig.data), 3)

    def test_portfolio_pnl_trend_requires_two_points(self):
        from modules.portfolio_pnl import build_portfolio_pnl_trend_chart

        fig, status = build_portfolio_pnl_trend_chart(pd.DataFrame([{"as_of_date": "2026-04-01", "total_pnl": 1}]))
        self.assertIsNone(fig)
        self.assertEqual(status["status"], "insufficient")


if __name__ == "__main__":
    unittest.main()
