import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class DashboardNavigationTests(unittest.TestCase):
    def test_top_navigation_keeps_only_main_workflow_pages(self):
        from modules.ui_components import top_nav_items

        labels = [label for label, _ in top_nav_items()]

        self.assertEqual(labels[:3], ["首頁", "持股管理", "觀察名單"])
        self.assertIn("市場雷達", labels)
        self.assertNotIn("資料來源", labels)
        self.assertNotIn("提醒規則", labels)
        self.assertNotIn("交易檢討", labels)


if __name__ == "__main__":
    unittest.main()
