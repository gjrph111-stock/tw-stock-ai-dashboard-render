import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class NextUpgradePagesStaticTests(unittest.TestCase):
    def test_navigation_hides_consolidated_upgrade_pages(self):
        from modules.ui_components import href_for_page, top_nav_items

        labels = [label for label, _ in top_nav_items()]

        self.assertNotIn("資料來源", labels)
        self.assertNotIn("提醒規則", labels)
        self.assertNotIn("交易檢討", labels)
        self.assertEqual(href_for_page("資料來源"), "/%E5%B8%82%E5%A0%B4%E9%9B%B7%E9%81%94")
        self.assertEqual(href_for_page("提醒規則"), "/%E6%8C%81%E8%82%A1%E7%AE%A1%E7%90%86")
        self.assertEqual(href_for_page("交易檢討"), "/%E6%8C%81%E8%82%A1%E7%AE%A1%E7%90%86")

    def test_upgrade_pages_exist_and_use_research_disclaimer(self):
        pages = [
            ROOT / "pages" / "7_資料來源.py",
            ROOT / "pages" / "8_提醒規則.py",
            ROOT / "pages" / "9_交易檢討.py",
        ]
        for page in pages:
            self.assertTrue(page.exists(), f"{page} should exist")
            source = page.read_text(encoding="utf-8")
            self.assertIn("研究輔助，不構成投資建議", source)
            self.assertIn("已整併", source)

    def test_home_uses_today_task_center_label(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")

        self.assertIn("今日任務中心", source)
        self.assertIn("read_today_task_settings", source)
        self.assertIn("任務排序", source)
        self.assertIn("build_today_chip_tasks", source)
        self.assertIn("籌碼燈號建議", source)

    def test_holdings_page_contains_today_task_order_settings(self):
        source = (ROOT / "pages" / "1_持股管理.py").read_text(encoding="utf-8")

        self.assertIn("今日任務排序設定", source)
        self.assertIn("後台管理：今日任務排序", source)

    def test_holdings_page_contains_alert_effectiveness_review(self):
        source = (ROOT / "pages" / "1_持股管理.py").read_text(encoding="utf-8")

        self.assertIn("提醒成效檢討", source)
        self.assertIn("render_alert_effectiveness_center", source)

    def test_watchlist_page_contains_recommendation_preference_settings(self):
        source = (ROOT / "pages" / "2_觀察名單.py").read_text(encoding="utf-8")

        self.assertIn("推薦偏好設定", source)
        self.assertIn("儲存推薦偏好", source)
        self.assertIn("read_recommendation_preferences", source)
        self.assertIn("籌碼燈號", source)
        self.assertIn("chip_signal_light", source)
        self.assertIn("紅燈推薦檢討", source)
        self.assertIn("summarize_red_light_recommendations", source)
        self.assertIn("紅燈推播控制", source)
        self.assertIn("red_light_intraday_policy", source)
        self.assertIn("一鍵重建推薦", source)
        self.assertIn("rebuild_watchlist_recommendation_bundle", source)
        self.assertIn("優先補 400 張大戶", source)
        self.assertIn("400 張大戶 × 推薦成效", source)
        self.assertIn("build_major_holder_recommendation_crosscheck", source)
        self.assertIn("每日推薦檢討摘要", source)
        self.assertIn("build_recommendation_performance_charts", source)
        self.assertIn("filter_recommendation_performance_rows", source)
        self.assertIn("族群推薦成效排行", source)
        self.assertIn("build_theme_recommendation_performance_rankings", source)
        self.assertIn("推薦成效時間序列", source)
        self.assertIn("build_recommendation_performance_timeseries", source)
        self.assertIn("近7日", source)
        self.assertIn("近14日", source)
        self.assertIn("近30日", source)
        self.assertIn("紅燈策略自動建議", source)
        self.assertIn("build_red_light_policy_suggestions", source)
        self.assertIn("一鍵套用紅燈策略建議", source)
        self.assertIn("apply_red_light_policy_suggestions", source)
        self.assertIn("400 張大戶補資料佇列預覽", source)
        self.assertIn("build_major_holder_backfill_queue", source)
        self.assertIn("分批補資料目標", source)
        self.assertIn("select_major_holder_backfill_batch", source)
        self.assertIn("執行本批 400 張大戶補資料", source)
        self.assertIn("execute_major_holder_backfill_batch", source)
        self.assertIn("入選理由", source)
        self.assertIn("分數拆解", source)
        self.assertIn("build_selection_score_breakdown_chart", source)
        self.assertIn("追價過熱檢討", source)
        self.assertIn("build_chase_suppression_review", source)
        self.assertIn("紅燈策略回測成效", source)
        self.assertIn("build_red_light_policy_backtest", source)
        self.assertIn("build_recommendation_data_repair_hint", source)
        self.assertIn("紅燈細分", source)
        self.assertIn("紅燈分類推播策略", source)
        self.assertIn("summarize_theme_chip_alert_effectiveness", source)
        self.assertIn("勝率守門員", source)
        self.assertIn("勝率策略模擬器", source)
        self.assertIn("build_win_rate_strategy_simulation", source)
        self.assertIn("possible_missed", source)
        self.assertIn("分族群勝率模型", source)
        self.assertIn("group_win_rate_profile", source)

    def test_market_radar_contains_major_holder_backfill_console(self):
        source = (ROOT / "pages" / "6_市場雷達.py").read_text(encoding="utf-8")

        self.assertIn("400 張大戶補資料控制台", source)
        self.assertIn("優先補資料", source)
        self.assertIn("select_priority_major_holder_targets", source)
        self.assertIn("build_major_holder_chip_cross_rows", source)
        self.assertIn("大戶 × 法人交叉判讀", source)
        self.assertIn("完整補完預估", source)
        self.assertIn("build_major_holder_backfill_monitor", source)
        self.assertIn("背景補齊任務", source)
        self.assertIn("build_major_holder_alert_rows", source)
        self.assertIn("400 張大戶連續變化警示", source)
        self.assertIn("build_major_holder_theme_signal_rankings", source)
        self.assertIn("400 張大戶族群燈號", source)
        self.assertIn("推薦籌碼成效", source)
        self.assertIn("summarize_recommendation_chip_effectiveness", source)

    def test_stock_analysis_contains_major_holder_chip_cross_signal(self):
        source = (ROOT / "pages" / "4_個股分析.py").read_text(encoding="utf-8")

        self.assertIn("major_holder_chip_cross_signal", source)
        self.assertIn("大戶 × 法人交叉判讀", source)
        self.assertIn("major_holder_price_reaction_signal", source)
        self.assertIn("大戶 × 股價反應", source)
        self.assertIn("major_holder_composite_chip_signal", source)
        self.assertIn("綜合籌碼燈號", source)
        self.assertIn("勝率守門員", source)


if __name__ == "__main__":
    unittest.main()
