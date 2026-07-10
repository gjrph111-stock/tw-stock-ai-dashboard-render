import tempfile
import unittest
from pathlib import Path


class AlertRulesTests(unittest.TestCase):
    def test_add_alert_rule_persists_enabled_rule(self):
        from modules.alert_rules import add_alert_rule, read_alert_rules

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alert_rules.csv"
            ok, message = add_alert_rule(
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "rule_type": "價格高於",
                    "target_value": "2500",
                    "note": "測試提醒",
                },
                path=path,
            )

            self.assertTrue(ok, message)
            data = read_alert_rules(path=path)
            self.assertEqual(len(data), 1)
            self.assertEqual(data.iloc[0]["stock_id"], "2330")
            self.assertEqual(data.iloc[0]["enabled"], "Y")
            self.assertIn("price_above", data.iloc[0]["rule_key"])

    def test_add_theme_alert_rule_accepts_theme_stock_id(self):
        from modules.alert_rules import add_alert_rule, read_alert_rules

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alert_rules.csv"
            ok, message = add_alert_rule(
                {
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "rule_type": "主題重大新聞",
                    "target_value": "",
                    "note": "重大新聞主動提醒",
                },
                path=path,
            )
            data = read_alert_rules(path=path)

        self.assertTrue(ok, message)
        self.assertEqual(data.iloc[0]["rule_key"], "theme_major_news")
        self.assertEqual(data.iloc[0]["stock_id"], "THEME:記憶體")

    def test_add_theme_chip_alert_rule_accepts_optional_target(self):
        from modules.alert_rules import add_alert_rule, read_alert_rules

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alert_rules.csv"
            ok, message = add_alert_rule(
                {
                    "stock_id": "THEME:記憶體",
                    "stock_name": "記憶體",
                    "rule_type": "族群籌碼轉強",
                    "target_value": "",
                    "note": "大戶與籌碼同步轉強時提醒",
                },
                path=path,
            )
            data = read_alert_rules(path=path)

        self.assertTrue(ok, message)
        self.assertEqual(data.iloc[0]["rule_key"], "theme_chip_green")
        self.assertEqual(data.iloc[0]["stock_id"], "THEME:記憶體")


if __name__ == "__main__":
    unittest.main()
