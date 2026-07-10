import unittest
from unittest.mock import patch


class AssetClassifierTests(unittest.TestCase):
    def test_financial_stock_is_analysis_asset_not_savings(self):
        from modules.asset_classifier import classify_asset, is_savings_asset

        with patch(
            "modules.asset_classifier.lookup_stock",
            return_value={"stock_id": "2883", "stock_name": "開發金", "market": "上市", "industry": "金融保險"},
        ):
            asset = classify_asset("2883", "開發金")

        self.assertEqual(asset["asset_type"], "financial")
        self.assertTrue(asset["is_financial"])
        self.assertEqual(asset["analysis_category"], "金融股")
        self.assertEqual(asset["category_group"], "金融")
        self.assertTrue(asset["is_analysis_candidate"])
        self.assertFalse(asset["is_savings"])
        self.assertFalse(is_savings_asset("2883", "開發金"))

    def test_etf_remains_savings_asset(self):
        from modules.asset_classifier import classify_asset, is_savings_asset

        with patch(
            "modules.asset_classifier.lookup_stock",
            return_value={"stock_id": "0056", "stock_name": "元大高股息", "market": "ETF", "industry": ""},
        ):
            asset = classify_asset("0056", "元大高股息")

        self.assertEqual(asset["asset_type"], "savings")
        self.assertEqual(asset["analysis_category"], "ETF / 儲蓄資產")
        self.assertEqual(asset["category_group"], "ETF")
        self.assertFalse(asset["is_analysis_candidate"])
        self.assertTrue(asset["is_etf"])
        self.assertTrue(asset["is_savings"])
        self.assertTrue(is_savings_asset("0056", "元大高股息"))


if __name__ == "__main__":
    unittest.main()
