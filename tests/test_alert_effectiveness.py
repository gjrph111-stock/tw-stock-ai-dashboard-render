import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class AlertEffectivenessTests(unittest.TestCase):
    def test_build_alert_effectiveness_calculates_1_3_5_day_reactions(self):
        from modules.alert_effectiveness import build_alert_effectiveness, summarize_alert_effectiveness

        history = pd.DataFrame(
            [
                {
                    "created_at": "2026-07-01 09:00:00",
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "alert_type": "族群資金轉強",
                    "status": "新聞與資金同步轉強",
                    "message": "測試提醒",
                    "resolved_at": "",
                    "source": "test",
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

        with patch("modules.alert_effectiveness.fetch_stock_price", return_value=prices):
            detail, status = build_alert_effectiveness(history=history, write_cache=False)
            summary = summarize_alert_effectiveness(detail)

        self.assertEqual(status["status"], "ok")
        self.assertEqual(len(detail), 1)
        row = detail.iloc[0]
        self.assertAlmostEqual(float(row["return_1d_pct"]), 2.0)
        self.assertAlmostEqual(float(row["return_3d_pct"]), 5.0)
        self.assertAlmostEqual(float(row["return_5d_pct"]), 7.0)
        self.assertEqual(row["result_3d"], "命中")
        self.assertEqual(summary.iloc[0]["alert_type"], "族群資金轉強")
        self.assertEqual(float(summary.iloc[0]["win_rate_3d_pct"]), 100.0)

    def test_theme_alert_without_stock_price_is_marked_data_insufficient(self):
        from modules.alert_effectiveness import build_alert_effectiveness

        history = pd.DataFrame(
            [
                {
                    "created_at": "2026-07-01 09:00:00",
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "alert_type": "主題重大新聞",
                    "status": "重大新聞",
                    "message": "測試提醒",
                    "resolved_at": "",
                    "source": "theme_alerts",
                }
            ]
        )

        detail, status = build_alert_effectiveness(history=history, write_cache=False)

        self.assertEqual(status["status"], "partial")
        self.assertEqual(detail.iloc[0]["data_status"], "主題提醒需看族群回測")

    def test_format_alert_effectiveness_reply_is_secret_safe(self):
        from modules.alert_effectiveness import format_alert_effectiveness_reply

        summary = pd.DataFrame(
            [
                {
                    "alert_type": "族群資金轉強",
                    "event_count": 3,
                    "evaluated_count": 2,
                    "avg_1d_pct": 1.2,
                    "avg_3d_pct": 2.3,
                    "avg_5d_pct": 3.4,
                    "win_rate_3d_pct": 50.0,
                    "signal_quality": "樣本不足",
                }
            ]
        )

        text = format_alert_effectiveness_reply(summary)

        self.assertIn("【提醒成效檢討】", text)
        self.assertIn("族群資金轉強", text)
        self.assertNotIn("Bearer", text)
        self.assertNotIn("eyJ", text)

    def test_summarize_theme_chip_alert_effectiveness_uses_theme_backtest(self):
        from modules.alert_effectiveness import summarize_theme_chip_alert_effectiveness

        alerts = pd.DataFrame(
            [
                {
                    "created_at": "2026-07-01 08:45:00",
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "alert_type": "族群籌碼轉強",
                    "data_status": "主題提醒需看族群回測",
                },
                {
                    "created_at": "2026-07-02 08:45:00",
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "alert_type": "族群籌碼轉強",
                    "data_status": "主題提醒需看族群回測",
                },
            ]
        )
        theme_backtest = pd.DataFrame(
            [
                {
                    "topic": "記憶體",
                    "event_count": 4,
                    "stock_count": 8,
                    "avg_1d_pct": 1.1,
                    "avg_3d_pct": 2.3,
                    "avg_5d_pct": 3.5,
                    "win_rate_3d_pct": 75.0,
                    "status": "ok",
                }
            ]
        )

        result = summarize_theme_chip_alert_effectiveness(alerts=alerts, theme_backtest=theme_backtest)

        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row["topic"], "記憶體")
        self.assertEqual(row["alert_type"], "族群籌碼轉強")
        self.assertEqual(int(row["alert_count"]), 2)
        self.assertEqual(row["signal_quality"], "相對有效")


if __name__ == "__main__":
    unittest.main()
