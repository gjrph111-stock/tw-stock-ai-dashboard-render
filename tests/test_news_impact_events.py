import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class NewsImpactEventTests(unittest.TestCase):
    def test_gigadevice_dram_statement_maps_to_memory_stocks(self):
        from modules.news_analyzer import analyze_news_items, build_news_impact_events
        from modules.news_fetcher import NEWS_ITEM_COLUMNS

        items = pd.DataFrame(
            [
                {
                    "item_id": "gigadevice-risk",
                    "fetched_at": "2026-07-01T08:00:00+08:00",
                    "source_name": "上海證交所公告",
                    "source_type": "official_announcement",
                    "category": "官方公告",
                    "published": "2026-06-30",
                    "title": "兆易創新關於股票交易風險提示的公告",
                    "summary": "GigaDevice 提醒存儲芯片與 DRAM 價格處於高位，未來可能價格回落，影響記憶體族群。",
                    "url": "https://www.sse.com.cn/assortment/stock/list/info/company/index.shtml?COMPANY_CODE=603986",
                    "fetch_status": "ok",
                }
            ],
            columns=NEWS_ITEM_COLUMNS,
        )

        analysis = analyze_news_items(items)
        impacts = build_news_impact_events(analysis)

        self.assertFalse(impacts.empty)
        first = impacts.iloc[0]
        self.assertIn("記憶體", first["theme_keywords"])
        self.assertIn("2408", first["affected_stock_ids"])
        self.assertIn("2344", first["affected_stock_ids"])
        self.assertIn("2337", first["affected_stock_ids"])
        self.assertGreaterEqual(float(first["impact_score"]), 70)
        self.assertIn(first["impact_level"], {"重大", "高"})

    def test_calculate_event_score_is_not_always_zero(self):
        from modules.news_analyzer import calculate_event_score

        score = calculate_event_score(
            mention_count=2,
            source_count=2,
            theme_count=3,
            positive_count=0,
            risk_count=2,
            official_count=1,
            high_impact_count=1,
        )

        self.assertGreater(score, 0)

    def test_year_like_text_does_not_match_stock_code_2020(self):
        from modules.news_analyzer import extract_news_stock_mentions

        mentions = extract_news_stock_mentions(
            "美股四大指數收紅，標普與那指創 2020 年來最佳單季。",
            {"2020": "美亞", "2330": "台積電"},
        )

        self.assertEqual(mentions, [])


if __name__ == "__main__":
    unittest.main()
