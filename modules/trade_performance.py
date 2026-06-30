from __future__ import annotations

from collections import Counter, deque
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price
from modules.technical_indicators import add_technical_indicators


_INDICATOR_CACHE: dict[str, pd.DataFrame] = {}


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _fmt(value: Any, digits: int = 0) -> str:
    try:
        return f"{float(value):,.{digits}f}"
    except Exception:
        return "--"


def _pct(value: Any) -> str:
    try:
        return f"{float(value):.1f}%"
    except Exception:
        return "--"


def _prepare_trades(trades: pd.DataFrame, start_date: str = "2026-04-01") -> pd.DataFrame:
    if trades is None or trades.empty:
        return pd.DataFrame()
    data = trades.copy()
    data["stock_id"] = data["stock_id"].map(normalize_stock_id)
    data["date_dt"] = pd.to_datetime(data["date"], errors="coerce")
    data = data[data["date_dt"] >= pd.to_datetime(start_date, errors="coerce")]
    for column in ["shares", "price", "fee", "tax"]:
        data[column] = pd.to_numeric(data[column], errors="coerce").fillna(0.0)
    return data.sort_values(["date_dt", "stock_id"]).reset_index(drop=True)


def build_closed_trade_results(trades: pd.DataFrame, start_date: str = "2026-04-01") -> pd.DataFrame:
    data = _prepare_trades(trades, start_date=start_date)
    if data.empty:
        return pd.DataFrame()
    lots: dict[str, deque[dict[str, Any]]] = {}
    rows: list[dict[str, Any]] = []
    for _, row in data.iterrows():
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        stock_name = str(row.get("stock_name", stock_id)).strip() or stock_id
        side = str(row.get("side", "")).strip()
        shares = int(_num(row.get("shares")))
        price = _num(row.get("price"))
        fee = _num(row.get("fee"))
        tax = _num(row.get("tax"))
        if not stock_id or shares <= 0 or price <= 0:
            continue
        book = lots.setdefault(stock_id, deque())
        if side == "買進":
            book.append({"shares": shares, "price": price, "fee_per_share": fee / shares if shares else 0, "date": row.get("date", "")})
            continue
        if side != "賣出":
            continue
        remaining = shares
        cost = 0.0
        matched = 0
        buy_dates: list[str] = []
        while remaining > 0 and book:
            lot = book[0]
            take = min(int(lot["shares"]), remaining)
            cost += take * _num(lot["price"]) + take * _num(lot.get("fee_per_share"))
            matched += take
            remaining -= take
            lot["shares"] -= take
            buy_dates.append(str(lot.get("date", "")))
            if lot["shares"] <= 0:
                book.popleft()
        proceeds = matched * price - fee - tax if matched else 0.0
        pnl = proceeds - cost if matched else 0.0
        return_rate = pnl / cost * 100 if cost else None
        rows.append(
            {
                "date": row.get("date", ""),
                "stock_id": stock_id,
                "stock_name": stock_name,
                "side": "賣出",
                "shares": shares,
                "matched_shares": matched,
                "price": price,
                "cost": round(cost, 2),
                "proceeds": round(proceeds, 2),
                "pnl": round(pnl, 2),
                "return_rate": round(return_rate, 2) if return_rate is not None else "",
                "result": "成本不足" if matched == 0 else "獲利" if pnl > 0 else "虧損" if pnl < 0 else "損益兩平",
                "buy_dates": "、".join(dict.fromkeys([item for item in buy_dates if item])),
            }
        )
    return pd.DataFrame(rows)


