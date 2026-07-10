from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from modules.asset_classifier import classify_asset
from modules.csv_manager import normalize_stock_id, upsert_csv_row
from modules.stock_master import lookup_stock


def _stock_code_from_text(value: Any) -> tuple[str, str]:
    text = str(value or "").strip()
    if not text:
        return "", ""
    match = re.match(r"^([0-9A-Za-z]{2,8})(?:[\s/,-]+(.+))?$", text)
    if not match:
        return "", ""
    stock_id = normalize_stock_id(match.group(1))
    stock_name = str(match.group(2) or "").strip()
    return stock_id, stock_name


def resolve_watch_stock_input(query: str) -> dict[str, Any]:
    """解析觀察名單輸入；主檔找不到時允許先用代號手動加入。"""

    clean_query = str(query or "").strip()
    if not clean_query:
        return {"ok": False, "message": "請輸入股票代號或名稱。"}

    found = lookup_stock(clean_query)
    if not found and " " in clean_query:
        parts = [part.strip() for part in clean_query.split(" ") if part.strip()]
        for part in parts:
            found = lookup_stock(part)
            if found:
                break
    if found:
        stock_id = normalize_stock_id(found.get("stock_id", ""))
        stock_name = str(found.get("stock_name", "") or "").strip() or stock_id
        if not stock_id:
            return {"ok": False, "message": "股票主檔回傳缺少股票代號，請先更新股票主檔。"}
        return {
            "ok": True,
            "stock_id": stock_id,
            "stock_name": stock_name,
            "market": str(found.get("market", "") or "").strip(),
            "industry": str(found.get("industry", "") or "").strip(),
            "source_status": "stock_master",
            "message": "已由股票主檔解析。",
        }

    stock_id, manual_name = _stock_code_from_text(clean_query)
    if not stock_id:
        return {"ok": False, "message": "找不到這檔股票；請輸入股票代號，或先更新股票主檔。"}
    return {
        "ok": True,
        "stock_id": stock_id,
        "stock_name": manual_name or stock_id,
        "market": "",
        "industry": "",
        "source_status": "manual_fallback",
        "message": "主檔待補：已先用手動輸入加入觀察名單。",
    }


def save_watch_stock_record(path: str | Path, stock: dict[str, Any], theme: str, note: str) -> dict[str, Any]:
    stock_id = normalize_stock_id(stock.get("stock_id", ""))
    stock_name = str(stock.get("stock_name", "") or "").strip() or stock_id
    if not stock_id:
        return {"ok": False, "message": "缺少股票代號，無法儲存。"}

    asset = classify_asset(stock_id, stock_name)
    ok = upsert_csv_row(
        path,
        "stock_id",
        stock_id,
        {
            "stock_id": stock_id,
            "stock_name": stock_name,
            "theme": str(theme or "").strip(),
            "note": str(note or "").strip(),
        },
    )
    if not ok:
        return {"ok": False, "message": "儲存失敗，請確認 watchlist.csv 沒有被 Excel 或其他程式鎖住。"}

    warning = ""
    if asset.get("is_savings"):
        warning = f"（提醒：{asset.get('reason', '儲蓄資產')} 可觀察，但不會作為操作型買進提醒主來源。）"
    source_note = str(stock.get("message", "") or "").strip()
    suffix = f" {source_note}" if source_note else ""
    return {
        "ok": True,
        "message": f"已新增或更新 {stock_id} {stock_name}。{warning}{suffix}".strip(),
        "asset": asset,
    }
