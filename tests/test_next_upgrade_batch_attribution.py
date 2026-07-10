import tempfile
import unittest
from pathlib import Path

import pandas as pd


class NextUpgradeBatchAttributionTests(unittest.TestCase):
    def test_select_failed_major_holder_backfill_targets_returns_retry_queue(self):
        from modules.major_holder_data import select_failed_major_holder_backfill_targets

        status = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "status": "ok", "message": ""},
                {"stock_id": "2344", "stock_name": "華邦電", "status": "error", "message": "timeout"},
                {"stock_id": "2883", "stock_name": "開發金", "status": "empty", "message": "no data"},
            ]
        )
        targets = select_failed_major_holder_backfill_targets(status=status, limit=2)
        self.assertEqual([item["stock_id"] for item in targets], ["2344", "2883"])
        self.assertEqual(targets[0]["priority_source"], "失敗重跑")

    def test_build_scheduled_major_holder_batch_plan_prefers_failed_then_resume(self):
        from modules.major_holder_data import build_scheduled_major_holder_batch_plan

        master = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電"},
                {"stock_id": "2344", "stock_name": "華邦電"},
                {"stock_id": "2883", "stock_name": "開發金"},
            ]
        )
        status = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "status": "ok", "updated_at": "2026-07-10 10:00:00"},
                {"stock_id": "2344", "stock_name": "華邦電", "status": "error", "updated_at": "2026-07-10 10:01:00"},
            ]
        )
        plan = build_scheduled_major_holder_batch_plan(master, status=status, batch_size=2, today="2026-07-10")
        self.assertEqual(plan["status"], "ok")
        self.assertEqual(plan["targets"][0]["stock_id"], "2344")
        self.assertEqual(plan["batch_size"], 2)
        self.assertIn("progress", plan)

    def test_portfolio_pnl_attribution_splits_asset_groups_fee_and_tax(self):
        from modules.portfolio_pnl import build_portfolio_pnl_attribution

        trades = pd.DataFrame(
            [
                {"date": "2026-04-01", "stock_id": "2883", "stock_name": "開發金", "side": "買進", "shares": 1000, "price": 20, "fee": 10, "tax": 0},
                {"date": "2026-04-10", "stock_id": "2330", "stock_name": "台積電", "side": "買進", "shares": 10, "price": 1000, "fee": 5, "tax": 0},
                {"date": "2026-04-20", "stock_id": "2330", "stock_name": "台積電", "side": "賣出", "shares": 10, "price": 1100, "fee": 5, "tax": 3},
                {"date": "2026-05-01", "stock_id": "0056", "stock_name": "元大高股息", "side": "買進", "shares": 100, "price": 30, "fee": 1, "tax": 0},
            ]
        )
        holdings = pd.DataFrame(
            [
                {"stock_id": "2883", "stock_name": "開發金", "shares": 1000, "cost_price": 20, "last_price": 22},
                {"stock_id": "0056", "stock_name": "元大高股息", "shares": 100, "cost_price": 30, "last_price": 31},
            ]
        )
        result = build_portfolio_pnl_attribution(
            trades,
            holdings,
            price_provider=lambda stock_id, fallback: {"2883": 22, "0056": 31}.get(stock_id, fallback),
            end_date="2026-07-10",
        )
        rows = result["rows"]
        self.assertIn("金融股", set(rows["analysis_category"]))
        self.assertIn("ETF / 儲蓄資產", set(rows["analysis_category"]))
        total = result["summary"]
        self.assertEqual(total["fee_total"], 21.0)
        self.assertEqual(total["tax_total"], 3.0)
        self.assertGreater(total["unrealized_pnl"], 0)

    def test_component_weight_template_can_apply_financial_profile(self):
        from modules.recommendation_component_weights import apply_component_weight_template, read_component_weights

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "component_weights.json"
            payload = apply_component_weight_template("金融股", path=path)
            self.assertEqual(payload["status"], "ok")
            weights = read_component_weights(path)["weights"]
            self.assertGreater(weights["quality_score"], weights["price_score"])


if __name__ == "__main__":
    unittest.main()
