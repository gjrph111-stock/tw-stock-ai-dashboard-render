from pathlib import Path
import unittest

import pandas as pd

from scripts.build_picker_public_snapshot import (
    build_payload,
    validate_no_sensitive_fields,
)


class PickerPublicSnapshotTests(unittest.TestCase):
    def test_validate_no_sensitive_fields_rejects_private_keys(self):
        payload = {
            "stocks": [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "cost_basis": 500,
                }
            ]
        }

        with self.assertRaisesRegex(ValueError, "cost_basis"):
            validate_no_sensitive_fields(payload)

    def test_build_payload_keeps_only_public_stock_fields(self):
        profiles = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "industry": "半導體",
                    "market": "上市",
                    "close": "2410",
                    "price_date": "2026-06-26",
                    "technical_score": "57",
                    "total_score": "56",
                    "action_gate": "風控優先",
                    "data_quality_status": "ok",
                    "financial_status": "基本面觀察",
                    "revenue_status": "營收轉強",
                    "chip_status": "ok",
                    "dcf_status": "估值觀察",
                    "dcf_message": "研究參考",
                    "profile_status": "ok",
                    "profile_message": "風控優先",
                    "updated_at": "2026-06-28T15:32:58+08:00",
                    "broker_account": "private",
                    "shares": "1000",
                }
            ]
        )
        recommendations = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "rank_score": "70.42",
                    "watch_status": "等待確認",
                    "watch_reason": "技術分達觀察門檻",
                    "preferred_buy_zone": "2372 ～ 2409",
                    "entry_trigger": "等待回測確認",
                    "avoid_reason": "不追價",
                    "risk_reward_ratio": "1.01",
                    "reward_risk_status": "風險報酬不足",
                    "next_step": "等待回測",
                    "risk_note": "研究參考，不構成投資建議",
                    "cost": "500",
                }
            ]
        )

        payload = build_payload(profiles, recommendations)

        self.assertEqual(payload["metadata"]["profile_count"], 1)
        self.assertEqual(payload["stocks"][0]["stock_id"], "2330")
        self.assertNotIn("broker_account", payload["stocks"][0])
        self.assertNotIn("shares", payload["stocks"][0])
        self.assertEqual(payload["recommendations"][0]["preferred_buy_zone"], "2372 ～ 2409")
        self.assertNotIn("cost", payload["recommendations"][0])
        validate_no_sensitive_fields(payload)


if __name__ == "__main__":
    unittest.main()
