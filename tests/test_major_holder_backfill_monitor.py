import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class MajorHolderBackfillMonitorTests(unittest.TestCase):
    def test_detects_running_full_backfill_process_and_latest_logs(self):
        from modules.major_holder_backfill_monitor import build_major_holder_backfill_monitor

        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            out_log = log_dir / "major_holder_full_backfill_20260704_185203.out.log"
            err_log = log_dir / "major_holder_full_backfill_20260704_185203.err.log"
            out_log.write_text("started\n", encoding="utf-8")
            err_log.write_text("", encoding="utf-8")
            processes = [
                {
                    "pid": 22564,
                    "name": "python.exe",
                    "command_line": "python scripts/backfill_major_holders.py --tdcc-history-only --all --priority",
                }
            ]

            status = build_major_holder_backfill_monitor(processes=processes, log_dir=log_dir)

        self.assertEqual(status["status"], "running")
        self.assertEqual(status["pid"], 22564)
        self.assertTrue(status["latest_stdout_log"].endswith(".out.log"))
        self.assertTrue(status["latest_stderr_log"].endswith(".err.log"))
        self.assertGreater(status["latest_stdout_size"], 0)

    def test_ignores_status_commands_and_reports_idle(self):
        from modules.major_holder_backfill_monitor import build_major_holder_backfill_monitor

        processes = [
            {
                "pid": 11,
                "name": "python.exe",
                "command_line": "python scripts/backfill_major_holders.py --status",
            }
        ]

        status = build_major_holder_backfill_monitor(processes=processes, log_dir=Path("missing"))

        self.assertEqual(status["status"], "idle")
        self.assertEqual(status["pid"], "")


if __name__ == "__main__":
    unittest.main()
