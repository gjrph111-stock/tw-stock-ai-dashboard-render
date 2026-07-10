import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ThemeAlertsTests(unittest.TestCase):
    def test_evaluate_theme_alerts_matches_enabled_theme_rules(self):
        from modules.theme_alerts import evaluate_theme_alerts, format_theme_alert_reply

        rules = pd.DataFrame(
            [
                {
                    "rule_id": "r1",
                    "enabled": "Y",
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "rule_type": "主題重大新聞",
                    "rule_key": "theme_major_news",
                    "target_value": "",
                    "note": "測試",
                },
                {
                    "rule_id": "r2",
                    "enabled": "N",
                    "stock_id": "THEME:光通訊",
                    "stock_name": "光通訊",
                    "rule_type": "族群資金轉強",
                    "rule_key": "theme_capital_strong",
                    "target_value": "",
                    "note": "",
                },
            ]
        )
        crosscheck = pd.DataFrame(
            [
                {
                    "topic": "記憶體",
                    "news_status": "重大新聞",
                    "rotation_status": "資金流出",
                    "capital_status": "風險新聞且資金流出",
                    "affected_stocks": "2344 華邦電",
                    "next_check": "先控風險",
                    "source_updated_at": "2026-07-02",
                }
            ]
        )

        alerts = evaluate_theme_alerts(rules=rules, crosscheck=crosscheck, write_history=False)
        reply = format_theme_alert_reply(alerts)

        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts.iloc[0]["topic"], "記憶體")
        self.assertIn("記憶體", reply)
        self.assertIn("研究輔助", reply)

    def test_evaluate_theme_alerts_matches_chip_theme_signal_rules(self):
        from modules.theme_alerts import evaluate_theme_alerts

        rules = pd.DataFrame(
            [
                {
                    "rule_id": "r-chip-1",
                    "enabled": "Y",
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "rule_type": "族群籌碼轉強",
                    "rule_key": "theme_chip_green",
                    "target_value": "",
                    "note": "測試",
                }
            ]
        )
        chip_signals = pd.DataFrame(
            [
                {
                    "sub_industry": "記憶體",
                    "theme_group": "記憶體",
                    "green_count": 3,
                    "red_count": 0,
                    "representative_green": "2344 華邦電",
                    "latest_date": "2026-07-03",
                }
            ]
        )

        alerts = evaluate_theme_alerts(
            rules=rules,
            crosscheck=pd.DataFrame(),
            chip_signals=chip_signals,
            write_history=False,
        )

        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts.iloc[0]["topic"], "記憶體")
        self.assertIn("籌碼轉強", alerts.iloc[0]["status"])
        self.assertIn("2344", alerts.iloc[0]["affected_stocks"])


if __name__ == "__main__":
    unittest.main()