def calculate_trade_win_rate(trades: pd.DataFrame, start_date: str = "2026-04-01") -> dict[str, Any]:
    closed = build_closed_trade_results(trades, start_date=start_date)
    if closed.empty:
        return {
            "closed_count": 0,
            "valid_count": 0,
            "win_count": 0,
            "loss_count": 0,
            "win_rate": 0.0,
            "avg_win": 0.0,
            "avg_loss": 0.0,
            "profit_loss_ratio": 0.0,
            "missing_cost_count": 0,
        }
    valid = closed[closed["result"].isin(["獲利", "虧損", "損益兩平"])].copy()
    wins = valid[valid["pnl"] > 0]
    losses = valid[valid["pnl"] < 0]
    avg_win = float(wins["pnl"].mean()) if not wins.empty else 0.0
    avg_loss = abs(float(losses["pnl"].mean())) if not losses.empty else 0.0
    return {
        "closed_count": int(len(closed)),
        "valid_count": int(len(valid)),
        "win_count": int(len(wins)),
        "loss_count": int(len(losses)),
        "win_rate": round(len(wins) / len(valid) * 100, 2) if len(valid) else 0.0,
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "profit_loss_ratio": round(avg_win / avg_loss, 2) if avg_loss else 0.0,
        "missing_cost_count": int((closed["result"] == "成本不足").sum()),
    }


def score_trade_quality(trade: dict[str, Any]) -> dict[str, Any]:
    stock_id = normalize_stock_id(trade.get("stock_id", ""))
    side = str(trade.get("side", "")).strip()
    price = _num(trade.get("price"))
    if not stock_id or price <= 0:
        return {"quality_score": 50, "quality_status": "資料不足", "quality_reason": "缺少股票代號或成交價", "quality_action": "補齊交易資料。"}
    if stock_id in _INDICATOR_CACHE:
        indicators = _INDICATOR_CACHE[stock_id]
    else:
        price_df = fetch_stock_price(stock_id, period="6mo")
        indicators = add_technical_indicators(price_df) if not price_df.empty else pd.DataFrame()
        _INDICATOR_CACHE[stock_id] = indicators
    if indicators.empty:
        return {"quality_score": 50, "quality_status": "資料不足", "quality_reason": "股價資料不足", "quality_action": "等待行情資料補齊後再評分。"}
    latest = indicators.iloc[-1]
    score = 70
    reasons: list[str] = []
    actions: list[str] = []
    ma20 = _num(latest.get("ma20"))
    ma60 = _num(latest.get("ma60"))
    support = _num(latest.get("support"))
    resistance = _num(latest.get("resistance"))
    rsi = _num(latest.get("rsi"), 50)
    close = _num(latest.get("close"))
    candle = str(latest.get("candle_type", "") or "")
    volume_status = str(latest.get("volume_status", "") or "")

    if side == "買進":
        if ma20 and price > ma20 * 1.08:
            score -= 18
            reasons.append("買進價高於 MA20 8% 以上")
            actions.append("等待回測 MA10/MA20 或突破後回測")
        if resistance and price >= resistance * 0.98:
            score -= 12
            reasons.append("接近壓力區買進")
            actions.append("壓力區先等站穩再追蹤")
        if support and price <= support * 1.05:
            score += 10
            reasons.append("接近支撐低接")
        if rsi >= 70:
            score -= 10
            reasons.append("RSI 過熱")
            actions.append("過熱區降低部位或等拉回")
        if candle in {"長黑K", "上影壓力", "倒T壓力"}:
            score -= 10
            reasons.append(f"K 線偏弱：{candle}")
    elif side == "賣出":
        if ma20 and price < ma20:
            score += 10
            reasons.append("賣在 MA20 下方，具停損紀律")
        if close > price * 1.05:
            score -= 15
            reasons.append("賣出後反彈超過 5%")
            actions.append("檢討是否太早出場，改用移動停利")
        if close < price:
            score += 10
            reasons.append("賣出後續跌，風控有效")
        if ma20 and ma60 and close > ma20 > ma60:
            score -= 8
            reasons.append("多頭排列中賣出")
            actions.append("多頭排列時可分批停利")

    score = max(0, min(100, score))
    status = "高品質" if score >= 75 else "可接受" if score >= 60 else "需改進"
    return {
        "quality_score": score,
        "quality_status": status,
        "quality_reason": "；".join(reasons) if reasons else "未偵測明顯扣分",
        "quality_action": "；".join(dict.fromkeys(actions)) if actions else "保留紀錄，持續累積樣本。",
        "volume_status": volume_status,
    }


