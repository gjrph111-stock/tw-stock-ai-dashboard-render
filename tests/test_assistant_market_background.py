import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class AssistantMarketBackgroundTests(unittest.TestCase):
    def test_format_market_background_lines_combines_trend_radar_and_derivatives(self):
        from modules.personal_assistant import _format_market_background_lines

        lines = _format_market_background_lines(
            market_trend={"market_status": "正常觀察", "chase_advice": "避免追高。"},
            market_radar={
                "top_industry": "半導體",
                "weak_industry": "塑膠",
                "theme_rows": [{"sub_industry": "記憶體", "weighted_change": 2.1, "total_amount": 1000}],
            },
            derivatives={"latest_date": "2026-06-30", "vix": {"vix": 18.5}, "institutional": {"net": 1200}},
        )
        text = "\n".join(lines)

        self.assertIn("大盤：正常觀察", text)
        self.assertIn("市場雷達：最強 半導體｜最弱 塑膠", text)
        self.assertIn("細產業輪動：記憶體 +2.10%", text)
        self.assertIn("期權：2026-06-30｜VIX 18.50｜法人淨額 1,200", text)

    def test_format_market_background_lines_includes_us_tech_context(self):
        from modules.personal_assistant import _format_market_background_lines

        lines = _format_market_background_lines(
            market_trend={
                "market_status": "正常觀察",
                "chase_advice": "避免追高。",
                "us_tech_status": "美股半導體偏強",
                "us_tech_detail": "費半 +1.20%｜那斯達克 +0.80%",
            },
            market_radar={"top_industry": "半導體", "weak_industry": "塑膠"},
            derivatives={},
        )
        text = "\n".join(lines)

        self.assertIn("美股：美股半導體偏強｜費半 +1.20%｜那斯達克 +0.80%", text)

    def test_market_background_lines_warn_on_us_taiwan_semiconductor_divergence(self):
        from modules.personal_assistant import _format_market_background_lines

        lines = _format_market_background_lines(
            market_trend={
                "market_status": "正常觀察",
                "chase_advice": "避免追高。",
                "us_tech_status": "美股半導體偏強",
                "us_tech_detail": "費半 +1.20%｜那斯達克 +0.80%",
            },
            market_radar={
                "top_industry": "電子零組件",
                "weak_industry": "半導體",
                "industry_rows": [{"industry": "半導體", "weighted_change": -1.4}],
            },
            derivatives={},
        )
        text = "\n".join(lines)

        self.assertIn("台股 vs 美股半導體：外強內弱，先觀察不追價", text)

    def test_finmind_reply_is_secret_safe(self):
        from modules.personal_assistant import _format_finmind_reply

        text = _format_finmind_reply(
            {
                "enabled": True,
                "token_configured": True,
                "status": "已設定",
                "message": "FinMind token 已設定；首頁不主動查詢配額。",
            }
        )

        self.assertIn("Token：已設定", text)
        self.assertNotIn("eyJ", text)
        self.assertNotIn("Bearer", text)

    def test_today_reply_uses_daily_summary_and_market_background(self):
        from modules.personal_assistant import _format_today_reply

        context = {
            "summary": {"generated_at": "2026-07-01 08:00:00", "headline": "今日摘要", "status": "可觀察"},
            "priority_actions": [{"title": "資料健康", "status": "需確認", "next_step": "重建快取"}],
            "watchlist_focus": [{"stock_id": "2330", "stock_name": "台積電", "status": "觀察", "buy_zone": "950-980", "missing": "等量價"}],
            "market_trend_summary": {"market_status": "正常觀察", "chase_advice": "避免追高。"},
            "market_radar_summary": {"top_industry": "半導體", "weak_industry": "塑膠"},
            "derivatives_summary": {},
            "dont_do": ["不要追高"],
        }

        text = _format_today_reply(context)

        self.assertIn("【今日看盤任務】", text)
        self.assertIn("市場背景", text)
        self.assertIn("資料健康：需確認", text)
        self.assertIn("2330 台積電", text)

    def test_today_reply_respects_task_section_order(self):
        from modules.personal_assistant import _format_today_reply

        context = {
            "summary": {"generated_at": "2026-07-01 08:00:00", "headline": "今日摘要", "status": "可觀察"},
            "priority_actions": [{"title": "持股風控", "status": "需確認", "next_step": "先看停損"}],
            "watchlist_focus": [{"stock_id": "2330", "stock_name": "台積電", "status": "觀察", "buy_zone": "950-980", "missing": "等量價"}],
            "market_trend_summary": {"market_status": "正常觀察", "chase_advice": "避免追高。"},
            "market_radar_summary": {"top_industry": "半導體", "weak_industry": "塑膠"},
            "derivatives_summary": {},
            "dont_do": ["不要追高"],
        }

        with patch(
            "modules.personal_assistant.read_today_task_settings",
            return_value={"preset": "觀察名單優先", "custom_order": ["觀察名單", "市場背景", "持股風控", "今日不要做"]},
        ):
            text = _format_today_reply(context)

        self.assertLess(text.index("觀察名單："), text.index("市場背景："))
        self.assertLess(text.index("市場背景："), text.index("持股風控："))

    def test_today_reply_includes_alert_effectiveness_in_trade_discipline(self):
        from modules.personal_assistant import _format_today_reply

        context = {
            "summary": {"generated_at": "2026-07-01 08:00:00", "headline": "今日摘要", "status": "可觀察"},
            "priority_actions": [],
            "watchlist_focus": [],
            "market_trend_summary": {},
            "market_radar_summary": {},
            "derivatives_summary": {},
            "dont_do": [],
            "alert_effectiveness_summary": {
                "status": "ok",
                "top_alert_type": "族群資金轉強",
                "win_rate_3d_pct": 66.7,
                "signal_quality": "相對有效",
            },
        }

        text = _format_today_reply(context)

        self.assertIn("提醒成效：族群資金轉強", text)
        self.assertIn("3日命中率 66.7%", text)

    def test_market_radar_summary_falls_back_when_cache_is_empty(self):
        from modules.personal_assistant import _build_market_radar_summary

        radar_rows = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體", "change_pct": 1.2, "amount": 1000, "volume_ratio": 1.1},
                {"stock_id": "1303", "stock_name": "南亞", "industry": "塑膠", "change_pct": -0.5, "amount": 500, "volume_ratio": 0.9},
            ]
        )

        with patch("modules.personal_assistant.read_market_radar_snapshot", return_value=pd.DataFrame()), patch(
            "modules.personal_assistant.build_market_radar_snapshot", return_value=(radar_rows, {"status": "fallback"})
        ):
            summary = _build_market_radar_summary()

        self.assertEqual(summary["row_count"], 2)
        self.assertEqual(summary["top_industry"], "半導體")


if __name__ == "__main__":
    unittest.main()
