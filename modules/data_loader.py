import os
import contextlib
import io
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def get_data_path(filename: str) -> Path:
    return get_project_root() / "data" / filename


def get_price_cache_path(stock_id: str, period: str) -> Path:
    clean_id = str(stock_id).strip().replace("/", "_").replace("\\", "_")
    clean_period = str(period).strip().replace("/", "_").replace("\\", "_")
    return get_project_root() / "data" / "price_cache" / f"{clean_id}_{clean_period}.csv"


def read_csv_safe(path) -> pd.DataFrame:
    try:
        file_path = Path(path)
        if not file_path.exists():
            return pd.DataFrame()
        return pd.read_csv(file_path, dtype={"stock_id": str}, encoding="utf-8-sig")
    except Exception:
        return pd.DataFrame()


def save_csv_safe(df: pd.DataFrame, path) -> bool:
    try:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(file_path, index=False, encoding="utf-8-sig")
        return True
    except Exception:
        return False


def tw_stock_symbol(stock_id, suffix: str = "TW") -> str:
    clean_id = str(stock_id).strip().replace(".TW", "").replace(".TWO", "")
    return f"{clean_id}.{suffix}"


def _normalize_price_frame(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    data = df.reset_index().copy()
    data.columns = [str(col).lower().replace(" ", "_") for col in data.columns]
    if "datetime" in data.columns and "date" not in data.columns:
        data = data.rename(columns={"datetime": "date"})

    required = ["date", "open", "high", "low", "close", "volume"]
    for col in required:
        if col not in data.columns:
            return pd.DataFrame()

    data = data[required].copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    for col in ["open", "high", "low", "close", "volume"]:
        data[col] = pd.to_numeric(data[col], errors="coerce")

    data = data.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
    return _apply_ohlc_quality_checks(data)


def _apply_ohlc_quality_checks(data: pd.DataFrame) -> pd.DataFrame:
    if data is None or data.empty:
        return data
    checked = data.copy()
    required_columns = {"date", "open", "high", "low", "close", "volume"}
    missing_columns = sorted(required_columns - set(checked.columns))
    if missing_columns:
        checked.attrs.update(data.attrs)
        checked.attrs["quality_warning"] = "缺少 OHLC 欄位：" + "、".join(missing_columns)
        checked.attrs["quality_checked"] = "OHLC 欄位不足"
        return checked
    original_count = len(checked)
    for col in ["open", "high", "low", "close", "volume"]:
        if col in checked.columns:
            checked[col] = pd.to_numeric(checked[col], errors="coerce")
    checked["date"] = pd.to_datetime(checked["date"], errors="coerce")
    valid = checked["date"].notna()
    for col in ["open", "high", "low", "close"]:
        valid = valid & checked[col].notna() & (checked[col] > 0)
    valid = valid & (checked["high"] >= checked["low"])
    open_in_range = checked["open"].between(checked["low"], checked["high"], inclusive="both")
    allow_open_outside_range = bool(data.attrs.get("allow_open_outside_range"))
    if not allow_open_outside_range:
        valid = valid & open_in_range
    valid = valid & checked["close"].between(checked["low"], checked["high"], inclusive="both")
    if "volume" in checked.columns:
        valid = valid & (checked["volume"].fillna(0) >= 0)

    invalid_count = int((~valid).sum())
    checked = checked[valid].sort_values("date").reset_index(drop=True)
    checked.attrs.update(data.attrs)
    warnings: list[str] = []
    if invalid_count:
        warnings.append(f"已排除 {invalid_count} 筆 OHLC 異常資料，原始 {original_count} 筆。")
    if allow_open_outside_range and int((~open_in_range & valid).sum()):
        warnings.append("部分開盤價不在 high-low 區間，已保留並標記為資料品質提醒。")
    if warnings:
        checked.attrs["quality_warning"] = "；".join(warnings)
    else:
        checked.attrs.setdefault("quality_warning", "")
    checked.attrs["quality_checked"] = "OHLC 已檢查"
    return checked


def normalize_data_source(source: str | None = None) -> str:
    clean = str(source or os.getenv("PRICE_DATA_SOURCE", "auto")).strip().lower()
    return clean if clean in {"auto", "shioaji", "finmind", "yfinance"} else "auto"


def _period_start(period: str) -> date:
    today = date.today()
    mapping = {
        "1mo": 35,
        "3mo": 100,
        "6mo": 190,
        "1y": 370,
        "2y": 740,
    }
    return today - timedelta(days=mapping.get(str(period).strip().lower(), 190))


def _attach_source(data: pd.DataFrame, source: str, status: str) -> pd.DataFrame:
    if data is None:
        data = pd.DataFrame()
    data.attrs["source"] = source
    data.attrs["source_status"] = status
    return data


def _to_naive_market_day(value) -> pd.Timestamp:
    """轉成台北時間的無時區日期，避免日線與 snapshot 時區混用。"""
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("Asia/Taipei").tz_localize(None)
    return pd.Timestamp(timestamp.date())


def _merge_snapshot_quote(data: pd.DataFrame, stock_id: str) -> pd.DataFrame:
    """把 Shioaji snapshot 合併成最新日 K，避免即時價與下方分析不同步。"""
    if data is None or data.empty:
        return data
    try:
        from modules.shioaji_client import get_snapshot

        quote = get_snapshot(str(stock_id).strip())
    except Exception:
        return data
    if not isinstance(quote, dict) or quote.get("status") != "ok":
        return data

    close = pd.to_numeric(quote.get("close"), errors="coerce")
    if pd.isna(close):
        return data
    quote_date = pd.to_datetime(quote.get("date"), errors="coerce")
    if pd.isna(quote_date):
        return data
    try:
        if quote_date.tzinfo is not None:
            quote_date = quote_date.tz_convert("Asia/Taipei")
    except Exception:
        pass
    quote_day = _to_naive_market_day(quote_date)

    merged = data.copy()
    merged["date"] = pd.to_datetime(merged["date"], errors="coerce")
    merged = merged.dropna(subset=["date"]).copy()
    merged["date"] = merged["date"].map(_to_naive_market_day)
    merged = merged.sort_values("date").reset_index(drop=True)
    if merged.empty:
        return data
    latest_day = _to_naive_market_day(merged.iloc[-1]["date"])
    if quote_day < latest_day:
        return data

    open_value = pd.to_numeric(quote.get("open"), errors="coerce")
    high_value = pd.to_numeric(quote.get("high"), errors="coerce")
    low_value = pd.to_numeric(quote.get("low"), errors="coerce")
    volume_value = pd.to_numeric(quote.get("total_volume") or quote.get("volume"), errors="coerce")
    row = {
        "date": quote_day,
        "open": float(open_value) if not pd.isna(open_value) else float(close),
        "high": float(high_value) if not pd.isna(high_value) else float(close),
        "low": float(low_value) if not pd.isna(low_value) else float(close),
        "close": float(close),
        "volume": float(volume_value) if not pd.isna(volume_value) else 0,
    }

    if quote_day == latest_day:
        for key, value in row.items():
            merged.loc[merged.index[-1], key] = value
    else:
        merged = pd.concat([merged, pd.DataFrame([row])], ignore_index=True)
    merged = merged.sort_values("date").reset_index(drop=True)
    merged.attrs.update(data.attrs)
    merged.attrs["source_status"] = f"{data.attrs.get('source_status', data.attrs.get('source', ''))}；含 Shioaji snapshot {quote_date.strftime('%Y-%m-%d %H:%M:%S')}"
    return _apply_ohlc_quality_checks(merged)


def _write_price_cache(stock_id: str, period: str, data: pd.DataFrame) -> None:
    if data is None or data.empty:
        return
    try:
        cache_path = get_price_cache_path(stock_id, period)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        data[["date", "open", "high", "low", "close", "volume"]].to_csv(cache_path, index=False, encoding="utf-8-sig")
    except Exception:
        return


def _read_price_cache(stock_id: str, period: str, fallback_reason: str = "") -> pd.DataFrame:
    try:
        cache_path = get_price_cache_path(stock_id, period)
        if not cache_path.exists():
            return _attach_source(pd.DataFrame(), "cache", "本機快取不存在")
        data = pd.read_csv(cache_path, encoding="utf-8-sig")
        data = _normalize_price_frame(data)
        if data.empty:
            return _attach_source(pd.DataFrame(), "cache", "本機快取無有效資料")
        status = f"本機快取；{fallback_reason}".strip("；")
        return _attach_source(data, "cache", status)
    except Exception as exc:
        return _attach_source(pd.DataFrame(), "cache", f"本機快取讀取失敗：{type(exc).__name__}")


def fetch_stock_price_yfinance(stock_id, period: str = "6mo") -> pd.DataFrame:
    clean_id = str(stock_id).strip()
    if not clean_id:
        return pd.DataFrame()

    for suffix in ["TW", "TWO"]:
        try:
            ticker = yf.Ticker(tw_stock_symbol(clean_id, suffix))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                data = ticker.history(period=period, auto_adjust=False, raise_errors=False)
            normalized = _normalize_price_frame(data)
            if not normalized.empty:
                return _attach_source(normalized, "yfinance", f"yfinance {suffix}")
        except Exception:
            continue
    return _attach_source(pd.DataFrame(), "yfinance", "yfinance 無資料")


def fetch_stock_price_finmind(stock_id, period: str = "6mo") -> pd.DataFrame:
    try:
        from modules.finmind_client import fetch_finmind_price

        data = fetch_finmind_price(str(stock_id).strip(), period=period)
        if not data.empty:
            return _attach_source(data, "finmind", data.attrs.get("source_status", "FinMind TaiwanStockPrice"))
        return _attach_source(data, "finmind", data.attrs.get("source_status", "FinMind 無資料"))
    except Exception as exc:
        return _attach_source(pd.DataFrame(), "finmind", f"FinMind 價格備援失敗：{type(exc).__name__}")


def fetch_stock_price_shioaji(stock_id, period: str = "6mo") -> pd.DataFrame:
    try:
        from modules.shioaji_client import get_kbars
    except Exception as exc:
        data = pd.DataFrame()
        data.attrs["source"] = "shioaji"
        data.attrs["source_status"] = f"Shioaji 模組不可用：{type(exc).__name__}"
        return data
    start = _period_start(period).isoformat()
    end = date.today().isoformat()
    return get_kbars(str(stock_id).strip(), start=start, end=end)


def fetch_stock_price(stock_id, period: str = "6mo", source: str | None = None) -> pd.DataFrame:
    clean_id = str(stock_id).strip()
    if not clean_id:
        return pd.DataFrame()
    selected = normalize_data_source(source)

    if selected in {"auto", "shioaji"}:
        shioaji_data = fetch_stock_price_shioaji(clean_id, period=period)
        if not shioaji_data.empty:
            shioaji_data = _merge_snapshot_quote(shioaji_data, clean_id)
            shioaji_data = _apply_ohlc_quality_checks(shioaji_data)
            _write_price_cache(clean_id, period, shioaji_data)
            return shioaji_data
        if selected == "shioaji":
            cache_data = _read_price_cache(clean_id, period, shioaji_data.attrs.get("source_status", "Shioaji 無資料"))
            return cache_data if not cache_data.empty else shioaji_data

    if selected in {"auto", "finmind"}:
        finmind_data = fetch_stock_price_finmind(clean_id, period=period)
        if not finmind_data.empty:
            if selected == "auto":
                finmind_data.attrs["source_status"] = f"FinMind fallback；{shioaji_data.attrs.get('source_status', 'Shioaji 無資料') if 'shioaji_data' in locals() else ''}".strip("；")
            finmind_data = _merge_snapshot_quote(finmind_data, clean_id)
            finmind_data = _apply_ohlc_quality_checks(finmind_data)
            _write_price_cache(clean_id, period, finmind_data)
            return finmind_data
        if selected == "finmind":
            cache_data = _read_price_cache(clean_id, period, finmind_data.attrs.get("source_status", "FinMind 無資料"))
            return cache_data if not cache_data.empty else finmind_data

    yfinance_data = fetch_stock_price_yfinance(clean_id, period=period)
    if not yfinance_data.empty:
        if selected == "auto":
            yfinance_data.attrs["source_status"] = f"yfinance fallback；{shioaji_data.attrs.get('source_status', 'Shioaji 無資料') if 'shioaji_data' in locals() else ''}"
        yfinance_data = _merge_snapshot_quote(yfinance_data, clean_id)
        yfinance_data = _apply_ohlc_quality_checks(yfinance_data)
        _write_price_cache(clean_id, period, yfinance_data)
        return yfinance_data
    if selected == "auto":
        cache_reason = yfinance_data.attrs.get("source_status", "yfinance 無資料")
        if "finmind_data" in locals():
            cache_reason = f"{finmind_data.attrs.get('source_status', 'FinMind 無資料')}；{cache_reason}"
        if "shioaji_data" in locals():
            cache_reason = f"{shioaji_data.attrs.get('source_status', 'Shioaji 無資料')}；{cache_reason}"
        cache_data = _read_price_cache(clean_id, period, cache_reason)
        if not cache_data.empty:
            return cache_data
    return yfinance_data


def fetch_latest_price(stock_id):
    data = fetch_stock_price(stock_id, period="1mo", source="auto")
    if data.empty:
        return None
    latest_close = data.iloc[-1].get("close")
    if pd.isna(latest_close):
        return None
    return float(latest_close)
