from pathlib import Path
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class RenderYamlStaticTests(unittest.TestCase):
    def test_render_yaml_contains_public_refresh_cron(self):
        content = (PROJECT_ROOT / "render.yaml").read_text(encoding="utf-8")

        self.assertIn("type: cron", content)
        self.assertIn("tw-stock-public-refresh", content)
        self.assertIn("schedule: '30 12 * * 1-5'", content)
        self.assertIn("scripts/auto_refresh_pipeline.py --target render-public", content)


if __name__ == "__main__":
    unittest.main()