def enrich_trade_cards(trades: pd.DataFrame, start_date: str = "2026-04-01") -> pd.DataFrame:
    data = _prepare_trades(trades, start_date=start_date)
    if data.empty:
        return pd.DataFrame()
    closed = build_closed_trade_results(data, start_date=start_date)
    closed_lookup = {}
    for _, row in closed.iterrows():
        closed_lookup[(str(row.get("date")), normalize_stock_id(row.get("stock_id")), int(_num(row.get("shares"))), f"{_num(row.get('price')):.4f}")] = row.to_dict()
    rows: list[dict[str, Any]] = []
    for _, row in data.iterrows():
        item = row.to_dict()
        quality = score_trade_quality(item)
        key = (str(item.get("date")), normalize_stock_id(item.get("stock_id")), int(_num(item.get("shares"))), f"{_num(item.get('price')):.4f}")
        realized = closed_lookup.get(key, {}) if item.get("side") == "賣出" else {}
        item.update(quality)
        item["trade_result"] = realized.get("result", "未平倉" if item.get("side") == "買進" else "成本不足")
        item["return_rate"] = realized.get("return_rate", "")
        item["realized_pnl"] = realized.get("pnl", "")
        rows.append(item)
    return pd.DataFrame(rows)


def build_trade_logic_cards(trades: pd.DataFrame, start_date: str = "2026-04-01") -> list[dict[str, Any]]:
    data = _prepare_trades(trades, start_date=start_date)
    if data.empty:
        return [{"title": "交易資料不足", "status": "資料不足", "fields": {"說明": f"沒有 {start_date} 之後的交易紀錄。"}}]
    enriched = enrich_trade_cards(data, start_date=start_date)
    closed = build_closed_trade_results(data, start_date=start_date)
    buys = enriched[enriched["side"].astype(str) == "買進"]
    sells = enriched[enriched["side"].astype(str) == "賣出"]
    by_stock = data.groupby(["stock_id", "stock_name"]).size().sort_values(ascending=False)
    first_date = data["date_dt"].min().date().isoformat()
    last_date = data["date_dt"].max().date().isoformat()
    days = max((data["date_dt"].max() - data["date_dt"].min()).days + 1, 1)
    avg_daily = len(data) / days
    buy_amount = (buys["shares"] * buys["price"]).sum() if not buys.empty else 0
    sell_amount = (sells["shares"] * sells["price"]).sum() if not sells.empty else 0
    total_amount = buy_amount + sell_amount
    chase_count = int(buys["quality_reason"].astype(str).str.contains("MA20 8%|壓力區|RSI 過熱", regex=True).sum()) if not buys.empty else 0
    low_buy_count = int(buys["quality_reason"].astype(str).str.contains("支撐低接").sum()) if not buys.empty else 0
    rebound_count = int(closed["result"].astype(str).ne("成本不足").sum() and sells["quality_reason"].astype(str).str.contains("反彈超過 5%").sum()) if not sells.empty else 0
    down_after_sell_count = int(sells["quality_reason"].astype(str).str.contains("賣出後續跌").sum()) if not sells.empty else 0
    stop_count = int(sells["quality_reason"].astype(str).str.contains("停損紀律|MA20 下方").sum()) if not sells.empty else 0
    common_actions = Counter()
    for text in enriched.get("quality_action", pd.Series(dtype=str)).astype(str):
        for part in text.split("；"):
            if part and part != "保留紀錄，持續累積樣本。":
                common_actions[part] += 1
    top_stock = "無"
    top_count = 0
    if not by_stock.empty:
        top_key = by_stock.index[0]
        top_stock = f"{top_key[1]} {top_key[0]}"
        top_count = int(by_stock.iloc[0])

    return [
        {
            "title": "交易頻率",
            "status": "過度交易" if avg_daily > 1 else "頻率可控",
            "fields": {"期間": f"{first_date} ~ {last_date}", "交易筆數": len(data), "日均交易": f"{avg_daily:.2f}", "改善": "若日均交易偏高，先降低出手頻率，等待技術與量價同時確認。"},
        },
        {
            "title": "買賣比重",
            "status": "有進有出" if len(sells) else "偏向買進",
            "fields": {"買進筆數": len(buys), "賣出筆數": len(sells), "買進金額占比": _pct(buy_amount / total_amount * 100 if total_amount else 0), "賣出金額占比": _pct(sell_amount / total_amount * 100 if total_amount else 0)},
        },
        {
            "title": "單檔集中度",
            "status": "留意集中" if top_count >= max(3, len(data) * 0.35) else "分散尚可",
            "fields": {"最高交易檔": top_stock, "最高交易次數": top_count, "交易總筆數": len(data), "改善": "同一檔反覆進出時，要記錄進場理由是否一致。"},
        },
        {
            "title": "追高 / 低接檢查",
            "status": "追高偏多" if chase_count > low_buy_count else "低接較多" if low_buy_count else "等待更多樣本",
            "fields": {"追高扣分": chase_count, "低接加分": low_buy_count, "買進筆數": len(buys), "改善": "壓力區、RSI 過熱或高於 MA20 8% 時，先等回測確認。"},
        },
        {
            "title": "賣出後反彈 / 續跌",
            "status": "出場偏早" if rebound_count > down_after_sell_count else "風控有效" if down_after_sell_count else "樣本不足",
            "fields": {"賣後反彈": rebound_count, "賣後續跌": down_after_sell_count, "賣出筆數": len(sells), "改善": "若常賣後反彈，改用分批停利或移動停損。"},
        },
        {
            "title": "停損紀律",
            "status": "有停損紀律" if stop_count else "需補停損規則",
            "fields": {"符合停損賣出": stop_count, "賣出筆數": len(sells), "判讀": "跌破 MA20 或趨勢轉弱時出場，視為風控有效。", "改善": "每筆買進前先寫好停損價與單筆最大損失。"},
        },
        {
            "title": "需要改進的交易規則",
            "status": "已產生清單" if common_actions else "持續累積",
            "fields": {"第一優先": common_actions.most_common(1)[0][0] if common_actions else "持續記錄每筆交易理由", "第二優先": common_actions.most_common(2)[1][0] if len(common_actions) > 1 else "等待更多交易樣本", "第三優先": common_actions.most_common(3)[2][0] if len(common_actions) > 2 else "建立固定檢查清單"},
        },
    ]


