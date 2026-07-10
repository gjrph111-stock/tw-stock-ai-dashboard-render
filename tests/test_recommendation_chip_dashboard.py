import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RecommendationChipDashboardTests(unittest.TestCase):
    def test_summarize_recommendation_chip_effectiveness_groups_lights_and_actions(self):
        from modules.recommendation_chip_dashboard import summarize_recommendation_chip_effectiveness

        detail = pd.DataFrame(
            [
                {
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                    "data_status": "ok",
                    "return_1d_pct": 1.0,
                    "return_3d_pct": 2.0,
                    "return_5d_pct": 3.0,
                    "result_3d": "命中",
                }
                for _ in range(6)
            ]
            + [
                {
                    "chip_signal_light": "紅燈",
                    "chip_signal_label": "籌碼同步偏弱",
                    "data_status": "ok",
                    "return_1d_pct": -1.0,
                    "return_3d_pct": -2.0,
                    "return_5d_pct": -3.0,
                    "result_3d": "未命中",
                }
                for _ in range(6)
            ]
        )

        summary = summarize_recommendation_chip_effectiveness(detail)

        green = summary.loc[summary["chip_signal_light"] == "綠燈"].iloc[0]
        red = summary.loc[summary["chip_signal_light"] == "紅燈"].iloc[0]
        self.assertEqual(float(green["win_rate_3d_pct"]), 100.0)
        self.assertEqual(green["next_action"], "可提高排序權重")
        self.assertEqual(float(red["win_rate_3d_pct"]), 0.0)
        self.assertEqual(red["next_action"], "降低排序權重並抑制推播")

    def test_format_recommendation_chip_effectiveness_reply_is_secret_safe(self):
        from modules.recommendation_chip_dashboard import format_recommendation_chip_effectiveness_reply

        summary = pd.DataFrame(
            [
                {
                    "chip_signal_light": "紅燈",
                    "chip_signal_label": "籌碼同步偏弱",
                    "event_count": 6,
                    "evaluated_count": 6,
                    "avg_3d_pct": -2.0,
                    "win_rate_3d_pct": 0.0,
                    "signal_quality": "雜訊偏高",
                    "next_action": "降低排序權重並抑制推播",
                }
            ]
        )

        text = format_recommendation_chip_effectiveness_reply(summary)

        self.assertIn("【籌碼燈號成效】", text)
        self.assertIn("紅燈/籌碼同步偏弱", text)
        self.assertIn("降低排序權重", text)
        self.assertNotIn("Bearer", text)
        self.assertNotIn("eyJ", text)

    def test_build_today_chip_tasks_prioritizes_red_and_green_actions(self):
        from modules.recommendation_chip_dashboard import build_today_chip_tasks

        summary = pd.DataFrame(
            [
                {
                    "chip_signal_light": "紅燈",
                    "chip_signal_label": "籌碼同步偏弱",
                    "event_count": 8,
                    "evaluated_count": 6,
                    "avg_3d_pct": -2.4,
                    "win_rate_3d_pct": 16.67,
                    "signal_quality": "雜訊偏高",
                    "next_action": "降低排序權重並抑制推播",
                },
                {
                    "chip_signal_light": "綠燈",
                    "chip_signal_label": "大戶法人同步",
                    "event_count": 9,
                    "evaluated_count": 6,
                    "avg_3d_pct": 2.1,
                    "win_rate_3d_pct": 66.67,
                    "signal_quality": "相對有效",
                    "next_action": "可提高排序權重",
                },
            ]
        )

        tasks = build_today_chip_tasks(summary, limit=3)

        self.assertGreaterEqual(len(tasks), 2)
        self.assertEqual(tasks[0]["status"], "風控優先")
        self.assertIn("籌碼紅燈", tasks[0]["title"])
        self.assertIn("抑制推播", tasks[0]["next_step"])
        self.assertEqual(tasks[1]["status"], "追蹤候選")
        self.assertIn("籌碼綠燈", tasks[1]["title"])


if __name__ == "__main__":
    unittest.main()
