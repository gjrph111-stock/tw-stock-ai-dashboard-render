from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from typing import Any

import pandas as pd

from modules.backup_manager import backup_data_file
from modules.csv_manager import normalize_stock_id
from modules.data_loader import save_csv_safe
from modules.portfolio_ledger import TRADE_COLUMNS, make_trade_id, read_trades, sync_holdings_cache, trades_path
from modules.stock_master import resolve_stock_name


COLUMN_ALIASES = {
    "date": ["date", "日期", "成交日", "交易日", "委託日期", "成交日期"],
    "stock_id": ["stock_id", "股票代號", "證券代號", "商品代號", "代號", "股票", "商品"],
    "stock_name": ["stock_name", "股票名稱", "證券名稱", "商品名稱", "名稱"],
    "side": ["side", "買賣", "買賣別", "交易別", "委託別"],
    "shares": ["shares", "股數", "成交股數", "成交數量", "數量"],
    "price": ["price", "成交價", "價格", "成交單價", "單價"],
    "fee": ["fee", "手續費", "交易手續費"],
    "tax": ["tax", "交易稅", "證交稅"],
    "note": ["note", "備註", "說明", "委託書號", "成交序號"],
}


def _clean_column(value: Any) -> str:
    return str(value or "").strip().replace(" ", "").replace("\ufeff", "")


def _find_column(columns: list[str], key: str) -> str | None:
    normalized = {_clean_column(column).lower(): column for column in columns}
    for alias in COLUMN_ALIASES[key]:
        clean = _clean_column(alias).lower()
        if clean in normalized:
            return normalized[clean]
    for column in columns:
        clean_column = _clean_column(column).lower()
        if any(_clean_column(alias).lower() in clean_column for alias in COLUMN_ALIASES[key]):
            return column
    return None


def _detect_header_row(raw: pd.DataFrame) -> int | None:
    for idx, row in raw.fillna("").iterrows():
        values = {_clean_column(value) for value in row.tolist()}
        if "成交日" in values and ("商品" in values or "股票代號" in values) and ("交易別" in values or "買賣別" in values):
            return int(idx)
    return None


def _read_excel_detect_header(raw: bytes) -> pd.DataFrame:
    preview = pd.read_excel(BytesIO(raw), header=None, dtype=str).fillna("")
    header_row = _detect_header_row(preview)
    if header_row is not None:
        return pd.read_excel(BytesIO(raw), header=header_row, dtype=str).fillna("")
    return pd.read_excel(BytesIO(raw), dtype=str).fillna("")


def _read_csv_detect_header(raw: bytes) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ["utf-8-sig", "big5", "cp950"]:
        try:
            preview = pd.read_csv(BytesIO(raw), header=None, dtype=str, encoding=encoding).fillna("")
            header_row = _detect_header_row(preview)
            if header_row is not None:
                return pd.read_csv(BytesIO(raw), header=header_row, dtype=str, encoding=encoding).fillna("")
            return pd.read_csv(BytesIO(raw), dtype=str, encoding=encoding).fillna("")
        except Exception as exc:
            last_error = exc
    if last_error:
        raise last_error
    return pd.DataFrame()


def _read_upload(uploaded_file) -> pd.DataFrame:
    name = str(getattr(uploaded_file, "name", "") or "").lower()
    raw = uploaded_file.getvalue()
    if name.endswith((".xlsx", ".xls")):
        return _read_excel_detect_header(raw)
    return _read_csv_detect_header(raw)


def read_trade_file(path: str | Path) -> pd.DataFrame:
    file_path = Path(path)
    raw = file_path.read_bytes()
    if file_path.suffix.lower() in {".xlsx", ".xls"}:
        return _read_excel_detect_header(raw)
    return _read_csv_detect_header(raw)


def normalize_side(value: Any) -> str:
    text = str(value or "").strip().upper()
    if any(word in text for word in ["買", "BUY", "B"]):
        return "買進"
    if any(word in text for word in ["賣", "SELL", "S"]):
        return "賣出"
    return ""


def split_product(value: Any) -> tuple[str, str]:
    text = str(value or "").strip()
    match = re.match(r"^([0-9A-Z]{4,8})\s+(.+)$", text)
    if not match:
        return normalize_stock_id(text), ""
    stock_id = normalize_stock_id(match.group(1))
    stock_name = re.sub(r"[*＊]+$", "", match.group(2).strip())
    return stock_id, stock_name


def _number(value: Any) -> float:
    return float(pd.to_numeric(str(value or "0").replace(",", ""), errors="coerce") or 0)


def _trade_key(row: dict[str, Any] | pd.Series) -> tuple[str, str, str, int, str]:
    price = _number(row.get("price", 0))
    return (
        str(row.get("date", "")).strip(),
        normalize_stock_id(row.get("stock_id", "")),
        str(row.get("side", "")).strip(),
        int(pd.to_numeric(row.get("shares", 0), errors="coerce") or 0),
        f"{price:.4f}",
    )


