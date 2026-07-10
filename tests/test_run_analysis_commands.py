import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CODEX_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(CODEX_ROOT))


class RunAnalysisCommandsTests(unittest.TestCase):
    def test_dashboard_assistant_commands_include_today_finmind_and_radar(self):
        from run_analysis import build_parser

        parser = build_parser()
        command_action = next(action for action in parser._actions if action.dest == "command")

        self.assertIn("today", command_action.choices)
        self.assertIn("finmind", command_action.choices)
        self.assertIn("radar", command_action.choices)
        self.assertIn("heatmap", command_action.choices)
        self.assertIn("news", command_action.choices)
        self.assertIn("alerts", command_action.choices)
        self.assertIn("alertreview", command_action.choices)
        self.assertIn("backtest", command_action.choices)
        self.assertIn("recommend", command_action.choices)
        self.assertIn("recommendreview", command_action.choices)
        self.assertIn("recommendexport", command_action.choices)
        self.assertIn("winsim", command_action.choices)


if __name__ == "__main__":
    unittest.main()