def build_integrated_trade_diagnosis(trades: pd.DataFrame, start_date: str = "2026-04-01") -> list[dict[str, Any]]:
    data = _prepare_trades(trades, start_date=start_date)
    if data.empty:
        return [
            {
                "title": "綜合交易診斷",
                "status": "資料不足",
                "fields": {
                    "結論": f"目前沒有 {start_date} 之後的交易紀錄。",
                    "下一步": "先匯入成交明細，再開始累積勝率與交易邏輯樣本。",
                },
            }
        ]

    enriched = enrich_trade_cards(data, start_date=start_date)
    closed = build_closed_trade_results(data, start_date=start_date)
    win_rate = calculate_trade_win_rate(data, start_date=start_date)
    buys = enriched[enriched["side"].astype(str) == "買進"]
    sells = enriched[enriched["side"].astype(str) == "賣出"]

    quality = pd.to_numeric(enriched.get("quality_score", pd.Series(dtype=float)), errors="coerce")
    avg_quality = float(quality.mean()) if not quality.empty else 0.0
    buy_amount = float((buys["shares"] * buys["price"]).sum()) if not buys.empty else 0.0
    sell_amount = float((sells["shares"] * sells["price"]).sum()) if not sells.empty else 0.0
    total_amount = buy_amount + sell_amount
    buy_ratio = buy_amount / total_amount * 100 if total_amount else 0.0
    sell_ratio = sell_amount / total_amount * 100 if total_amount else 0.0

    reason_counter: Counter[str] = Counter()
    action_counter: Counter[str] = Counter()
    for text in enriched.get("quality_reason", pd.Series(dtype=str)).astype(str):
        for part in text.split("；"):
            clean = part.strip()
            if clean and clean not in {"未偵測明顯扣分"}:
                reason_counter[clean] += 1
    for text in enriched.get("quality_action", pd.Series(dtype=str)).astype(str):
        for part in text.split("；"):
            clean = part.strip()
            if clean and clean != "保留紀錄，持續累積樣本。":
                action_counter[clean] += 1

    by_stock_amount = data.assign(amount=data["shares"] * data["price"]).groupby(["stock_id", "stock_name"])["amount"].sum().sort_values(ascending=False)
    top_stock = "資料不足"
    top_stock_ratio = 0.0
    if not by_stock_amount.empty:
        top_key = by_stock_amount.index[0]
        top_stock = f"{top_key[1]} {top_key[0]}"
        top_stock_ratio = float(by_stock_amount.iloc[0]) / float(by_stock_amount.sum()) * 100 if by_stock_amount.sum() else 0.0

    rebound_count = int(sells["quality_reason"].astype(str).str.contains("反彈超過 5%").sum()) if not sells.empty else 0
    down_after_sell_count = int(sells["quality_reason"].astype(str).str.contains("賣出後續跌").sum()) if not sells.empty else 0
    chase_count = int(buys["quality_reason"].astype(str).str.contains("MA20 8%|壓力區|RSI 過熱", regex=True).sum()) if not buys.empty else 0
    low_buy_count = int(buys["quality_reason"].astype(str).str.contains("支撐低接").sum()) if not buys.empty else 0
    stop_count = int(sells["quality_reason"].astype(str).str.contains("停損紀律|MA20 下方").sum()) if not sells.empty else 0

    core_status = "需要收斂交易規則"
    if win_rate.get("win_rate", 0) >= 55 and avg_quality >= 70:
        core_status = "交易品質穩定"
    elif win_rate.get("win_rate", 0) >= 50:
        core_status = "勝率接近打平"

    main_problem = reason_counter.most_common(1)[0][0] if reason_counter else "尚未累積明確扣分模式"
    first_rule = action_counter.most_common(1)[0][0] if action_counter else "每次買進前先寫下進場理由、停損價與預計出場條件"
    second_rule = action_counter.most_common(2)[1][0] if len(action_counter) > 1 else "同一套規則連續執行 20 筆後再調整"
    third_rule = action_counter.most_common(3)[2][0] if len(action_counter) > 2 else "避免因新聞題材或短線拉抬臨時追價"

    return [
        {
            "title": "整體交易結論",
            "status": core_status,
            "fields": {
                "勝率": f"{win_rate.get('win_rate', 0):.1f}%",
                "交易品質": f"{avg_quality:.0f} 分",
                "主要問題": main_problem,
                "結論": "目前策略不是單一股票問題，而是進場確認與出場節奏需要更一致。",
            },
        },
        {
            "title": "主要優點",
            "status": "有風控意識" if stop_count or down_after_sell_count else "待建立",
            "fields": {
                "停損紀律": f"{stop_count} 筆",
                "賣後續跌": f"{down_after_sell_count} 筆",
                "低接紀錄": f"{low_buy_count} 筆",
                "判讀": "有出場控風險的行為，後續要把規則固定化，而不是臨場判斷。",
            },
        },
        {
            "title": "主要缺點",
            "status": "追高偏多" if chase_count else "樣本持續累積",
            "fields": {
                "追高扣分": f"{chase_count} 筆",
                "賣後反彈": f"{rebound_count} 筆",
                "最常見扣分": main_problem,
                "判讀": "買點與賣點容易受短線波動影響，應先用 MA20、壓力區與量價確認過濾。",
            },
        },
        {
            "title": "資金與集中度",
            "status": "留意集中" if top_stock_ratio >= 35 else "分散尚可",
            "fields": {
                "最高交易金額": top_stock,
                "集中度": f"{top_stock_ratio:.1f}%",
                "買進金額占比": _pct(buy_ratio),
                "賣出金額占比": _pct(sell_ratio),
            },
        },
        {
            "title": "下次交易前檢查",
            "status": "必做",
            "fields": {
                "規則一": first_rule,
                "規則二": second_rule,
                "規則三": third_rule,
                "風控底線": "未設定停損、技術分低於 55、跌破關鍵均線時，不加碼。",
            },
        },
    ]


