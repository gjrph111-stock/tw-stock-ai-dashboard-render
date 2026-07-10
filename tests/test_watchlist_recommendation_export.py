import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WatchlistRecommendationExportTests(unittest.TestCase):
    def test_export_daily_recommendations_writes_markdown_and_csv(self):
        from modules.watchlist_recommendation_export import export_daily_recommendations
        from modules.watchlist_recommendations import build_daily_recommendation_buckets

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "4958",
                    "stock_name": "臻鼎-KY",
                    "close": 591,
                    "readiness_score": 82,
                    "preferred_buy_zone": "575.67 ～ 602.40",
                    "buy_price_zone": "575.67 ～ 602.40",
                    "resistance": 659,
                    "short_stop": 450,
                    "volume_ratio": 1.6,
                    "error": "",
                }
            ]
        )
        payload = build_daily_recommendation_buckets(cache=cache, limit=3)

        with tempfile.TemporaryDirectory() as tmp:
            result = export_daily_recommendations(payload=payload, output_dir=Path(tmp))
            markdown = Path(result["markdown_path"])
            csv_path = Path(result["csv_path"])
            review_text = Path(result["review_markdown_path"]).read_text(encoding="utf-8")

            self.assertTrue(markdown.exists())
            self.assertTrue(csv_path.exists())
            self.assertIn("每日推薦名單", markdown.read_text(encoding="utf-8"))
            self.assertIn("4958", markdown.read_text(encoding="utf-8"))
            exported = pd.read_csv(csv_path, dtype=str).fillna("")
            self.assertIn("籌碼", review_text)
            self.assertIn("籌碼燈號調整建議", review_text)
            self.assertIn("本日加權 / 降權原因", review_text)
            self.assertIn("調整原因", review_text)

        self.assertEqual(result["status"], "ok")
        self.assertIn("exported_count", result)
        self.assertEqual(exported.iloc[0]["stock_id"], "4958")
        self.assertEqual(exported.iloc[0]["price_bucket"], "100元～1000元")
        self.assertIn("chip_signal_light", exported.columns)
        self.assertIn("chip_signal_label", exported.columns)


if __name__ == "__main__":
    unittest.main()
