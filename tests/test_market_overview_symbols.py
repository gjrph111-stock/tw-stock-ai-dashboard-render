import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class MarketOverviewSymbolsTests(unittest.TestCase):
    def test_market_symbols_include_us_technology_background(self):
        from modules.market_overview import MARKET_SYMBOLS

        names = [item.name for item in MARKET_SYMBOLS]

        self.assertIn("費城半導體", names)
        self.assertIn("那斯達克", names)
        self.assertIn("標普500", names)
        self.assertIn("道瓊", names)


if __name__ == "__main__":
    unittest.main()
