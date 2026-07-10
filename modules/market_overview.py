from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
import json
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from modules.data_loader import get_data_path


@dataclass
class MarketSymbol:
    name: str
    symbol: str
    source: str = "Yahoo"
    shioaji_group: str = ""
    shioaji_market: str = ""
    shioaji_code: str = ""


MARKET_SYMBOLS = [
    MarketSymbol("加權指數", "^TWII", "Yahoo 即時", "Indexs", "TSE", "001"),
    MarketSymbol("櫃買指數", "^TWOII", "Yahoo 即時", "Indexs", "OTC", "101"),
    MarketSymbol("台指期貨（日盤）", "IX0126.TW", "Yahoo 日盤", "Futures", "TXF", "TXFR1"),
    MarketSymbol("台指電子盤（夜盤）", "IX0126.TW", "Shioaji 期貨", "Futures", "TXF", "TXFR1"),
    MarketSymbol("費城半導體", "^SOX", "Yahoo 即時"),
    MarketSymbol("那斯達克", "^IXIC", "Yahoo 即時"),
    MarketSymbol("標普500", "^GSPC", "Yahoo 即時"),
    MarketSymbol("道瓊", "^DJI", "Yahoo 即時"),
]

YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0"}
TAIPEI_TZ = ZoneInfo("Asia/Taipei")
CACHE_FILENAME = "realtime_market_snapshot.json"