def build_trade_period_stats(trades: pd.DataFrame, start_date: str = "2026-04-01") -> list[dict[str, Any]]:
    data = _prepare_trades(trades, start_date=start_date)
    if data.empty:
        return [{"title": "交易週/月統計", "status": "資料不足", "fields": {"說明": f"沒有 {start_date} 之後的交易紀錄。"}}]
    data["week"] = data["date_dt"].dt.strftime("%Y-W%U")
    data["month"] = data["date_dt"].dt.strftime("%Y-%m")
    buys = data[data["side"].astype(str) == "買進"]
    sells = data[data["side"].astype(str) == "賣出"]
    buy_amount = float((buys["shares"] * buys["price"]).sum()) if not buys.empty else 0.0
    sell_amount = float((sells["shares"] * sells["price"]).sum()) if not sells.empty else 0.0
    total_amount = buy_amount + sell_amount
    buy_ratio = buy_amount / total_amount * 100 if total_amount else 0.0
    sell_ratio = sell_amount / total_amount * 100 if total_amount else 0.0
    win_rate = calculate_trade_win_rate(data, start_date=start_date)
    by_stock = data.groupby(["stock_id", "stock_name"]).size().sort_values(ascending=False)
    top_stock = "資料不足"
    top_count = 0
    if not by_stock.empty:
        top_key = by_stock.index[0]
        top_stock = f"{top_key[1]} {top_key[0]}"
        top_count = int(by_stock.iloc[0])

    weekly = data.groupby("week").size().tail(4)
    monthly = data.groupby("month").size().tail(4)
    return [
        {
            "title": "週交易節奏",
            "status": "過度交易" if weekly.max() >= 8 else "節奏可控",
            "fields": {
                "近 4 週筆數": " / ".join(f"{idx}:{value}" for idx, value in weekly.items()),
                "最高週交易": int(weekly.max()) if not weekly.empty else 0,
                "改善": "若單週超過 8 筆，下一週先降頻，只做最明確的持股風控與觀察股確認。",
            },
        },
        {
            "title": "月交易節奏",
            "status": "樣本可追蹤",
            "fields": {
                "近 4 月筆數": " / ".join(f"{idx}:{value}" for idx, value in monthly.items()),
                "本期勝率": f"{win_rate.get('win_rate', 0):.1f}%",
                "盈虧比": _fmt(win_rate.get("profit_loss_ratio", 0), 2),
            },
        },
        {
            "title": "紀律指標",
            "status": "需檢查" if buy_ratio >= 70 or top_count >= max(3, len(data) * 0.35) else "紀律尚可",
            "fields": {
                "買進金額占比": _pct(buy_ratio),
                "賣出金額占比": _pct(sell_ratio),
                "最高交易檔": top_stock,
                "最常檢查": "買進偏重、單檔集中或缺少賣出紀律" if buy_ratio >= 70 or top_count >= max(3, len(data) * 0.35) else "維持固定進出場紀律",
            },
        },
    ]
