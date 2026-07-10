import unittest
from pathlib import Path


class HoldingsPageStaticTests(unittest.TestCase):
    def test_holdings_page_does_not_mix_watchlist_decision_center(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "pages" / "1_持股管理.py").read_text(encoding="utf-8")

        self.assertNotIn("build_decision_center_summary", source)
        self.assertNotIn("觀察排行", source)
        self.assertNotIn("先看需要處理的持股，再看已快取的觀察名單", source)

    def test_holdings_page_uses_april_to_current_pnl_wording(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "pages" / "1_持股管理.py").read_text(encoding="utf-8")

        self.assertIn("4 月起綜合損益", source)
        self.assertNotIn("4~6 月綜合損益", source)


if __name__ == "__main__":
    unittest.main()
