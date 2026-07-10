import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WatchlistIntradayAlertsTests(unittest.TestCase):
    def test_format_buy_zone_alert_message_matches_requested_template(self):
        from modules.watchlist_intraday_alerts import format_buy_zone_alert_message

        message = format_buy_zone_alert_message(
            {
                "stock_id": "2330",
                "stock_name": "台積電",
                "current_price": 2420,
                "buy_zone": "2380.00 ～ 2428.00",
                "take_profit_zone": "2465.00",
                "stop_loss_zone": "2309.00",
                "quality_label": "剛進買進區",
                "quality_note": "價格剛進入區間，先確認量價與新聞風險。",
            }
        )

        self.assertEqual(
            message,
            "📊2330/台積電📈   現價：2420\n\n"
            "➕買入區間：2380.00 ～ 2428.00\n\n"
            "✔️停利區間：2465.00\n\n"
            "🚫停損區間：2309.00\n\n"
            "⭐️命中品質：剛進買進區\n\n"
            "⚠️注意事項：價格剛進入區間，先確認量價與新聞風險。",
        )

    def test_format_buy_zone_alert_message_includes_notification_policy(self):
        from modules.watchlist_intraday_alerts import format_buy_zone_alert_message

        message = format_buy_zone_alert_message(
            {
                "stock_id": "4958",
                "stock_name": "臻鼎-KY",
                "current_price": 591,
                "buy_zone": "575.67 ～ 602.40",
                "take_profit_zone": "659.00",
                "stop_loss_zone": "450.00",
                "quality_label": "量價轉強",
                "risk_light": "黃燈",
                "chip_signal_light": "黃燈",
                "chip_signal_label": "籌碼觀察",
                "notification_policy": "保守提醒",
                "quality_note": "量能或族群資金轉強，但仍需確認是否追價過熱。",
            }
        )

        self.assertIn("📣提醒分級：保守提醒", message)
        self.assertIn("現價：591", message)

    def test_evaluate_buy_zone_quality_prioritizes_news_risk_and_stop_gap(self):
        from modules.watchlist_intraday_alerts import evaluate_buy_zone_quality

        risk = evaluate_buy_zone_quality(
            current_price=101,
            zone=(100, 110),
            stop_loss=99,
            row={"news_risk_status": "重大新聞風險未解除", "volume_ratio": 1.8},
        )
        near_stop = evaluate_buy_zone_quality(
            current_price=101,
            zone=(100, 110),
            stop_loss=99,
            row={"volume_ratio": 1.8},
        )

        self.assertEqual(risk["quality_label"], "新聞風險未解除")
        self.assertIn("先不要只因到價就行動", risk["quality_note"])
        self.assertEqual(near_stop["quality_label"], "接近停損")
        self.assertIn("離停損太近", near_stop["quality_note"])

    def test_evaluate_buy_zone_quality_marks_volume_strength_and_new_entry(self):
        from modules.watchlist_intraday_alerts import evaluate_buy_zone_quality

        overheated = evaluate_buy_zone_quality(
            current_price=109,
            zone=(100, 110),
            stop_loss=92,
            row={"volume_ratio": 2.2, "rsi": 78},
        )
        volume_strong = evaluate_buy_zone_quality(
            current_price=106,
            zone=(100, 110),
            stop_loss=92,
            row={"volume_ratio": 1.6, "rotation_status": "法人同步流入"},
        )
        new_entry = evaluate_buy_zone_quality(
            current_price=101,
            zone=(100, 110),
            stop_loss=92,
            row={"volume_ratio": 0.9},
        )

        self.assertEqual(overheated["quality_label"], "追價過熱")
        self.assertIn("接近買進區上緣", overheated["quality_note"])
        self.assertEqual(volume_strong["quality_label"], "量價轉強")
        self.assertIn("仍需確認是否追價過熱", volume_strong["quality_note"])
        self.assertEqual(new_entry["quality_label"], "剛進買進區")
        self.assertIn("剛進入買進區", new_entry["quality_note"])

    def test_evaluate_buy_zone_quality_returns_chase_heat(self):
        from modules.watchlist_intraday_alerts import evaluate_buy_zone_quality

        hot = evaluate_buy_zone_quality(
            current_price=109,
            zone=(100, 110),
            stop_loss=92,
            row={"volume_ratio": 2.4, "rsi": 80},
        )
        cool = evaluate_buy_zone_quality(
            current_price=101,
            zone=(100, 110),
            stop_loss=92,
            row={"volume_ratio": 0.9, "rsi": 55},
        )

        self.assertEqual(hot["chase_heat"], "追價過熱")
        self.assertIn("上緣", hot["chase_heat_note"])
        self.assertEqual(cool["chase_heat"], "低風險到價")

    def test_intraday_alerts_suppress_overheated_chase_heat(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_intraday_alerts import build_chase_suppression_review, build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "4958",
                    "stock_name": "臻鼎-KY",
                    "close": 601,
                    "readiness_score": 92,
                    "preferred_buy_zone": "575.67 ～ 602.40",
                    "buy_price_zone": "575.67 ～ 602.40",
                    "resistance": 659,
                    "short_stop": 450,
                    "volume_ratio": 2.8,
                    "rsi": 82,
                    "error": "",
                }
            ]
        )

        result = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=True, use_realtime=False, preference=profile_for_mode("積極"))

        self.assertEqual(result["created"], 0)
        self.assertEqual(result["chase_suppressed"], 1)
        self.assertEqual(len(result["suppressed_alerts"]), 1)
        self.assertIn("追價過熱", result["message"])
        review = build_chase_suppression_review(result)
        self.assertEqual(review["status"], "ok")
        self.assertEqual(review["suppressed_count"], 1)
        self.assertIn("4958", review["text"])

    def test_build_watchlist_buy_zone_alerts_marks_created_and_skipped(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "close": 2420,
                    "readiness_score": 91,
                    "preferred_buy_zone": "2400 ～ 2450",
                    "buy_price_zone": "2400 ～ 2450",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "error": "",
                },
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 90,
                    "readiness_score": 86,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
            ]
        )

        with patch("modules.watchlist_intraday_alerts.log_alert") as mocked_log:
            mocked_log.side_effect = [
                {"ok": True, "skipped": False, "message": "已寫入提醒紀錄。"},
            ]
            result = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=True, preference=profile_for_mode("積極"))

        self.assertEqual(result["status"], "triggered")
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["skipped"], 0)
        self.assertEqual(len(result["alerts"]), 1)
        self.assertEqual(result["alerts"][0]["stock_id"], "2330")
        self.assertIn("quality_label", result["alerts"][0])
        self.assertIn("現價：2420", result["alerts"][0]["message"])
        self.assertIn("➕買入區間：2400 ～ 2450", result["alerts"][0]["message"])
        self.assertIn("⭐️命中品質：", result["alerts"][0]["message"])

    def test_red_composite_chip_signal_suppresses_telegram_alerts(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2408",
                    "stock_name": "南亞科",
                    "close": 73,
                    "readiness_score": 88,
                    "preferred_buy_zone": "72 ～ 75",
                    "buy_price_zone": "72 ～ 75",
                    "resistance": 88,
                    "short_stop": 69,
                    "major_holder_direction": "decrease",
                    "major_holder_streak_count": 2,
                    "institutional_net": -900,
                    "margin_change": 300,
                    "short_change": 40,
                    "error": "",
                }
            ]
        )

        result = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=True, preference=profile_for_mode("積極"))

        self.assertEqual(result["created"], 0)
        self.assertEqual(result["red_suppressed"], 1)

    def test_red_light_category_policy_can_allow_chip_red_alerts(self):
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 90,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "resistance": 92,
                    "short_stop": 76,
                    "major_holder_direction": "decrease",
                    "major_holder_streak_count": 2,
                    "institutional_net": -900,
                    "margin_change": 300,
                    "short_change": 40,
                    "error": "",
                }
            ]
        )
        preference = {
            "mode": "積極",
            "min_ai_score": 0,
            "intraday_allowed_quality_labels": ["量價轉強", "剛進買進區", "到價觀察"],
            "intraday_allowed_risk_lights": ["綠燈", "黃燈", "紅燈"],
            "red_light_intraday_policy": "report_only",
            "red_light_category_policies": {"籌碼紅燈": "push"},
        }

        with patch("modules.watchlist_intraday_alerts.log_alert", return_value={"ok": True, "skipped": False}):
            result = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=True, use_realtime=False, preference=preference)

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["alerts"][0]["notification_policy"], "分類允許推播")
        self.assertIn("品質判讀", result["alerts"][0]["message"])

    def test_build_watchlist_buy_zone_alerts_groups_same_industry_messages(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts, format_watchlist_buy_zone_alert_summary

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "4958",
                    "stock_name": "臻鼎-KY",
                    "industry": "PCB / 載板",
                    "close": 591,
                    "readiness_score": 82,
                    "preferred_buy_zone": "575.67 ～ 602.40",
                    "buy_price_zone": "575.67 ～ 602.40",
                    "resistance": 659,
                    "short_stop": 450,
                    "volume_ratio": 1.6,
                    "error": "",
                },
                {
                    "stock_id": "3037",
                    "stock_name": "欣興",
                    "industry": "PCB / 載板",
                    "close": 980,
                    "readiness_score": 78,
                    "preferred_buy_zone": "964.55 ～ 993.80",
                    "buy_price_zone": "964.55 ～ 993.80",
                    "resistance": 1115,
                    "short_stop": 811,
                    "volume_ratio": 1.5,
                    "error": "",
                },
            ]
        )

        result = build_watchlist_buy_zone_alerts(
            cache=cache,
            record_alerts=False,
            preference=profile_for_mode("積極"),
        )
        summary = format_watchlist_buy_zone_alert_summary(result)

        self.assertEqual(result["created"], 2)
        self.assertEqual(result["message_count"], 1)
        self.assertEqual(len(result["messages"]), 1)
        self.assertIn("PCB / 載板族群買進區提醒", result["messages"][0])
        self.assertIn("4958/臻鼎-KY", result["messages"][0])
        self.assertIn("3037/欣興", result["messages"][0])
        self.assertIn("合併 1 則", summary)

    def test_conservative_preference_filters_intraday_alerts(self):
        from modules.recommendation_preferences import profile_for_mode
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "close": 2420,
                    "readiness_score": 91,
                    "preferred_buy_zone": "2400 ～ 2450",
                    "buy_price_zone": "2400 ～ 2450",
                    "news_risk_status": "重大新聞風險未解除",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "error": "",
                },
                {
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "close": 82,
                    "readiness_score": 86,
                    "preferred_buy_zone": "80 ～ 85",
                    "buy_price_zone": "80 ～ 85",
                    "volume_ratio": 1.6,
                    "resistance": 92,
                    "short_stop": 77,
                    "error": "",
                },
                {
                    "stock_id": "2303",
                    "stock_name": "聯電",
                    "close": 165.5,
                    "readiness_score": 30,
                    "preferred_buy_zone": "165.4 ～ 165.9",
                    "buy_price_zone": "165.4 ～ 165.9",
                    "resistance": 185.5,
                    "short_stop": 116.5,
                    "error": "",
                },
            ]
        )

        result = build_watchlist_buy_zone_alerts(
            cache=cache,
            record_alerts=False,
            preference=profile_for_mode("保守"),
        )

        self.assertEqual([row["stock_id"] for row in result["alerts"]], ["2344"])
        self.assertEqual(result["alerts"][0]["quality_label"], "量價轉強")

    def test_summary_distinguishes_preview_from_telegram_send(self):
        from modules.watchlist_intraday_alerts import format_watchlist_buy_zone_alert_summary

        preview = format_watchlist_buy_zone_alert_summary({"record_alerts": False, "created": 2, "skipped": 0})
        sent = format_watchlist_buy_zone_alert_summary({"record_alerts": True, "created": 2, "skipped": 0})

        self.assertIn("本機預覽命中 2 檔，合併 2 則，未推播", preview)
        self.assertIn("已送出 2 則，涵蓋 2 檔", sent)


if __name__ == "__main__":
    unittest.main()
