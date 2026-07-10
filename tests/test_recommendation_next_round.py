import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecommendationNextRoundTests(unittest.TestCase):
    def test_manual_weight_adjustment_overrides_auto_adjustment(self):
        from modules.recommendation_weighting import save_manual_weight_adjustment, score_adjustment_for

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "weights.json"
            save_manual_weight_adjustment(
                "100元以下",
                "AI分數最高",
                "量價轉強",
                12,
                "使用者手動提高記憶體低價股權重",
                path=path,
            )
            result = score_adjustment_for(
                None,
                price_bucket="100元以下",
                recommendation_type="AI分數最高",
                quality_label="量價轉強",
                path=path,
            )

        self.assertEqual(result["score_adjustment"], 12)
        self.assertEqual(result["source"], "manual")

    def test_weight_template_adds_manual_adjustments(self):
        from modules.recommendation_weighting import apply_weight_template, score_adjustment_for

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "weights.json"
            payload = apply_weight_template("保守風控", path=path)
            result = score_adjustment_for(
                payload,
                price_bucket="全部",
                recommendation_type="全部",
                quality_label="新聞風險未解除",
                path=path,
            )

        self.assertEqual(result["source"], "manual")
        self.assertLess(result["score_adjustment"], 0)

    def test_red_light_alerts_are_suppressed_when_recording_telegram_alerts(self):
        from modules.watchlist_intraday_alerts import build_watchlist_buy_zone_alerts

        cache = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "latest_price": 2420,
                    "readiness_score": 95,
                    "preferred_buy_zone": "2400 ～ 2450",
                    "resistance": 2500,
                    "short_stop": 2360,
                    "news_risk_status": "重大新聞風險未解除",
                    "error": "",
                }
            ]
        )
        prefs = {
            "mode": "積極",
            "min_ai_score": 0,
            "intraday_allowed_quality_labels": ["新聞風險未解除"],
            "intraday_allowed_risk_lights": ["紅燈"],
        }

        preview = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=False, use_realtime=False, preference=prefs)
        telegram = build_watchlist_buy_zone_alerts(cache=cache, record_alerts=True, use_realtime=False, preference=prefs)

        self.assertEqual(preview["created"], 1)
        self.assertEqual(telegram["created"], 0)
        self.assertEqual(telegram["red_suppressed"], 1)

    def test_recommendation_effectiveness_summary_keeps_quality_and_theme(self):
        from modules.watchlist_recommendation_effectiveness import summarize_watchlist_recommendation_effectiveness

        detail = pd.DataFrame(
            [
                {
                    "price_bucket": "100元以下",
                    "recommendation_type": "AI分數最高",
                    "quality_label": "量價轉強",
                    "risk_light": "綠燈",
                    "theme_group": "記憶體",
                    "data_status": "ok",
                    "ai_score": 80,
                    "return_1d_pct": 1,
                    "return_3d_pct": 2,
                    "return_5d_pct": 3,
                    "result_3d": "命中",
                }
            ]
        )

        summary = summarize_watchlist_recommendation_effectiveness(detail)

        self.assertIn("quality_label", summary.columns)
        self.assertIn("theme_group", summary.columns)
        self.assertEqual(summary.iloc[0]["quality_label"], "量價轉強")
        self.assertEqual(summary.iloc[0]["theme_group"], "記憶體")

    def test_recommendation_trade_review_links_later_trade(self):
        from modules.recommendation_trade_review import build_recommendation_trade_review

        history = pd.DataFrame(
            [
                {
                    "generated_at": "2026-07-01 08:30:00",
                    "generated_date": "2026-07-01",
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "price_bucket": "1000元以上",
                    "recommendation_type": "AI分數最高",
                    "ai_score": 90,
                }
            ]
        )
        trades = pd.DataFrame(
            [
                {
                    "date": "2026-07-02",
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "side": "買進",
                    "shares": 1000,
                    "price": 2400,
                }
            ]
        )

        result = build_recommendation_trade_review(history=history, trades=trades)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["matched_count"], 1)
        self.assertEqual(result["rows"].iloc[0]["trade_status"], "推薦後有進場")

    def test_recommendation_trade_review_tracks_take_profit_after_entry(self):
        from modules.recommendation_trade_review import build_recommendation_trade_review

        history = pd.DataFrame(
            [
                {
                    "generated_at": "2026-07-01 08:30:00",
                    "generated_date": "2026-07-01",
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "recommendation_type": "進入買入區",
                    "take_profit_zone": "2500",
                    "stop_loss_zone": "2300",
                }
            ]
        )
        trades = pd.DataFrame([{"date": "2026-07-02", "stock_id": "2330", "side": "買進", "price": 2400}])
        price_data = {
            "2330": pd.DataFrame(
                [
                    {"date": "2026-07-02", "close": 2400},
                    {"date": "2026-07-04", "close": 2520},
                ]
            )
        }

        result = build_recommendation_trade_review(history=history, trades=trades, price_data_map=price_data)

        row = result["rows"].iloc[0]
        self.assertEqual(row["followup_status"], "達停利")
        self.assertEqual(float(row["latest_close"]), 2520)

    def test_risk_light_for_quality_returns_red_category(self):
        from modules.buy_zone_quality import risk_light_for_quality

        result = risk_light_for_quality("新聞風險未解除", {})

        self.assertEqual(result["risk_light"], "紅燈")
        self.assertEqual(result["red_light_category"], "新聞紅燈")

    def test_classify_red_light_category_splits_red_reasons(self):
        from modules.buy_zone_quality import classify_red_light_category

        self.assertEqual(classify_red_light_category("新聞風險未解除", {}), "新聞紅燈")
        self.assertEqual(classify_red_light_category("追價過熱", {}), "追價紅燈")
        self.assertEqual(classify_red_light_category("接近停損", {"force_stop_red": True}), "停損紅燈")
        self.assertEqual(classify_red_light_category("到價觀察", {"chip_signal_light": "紅燈"}), "籌碼紅燈")

    def test_red_light_recommendation_review_summarizes_chip_reasons(self):
        from modules.recommendation_trade_review import summarize_red_light_recommendations

        history = pd.DataFrame(
            [
                {
                    "generated_date": "2026-07-01",
                    "stock_id": "2344",
                    "stock_name": "華邦電",
                    "risk_light": "紅燈",
                    "red_light_category": "大戶與法人同步偏弱",
                    "chip_signal_light": "紅燈",
                    "chip_signal_label": "籌碼同步偏弱",
                },
                {
                    "generated_date": "2026-07-01",
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "risk_light": "綠燈",
                    "red_light_category": "",
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                },
            ]
        )

        summary = summarize_red_light_recommendations(history)

        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["red_count"], 1)
        self.assertEqual(summary["top_reasons"][0]["reason"], "大戶與法人同步偏弱")
        self.assertEqual(summary["top_chip_labels"][0]["label"], "籌碼同步偏弱")


if __name__ == "__main__":
    unittest.main()