def normalize_imported_trades(raw: pd.DataFrame, start_date: str = "2026-04-01") -> tuple[pd.DataFrame, list[str]]:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS), ["匯入檔沒有資料。"]

    columns = list(raw.columns)
    mapping = {key: _find_column(columns, key) for key in COLUMN_ALIASES}
    required = ["date", "stock_id", "side", "shares", "price"]
    missing = [key for key in required if not mapping.get(key)]
    if missing:
        return pd.DataFrame(columns=TRADE_COLUMNS), [f"缺少必要欄位：{', '.join(missing)}。目前欄位：{', '.join(map(str, columns))}"]

    data = raw.copy().fillna("")
    rows: list[dict[str, Any]] = []
    issues: list[str] = []
    start_ts = pd.to_datetime(start_date, errors="coerce")
    for _, row in data.iterrows():
        trade_date = pd.to_datetime(row.get(mapping["date"], ""), errors="coerce")
        if pd.isna(trade_date) or (not pd.isna(start_ts) and trade_date < start_ts):
            continue
        stock_raw = row.get(mapping["stock_id"], "")
        stock_id, parsed_name = split_product(stock_raw)
        if not stock_id:
            continue
        side = normalize_side(row.get(mapping["side"], ""))
        shares = int(pd.to_numeric(row.get(mapping["shares"], 0), errors="coerce") or 0)
        price = _number(row.get(mapping["price"], 0))
        if side not in {"買進", "賣出"} or shares <= 0 or price <= 0:
            issues.append(f"略過資料不完整交易：{trade_date.date() if not pd.isna(trade_date) else ''} {stock_id}")
            continue
        stock_name = str(row.get(mapping.get("stock_name") or "", "") or "").strip() or parsed_name or resolve_stock_name(stock_id, stock_id)
        fee = _number(row.get(mapping.get("fee") or "", 0))
        tax = _number(row.get(mapping.get("tax") or "", 0))
        note = str(row.get(mapping.get("note") or "", "") or "").strip()
        rows.append(
            {
                "trade_id": make_trade_id(),
                "date": trade_date.date().isoformat(),
                "stock_id": stock_id,
                "stock_name": stock_name,
                "side": side,
                "shares": shares,
                "price": price,
                "fee": fee,
                "tax": tax,
                "note": note or "永豐成交明細匯入",
            }
        )
    return pd.DataFrame(rows, columns=TRADE_COLUMNS), issues


def preview_trade_file(path: str | Path, start_date: str = "2026-04-01") -> dict[str, Any]:
    raw = read_trade_file(path)
    imported, issues = normalize_imported_trades(raw, start_date=start_date)
    if imported.empty:
        return {
            "rows": 0,
            "start_date": "",
            "end_date": "",
            "buy_count": 0,
            "sell_count": 0,
            "issues": issues,
            "columns": list(raw.columns),
        }
    dates = pd.to_datetime(imported["date"], errors="coerce")
    return {
        "rows": len(imported),
        "start_date": dates.min().date().isoformat() if not dates.empty else "",
        "end_date": dates.max().date().isoformat() if not dates.empty else "",
        "buy_count": int((imported["side"].astype(str) == "買進").sum()),
        "sell_count": int((imported["side"].astype(str) == "賣出").sum()),
        "issues": issues,
        "columns": list(raw.columns),
    }


def _merge_imported_trades(imported: pd.DataFrame) -> dict[str, Any]:
    existing = read_trades(init_from_holdings=False)
    combined = existing.copy() if existing is not None and not existing.empty else pd.DataFrame(columns=TRADE_COLUMNS)
    for column in TRADE_COLUMNS:
        if column not in combined.columns:
            combined[column] = ""

    key_to_index = {_trade_key(row): idx for idx, row in combined.iterrows()}
    added = 0
    overwritten = 0
    updated = combined[TRADE_COLUMNS].copy()
    for _, row in imported.iterrows():
        payload = {column: row.get(column, "") for column in TRADE_COLUMNS}
        key = _trade_key(payload)
        if key in key_to_index:
            idx = key_to_index[key]
            payload["trade_id"] = updated.at[idx, "trade_id"] or payload["trade_id"]
            for column, value in payload.items():
                updated.at[idx, column] = value
            overwritten += 1
        else:
            key_to_index[key] = len(updated)
            updated = pd.concat([updated, pd.DataFrame([payload], columns=TRADE_COLUMNS)], ignore_index=True)
            added += 1

    updated["date_dt"] = pd.to_datetime(updated["date"], errors="coerce")
    updated = updated.sort_values(["date_dt", "stock_id", "side"]).drop(columns=["date_dt"]).reset_index(drop=True)
    backup_data_file("trades.csv", reason="匯入成交明細前自動備份")
    save_csv_safe(updated[TRADE_COLUMNS], trades_path())
    sync_holdings_cache(updated[TRADE_COLUMNS])
    return {"added": added, "overwritten": overwritten, "total": len(updated)}


