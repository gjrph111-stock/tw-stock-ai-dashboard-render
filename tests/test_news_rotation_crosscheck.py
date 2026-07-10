import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class NewsRotationCrosscheckTests(unittest.TestCase):
    def test_memory_news_and_capital_outflow_maps_to_risk_status(self):
        from modules.news_rotation_crosscheck import build_news_rotation_crosscheck

        news = pd.DataFrame(
            [
                {
                    "theme_keywords": "記憶體",
                    "impact_level": "高",
                    "risk_keywords": "風險提示",
                    "affected_stocks": "2337 旺宏、2344 華邦電、2408 南亞科",
                    "title": "記憶體族群風險提示",
                    "published": "2026-07-02 09:00",
                }
            ]
        )
        radar = pd.DataFrame(
            [
                {"sub_industry": "記憶體", "theme_group": "記憶體", "change_pct": -2.5, "amount": 1000, "stock_id": "2344"},
                {"sub_industry": "晶圓代工", "theme_group": "半導體", "change_pct": 1.0, "amount": 800, "stock_id": "2330"},
            ]
        )
        rotation = pd.DataFrame(
            [
                {"sub_industry": "記憶體", "theme_group": "記憶體", "rotation_status": "資金流出", "institutional_net": -1000, "top_stocks": "華邦電 2344"},
            ]
        )

        result = build_news_rotation_crosscheck(news_events=news, radar_data=radar, rotation_rows=rotation)

        self.assertEqual(result.iloc[0]["topic"], "記憶體")
        self.assertEqual(result.iloc[0]["capital_status"], "風險新聞且資金流出")
        self.assertIn("2337", result.iloc[0]["affected_stocks"])

    def test_hot_news_without_rotation_follow_through_is_flagged(self):
        from modules.news_rotation_crosscheck import build_news_rotation_crosscheck

        news = pd.DataFrame([{"theme_keywords": "光通訊", "impact_level": "中", "risk_keywords": "", "affected_stocks": "3363 上詮"}])
        radar = pd.DataFrame([{"sub_industry": "光通訊", "theme_group": "AI 供應鏈", "change_pct": -0.2, "amount": 1000, "stock_id": "3363"}])
        rotation = pd.DataFrame([{"sub_industry": "光通訊", "rotation_status": "資料不足", "institutional_net": 0}])

        result = build_news_rotation_crosscheck(news_events=news, radar_data=radar, rotation_rows=rotation)

        self.assertEqual(result.iloc[0]["capital_status"], "新聞熱但資金未跟")


if __name__ == "__main__":
    unittest.main()
