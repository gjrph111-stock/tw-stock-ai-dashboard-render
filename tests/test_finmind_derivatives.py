import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FinMindDerivativesTests(unittest.TestCase):
    def test_normalize_derivatives_keeps_safe_summary_columns(self):
        from modules.finmind_derivatives import DERIVATIVE_COLUMNS, normalize_derivatives_summary

        futures = pd.DataFrame(
            [
                {
                    "date": "2026-06-30",
                    "futures_id": "TX",
                    "contract_date": "202607",
                    "close": 23500,
                    "settlement_price": 23510,
                    "volume": 120000,
                    "open_interest": 85000,
                    "spread_per": 0.8,
                    "trading_session": "position",
                }
            ]
        )
        vix = pd.DataFrame([{"date": "2026-06-30", "index": 18.5}])

        data = normalize_derivatives_summary(
            {
                "TaiwanFuturesDaily": futures,
                "TaiwanOptionVix": vix,
            },
            {"TaiwanFuturesDaily": {"status": "ok"}, "TaiwanOptionVix": {"status": "ok"}},
        )

        self.assertEqual(list(data.columns), DERIVATIVE_COLUMNS)
        self.assertEqual(len(data), 2)
        self.assertNotIn("token", " ".join(data.columns).lower())
        self.assertEqual(data.iloc[0]["product_id"], "TX")
        self.assertEqual(data.iloc[1]["category"], "選擇權波動率")

    def test_derivatives_summary_without_token_does_not_fetch(self):
        from modules.finmind_derivatives import build_derivatives_summary

        def fail_fetcher(*args, **kwargs):
            raise AssertionError("fetcher should not be called without token")

        with patch("modules.finmind_derivatives._token", return_value=""):
            data, status = build_derivatives_summary(write_cache=False, fetcher=fail_fetcher)

        self.assertTrue(data.empty)
        self.assertEqual(status["status"], "not_configured")

    def test_data_health_tracks_derivatives_cache(self):
        from modules.data_health import build_data_health_report

        report = build_data_health_report(check_shioaji=False)
        names = [row["name"] for row in report["rows"]]

        self.assertIn("FinMind 衍生性商品快取", names)
        self.assertIn("提醒成效快取", names)


if __name__ == "__main__":
    unittest.main()