def _fmt_number(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "--"
    return f"{value:,.{digits}f}"


def _fmt_time(epoch: int | float | None) -> str:
    if not epoch:
        return "等待更新"
    try:
        return datetime.fromtimestamp(float(epoch), TAIPEI_TZ).strftime("%H:%M:%S")
    except Exception:
        return "等待更新"


def _fetch_yahoo_quote(symbol: str) -> dict:
    if not symbol:
        return {}
    try:
        response = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
            params={"range": "1d", "interval": "1m"},
            headers=YAHOO_HEADERS,
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        result = (payload.get("chart") or {}).get("result") or []
        if not result:
            return {}
        meta = result[0].get("meta") or {}
        price = meta.get("regularMarketPrice")
        previous = meta.get("chartPreviousClose") or meta.get("previousClose")
        if price is None:
            return {}
        change = float(price) - float(previous) if previous not in {None, 0} else None
        change_pct = (change / float(previous) * 100) if change is not None and previous else None
        return {
            "price": float(price),
            "previous": float(previous) if previous not in {None, 0} else None,
            "change": change,
            "change_pct": change_pct,
            "time": _fmt_time(meta.get("regularMarketTime")),
            "exchange": meta.get("exchangeName") or "",
            "status": "即時更新",
        }
    except Exception:
        return {}


def _obj_value(obj, *names: str):
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj.get(name)
        if hasattr(obj, name):
            return getattr(obj, name)
    return None


def _snapshot_to_quote(snap, symbol: MarketSymbol) -> dict:
    close = _obj_value(snap, "close", "price")
    if close is None:
        return {"error": "Shioaji snapshot 缺少 close"}
    previous = _obj_value(snap, "reference_price", "yesterday_close")
    if previous in {None, 0}:
        previous = None
    change = float(close) - float(previous) if previous else None
    change_pct = (change / float(previous) * 100) if previous and change is not None else None
    if change is None:
        raw_change = _obj_value(snap, "change_price")
        raw_rate = _obj_value(snap, "change_rate")
        change_type = str(_obj_value(snap, "change_type") or "")
        if raw_change is not None:
            sign = -1 if "Down" in change_type or "跌" in change_type else 1
            change = sign * abs(float(raw_change))
        if raw_rate is not None:
            sign = -1 if "Down" in change_type or "跌" in change_type else 1
            change_pct = sign * abs(float(raw_rate))
    ts = _obj_value(snap, "ts", "datetime", "time")
    if isinstance(ts, (pd.Timestamp, datetime)):
        time_text = ts.astimezone(TAIPEI_TZ).strftime("%H:%M:%S") if ts.tzinfo else ts.strftime("%H:%M:%S")
    else:
        time_text = datetime.now(TAIPEI_TZ).strftime("%H:%M:%S")
    return {
        "price": float(close),
        "previous": float(previous) if previous else None,
        "change": change,
        "change_pct": change_pct,
        "time": time_text,
        "exchange": str(_obj_value(snap, "exchange") or "Shioaji"),
        "status": "Shioaji 即時",
    }


def _get_shioaji_contract(api, symbol: MarketSymbol):
    group = getattr(api.Contracts, symbol.shioaji_group, None)
    market = getattr(group, symbol.shioaji_market, None) if group is not None else None
    if market is None:
        return None
    try:
        return market[symbol.shioaji_code]
    except Exception:
        try:
            return market.get(symbol.shioaji_code)
        except Exception:
            return None


def _fetch_shioaji_quotes(symbols: list[MarketSymbol]) -> dict[str, dict]:
    active_symbols = [item for item in symbols if item.shioaji_group and item.shioaji_market and item.shioaji_code]
    if not active_symbols:
        return {}
    try:
        from modules.shioaji_client import _quiet_shioaji_call, login_shioaji

        login = login_shioaji()
        if not login.get("ok"):
            return {item.name: {"error": login.get("message", "Shioaji 未登入")} for item in active_symbols}
        api = login.get("api")
        contracts = []
        symbols_by_code: dict[str, list[MarketSymbol]] = {}
        for item in active_symbols:
            contract = _get_shioaji_contract(api, item)
            if contract is None:
                continue
            contracts.append(contract)
            code = str(_obj_value(contract, "code", "symbol") or item.shioaji_code)
            symbols_by_code.setdefault(code, []).append(item)
        if not contracts:
            return {}
        snapshots = _quiet_shioaji_call(api.snapshots, contracts, settle_seconds=0.03)
        output: dict[str, dict] = {}
        for snap in snapshots or []:
            code = str(_obj_value(snap, "code", "symbol") or "")
            matched_symbols = symbols_by_code.get(code, active_symbols if len(active_symbols) == 1 else [])
            for item in matched_symbols:
                output[item.name] = _snapshot_to_quote(snap, item)
        return output
    except Exception as exc:
        return {item.name: {"error": f"Shioaji 失敗：{type(exc).__name__}"} for item in active_symbols}


def _fetch_shioaji_quote(symbol: MarketSymbol) -> dict:
    if not symbol.shioaji_group or not symbol.shioaji_market or not symbol.shioaji_code:
        return {}
    try:
        from modules.shioaji_client import _quiet_shioaji_call, login_shioaji

        login = login_shioaji()
        if not login.get("ok"):
            return {"error": login.get("message", "Shioaji 未登入")}
        api = login.get("api")
        contract = _get_shioaji_contract(api, symbol)
        if contract is None:
            return {"error": f"找不到 Shioaji 合約 {symbol.shioaji_code}"}
        snapshots = _quiet_shioaji_call(api.snapshots, [contract], settle_seconds=0.03)
        if not snapshots:
            return {"error": "Shioaji snapshot 無資料"}
        return _snapshot_to_quote(snapshots[0], symbol)
    except Exception as exc:
        return {"error": f"Shioaji 失敗：{type(exc).__name__}"}


@lru_cache(maxsize=32)
def _fetch_history(symbol: str, period: str = "3mo") -> pd.DataFrame:
    if not symbol:
        return pd.DataFrame()
    try:
        data = yf.Ticker(symbol).history(period=period, auto_adjust=False)
    except Exception:
        return pd.DataFrame()
    if data is None or data.empty:
        return pd.DataFrame()
    data = data.reset_index()
    data.columns = [str(col).lower().replace(" ", "_") for col in data.columns]
    if "date" not in data.columns and "datetime" in data.columns:
        data = data.rename(columns={"datetime": "date"})
    required = {"date", "open", "high", "low", "close", "volume"}
    if not required.issubset(data.columns):
        return pd.DataFrame()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    for col in ["open", "high", "low", "close", "volume"]:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    return data.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)


