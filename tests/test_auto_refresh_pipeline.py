import unittest
import os

from scripts.auto_refresh_pipeline import build_pipeline_steps


class AutoRefreshPipelineTests(unittest.TestCase):
    def test_local_target_contains_sync_backfill_and_snapshots(self):
        steps = build_pipeline_steps("local", deploy=False, full_market_all=False, backfill_limit=90)
        names = [step.name for step in steps]

        self.assertEqual(
            names,
            [
                "本機盤後同步",
                "增量補全市場資料",
                "補最新全市場 400 張大戶",
                "增量補 400 張大戶近三個月歷史",
                "重建市場雷達摘要",
                "重建提醒成效檢討",
                "重建推薦成效檢討",
                "重建籌碼燈號成效摘要",
                "重建推薦自動調權",
                "產生每日推薦復盤",
                "重建私人手機快照",
                "重建公開選股快照",
            ],
        )
        self.assertIn("daily_sync_runner.py", " ".join(steps[0].command))
        self.assertIn("--limit", steps[1].command)
        self.assertIn("90", steps[1].command)
        self.assertIn("backfill_major_holders.py", " ".join(steps[2].command))
        self.assertIn("--tdcc-current-only", steps[2].command)
        self.assertIn("--tdcc-history-only", steps[3].command)
        self.assertIn("--priority", steps[3].command)
        self.assertIn("--limit", steps[3].command)
        self.assertIn("5", steps[3].command)
        self.assertIn("build_market_radar_snapshot", " ".join(steps[4].command))
        self.assertIn("build_alert_effectiveness", " ".join(steps[5].command))
        self.assertIn("build_watchlist_recommendation_effectiveness", " ".join(steps[6].command))
        self.assertIn("summarize_recommendation_chip_effectiveness", " ".join(steps[7].command))
        self.assertIn("build_recommendation_weight_adjustments", " ".join(steps[8].command))
        self.assertIn("export_daily_recommendations", " ".join(steps[9].command))

    def test_picker_target_can_include_netlify_deploy(self):
        steps = build_pipeline_steps("picker", deploy=True, full_market_all=False, backfill_limit=60)
        names = [step.name for step in steps]

        self.assertEqual(names, ["重建公開選股快照", "部署 Netlify 互動選股站"])
        self.assertEqual(steps[1].cwd.name, "picker_site")
        self.assertIn("netlify-cli", " ".join(steps[1].command))
        if os.name == "nt":
            self.assertEqual(steps[1].command[0], "npx.cmd")

    def test_render_public_target_does_not_include_private_snapshot_or_deploy(self):
        steps = build_pipeline_steps("render-public", deploy=False, full_market_all=False, backfill_limit=60)
        names = [step.name for step in steps]

        self.assertEqual(names, ["雲端公開資料同步", "重建公開選股快照"])
        commands = " ".join(" ".join(step.command) for step in steps)
        self.assertNotIn("build_mobile_snapshot.py", commands)
        self.assertNotIn("netlify-cli", commands)


if __name__ == "__main__":
    unittest.main()
