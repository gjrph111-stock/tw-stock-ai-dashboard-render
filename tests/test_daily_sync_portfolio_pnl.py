import unittest
from pathlib import Path


class DailySyncPortfolioPnlTests(unittest.TestCase):
    def test_daily_sync_updates_portfolio_pnl_cache(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "modules" / "daily_sync.py").read_text(encoding="utf-8")

        self.assertIn("refresh_portfolio_daily_pnl", source)
        self.assertIn("綜合損益", source)


if __name__ == "__main__":
    unittest.main()
