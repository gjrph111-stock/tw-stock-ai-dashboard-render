from __future__ import annotations

import unittest


class ScheduleCenterTests(unittest.TestCase):
    def test_expected_schedule_tasks_include_theme_alerts(self):
        from modules.schedule_center import expected_schedule_tasks

        tasks = expected_schedule_tasks()
        names = {row["task_name"] for row in tasks}

        self.assertIn("CodexStockPreTelegram", names)
        self.assertIn("CodexStockAfterTelegram", names)
        self.assertIn("CodexStockThemeAlerts", names)
        self.assertIn("CodexMajorHolderFullBackfill", names)
        theme = next(row for row in tasks if row["task_name"] == "CodexStockThemeAlerts")
        self.assertEqual(theme["command"], "python run_analysis.py alerts --telegram")
        self.assertEqual(theme["category"], "Telegram")
        major_holder = next(row for row in tasks if row["task_name"] == "CodexMajorHolderFullBackfill")
        self.assertIn("backfill_major_holders.py --scheduled-batch", major_holder["command"])
        self.assertEqual(major_holder["category"], "資料更新")

    def test_parse_schtasks_output_keeps_safe_fields(self):
        from modules.schedule_center import parse_schtasks_detail

        raw = """
TaskName: \\CodexStockThemeAlerts
Next Run Time: 2026/07/03 08:45:00
Last Run Time: 2026/07/02 08:45:00
Last Result: 0
Task To Run: cmd.exe /c cd /d "D:\\CODEX" && "python" run_analysis.py alerts --telegram
"""
        row = parse_schtasks_detail(raw, "CodexStockThemeAlerts")

        self.assertEqual(row["exists"], "true")
        self.assertEqual(row["next_run_time"], "2026/07/03 08:45:00")
        self.assertEqual(row["last_result"], "0")
        self.assertIn("run_analysis.py alerts --telegram", row["task_to_run"])

    def test_build_schedule_center_rows_marks_missing_task(self):
        from modules.schedule_center import build_schedule_center_rows

        def fake_query(task_name: str) -> tuple[int, str]:
            if task_name == "CodexStockThemeAlerts":
                return 0, "TaskName: \\CodexStockThemeAlerts\nNext Run Time: N/A\nLast Result: 0\nTask To Run: python run_analysis.py alerts --telegram"
            return 1, "ERROR: The system cannot find the file specified."

        rows = build_schedule_center_rows(query_runner=fake_query)
        lookup = {row["task_name"]: row for row in rows}

        self.assertEqual(lookup["CodexStockThemeAlerts"]["exists"], "true")
        self.assertEqual(lookup["CodexStockPreTelegram"]["exists"], "false")
        self.assertEqual(lookup["CodexStockPreTelegram"]["status"], "未註冊")

    def test_detect_schedule_overlaps_flags_close_telegram_tasks(self):
        from modules.schedule_center import detect_schedule_overlaps

        rows = [
            {
                "task_name": "CodexStockPreTelegram",
                "label": "盤前 Telegram",
                "category": "Telegram",
                "schedule": "週一到週五 08:30",
                "expected_command": "python run_analysis.py pre --telegram",
            },
            {
                "task_name": "CodexStockThemeAlerts",
                "label": "主題提醒 Telegram",
                "category": "Telegram",
                "schedule": "週一到週五 08:45",
                "expected_command": "python run_analysis.py alerts --telegram",
            },
        ]

        warnings = detect_schedule_overlaps(rows)

        self.assertTrue(warnings)
        self.assertEqual(warnings[0]["risk_level"], "高")
        self.assertIn("時間過近", warnings[0]["reason"])

    def test_detect_schedule_overlaps_flags_duplicate_commands(self):
        from modules.schedule_center import detect_schedule_overlaps

        rows = [
            {
                "task_name": "TaskA",
                "label": "A",
                "category": "Telegram",
                "schedule": "週一到週五 15:30",
                "expected_command": "python run_analysis.py after --telegram",
            },
            {
                "task_name": "TaskB",
                "label": "B",
                "category": "Telegram",
                "schedule": "週一到週五 16:10",
                "task_to_run": "cmd /c python run_analysis.py after --telegram",
                "expected_command": "python run_analysis.py after --telegram",
            },
        ]

        warnings = detect_schedule_overlaps(rows)

        self.assertTrue(any(row["type"] == "duplicate_command" for row in warnings))

    def test_summarize_schedule_center_includes_overlap_count(self):
        from modules.schedule_center import summarize_schedule_center

        rows = [
            {"exists": "true", "task_name": "A", "label": "A", "category": "Telegram", "schedule": "週一到週五 08:30", "expected_command": "python a"},
            {"exists": "true", "task_name": "B", "label": "B", "category": "Telegram", "schedule": "週一到週五 08:40", "expected_command": "python b"},
        ]

        summary = summarize_schedule_center(rows)

        self.assertEqual(summary["overlap_count"], 1)
        self.assertEqual(summary["high_risk_overlap_count"], 1)

    def test_build_schedule_repair_plan_recommends_safe_times_for_known_tasks(self):
        from modules.schedule_center import build_schedule_repair_plan

        rows = [
            {"exists": "true", "task_name": "CodexStockPreTelegram", "label": "盤前 Telegram", "category": "Telegram", "schedule": "週一到週五 08:30", "expected_command": "python run_analysis.py pre --telegram"},
            {"exists": "true", "task_name": "CodexStockThemeAlerts", "label": "主題提醒 Telegram", "category": "Telegram", "schedule": "週一到週五 08:45", "expected_command": "python run_analysis.py alerts --telegram"},
            {"exists": "true", "task_name": "CodexStockFullLocalRefresh1500", "label": "本機完整刷新", "category": "資料更新", "schedule": "週一到週五 15:00", "expected_command": "powershell scripts\\run_full_local_refresh.ps1"},
            {"exists": "true", "task_name": "CodexStockAfterTelegram", "label": "盤後 Telegram", "category": "Telegram", "schedule": "週一到週五 15:30", "expected_command": "python run_analysis.py after --telegram"},
            {"exists": "true", "task_name": "CodexDashboardAfterSync", "label": "Dashboard 盤後同步", "category": "資料更新", "schedule": "週一到週五 15:45", "expected_command": "python scripts/auto_refresh_pipeline.py --target local"},
        ]

        plan = build_schedule_repair_plan(rows)
        actions = {row["task_name"]: row for row in plan["actions"]}

        self.assertEqual(plan["status"], "needs_repair")
        self.assertEqual(actions["CodexStockPreTelegram"]["recommended_time"], "08:25")
        self.assertEqual(actions["CodexStockThemeAlerts"]["recommended_time"], "08:55")
        self.assertEqual(actions["CodexStockFullLocalRefresh1500"]["recommended_time"], "14:45")
        self.assertEqual(actions["CodexStockAfterTelegram"]["recommended_time"], "15:50")
        self.assertEqual(actions["CodexDashboardAfterSync"]["recommended_time"], "16:20")
        self.assertGreaterEqual(plan["overlap_count"], 1)


if __name__ == "__main__":
    unittest.main()
