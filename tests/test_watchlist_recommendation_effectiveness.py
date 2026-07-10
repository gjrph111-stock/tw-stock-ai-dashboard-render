import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WatchlistRecommendationEffectivenessTests(unittest.TestCase):
    def test_append_recommendation_history_deduplicates_same_day_bucket_and_type(self):
        from modules.watchlist_recommendation_effectiveness import append_recommendation_history

        payload = {
            "generated_at": "2026-07-01 08:30:00",
            "buckets": {
                "100元～1000元": {
                    "top_ai": [
                        {
                            "stock_id": "2330",
                            "stock_name": "台積電",
                            "ai_score": 88,
                            "current_price": 100,
                            "buy_zone": "98.00 ～ 102.00",
                            "take_profit_zone": "110.00",
                            "stop_loss_zone": "95.00",
                            "entry_trigger": "測試",
                        }
                    ],
                    "reached_buy": [],
                }
            },
        }

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recommendation_history.csv"
            first = append_recommendation_history(payload, path=path)
            second = append_recommendation_history(payload, path=path)

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(second.iloc[0]["recommendation_type"], "AI分數最高")

    def test_build_recommendation_effectiveness_calculates_1_3_5_day_reactions(self):
        from modules.watchlist_recommendation_effectiveness import (
            build_watchlist_recommendation_effectiveness,
            summarize_watchlist_recommendation_effectiveness,
        )

        history = pd.DataFrame(
            [
                {
                    "generated_at": "2026-07-01 08:30:00",
                    "generated_date": "2026-07-01",
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "price_bucket": "100元～1000元",
                    "recommendation_type": "進入買入區",
                    "ai_score": 88,
                    "trigger_price": 100,
                    "buy_zone": "98.00 ～ 102.00",
                    "take_profit_zone": "110.00",
                    "stop_loss_zone": "95.00",
                    "entry_trigger": "測試",
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                }
            ]
        )
        prices = pd.DataFrame(
            {
                "date": pd.to_datetime(["2026-07-01", "2026-07-02", "2026-07-06", "2026-07-08"]),
                "open": [100, 101, 102, 103],
                "high": [101, 103, 106, 108],
                "low": [99, 100, 101, 102],
                "close": [100, 102, 105, 107],
                "volume": [1000, 1200, 1500, 1300],
            }
        )

        with patch("modules.watchlist_recommendation_effectiveness.fetch_stock_price", return_value=prices):
            detail, status = build_watchlist_recommendation_effectiveness(history=history, write_cache=False)
            summary = summarize_watchlist_recommendation_effectiveness(detail)

        self.assertEqual(status["status"], "ok")
        row = detail.iloc[0]
        self.assertAlmostEqual(float(row["return_1d_pct"]), 2.0)
        self.assertAlmostEqual(float(row["return_3d_pct"]), 5.0)
        self.assertAlmostEqual(float(row["return_5d_pct"]), 7.0)
        self.assertEqual(row["result_3d"], "命中")
        self.assertEqual(summary.iloc[0]["price_bucket"], "100元～1000元")
        self.assertEqual(float(summary.iloc[0]["win_rate_3d_pct"]), 100.0)
        self.assertEqual(summary.iloc[0]["chip_signal_light"], "綠燈")
        self.assertEqual(summary.iloc[0]["chip_signal_label"], "大戶法人同步")

    def test_format_recommendation_effectiveness_reply_is_secret_safe(self):
        from modules.watchlist_recommendation_effectiveness import format_recommendation_effectiveness_reply

        summary = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "event_count": 4,
                    "evaluated_count": 3,
                    "avg_ai_score": 82,
                    "avg_1d_pct": 1.2,
                    "avg_3d_pct": 2.3,
                    "avg_5d_pct": 3.4,
                    "win_rate_3d_pct": 66.67,
                    "signal_quality": "相對有效",
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                }
            ]
        )

        text = format_recommendation_effectiveness_reply(summary)

        self.assertIn("【推薦名單成效檢討】", text)
        self.assertIn("100元以下", text)
        self.assertIn("籌碼 綠燈/大戶法人同步", text)
        self.assertNotIn("Bearer", text)
        self.assertNotIn("eyJ", text)


if __name__ == "__main__":
    unittest.main()