def import_trades_from_upload(uploaded_file, start_date: str = "2026-04-01") -> dict[str, Any]:
    try:
        raw = _read_upload(uploaded_file)
        imported, issues = normalize_imported_trades(raw, start_date=start_date)
    except Exception as exc:
        return {"ok": False, "message": f"匯入失敗：{type(exc).__name__}: {exc}", "imported": 0, "skipped": 0, "issues": []}

    if imported.empty:
        return {"ok": False, "message": "沒有可匯入的交易紀錄。", "imported": 0, "skipped": 0, "issues": issues}

    merged = _merge_imported_trades(imported)
    return {"ok": True, "message": f"匯入完成：新增 {merged['added']} 筆，覆蓋 {merged['overwritten']} 筆。", "imported": merged["added"], "overwritten": merged["overwritten"], "skipped": 0, "issues": issues}


def import_trades_from_file(path: str | Path, start_date: str = "2026-04-01") -> dict[str, Any]:
    try:
        raw = read_trade_file(path)
        imported, issues = normalize_imported_trades(raw, start_date=start_date)
    except Exception as exc:
        return {"ok": False, "message": f"匯入失敗：{type(exc).__name__}: {exc}", "imported": 0, "overwritten": 0, "issues": []}
    if imported.empty:
        return {"ok": False, "message": "沒有可匯入的交易紀錄。", "imported": 0, "overwritten": 0, "issues": issues}
    merged = _merge_imported_trades(imported)
    return {"ok": True, "message": f"匯入完成：新增 {merged['added']} 筆，覆蓋 {merged['overwritten']} 筆。", "imported": merged["added"], "overwritten": merged["overwritten"], "issues": issues}


def build_trade_logic_cards(trades: pd.DataFrame, start_date: str = "2026-04-01") -> list[dict[str, Any]]:
    if trades is None or trades.empty:
        return [{"title": "交易資料不足", "status": "資料不足", "fields": {"說明": "尚未匯入 2026/04 起交易紀錄。"}}]

    data = trades.copy()
    data["date_dt"] = pd.to_datetime(data["date"], errors="coerce")
    data = data[data["date_dt"] >= pd.to_datetime(start_date)]
    if data.empty:
        return [{"title": "交易資料不足", "status": "資料不足", "fields": {"說明": f"沒有 {start_date} 之後的交易紀錄。"}}]

    buys = data[data["side"].astype(str) == "買進"]
    sells = data[data["side"].astype(str) == "賣出"]
    by_stock = data.groupby("stock_id").size().sort_values(ascending=False)
    turnover_note = "交易集中在少數股票" if not by_stock.empty and by_stock.iloc[0] >= max(3, len(data) * 0.35) else "交易分散度尚可"
    buy_amount = (pd.to_numeric(buys["shares"], errors="coerce").fillna(0) * pd.to_numeric(buys["price"], errors="coerce").fillna(0)).sum()
    sell_amount = (pd.to_numeric(sells["shares"], errors="coerce").fillna(0) * pd.to_numeric(sells["price"], errors="coerce").fillna(0)).sum()
    first_date = data["date_dt"].min().date().isoformat()
    last_date = data["date_dt"].max().date().isoformat()
    avg_daily_trades = round(len(data) / max((data["date_dt"].max() - data["date_dt"].min()).days + 1, 1), 2)

    return [
        {
            "title": "交易頻率",
            "status": "檢查紀律",
            "fields": {
                "期間": f"{first_date} ~ {last_date}",
                "交易筆數": len(data),
                "日均交易": avg_daily_trades,
                "改善": "若日均交易偏高，先降低出手頻率，等待技術與量價同時確認。",
            },
        },
        {
            "title": "買賣結構",
            "status": "有紀錄可檢討",
            "fields": {
                "買進筆數": len(buys),
                "賣出筆數": len(sells),
                "買進金額": f"{buy_amount:,.0f}",
                "賣出金額": f"{sell_amount:,.0f}",
            },
        },
        {
            "title": "集中度",
            "status": "留意集中" if "集中" in turnover_note else "分散尚可",
            "fields": {
                "最高交易檔": by_stock.index[0] if not by_stock.empty else "無",
                "最高交易次數": int(by_stock.iloc[0]) if not by_stock.empty else 0,
                "判讀": turnover_note,
                "改善": "同一檔反覆進出時，要記錄進場理由是否一致，避免被短線波動牽著走。",
            },
        },
    ]
