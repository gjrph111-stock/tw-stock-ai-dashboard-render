import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecommendationExportReviewTests(unittest.TestCase):
    def test_export_daily_recommendations_writes_review_markdown(self):
        from modules.watchlist_recommendation_export import export_daily_recommendations

        payload = {
            "status": "ok",
            "generated_at": "2026-07-03 08:30:00",
            "buckets": {
                "100元以下": {
                    "top_ai": [
                        {
                            "stock_id": "2344",
                            "stock_name": "華邦電",
                            "ai_score": 88,
                            "adjusted_score": 86,
                            "current_price": 80,
                            "buy_zone": "78 ～ 82",
                            "take_profit_zone": "90",
                            "stop_loss_zone": "75",
                            "entry_trigger": "測試",
                            "quality_label": "量價轉強",
                            "risk_light": "綠燈",
                        }
                    ],
                    "reached_buy": [],
                }
            },
        }
        effectiveness = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "event_count": 6,
                    "evaluated_count": 6,
                    "avg_1d_pct": 1.0,
                    "avg_3d_pct": 2.0,
                    "avg_5d_pct": 3.0,
                    "win_rate_3d_pct": 66.67,
                    "signal_quality": "相對有效",
                }
            ]
        )

        with tempfile.TemporaryDirectory() as tmp, patch(
            "modules.watchlist_recommendation_export.summarize_watchlist_recommendation_effectiveness",
            return_value=effectiveness,
        ):
            result = export_daily_recommendations(payload=payload, output_dir=tmp)
            review_text = Path(result["review_markdown_path"]).read_text(encoding="utf-8")

        self.assertIn("review_markdown_path", result)
        self.assertIn("每日推薦檢討報告", review_text)
        self.assertIn("100元以下", review_text)
        self.assertIn("相對有效", review_text)


if __name__ == "__main__":
    unittest.main()
