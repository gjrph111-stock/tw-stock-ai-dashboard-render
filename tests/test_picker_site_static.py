from pathlib import Path
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PickerSiteStaticTests(unittest.TestCase):
    def test_picker_html_contains_page_navigation(self):
        html = (PROJECT_ROOT / "picker_site" / "public" / "index.html").read_text(encoding="utf-8")

        for label in ["總覽", "個股分析", "自選清單", "每日推薦", "AI 盯盤", "Telegram", "使用說明"]:
            self.assertIn(label, html)
        self.assertIn("data-route", html)

    def test_picker_app_uses_hash_router_and_local_storage(self):
        script = (PROJECT_ROOT / "picker_site" / "public" / "assets" / "app.js").read_text(encoding="utf-8")

        self.assertIn("tw_stock_picker_watchlist_v1", script)
        self.assertIn("hashchange", script)
        self.assertIn("renderRoute", script)

    def test_picker_css_has_mobile_bottom_navigation(self):
        css = (PROJECT_ROOT / "picker_site" / "public" / "assets" / "styles.css").read_text(encoding="utf-8")

        self.assertIn(".bottom-nav", css)
        self.assertIn("@media (max-width: 760px)", css)


if __name__ == "__main__":
    unittest.main()
