import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class MajorHolderDataTests(unittest.TestCase):
    def test_get_major_holder_summary_detects_increase(self):
        from modules.major_holder_data import get_major_holder_summary

        data = pd.DataFrame(
            [
                {
                    "stock_id": "2330",
                    "stock_name": "台積電",
                    "date": "2026-06-21",
                    "holders_400_lot": 1200,
                    "holders_400_lot_change": 15,
                    "source": "測試快取",
                    "updated_at": "2026-06-22 10:00:00",
                }
            ]
        )

        summary = get_major_holder_summary("2330", data=data)

        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["trend_label"], "大戶增加")
        self.assertEqual(summary["holders_400_lot"], 1200)

    def test_empty_major_holder_cache_returns_data_insufficient(self):
        from modules.major_holder_data import get_major_holder_summary

        summary = get_major_holder_summary("6770", data=pd.DataFrame())

        self.assertEqual(summary["status"], "empty")
        self.assertEqual(summary["trend_label"], "資料不足")
        self.assertIn("資料不足", summary["message"])

    def test_read_major_holder_cache_keeps_required_columns(self):
        from modules.major_holder_data import MAJOR_HOLDER_COLUMNS, read_major_holder_cache

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "major_holder_cache.csv"
            pd.DataFrame([{"stock_id": "2330"}]).to_csv(path, index=False, encoding="utf-8-sig")
            data = read_major_holder_cache(path)

        self.assertEqual(list(data.columns), MAJOR_HOLDER_COLUMNS)

    def test_normalize_finmind_major_holder_rows_sums_400_lot_levels(self):
        from modules.major_holder_data import normalize_finmind_major_holder_rows

        raw = pd.DataFrame(
            [
                {"stock_id": "2330", "date": "2026-06-21", "HoldingSharesLevel": "400,001-600,000", "people": 10, "percent": 2.5},
                {"stock_id": "2330", "date": "2026-06-21", "HoldingSharesLevel": "600,001-800,000", "people": 7, "percent": 1.5},
                {"stock_id": "2330", "date": "2026-06-14", "HoldingSharesLevel": "400,001-600,000", "people": 12, "percent": 2.0},
                {"stock_id": "2330", "date": "2026-06-14", "HoldingSharesLevel": "800,001-1,000,000", "people": 6, "percent": 1.0},
                {"stock_id": "2330", "date": "2026-06-21", "HoldingSharesLevel": "1-999", "people": 1000, "percent": 0.5},
            ]
        )

        data = normalize_finmind_major_holder_rows(raw, stock_name="台積電")

        latest = data[data["date"] == "2026-06-21"].iloc[0]
        self.assertEqual(int(latest["holders_400_lot"]), 17)
        self.assertEqual(int(latest["holders_400_lot_change"]), -1)
        self.assertEqual(latest["source"], "FinMind TaiwanStockHoldingSharesPer")

    def test_normalize_tdcc_major_holder_rows_sums_latest_400_lot_levels(self):
        from modules.major_holder_data import normalize_tdcc_major_holder_rows

        raw = pd.DataFrame(
            [
                {"資料日期": "20260703", "證券代號": "2330", "持股分級": "11", "人數": "999", "占集保庫存數比例%": "1.0"},
                {"資料日期": "20260703", "證券代號": "2330", "持股分級": "12", "人數": "10", "占集保庫存數比例%": "2.0"},
                {"資料日期": "20260703", "證券代號": "2330", "持股分級": "13", "人數": "5", "占集保庫存數比例%": "3.0"},
                {"資料日期": "20260703", "證券代號": "2330", "持股分級": "17", "人數": "1014", "占集保庫存數比例%": "100.0"},
            ]
        )

        data = normalize_tdcc_major_holder_rows(raw, stock_names={"2330": "台積電"})

        self.assertEqual(len(data), 1)
        self.assertEqual(data.iloc[0]["date"], "2026-07-03")
        self.assertEqual(int(data.iloc[0]["holders_400_lot"]), 15)
        self.assertEqual(data.iloc[0]["source"], "TDCC OpenData 股權分散表")

    def test_parse_tdcc_available_dates_filters_lookback_days(self):
        from modules.major_holder_data import parse_tdcc_available_dates

        html = """
        <select id="scaDate">
          <option value="20260703">20260703</option>
          <option value="20260626">20260626</option>
          <option value="20260402">20260402</option>
          <option value="20260320">20260320</option>
          <option value="bad">bad</option>
        </select>
        """

        dates = parse_tdcc_available_dates(html, lookback_days=95, today="2026-07-04")

        self.assertEqual(dates, ["20260703", "20260626", "20260402"])

    def test_parse_tdcc_stock_holding_history_html_sums_400_lot_levels(self):
        from modules.major_holder_data import parse_tdcc_stock_holding_history_html

        html = """
        <table>
          <tr><th>序</th><th>持股/單位數分級</th><th>人數</th><th>股數/單位數</th><th>占集保庫存數比例 (%)</th></tr>
          <tr><td>11</td><td>200,001-400,000</td><td>999</td><td>1</td><td>1.0</td></tr>
          <tr><td>12</td><td>400,001-600,000</td><td>10</td><td>1</td><td>2.0</td></tr>
          <tr><td>13</td><td>600,001-800,000</td><td>5</td><td>1</td><td>3.0</td></tr>
          <tr><td>15</td><td>1,000,001以上</td><td>20</td><td>1</td><td>80.0</td></tr>
          <tr><td>16</td><td>合　計</td><td>1034</td><td>1</td><td>100.0</td></tr>
        </table>
        """

        data = parse_tdcc_stock_holding_history_html(html, stock_id="2330", stock_name="台積電", sca_date="20260703")

        self.assertEqual(len(data), 1)
        self.assertEqual(data.iloc[0]["date"], "2026-07-03")
        self.assertEqual(int(data.iloc[0]["holders_400_lot"]), 35)
        self.assertEqual(float(data.iloc[0]["holders_400_lot_change_pct"]), 85.0)
        self.assertEqual(data.iloc[0]["source"], "TDCC 歷史查詢")

    def test_fetch_tdcc_stock_holding_history_uses_form_token_and_dates(self):
        from modules.major_holder_data import fetch_tdcc_stock_holding_history

        class FakeResponse:
            def __init__(self, text: str):
                self.text = text

            def raise_for_status(self):
                return None

        class FakeSession:
            def __init__(self):
                self.posts = []

            def get(self, url, headers=None, timeout=30):
                html = """
                <form>
                  <input name="SYNCHRONIZER_TOKEN" value="token-1">
                  <input name="SYNCHRONIZER_URI" value="/portal/zh/smWeb/qryStock">
                  <input name="method" value="submit">
                  <input name="firDate" value="20260703">
                  <select id="scaDate"><option value="20260703">20260703</option></select>
                </form>
                """
                return FakeResponse(html)

            def post(self, url, headers=None, data=None, timeout=30):
                self.posts.append(data)
                html = """
                <table>
                  <tr><th>序</th><th>持股/單位數分級</th><th>人數</th><th>股數/單位數</th><th>占集保庫存數比例 (%)</th></tr>
                  <tr><td>12</td><td>400,001-600,000</td><td>10</td><td>1</td><td>2.0</td></tr>
                  <tr><td>13</td><td>600,001-800,000</td><td>5</td><td>1</td><td>3.0</td></tr>
                </table>
                """
                return FakeResponse(html)

        session = FakeSession()
        data, status = fetch_tdcc_stock_holding_history("2330", stock_name="台積電", dates=["20260703"], session=session)

        self.assertEqual(status["status"], "ok")
        self.assertEqual(len(data), 1)
        self.assertEqual(int(data.iloc[0]["holders_400_lot"]), 15)
        self.assertEqual(session.posts[0]["SYNCHRONIZER_TOKEN"], "token-1")
        self.assertEqual(session.posts[0]["stockNo"], "2330")

    def test_refresh_tdcc_major_holder_history_for_stocks_uses_fetcher_and_combines_rows(self):
        from modules.major_holder_data import refresh_tdcc_major_holder_history_for_stocks

        def fake_fetcher(stock_id, **kwargs):
            return (
                pd.DataFrame(
                    [
                        {"stock_id": stock_id, "stock_name": kwargs.get("stock_name", ""), "date": "2026-06-26", "holders_400_lot": 10, "holders_400_lot_change": 0, "source": "測試"},
                        {"stock_id": stock_id, "stock_name": kwargs.get("stock_name", ""), "date": "2026-07-03", "holders_400_lot": 13, "holders_400_lot_change": 3, "source": "測試"},
                    ]
                ),
                {"status": "ok", "message": "ok"},
            )

        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "major_holder_cache.csv"
            data, status = refresh_tdcc_major_holder_history_for_stocks(
                ["2330"],
                stock_names={"2330": "台積電"},
                write_cache=False,
                fetcher=fake_fetcher,
                cache_path=cache_path,
            )

        self.assertEqual(status["status"], "ok")
        self.assertEqual(status["updated_count"], 1)
        self.assertEqual(len(data[data["stock_id"] == "2330"]), 2)

    def test_refresh_tdcc_history_writes_each_stock_before_later_failure(self):
        from modules.major_holder_data import read_major_holder_cache, read_major_holder_backfill_status, refresh_tdcc_major_holder_history_for_stocks

        def flaky_fetcher(stock_id, **kwargs):
            if stock_id == "2408":
                raise RuntimeError("network failed")
            return (
                pd.DataFrame(
                    [
                        {"stock_id": stock_id, "stock_name": kwargs.get("stock_name", ""), "date": "2026-07-03", "holders_400_lot": 13, "holders_400_lot_change": 0, "source": "測試"}
                    ]
                ),
                {"status": "ok", "message": "ok"},
            )

        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "major_holder_cache.csv"
            status_path = Path(tmp) / "major_holder_backfill_status.csv"
            data, status = refresh_tdcc_major_holder_history_for_stocks(
                ["2330", "2408"],
                stock_names={"2330": "台積電", "2408": "南亞科"},
                write_cache=True,
                cache_path=cache_path,
                status_path=status_path,
                fetcher=flaky_fetcher,
            )
            saved = read_major_holder_cache(cache_path)
            saved_status = read_major_holder_backfill_status(status_path)

        self.assertEqual(status["updated_count"], 1)
        self.assertEqual(status["failed_count"], 1)
        self.assertIn("2330", saved["stock_id"].tolist())
        self.assertIn("2408", saved_status["stock_id"].tolist())

    def test_build_major_holder_theme_rankings_groups_by_sub_industry(self):
        from modules.major_holder_data import build_major_holder_theme_rankings

        holder_data = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "date": "2026-07-01", "holders_400_lot_change": 8, "holders_400_lot_change_pct": 1.5},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-07-01", "holders_400_lot_change": 6, "holders_400_lot_change_pct": 1.2},
                {"stock_id": "2330", "stock_name": "台積電", "date": "2026-07-01", "holders_400_lot_change": -2, "holders_400_lot_change_pct": -0.3},
            ]
        )
        stock_master = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "industry": "半導體"},
                {"stock_id": "2408", "stock_name": "南亞科", "industry": "半導體"},
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體"},
            ]
        )

        ranking = build_major_holder_theme_rankings(holder_data=holder_data, stock_master=stock_master)

        memory = ranking[ranking["sub_industry"] == "記憶體"].iloc[0]
        self.assertEqual(int(memory["stock_count"]), 2)
        self.assertEqual(float(memory["total_holder_change"]), 14)
        self.assertIn("2344", memory["top_increase_stock"])

    def test_get_major_holder_history_filters_stock_and_sorts_by_date(self):
        from modules.major_holder_data import get_major_holder_history

        data = pd.DataFrame(
            [
                {"stock_id": "2330", "date": "2026-07-08", "holders_400_lot": 13, "holders_400_lot_change": 3, "holders_400_lot_change_pct": 0.3, "source": "測試"},
                {"stock_id": "2344", "date": "2026-07-01", "holders_400_lot": 50, "holders_400_lot_change": 5, "holders_400_lot_change_pct": 0.5, "source": "測試"},
                {"stock_id": "2330", "date": "2026-07-01", "holders_400_lot": 10, "holders_400_lot_change": 0, "holders_400_lot_change_pct": 0, "source": "測試"},
            ]
        )

        history = get_major_holder_history("2330", data=data)

        self.assertEqual(history["stock_id"].tolist(), ["2330", "2330"])
        self.assertEqual(history["date"].tolist(), ["2026-07-01", "2026-07-08"])
        self.assertEqual(history.iloc[-1]["holders_400_lot"], 13)

    def test_get_major_holder_history_returns_empty_for_missing_stock(self):
        from modules.major_holder_data import get_major_holder_history

        data = pd.DataFrame([{"stock_id": "2330", "date": "2026-07-01", "holders_400_lot": 10}])

        history = get_major_holder_history("6770", data=data)

        self.assertTrue(history.empty)
        self.assertIn("holders_400_lot_change_pct", history.columns)

    def test_build_major_holder_history_chart_requires_two_points(self):
        from modules.major_holder_data import build_major_holder_history_chart, get_major_holder_history

        one_point = get_major_holder_history(
            "2330",
            data=pd.DataFrame([{"stock_id": "2330", "date": "2026-07-01", "holders_400_lot": 10, "holders_400_lot_change": 0}]),
        )
        fig, status = build_major_holder_history_chart(one_point)

        self.assertIsNone(fig)
        self.assertEqual(status["status"], "insufficient")

    def test_build_major_holder_history_chart_builds_line_and_bar(self):
        from modules.major_holder_data import build_major_holder_history_chart, get_major_holder_history

        history = get_major_holder_history(
            "2330",
            data=pd.DataFrame(
                [
                    {"stock_id": "2330", "date": "2026-07-01", "holders_400_lot": 10, "holders_400_lot_change": 0},
                    {"stock_id": "2330", "date": "2026-07-08", "holders_400_lot": 13, "holders_400_lot_change": 3},
                ]
            ),
        )

        fig, status = build_major_holder_history_chart(history)

        self.assertEqual(status["status"], "ok")
        self.assertIsNotNone(fig)
        self.assertGreaterEqual(len(fig.data), 2)
        self.assertEqual(fig.data[0].type, "bar")
        self.assertIn("400張以上大戶人數", fig.data[0].name)

    def test_build_major_holder_history_chart_can_overlay_close_price(self):
        from modules.major_holder_data import build_major_holder_history_chart, get_major_holder_history

        history = get_major_holder_history(
            "2330",
            data=pd.DataFrame(
                [
                    {"stock_id": "2330", "date": "2026-07-01", "holders_400_lot": 10, "holders_400_lot_change": 0},
                    {"stock_id": "2330", "date": "2026-07-08", "holders_400_lot": 13, "holders_400_lot_change": 3},
                ]
            ),
        )
        prices = pd.DataFrame(
            [
                {"date": "2026-07-01", "close": 2400},
                {"date": "2026-07-08", "close": 2500},
            ]
        )

        fig, status = build_major_holder_history_chart(history, price_data=prices)

        self.assertEqual(status["price_overlay"], "ok")
        self.assertIn("收盤價", [trace.name for trace in fig.data])

    def test_major_holder_streak_detects_three_week_increase(self):
        from modules.major_holder_data import major_holder_streak

        history = pd.DataFrame(
            [
                {"date": "2026-06-17", "holders_400_lot_change": -1},
                {"date": "2026-06-24", "holders_400_lot_change": 2},
                {"date": "2026-07-01", "holders_400_lot_change": 3},
                {"date": "2026-07-08", "holders_400_lot_change": 4},
            ]
        )

        signal = major_holder_streak(history)

        self.assertEqual(signal["direction"], "increase")
        self.assertEqual(signal["streak_count"], 3)
        self.assertEqual(signal["status"], "大戶連續增加")

    def test_major_holder_recommendation_adjustment_rewards_increase_and_penalizes_decrease(self):
        from modules.major_holder_data import major_holder_recommendation_adjustment

        data = pd.DataFrame(
            [
                {"stock_id": "2330", "date": "2026-06-17", "holders_400_lot_change": 1},
                {"stock_id": "2330", "date": "2026-06-24", "holders_400_lot_change": 2},
                {"stock_id": "2330", "date": "2026-07-01", "holders_400_lot_change": 3},
                {"stock_id": "2408", "date": "2026-06-24", "holders_400_lot_change": -2},
                {"stock_id": "2408", "date": "2026-07-01", "holders_400_lot_change": -3},
            ]
        )

        increase = major_holder_recommendation_adjustment("2330", data=data)
        decrease = major_holder_recommendation_adjustment("2408", data=data)

        self.assertGreater(increase["score_delta"], 0)
        self.assertLess(decrease["score_delta"], 0)
        self.assertGreaterEqual(increase["score_delta"], 6)

    def test_major_holder_price_reaction_signal_detects_sync_and_divergence(self):
        from modules.major_holder_data import major_holder_price_reaction_signal

        history = pd.DataFrame(
            [
                {"date": "2026-06-17", "holders_400_lot_change": 1},
                {"date": "2026-06-24", "holders_400_lot_change": 2},
                {"date": "2026-07-01", "holders_400_lot_change": 3},
            ]
        )
        rising_price = pd.DataFrame(
            [
                {"date": "2026-06-17", "close": 100},
                {"date": "2026-07-01", "close": 108},
            ]
        )
        falling_price = pd.DataFrame(
            [
                {"date": "2026-06-17", "close": 100},
                {"date": "2026-07-01", "close": 96},
            ]
        )

        sync = major_holder_price_reaction_signal(history, rising_price)
        divergence = major_holder_price_reaction_signal(history, falling_price)

        self.assertEqual(sync["status"], "大戶與股價同步轉強")
        self.assertEqual(sync["tone"], "tone-up")
        self.assertEqual(divergence["status"], "大戶加碼但股價未跟")
        self.assertEqual(divergence["tone"], "tone-warn")

    def test_build_major_holder_alert_rows_lists_consecutive_changes(self):
        from modules.major_holder_data import build_major_holder_alert_rows

        holder_data = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "date": "2026-06-17", "holders_400_lot_change": 1},
                {"stock_id": "2330", "stock_name": "台積電", "date": "2026-06-24", "holders_400_lot_change": 2},
                {"stock_id": "2330", "stock_name": "台積電", "date": "2026-07-01", "holders_400_lot_change": 3},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-06-24", "holders_400_lot_change": -2},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-07-01", "holders_400_lot_change": -3},
            ]
        )
        master = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體"},
                {"stock_id": "2408", "stock_name": "南亞科", "industry": "半導體"},
            ]
        )

        rows = build_major_holder_alert_rows(holder_data=holder_data, stock_master=master, min_streak=2)

        self.assertIn("大戶連續增加", set(rows["holder_status"]))
        self.assertIn("大戶連續減少", set(rows["holder_status"]))
        self.assertIn("sub_industry", rows.columns)

    def test_major_holder_composite_chip_signal_returns_risk_lights(self):
        from modules.major_holder_data import major_holder_composite_chip_signal

        increasing_history = pd.DataFrame(
            [
                {"date": "2026-06-24", "holders_400_lot_change": 2},
                {"date": "2026-07-01", "holders_400_lot_change": 3},
            ]
        )
        decreasing_history = pd.DataFrame(
            [
                {"date": "2026-06-24", "holders_400_lot_change": -2},
                {"date": "2026-07-01", "holders_400_lot_change": -3},
            ]
        )

        green = major_holder_composite_chip_signal(increasing_history, {"institutional_net": 1200, "margin_change": -50, "short_change": -10})
        red = major_holder_composite_chip_signal(decreasing_history, {"institutional_net": -900, "margin_change": 300, "short_change": 40})

        self.assertEqual(green["risk_light"], "綠燈")
        self.assertEqual(green["quality_label"], "大戶法人同步")
        self.assertGreater(green["score_delta"], 0)
        self.assertEqual(red["risk_light"], "紅燈")
        self.assertEqual(red["red_light_category"], "大戶與法人同步偏弱")
        self.assertLess(red["score_delta"], 0)

    def test_build_major_holder_theme_signal_rankings_groups_composite_lights(self):
        from modules.major_holder_data import build_major_holder_theme_signal_rankings

        holder_data = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "date": "2026-06-24", "holders_400_lot_change": 2},
                {"stock_id": "2344", "stock_name": "華邦電", "date": "2026-07-01", "holders_400_lot_change": 3},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-06-24", "holders_400_lot_change": -2},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-07-01", "holders_400_lot_change": -3},
            ]
        )
        chip_data = pd.DataFrame(
            [
                {"stock_id": "2344", "institutional_net": 900, "margin_change": -20, "short_change": -5},
                {"stock_id": "2408", "institutional_net": -800, "margin_change": 150, "short_change": 30},
            ]
        )
        master = pd.DataFrame(
            [
                {"stock_id": "2344", "stock_name": "華邦電", "industry": "半導體"},
                {"stock_id": "2408", "stock_name": "南亞科", "industry": "半導體"},
            ]
        )

        ranking = build_major_holder_theme_signal_rankings(holder_data=holder_data, chip_data=chip_data, stock_master=master)

        self.assertFalse(ranking.empty)
        self.assertIn("green_count", ranking.columns)
        self.assertIn("red_count", ranking.columns)
        self.assertEqual(ranking.iloc[0]["sub_industry"], "記憶體")

    def test_major_holder_chip_cross_signal_detects_sync_and_divergence(self):
        from modules.major_holder_data import major_holder_chip_cross_signal

        increasing_history = pd.DataFrame(
            [
                {"date": "2026-06-24", "holders_400_lot_change": 2},
                {"date": "2026-07-01", "holders_400_lot_change": 3},
            ]
        )
        decreasing_history = pd.DataFrame(
            [
                {"date": "2026-06-24", "holders_400_lot_change": -2},
                {"date": "2026-07-01", "holders_400_lot_change": -3},
            ]
        )

        strong = major_holder_chip_cross_signal(increasing_history, {"institutional_net": 1200, "trust_net": 300})
        divergence = major_holder_chip_cross_signal(increasing_history, {"institutional_net": -900, "trust_net": 0})
        weak = major_holder_chip_cross_signal(decreasing_history, {"institutional_net": -900, "trust_net": 0})

        self.assertEqual(strong["status"], "籌碼同步轉強")
        self.assertEqual(divergence["status"], "大戶增、法人賣")
        self.assertEqual(weak["status"], "籌碼同步偏弱")

    def test_build_major_holder_chip_cross_rows_returns_stock_level_signals(self):
        from modules.major_holder_data import build_major_holder_chip_cross_rows

        holder_data = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "date": "2026-06-24", "holders_400_lot_change": 2},
                {"stock_id": "2330", "stock_name": "台積電", "date": "2026-07-01", "holders_400_lot_change": 3},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-06-24", "holders_400_lot_change": -2},
                {"stock_id": "2408", "stock_name": "南亞科", "date": "2026-07-01", "holders_400_lot_change": -3},
            ]
        )
        chip_data = pd.DataFrame(
            [
                {"stock_id": "2330", "institutional_net": 1000, "trust_net": 200, "trade_date": "20260701"},
                {"stock_id": "2408", "institutional_net": -800, "trust_net": -100, "trade_date": "20260701"},
            ]
        )
        master = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電", "industry": "半導體"},
                {"stock_id": "2408", "stock_name": "南亞科", "industry": "半導體"},
            ]
        )

        rows = build_major_holder_chip_cross_rows(holder_data=holder_data, chip_data=chip_data, stock_master=master)

        self.assertEqual(rows.iloc[0]["cross_status"], "籌碼同步轉強")
        self.assertIn("sub_industry", rows.columns)
        self.assertIn("institutional_net", rows.columns)
        self.assertIn("籌碼同步偏弱", set(rows["cross_status"]))

    def test_major_holder_backfill_targets_skip_recent_completed_rows(self):
        from modules.major_holder_data import select_major_holder_backfill_targets

        master = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電"},
                {"stock_id": "2344", "stock_name": "華邦電"},
                {"stock_id": "2408", "stock_name": "南亞科"},
            ]
        )
        status = pd.DataFrame(
            [
                {"stock_id": "2330", "status": "ok", "updated_at": "2026-07-04 08:00:00"},
                {"stock_id": "2344", "status": "error", "updated_at": "2026-07-04 08:00:00"},
            ]
        )

        targets = select_major_holder_backfill_targets(master, status=status, resume=True, today="2026-07-04")

        self.assertNotIn("2330", [item["stock_id"] for item in targets])
        self.assertIn("2344", [item["stock_id"] for item in targets])
        self.assertIn("2408", [item["stock_id"] for item in targets])

    def test_build_major_holder_backfill_queue_marks_priority_and_skips_recent(self):
        from modules.major_holder_data import build_major_holder_backfill_queue

        targets = [
            {"stock_id": "2330", "stock_name": "台積電", "priority_source": "觀察名單"},
            {"stock_id": "2344", "stock_name": "華邦電", "priority_source": "每日推薦"},
        ]
        status = pd.DataFrame(
            [
                {"stock_id": "2330", "status": "ok", "updated_at": "2026-07-04 08:00:00"},
            ]
        )

        queue = build_major_holder_backfill_queue(targets, status=status, today="2026-07-05", stale_days=7)

        self.assertEqual(len(queue), 1)
        self.assertEqual(queue.iloc[0]["stock_id"], "2344")
        self.assertEqual(queue.iloc[0]["queue_status"], "pending")
        self.assertEqual(queue.iloc[0]["priority_rank"], 1)

    def test_select_major_holder_backfill_batch_limits_pending_queue(self):
        from modules.major_holder_data import select_major_holder_backfill_batch

        queue = pd.DataFrame(
            [
                {"priority_rank": 1, "stock_id": "2330", "stock_name": "台積電", "queue_status": "pending"},
                {"priority_rank": 2, "stock_id": "2344", "stock_name": "華邦電", "queue_status": "pending"},
                {"priority_rank": 3, "stock_id": "2408", "stock_name": "南亞科", "queue_status": "pending"},
            ]
        )

        batch = select_major_holder_backfill_batch(queue, batch_size=2)

        self.assertEqual([row["stock_id"] for row in batch], ["2330", "2344"])
        self.assertEqual(batch[0]["stock_name"], "台積電")

    def test_execute_major_holder_backfill_batch_uses_selected_targets(self):
        from modules.major_holder_data import execute_major_holder_backfill_batch

        queue = pd.DataFrame(
            [
                {"priority_rank": 1, "stock_id": "2330", "stock_name": "台積電", "queue_status": "pending"},
                {"priority_rank": 2, "stock_id": "2344", "stock_name": "華邦電", "queue_status": "pending"},
                {"priority_rank": 3, "stock_id": "2408", "stock_name": "南亞科", "queue_status": "pending"},
            ]
        )
        calls = []

        def fake_refresh(stock_ids, **kwargs):
            calls.append(list(stock_ids))
            return pd.DataFrame(), {"status": "ok", "updated_count": len(stock_ids), "failed_count": 0, "message": "ok"}

        result = execute_major_holder_backfill_batch(queue, batch_size=2, refresh_func=fake_refresh)

        self.assertEqual(calls, [["2330", "2344"]])
        self.assertEqual(result["target_count"], 2)
        self.assertEqual(result["updated_count"], 2)
        self.assertEqual(result["status"], "ok")

    def test_build_major_holder_backfill_dashboard_summarizes_progress(self):
        from modules.major_holder_data import build_major_holder_backfill_dashboard

        master = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電"},
                {"stock_id": "2344", "stock_name": "華邦電"},
                {"stock_id": "2408", "stock_name": "南亞科"},
            ]
        )
        status = pd.DataFrame(
            [
                {"stock_id": "2330", "status": "ok", "row_count": 9, "latest_date": "2026-07-03"},
                {"stock_id": "2344", "status": "latest_only", "row_count": 1, "latest_date": "2026-06-26"},
            ]
        )
        cache = pd.DataFrame(
            [
                {"stock_id": "2330", "date": "2026-07-03"},
                {"stock_id": "2344", "date": "2026-06-26"},
            ]
        )

        summary = build_major_holder_backfill_dashboard(stock_master=master, status=status, cache=cache)

        self.assertEqual(summary["stock_total"], 3)
        self.assertEqual(summary["history_done"], 1)
        self.assertEqual(summary["latest_only"], 1)
        self.assertEqual(summary["history_pending"], 2)
        self.assertEqual(summary["latest_cache_date"], "2026-07-03")
        self.assertEqual(summary["estimated_seconds_per_stock"], 30)
        self.assertEqual(summary["estimated_remaining_minutes"], 1)

    def test_select_priority_major_holder_targets_prefers_holdings_watchlist_and_recommendations(self):
        from modules.major_holder_data import select_priority_major_holder_targets

        master = pd.DataFrame(
            [
                {"stock_id": "2330", "stock_name": "台積電"},
                {"stock_id": "2344", "stock_name": "華邦電"},
                {"stock_id": "2408", "stock_name": "南亞科"},
                {"stock_id": "2454", "stock_name": "聯發科"},
            ]
        )
        status = pd.DataFrame([{"stock_id": "2454", "status": "ok", "updated_at": "2026-07-04 08:00:00"}])
        holdings = pd.DataFrame([{"stock_id": "2330"}])
        watchlist = pd.DataFrame([{"stock_id": "2344"}])
        recommendations = [
            {"stock_id": "2408", "adjusted_score": 90, "recommendation_type": "AI分數最高"},
            {"stock_id": "2454", "adjusted_score": 99, "recommendation_type": "AI分數最高"},
        ]

        targets = select_priority_major_holder_targets(
            master,
            status=status,
            holdings=holdings,
            watchlist=watchlist,
            recommendations=recommendations,
            limit=4,
            today="2026-07-04",
        )

        self.assertEqual([item["stock_id"] for item in targets], ["2330", "2344", "2408"])
        self.assertEqual(targets[0]["priority_source"], "持股")
        self.assertEqual(targets[1]["priority_source"], "觀察名單")
        self.assertEqual(targets[2]["priority_source"], "每日推薦")


if __name__ == "__main__":
    unittest.main()
