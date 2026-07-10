import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class MarketRadarTests(unittest.TestCase):
    def test_build_radar_rows_from_profiles_fallback(self):
        from modules.market_radar import build_radar_rows_from_profiles

        profiles = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "market": "上市", "industry": "半導體", "close": 1000, "total_score": 70, "price_date": "2026-06-30"},
                {"stock_id": "2344", "stock_name": "華邦電", "market": "上市", "industry": "半導體", "close": 20, "total_score": 45, "price_date": "2026-06-30"},
            ]
        )

        data = build_radar_rows_from_profiles(profiles)

        self.assertEqual(len(data), 2)
        self.assertGreater(data.iloc[0]["amount"], 0)
        self.assertIn("full_market_stock_profiles", set(data["source"]))
        self.assertIn("sub_industry", data.columns)
        self.assertIn("theme_group", data.columns)
        self.assertEqual(data.loc[data["stock_id"] == "2330", "sub_industry"].iloc[0], "晶圓代工")
        self.assertEqual(data.loc[data["stock_id"] == "2344", "sub_industry"].iloc[0], "記憶體")
        self.assertNotIn("cost", data.columns)
        self.assertNotIn("shares", data.columns)

    def test_summarize_market_radar_finds_strong_and_weak_industries(self):
        from modules.market_radar import summarize_market_radar

        data = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體", "change_pct": 2.0, "amount": 1000, "volume_ratio": 1.2},
                {"stock_id": "2344", "stock_name": "華邦電", "industry": "半導體", "change_pct": 1.0, "amount": 500, "volume_ratio": 2.1},
                {"stock_id": "1303", "stock_name": "南亞", "industry": "塑膠", "change_pct": -3.0, "amount": 800, "volume_ratio": 0.8},
            ]
        )

        summary = summarize_market_radar(data)

        self.assertEqual(summary["top_industry"], "半導體")
        self.assertEqual(summary["weak_industry"], "塑膠")
        self.assertEqual(summary["volume_leaders"][0]["stock_id"], "2344")

    def test_validate_public_radar_payload_rejects_private_fields(self):
        from modules.market_radar import validate_public_radar_frame

        data = pd.DataFrame([{"stock_id": "2330", "stock_name": "台積電", "shares": 1000}])

        with self.assertRaisesRegex(ValueError, "shares"):
            validate_public_radar_frame(data)

    def test_build_market_radar_snapshot_uses_local_sources_only(self):
        from modules.market_radar import build_market_radar_snapshot

        realtime = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "market": "上市",
                    "industry": "半導體",
                    "price": 1000,
                    "change_pct": 1.2,
                    "volume": 1000,
                    "amount": 1_000_000,
                    "volume_ratio": 1.1,
                    "snapshot_time": "2026-07-01 13:30:00",
                    "source": "realtime_stock_snapshot",
                }
            ]
        )

        with patch("modules.market_radar.read_market_radar_snapshot", return_value=pd.DataFrame()), patch(
            "modules.market_radar.build_radar_rows_from_realtime_cache", return_value=realtime
        ), patch("modules.market_radar.build_radar_rows_from_profiles", return_value=pd.DataFrame()), patch(
            "modules.market_radar.write_market_radar_snapshot", return_value=True
        ):
            data, status = build_market_radar_snapshot(write_cache=True)

        self.assertEqual(len(data), 1)
        self.assertEqual(status["source"], "realtime_stock_snapshot")
        self.assertNotIn("FinMind", status["message"])
        self.assertNotIn("板塊圖", status["message"])

    def test_theme_filters_match_common_watch_groups(self):
        from modules.market_radar import theme_filter_options

        options = theme_filter_options()

        self.assertIn("半導體", options)
        self.assertIn("AI", options)
        self.assertIn("記憶體", options)
        self.assertIn("晶圓代工", options)
        self.assertIn("IC 設計", options)
        self.assertIn("AI 伺服器", options)
        self.assertIn("散熱", options)
        self.assertIn("光通訊", options)
        self.assertIn("電子零組件", options)
        self.assertIn("持股", options)
        self.assertIn("觀察名單", options)

    def test_theme_filter_uses_sub_industry(self):
        from modules.market_radar import filter_radar_by_theme

        data = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "industry": "半導體", "sub_industry": "記憶體", "theme_group": "記憶體"},
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體", "sub_industry": "晶圓代工", "theme_group": "半導體"},
            ]
        )

        filtered = filter_radar_by_theme(data, "記憶體")

        self.assertEqual(list(filtered["stock_id"]), ["2344"])

    def test_summarize_theme_comparison_returns_safe_peer_rows(self):
        from modules.market_radar import summarize_theme_comparison

        data = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "industry": "半導體", "sub_industry": "記憶體", "theme_group": "記憶體", "change_pct": 2.0, "amount": 1000, "volume_ratio": 1.5},
                {"stock_id": "2408", "stock_name": "南亞科", "industry": "半導體", "sub_industry": "記憶體", "theme_group": "記憶體", "change_pct": -1.0, "amount": 500, "volume_ratio": 1.1},
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體", "sub_industry": "晶圓代工", "theme_group": "半導體", "change_pct": 0.5, "amount": 800, "volume_ratio": 0.9},
            ]
        )

        summary = summarize_theme_comparison(data, "記憶體")

        self.assertEqual(summary["topic"], "記憶體")
        self.assertEqual(summary["stock_count"], 2)
        self.assertEqual(summary["strong_rows"][0]["stock_id"], "2344")
        self.assertNotIn("shares", summary["peer_rows"][0])


if __name__ == "__main__":
    unittest.main()
