import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ReportImageSettingsTests(unittest.TestCase):
    def test_default_settings_use_readable_handbook_style(self):
        from modules.report_image_settings import read_report_image_settings

        with tempfile.TemporaryDirectory() as tmp:
            settings = read_report_image_settings(path=Path(tmp) / "missing.json")

        self.assertEqual(settings["style"], "手帳版")
        self.assertEqual(settings["font_name"], "kaiu.ttf")
        self.assertIn("風險", settings["pre_section_order"])
        self.assertIn("持股", settings["after_section_order"])

    def test_save_and_read_settings_normalizes_invalid_values(self):
        from modules.report_image_settings import read_report_image_settings, save_report_image_settings

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report_image_settings.json"
            ok, message = save_report_image_settings(
                {
                    "style": "不存在",
                    "font_name": "mingliu.ttc",
                    "highlight_color": "bad-color",
                    "pre_section_order": ["新聞", "持股"],
                    "after_section_order": ["交易", "風險"],
                },
                path=path,
            )
            settings = read_report_image_settings(path=path)

        self.assertTrue(ok, message)
        self.assertEqual(settings["style"], "手帳版")
        self.assertEqual(settings["font_name"], "mingliu.ttc")
        self.assertEqual(settings["highlight_color"], "#ffd2cc")
        self.assertEqual(settings["pre_section_order"][:2], ["新聞", "持股"])

    def test_ordered_report_sections_changes_image_order_only(self):
        from modules.report_image_settings import ordered_report_sections

        sections = [
            "盤前分析\n一般說明",
            "持股今日短線觀察\n2344 風險",
            "重大新聞\n記憶體風險",
        ]
        settings = {"pre_section_order": ["重大新聞", "持股"], "after_section_order": []}

        ordered = ordered_report_sections("pre", sections, settings)

        self.assertEqual(ordered[0], sections[2])
        self.assertEqual(ordered[1], sections[1])
        self.assertEqual(sections[0], "盤前分析\n一般說明")

    def test_font_candidates_include_user_font_folder_before_system_folder(self):
        from modules.report_image_settings import list_report_image_font_candidates

        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "user"
            system_dir = Path(tmp) / "system"
            user_dir.mkdir()
            system_dir.mkdir()
            (user_dir / "04-HanyiSenty-LotusHandwriting.ttf").write_text("", encoding="utf-8")
            (user_dir / "SameName.ttf").write_text("", encoding="utf-8")
            (system_dir / "SameName.ttf").write_text("", encoding="utf-8")
            (system_dir / "kaiu.ttf").write_text("", encoding="utf-8")

            fonts = list_report_image_font_candidates(font_dirs=[user_dir, system_dir], include_sources=True)

        names = [row["name"] for row in fonts]
        self.assertIn("04-HanyiSenty-LotusHandwriting.ttf", names)
        self.assertEqual(names.count("SameName.ttf"), 1)
        same_name = next(row for row in fonts if row["name"] == "SameName.ttf")
        self.assertEqual(Path(same_name["path"]).parent.name, "user")


if __name__ == "__main__":
    unittest.main()