def _summarize(symbol: MarketSymbol, shioaji_live: dict | None = None) -> dict:
    data = _fetch_history(symbol.symbol, period="3mo")
    shioaji_live = shioaji_live if shioaji_live is not None else _fetch_shioaji_quote(symbol)
    shioaji_error = shioaji_live.get("error") if isinstance(shioaji_live, dict) else ""
    live = shioaji_live if shioaji_live.get("price") is not None else _fetch_yahoo_quote(symbol.symbol)
    used_yahoo_backup = bool(shioaji_error and live and live.get("price") is not None and not str(live.get("status", "")).startswith("Shioaji"))
    if data.empty and not live:
        return {
            "name": symbol.name,
            "symbol": symbol.symbol,
            "value": "--",
            "delta": "等待更新",
            "change": None,
            "change_pct": None,
            "date": "等待更新",
            "history": data,
            "source": symbol.source,
            "status": "等待更新",
            "updated_at": "等待更新",
        }
    if live:
        close = live.get("price")
        change = live.get("change")
        change_pct = live.get("change_pct")
        if (change is None or change_pct is None) and data is not None and len(data) >= 2:
            previous_close = float(data.iloc[-2]["close"])
            change = float(close) - previous_close if previous_close else None
            change_pct = (change / previous_close * 100) if previous_close and change is not None else None
        date_text = live.get("time", "即時更新")
        status = live.get("status", "即時更新")
        source = "Shioaji" if status.startswith("Shioaji") else symbol.source
        if used_yahoo_backup:
            status = "Snapshot 失敗 / Yahoo 備援"
        if change is None or change_pct is None:
            status = f"{status}｜缺昨收"
    else:
        latest = data.iloc[-1]
        previous = data.iloc[-2] if len(data) >= 2 else latest
        close = float(latest["close"])
        prev_close = float(previous["close"])
        change = close - prev_close
        change_pct = (change / prev_close * 100) if prev_close else 0
        date_value = latest["date"]
        date_text = date_value.strftime("%Y/%m/%d") if hasattr(date_value, "strftime") else str(date_value)
        status = "日線備援"
        source = f"{symbol.source} 日線"
    return {
        "name": symbol.name,
        "symbol": symbol.symbol,
        "value": _fmt_number(close),
        "delta": f"{change:+,.2f}｜{change_pct:+.2f}%" if change is not None and change_pct is not None else "等待更新",
        "change": change,
        "change_pct": change_pct,
        "date": date_text,
        "history": data,
        "source": source,
        "status": status,
        "updated_at": date_text,
    }


def _read_market_cache(max_age_seconds: int = 15) -> dict:
    try:
        path = get_data_path(CACHE_FILENAME)
        if not path.exists():
            return {}
        age_seconds = datetime.now(TAIPEI_TZ).timestamp() - path.stat().st_mtime
        if max_age_seconds > 0 and age_seconds > max_age_seconds:
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not payload.get("items"):
            return {}
        payload["cache_age_seconds"] = round(age_seconds, 1)
        return payload
    except Exception:
        return {}


def _attach_history(items: list[dict]) -> list[dict]:
    output = []
    symbol_map = {item.name: item for item in MARKET_SYMBOLS}
    for item in items:
        enriched = dict(item)
        history = enriched.get("history")
        if history is None or getattr(history, "empty", True):
            symbol = symbol_map.get(str(enriched.get("name", "")))
            if symbol is not None:
                enriched["history"] = _fetch_history(symbol.symbol, period="3mo")
        output.append(enriched)
    return output


def get_market_snapshot(prefer_cache: bool = False, max_cache_age_seconds: int = 15, include_history: bool = False) -> dict:
    if prefer_cache:
        cached = _read_market_cache(max_cache_age_seconds)
        if cached:
            if include_history:
                cached["items"] = _attach_history(cached.get("items", []))
                cached["weighted"] = cached["items"][0] if cached.get("items") else {}
                cached["otc"] = cached["items"][1] if len(cached.get("items", [])) > 1 else {}
            return cached
    shioaji_quotes = _fetch_shioaji_quotes(MARKET_SYMBOLS)
    items = [_summarize(symbol, shioaji_quotes.get(symbol.name)) for symbol in MARKET_SYMBOLS]
    if not include_history:
        items = [{key: value for key, value in item.items() if key != "history"} for item in items]
    snapshot = {
        "items": items,
        "weighted": items[0] if items else {},
        "otc": items[1] if len(items) > 1 else {},
        "updated_at": datetime.now(TAIPEI_TZ).strftime("%H:%M:%S"),
    }
    _write_market_cache(snapshot)
    return snapshot


def get_market_trend_items(force_refresh: bool = False) -> list[dict]:
    snapshot = get_market_snapshot(prefer_cache=not force_refresh, max_cache_age_seconds=300, include_history=True)
    return snapshot.get("items", [])


def _write_market_cache(snapshot: dict) -> None:
    try:
        path = get_data_path(CACHE_FILENAME)
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_snapshot = {"updated_at": snapshot.get("updated_at", "")}
        safe_items = []
        for item in snapshot.get("items", []):
            safe_items.append({key: value for key, value in item.items() if key != "history"})
        safe_snapshot["items"] = safe_items
        safe_snapshot["weighted"] = safe_items[0] if safe_items else {}
        safe_snapshot["otc"] = safe_items[1] if len(safe_items) > 1 else {}
        path.write_text(json.dumps(safe_snapshot, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        return


def build_market_chart(items: list[dict]) -> pd.DataFrame:
    rows = []
    for item in items[:2]:
        history = item.get("history")
        if history is None or history.empty:
            continue
        for _, row in history.tail(60).iterrows():
            rows.append(
                {
                    "date": row["date"],
                    "name": item["name"],
                    "close": row["close"],
                }
            )
    return pd.DataFrame(rows)
