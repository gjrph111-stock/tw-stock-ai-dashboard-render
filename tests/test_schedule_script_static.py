from pathlib import Path
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ScheduleScriptStaticTests(unittest.TestCase):
    def test_register_script_contains_expected_tasks_and_times(self):
        script = (PROJECT_ROOT / "scripts" / "register_dashboard_auto_refresh.ps1").read_text(encoding="utf-8")

        self.assertIn("CodexDashboardAfterSync", script)
        self.assertIn("CodexPickerPublicDeploy", script)
        self.assertIn("15:45", script)
        self.assertIn("20:30", script)
        self.assertIn("auto_refresh_pipeline.py", script)
        self.assertIn("--target local", script)
        self.assertIn("--target picker", script)
        self.assertIn("CodexMajorHolderFullBackfill", script)
        self.assertIn("backfill_major_holders.py --scheduled-batch", script)

    def test_repair_schedule_conflicts_script_contains_safe_staggered_times(self):
        script = (PROJECT_ROOT / "scripts" / "repair_codex_schedule_conflicts.ps1").read_text(encoding="utf-8")

        self.assertIn("CodexStockPreTelegram", script)
        self.assertIn("CodexStockThemeAlerts", script)
        self.assertIn("CodexStockFullLocalRefresh1500", script)
        self.assertIn("CodexStockAfterTelegram", script)
        self.assertIn("CodexDashboardAfterSync", script)
        self.assertIn("08:25", script)
        self.assertIn("08:55", script)
        self.assertIn("14:45", script)
        self.assertIn("15:50", script)
        self.assertIn("16:20", script)
        self.assertIn("run_intraday_monitor.ps1", script)


if __name__ == "__main__":
    unittest.main()
