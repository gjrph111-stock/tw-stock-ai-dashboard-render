import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class TodayTaskSettingsTests(unittest.TestCase):
    def test_missing_settings_uses_default_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "today_task_settings.json"
            with patch.dict(os.environ, {"TODAY_TASK_SETTINGS_PATH": str(settings_path)}):
                from modules.today_task_settings import read_today_task_settings

                settings = read_today_task_settings()

        self.assertEqual(settings["preset"], "持股優先")
        self.assertIn("持股風控", settings["custom_order"])
        self.assertIn("重大新聞", settings["custom_order"])

    def test_save_settings_normalizes_custom_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "today_task_settings.json"
            with patch.dict(os.environ, {"TODAY_TASK_SETTINGS_PATH": str(settings_path)}):
                from modules.today_task_settings import read_today_task_settings, save_today_task_settings

                ok, message = save_today_task_settings(
                    {
                        "preset": "新聞優先",
                        "custom_order": ["重大新聞", "觀察名單", "不存在", "重大新聞"],
                    }
                )
                settings = read_today_task_settings()

        self.assertTrue(ok, message)
        self.assertEqual(settings["preset"], "新聞優先")
        self.assertEqual(settings["custom_order"][:2], ["重大新聞", "觀察名單"])
        self.assertNotIn("不存在", settings["custom_order"])
        self.assertEqual(settings["custom_order"].count("重大新聞"), 1)

    def test_ordered_today_sections_respects_settings_and_appends_missing_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "today_task_settings.json"
            with patch.dict(os.environ, {"TODAY_TASK_SETTINGS_PATH": str(settings_path)}):
                from modules.today_task_settings import ordered_today_sections, save_today_task_settings

                save_today_task_settings({"preset": "自訂", "custom_order": ["觀察名單", "市場背景"]})
                lines = ordered_today_sections(
                    {
                        "市場背景": ["市場背景：", "- 台股正常"],
                        "觀察名單": ["觀察名單：", "- 2330 台積電"],
                        "持股風控": ["持股風控：", "- 先看停損"],
                    }
                )

        text = "\n".join(lines)
        self.assertLess(text.index("觀察名單："), text.index("市場背景："))
        self.assertIn("持股風控：", text)


if __name__ == "__main__":
    unittest.main()
