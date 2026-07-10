from __future__ import annotations

import io
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe


MAJOR_HOLDER_COLUMNS = [
    "stock_id",
    "stock_name",
    "date",
    "holders_400_lot",
    "holders_400_lot_change",
    "holders_400_lot_change_pct",
    "source",
    "updated_at",
    "status",
    "message",
]

MAJOR_HOLDER_HISTORY_COLUMNS = [
    "stock_id",
    "stock_name",
    "date",
    "holders_400_lot",
    "holders_400_lot_change",
    "holders_400_lot_change_pct",
    "source",
    "status",
]

MAJOR_HOLDER_BACKFILL_COLUMNS = [
    "stock_id",
    "stock_name",
    "status",
    "row_count",
    "latest_date",
    "updated_at",
    "message",
]

TDCC_HOLDING_SHARES_OPENAPI_URL = "https://openapi.tdcc.com.tw/v1/opendata/1-5"
TDCC_HOLDING_SHARES_OPENDATA_URL = "https://opendata.tdcc.com.tw/getOD.ashx?id=1-5"
TDCC_HOLDING_SHARES_HISTORY_URL = "https://www.tdcc.com.tw/portal/zh/smWeb/qryStock"


def major_holder_cache_path() -> Path:
    return get_data_path("major_holder_cache.csv")


def major_holder_backfill_status_path() -> Path:
    return get_data_path("major_holder_backfill_status.csv")


def _with_columns(data: pd.DataFrame) -> pd.DataFrame:
    work = data.copy() if data is not None else pd.DataFrame()
    for column in MAJOR_HOLDER_COLUMNS:
        if column not in work.columns:
            work[column] = ""
    if work.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    return work[MAJOR_HOLDER_COLUMNS].fillna("")


def _safe_float(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _parse_number(value: Any, default: float = 0.0) -> float:
    text = str(value or "").replace(",", "").replace("%", "").strip()
    number = pd.to_numeric(text, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def read_major_holder_cache(path: str | Path | None = None) -> pd.DataFrame:
    return _with_columns(read_csv_safe(path or major_holder_cache_path()))


def read_major_holder_backfill_status(path: str | Path | None = None) -> pd.DataFrame:
    data = read_csv_safe(path or major_holder_backfill_status_path())
    for column in MAJOR_HOLDER_BACKFILL_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[MAJOR_HOLDER_BACKFILL_COLUMNS].fillna("")


def _level_lower_bound(value: Any) -> float:
    text = str(value or "").replace(",", "").replace("股", "").strip()
    import re

    numbers = re.findall(r"[0-9]+(?:\.[0-9]+)?", text)
    if not numbers:
        return 0.0
    return float(numbers[0])


def normalize_finmind_major_holder_rows(raw: pd.DataFrame, stock_name: str = "") -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    data = raw.copy().fillna("")
    required = {"stock_id", "date", "HoldingSharesLevel", "people"}
    if not required.issubset(data.columns):
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    data["_lower"] = data["HoldingSharesLevel"].map(_level_lower_bound)
    data = data[data["_lower"] >= 400_000].copy()
    if data.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    data["people"] = pd.to_numeric(data["people"], errors="coerce").fillna(0)
    data["percent"] = pd.to_numeric(data.get("percent", 0), errors="coerce").fillna(0)
    grouped = (
        data.groupby(["stock_id", "date"], dropna=False)
        .agg(holders_400_lot=("people", "sum"), holders_400_lot_change_pct=("percent", "sum"))
        .reset_index()
    )
    grouped["date"] = pd.to_datetime(grouped["date"], errors="coerce")
    grouped = grouped.dropna(subset=["date"]).sort_values(["stock_id", "date"]).reset_index(drop=True)
    if grouped.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    grouped["holders_400_lot_change"] = grouped.groupby("stock_id")["holders_400_lot"].diff().fillna(0)
    grouped["stock_name"] = stock_name
    grouped["source"] = "FinMind TaiwanStockHoldingSharesPer"
    grouped["updated_at"] = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    grouped["status"] = "ok"
    grouped["message"] = "400 張大戶資料已由 FinMind 集保股權分散表更新。"
    grouped["date"] = grouped["date"].dt.strftime("%Y-%m-%d")
    return _with_columns(grouped)


def normalize_tdcc_major_holder_rows(raw: pd.DataFrame, stock_names: dict[str, str] | None = None) -> pd.DataFrame:
    """把 TDCC 股權分散表轉成系統統一的 400 張大戶快取格式。

    TDCC 分級 12 起約等於 400,001 股以上；分級 17 是總計列，需排除。
    """
    if raw is None or raw.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    data = raw.copy().fillna("")
    data.columns = [str(column).replace("\ufeff", "").strip() for column in data.columns]
    required = {"資料日期", "證券代號", "持股分級", "人數"}
    if not required.issubset(data.columns):
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    data["stock_id"] = data["證券代號"].astype(str).map(normalize_stock_id)
    data["_date"] = pd.to_datetime(data["資料日期"].astype(str).str.strip(), format="%Y%m%d", errors="coerce")
    data["_level"] = pd.to_numeric(data["持股分級"].astype(str).str.strip(), errors="coerce")
    data["_people"] = data["人數"].map(_parse_number)
    pct_column = "占集保庫存數比例%" if "占集保庫存數比例%" in data.columns else ""
    data["_percent"] = data[pct_column].map(_parse_number) if pct_column else 0.0
    data = data[
        (data["stock_id"].astype(str).str.strip() != "")
        & data["_date"].notna()
        & (data["_level"] >= 12)
        & (data["_level"] < 17)
    ].copy()
    if data.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    grouped = (
        data.groupby(["stock_id", "_date"], dropna=False)
        .agg(holders_400_lot=("_people", "sum"), holders_400_lot_change_pct=("_percent", "sum"))
        .reset_index()
    )
    grouped["date"] = grouped["_date"].dt.strftime("%Y-%m-%d")
    grouped["holders_400_lot_change"] = 0
    grouped["stock_name"] = grouped["stock_id"].map(stock_names or {}).fillna("")
    grouped["source"] = "TDCC OpenData 股權分散表"
    grouped["updated_at"] = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    grouped["status"] = "latest_only"
    grouped["message"] = "TDCC OpenData 已補入最新一期 400 張大戶資料；歷史變化需靠後續週資料累積或其他歷史來源。"
    return _with_columns(grouped)


def parse_tdcc_available_dates(html: str, *, lookback_days: int = 95, today: str | date | None = None) -> list[str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    dates: list[str] = []
    today_ts = pd.to_datetime(today or date.today(), errors="coerce")
    if pd.isna(today_ts):
        today_ts = pd.Timestamp.today()
    cutoff = today_ts.normalize() - pd.Timedelta(days=max(0, int(lookback_days)))
    for option in soup.select("#scaDate option"):
        value = str(option.get("value") or option.get_text(strip=True) or "").strip()
        parsed = pd.to_datetime(value, format="%Y%m%d", errors="coerce")
        if pd.isna(parsed) or parsed < cutoff:
            continue
        if value not in dates:
            dates.append(value)
    return dates


def parse_tdcc_stock_holding_history_html(
    html: str,
    *,
    stock_id: str,
    stock_name: str = "",
    sca_date: str,
) -> pd.DataFrame:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    rows: list[dict[str, Any]] = []
    for table in soup.find_all("table"):
        headers = [cell.get_text(strip=True) for cell in table.find_all("th")]
        if not any("持股" in header and "分級" in header for header in headers):
            continue
        for tr in table.find_all("tr"):
            cells = [cell.get_text(strip=True) for cell in tr.find_all(["td", "th"])]
            if len(cells) < 5 or cells[0] == "序":
                continue
            level = pd.to_numeric(str(cells[0]).strip(), errors="coerce")
            if pd.isna(level) or level < 12:
                continue
            level_name = str(cells[1] or "")
            if "合" in level_name or "差異" in level_name:
                continue
            rows.append(
                {
                    "stock_id": normalize_stock_id(stock_id),
                    "stock_name": stock_name,
                    "date": pd.to_datetime(sca_date, format="%Y%m%d", errors="coerce"),
                    "holders_400_lot": _parse_number(cells[2]),
                    "holders_400_lot_change_pct": _parse_number(cells[4]),
                }
            )
    if not rows:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    raw = pd.DataFrame(rows).dropna(subset=["date"])
    if raw.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    grouped = (
        raw.groupby(["stock_id", "stock_name", "date"], dropna=False)
        .agg(holders_400_lot=("holders_400_lot", "sum"), holders_400_lot_change_pct=("holders_400_lot_change_pct", "sum"))
        .reset_index()
    )
    grouped["holders_400_lot_change"] = 0
    grouped["source"] = "TDCC 歷史查詢"
    grouped["updated_at"] = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    grouped["status"] = "ok"
    grouped["message"] = "TDCC 單檔歷史查詢已補入 400 張大戶資料。"
    grouped["date"] = pd.to_datetime(grouped["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    return _with_columns(grouped)


def _tdcc_form_payload(html: str, *, sca_date: str, stock_id: str) -> dict[str, str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    payload: dict[str, str] = {}
    for input_tag in soup.find_all("input"):
        name = input_tag.get("name")
        if name:
            payload[str(name)] = str(input_tag.get("value") or "")
    payload.update(
        {
            "method": "submit",
            "scaDate": str(sca_date),
            "sqlMethod": "StockNo",
            "stockNo": normalize_stock_id(stock_id),
            "stockName": "",
        }
    )
    return payload


def fetch_tdcc_stock_holding_history(
    stock_id: str,
    *,
    stock_name: str = "",
    dates: list[str] | None = None,
    lookback_days: int = 95,
    session: Any | None = None,
    timeout: int = 30,
    sleep_seconds: float = 0.0,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    try:
        import requests
        import time

        client = session or requests.Session()
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": TDCC_HOLDING_SHARES_HISTORY_URL,
        }
        first = client.get(TDCC_HOLDING_SHARES_HISTORY_URL, headers=headers, timeout=timeout)
        first.raise_for_status()
        target_dates = dates or parse_tdcc_available_dates(first.text, lookback_days=lookback_days)
        if not target_dates:
            return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS), {"status": "empty", "message": "TDCC 沒有可用的近三個月日期。"}
        rows: list[pd.DataFrame] = []
        errors: list[str] = []
        form_html = first.text
        for index, sca_date in enumerate(target_dates):
            if index > 0:
                refreshed = client.get(TDCC_HOLDING_SHARES_HISTORY_URL, headers=headers, timeout=timeout)
                refreshed.raise_for_status()
                form_html = refreshed.text
            payload = _tdcc_form_payload(form_html, sca_date=sca_date, stock_id=stock_id)
            response = client.post(TDCC_HOLDING_SHARES_HISTORY_URL, headers=headers, data=payload, timeout=timeout)
            response.raise_for_status()
            normalized = parse_tdcc_stock_holding_history_html(
                response.text,
                stock_id=stock_id,
                stock_name=stock_name,
                sca_date=sca_date,
            )
            if normalized.empty:
                errors.append(str(sca_date))
            else:
                rows.append(normalized)
            if sleep_seconds > 0:
                time.sleep(float(sleep_seconds))
        data = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
        data = _recalculate_major_holder_changes(data)
        status = "ok" if not data.empty else "empty"
        return data, {
            "status": status,
            "requested_dates": len(target_dates),
            "row_count": len(data),
            "missing_dates": errors[:10],
            "message": f"TDCC 單檔歷史已取得 {len(data)}/{len(target_dates)} 筆。" if not data.empty else "TDCC 單檔歷史沒有取得資料。",
        }
    except Exception as exc:
        return pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS), {"status": "error", "message": f"TDCC 單檔歷史取得失敗：{exc}"}


def _recalculate_major_holder_changes(data: pd.DataFrame) -> pd.DataFrame:
    work = _with_columns(data)
    if work.empty:
        return work
    work["_date"] = pd.to_datetime(work["date"], errors="coerce")
    work["holders_400_lot"] = pd.to_numeric(work["holders_400_lot"], errors="coerce").fillna(0)
    work = work.dropna(subset=["_date"]).sort_values(["stock_id", "_date"]).copy()
    work["holders_400_lot_change"] = work.groupby("stock_id")["holders_400_lot"].diff().fillna(0)
    work["date"] = work["_date"].dt.strftime("%Y-%m-%d")
    return _with_columns(work)


def fetch_tdcc_current_holding_shares(*, timeout: int = 30, session: Any | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    try:
        import requests

        client = session or requests
        response = client.get(TDCC_HOLDING_SHARES_OPENAPI_URL, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        data = pd.DataFrame(payload).fillna("")
        if data.empty:
            return data, {"status": "empty", "message": "TDCC OpenData 回傳空資料。"}
        return data, {"status": "ok", "message": f"TDCC OpenAPI 已取得 {len(data)} 筆股權分散資料。"}
    except Exception as exc:
        try:
            import requests

            client = session or requests
            response = client.get(TDCC_HOLDING_SHARES_OPENDATA_URL, timeout=timeout)
            response.raise_for_status()
            if hasattr(response, "apparent_encoding") and response.apparent_encoding:
                response.encoding = response.apparent_encoding
            text = response.text.lstrip("\ufeff")
            data = pd.read_csv(io.StringIO(text), dtype=str).fillna("")
            if data.empty:
                return data, {"status": "empty", "message": "TDCC OpenData CSV 回傳空資料。"}
            return data, {"status": "ok", "message": f"TDCC OpenData CSV 已取得 {len(data)} 筆股權分散資料。"}
        except Exception as fallback_exc:
            return pd.DataFrame(), {"status": "error", "message": f"TDCC OpenData 取得失敗：{fallback_exc}"}


def refresh_tdcc_current_major_holder_cache(
    *,
    stock_names: dict[str, str] | None = None,
    write_cache: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    raw, source_status = fetch_tdcc_current_holding_shares()
    if source_status.get("status") != "ok":
        return read_major_holder_cache(), {
            "status": source_status.get("status", "error"),
            "updated_count": 0,
            "message": source_status.get("message", "TDCC OpenData 不可用。"),
        }
    normalized = normalize_tdcc_major_holder_rows(raw, stock_names=stock_names)
    if normalized.empty:
        return read_major_holder_cache(), {
            "status": "empty",
            "updated_count": 0,
            "message": "TDCC OpenData 沒有可用的 400 張大戶分級資料。",
        }
    existing = read_major_holder_cache()
    combined = pd.concat([existing, normalized], ignore_index=True)
    combined = _with_columns(combined)
    combined = combined.drop_duplicates(subset=["stock_id", "date"], keep="last").reset_index(drop=True)
    combined = _recalculate_major_holder_changes(combined)
    if write_cache:
        save_csv_safe(combined, major_holder_cache_path())
        now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        latest_date = str(normalized["date"].max())
        status_rows = [
            {
                "stock_id": str(row.get("stock_id", "")),
                "stock_name": str(row.get("stock_name", "") or row.get("stock_id", "")),
                "status": "latest_only",
                "row_count": 1,
                "latest_date": latest_date,
                "updated_at": now_text,
                "message": "TDCC OpenData 已補最新一期；近三個月歷史需後續累積或 FinMind sponsor 權限。",
            }
            for _, row in normalized.drop_duplicates(subset=["stock_id"]).iterrows()
        ]
        update_major_holder_backfill_status(status_rows)
    return combined, {
        "status": "ok",
        "updated_count": int(normalized["stock_id"].nunique()),
        "latest_date": str(normalized["date"].max()),
        "message": f"TDCC OpenData 已補入最新一期 400 張大戶資料，共 {normalized['stock_id'].nunique()} 檔。",
    }


def refresh_tdcc_major_holder_history_for_stocks(
    stock_ids: list[str],
    *,
    stock_names: dict[str, str] | None = None,
    write_cache: bool = True,
    lookback_days: int = 95,
    sleep_seconds: float = 0.0,
    fetcher: Any | None = None,
    cache_path: str | Path | None = None,
    status_path: str | Path | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    clean_ids: list[str] = []
    for stock_id in stock_ids or []:
        clean = normalize_stock_id(stock_id)
        if clean and clean not in clean_ids:
            clean_ids.append(clean)
    existing = read_major_holder_cache(cache_path)
    rows: list[pd.DataFrame] = []
    status_rows: list[dict[str, Any]] = []
    fetch = fetcher or fetch_tdcc_stock_holding_history
    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ok = failed = 0
    for stock_id in clean_ids:
        stock_name = (stock_names or {}).get(stock_id, "")
        try:
            data, status = fetch(
                stock_id,
                stock_name=stock_name,
                lookback_days=lookback_days,
                sleep_seconds=sleep_seconds,
            )
        except Exception as exc:
            data = pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
            status = {"status": "error", "message": f"TDCC 歷史補資料失敗：{exc}"}
        data = _with_columns(data)
        if not data.empty:
            rows.append(data)
            ok += 1
            row_status = "ok"
            latest_date = str(data["date"].max())
            message = f"TDCC 歷史已補 {len(data)} 筆。"
        else:
            failed += 1
            row_status = str(status.get("status") or "empty")
            latest_date = ""
            message = str(status.get("message") or "TDCC 歷史沒有取得資料。")
        status_rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name or stock_id,
                "status": row_status,
                "row_count": int(len(data)),
                "latest_date": latest_date,
                "updated_at": now_text,
                "message": message,
            }
        )
        if write_cache:
            if not data.empty:
                existing = pd.concat([existing, data], ignore_index=True)
                existing = _with_columns(existing)
                existing = existing.drop_duplicates(subset=["stock_id", "date"], keep="last").reset_index(drop=True)
                existing = _recalculate_major_holder_changes(existing)
                save_csv_safe(existing, cache_path or major_holder_cache_path())
            update_major_holder_backfill_status([status_rows[-1]], path=status_path)
    combined = existing
    if rows and not write_cache:
        combined = pd.concat([existing, *rows], ignore_index=True)
        combined = _with_columns(combined)
        combined = combined.drop_duplicates(subset=["stock_id", "date"], keep="last").reset_index(drop=True)
        combined = _recalculate_major_holder_changes(combined)
    return combined, {
        "status": "ok" if ok else "empty",
        "requested_count": len(clean_ids),
        "updated_count": ok,
        "failed_count": failed,
        "message": f"TDCC 單檔歷史補資料完成：成功 {ok}/{len(clean_ids)} 檔。",
    }


def refresh_major_holder_cache_for_stocks(
    stock_ids: list[str],
    *,
    stock_names: dict[str, str] | None = None,
    write_cache: bool = True,
    max_stocks: int = 80,
    lookback_days: int = 95,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    from modules.finmind_client import fetch_finmind_dataset

    clean_ids = []
    for stock_id in stock_ids or []:
        clean = normalize_stock_id(stock_id)
        if clean and clean not in clean_ids:
            clean_ids.append(clean)
    if max_stocks is not None and max_stocks > 0:
        clean_ids = clean_ids[:max_stocks]
    existing = read_major_holder_cache()
    rows: list[pd.DataFrame] = []
    statuses: list[str] = []
    start_date = (date.today() - timedelta(days=max(30, int(lookback_days)))).isoformat()
    end_date = date.today().isoformat()
    for stock_id in clean_ids:
        raw, status = fetch_finmind_dataset(
            "TaiwanStockHoldingSharesPer",
            data_id=stock_id,
            start_date=start_date,
            end_date=end_date,
        )
        statuses.append(f"{stock_id}:{status.get('status')}")
        normalized = normalize_finmind_major_holder_rows(raw, stock_name=(stock_names or {}).get(stock_id, ""))
        if not normalized.empty:
            rows.append(normalized)
    refreshed = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=MAJOR_HOLDER_COLUMNS)
    if not refreshed.empty:
        combined = pd.concat([existing, refreshed], ignore_index=True)
        combined = _with_columns(combined)
        combined = combined.drop_duplicates(subset=["stock_id", "date"], keep="last").sort_values(["stock_id", "date"]).reset_index(drop=True)
        combined = _recalculate_major_holder_changes(combined)
    else:
        combined = existing
    if write_cache:
        save_csv_safe(combined, major_holder_cache_path())
    ok_count = int(len(refreshed["stock_id"].drop_duplicates())) if not refreshed.empty else 0
    return combined, {
        "status": "ok" if ok_count else "empty",
        "requested_count": len(clean_ids),
        "updated_count": ok_count,
        "message": f"400 張大戶已更新 {ok_count}/{len(clean_ids)} 檔。" if ok_count else "400 張大戶沒有取得新資料，保留既有快取。",
        "source_status": "；".join(statuses[:12]),
    }


def select_major_holder_backfill_targets(
    stock_master: pd.DataFrame,
    *,
    status: pd.DataFrame | None = None,
    resume: bool = True,
    stale_days: int = 7,
    limit: int | None = None,
    today: str | date | None = None,
) -> list[dict[str, str]]:
    if stock_master is None or stock_master.empty:
        return []
    master = stock_master.copy().fillna("")
    if "stock_id" not in master.columns:
        return []
    for column in ["stock_name", "market", "industry"]:
        if column not in master.columns:
            master[column] = ""
    master["stock_id"] = master["stock_id"].astype(str).map(normalize_stock_id)
    master = master[master["stock_id"].astype(str).str.strip() != ""].drop_duplicates(subset=["stock_id"])

    status_data = read_major_holder_backfill_status() if status is None else status.copy().fillna("")
    if status_data.empty:
        completed: dict[str, pd.Timestamp] = {}
    else:
        for column in MAJOR_HOLDER_BACKFILL_COLUMNS:
            if column not in status_data.columns:
                status_data[column] = ""
        status_data["stock_id"] = status_data["stock_id"].astype(str).map(normalize_stock_id)
        status_data["_updated_at"] = pd.to_datetime(status_data["updated_at"], errors="coerce")
        ok_status = status_data[status_data["status"].astype(str).eq("ok")].copy()
        completed = {
            str(row.get("stock_id", "")): row.get("_updated_at")
            for _, row in ok_status.iterrows()
            if pd.notna(row.get("_updated_at"))
        }

    today_ts = pd.to_datetime(today or date.today(), errors="coerce")
    if pd.isna(today_ts):
        today_ts = pd.Timestamp.today()
    cutoff = today_ts.normalize() - pd.Timedelta(days=max(0, int(stale_days)))
    targets: list[dict[str, str]] = []
    for _, row in master.iterrows():
        stock_id = str(row.get("stock_id", "")).strip()
        if not stock_id:
            continue
        if resume and stock_id in completed and completed[stock_id] >= cutoff:
            continue
        targets.append(
            {
                "stock_id": stock_id,
                "stock_name": str(row.get("stock_name", "") or stock_id),
                "market": str(row.get("market", "")),
                "industry": str(row.get("industry", "")),
            }
        )
        if limit is not None and len(targets) >= int(limit):
            break
    return targets


def update_major_holder_backfill_status(
    rows: list[dict[str, Any]],
    *,
    path: str | Path | None = None,
) -> pd.DataFrame:
    if not rows:
        return read_major_holder_backfill_status(path)
    existing = read_major_holder_backfill_status(path)
    incoming = pd.DataFrame(rows)
    for column in MAJOR_HOLDER_BACKFILL_COLUMNS:
        if column not in incoming.columns:
            incoming[column] = ""
    incoming = incoming[MAJOR_HOLDER_BACKFILL_COLUMNS].fillna("")
    combined = pd.concat([existing, incoming], ignore_index=True)
    combined = combined.drop_duplicates(subset=["stock_id"], keep="last").sort_values("stock_id").reset_index(drop=True)
    save_csv_safe(combined, path or major_holder_backfill_status_path())
    return combined


def build_major_holder_backfill_dashboard(
    *,
    stock_master: pd.DataFrame | None = None,
    status: pd.DataFrame | None = None,
    cache: pd.DataFrame | None = None,
) -> dict[str, Any]:
    from modules.stock_master import read_stock_master

    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    status_data = read_major_holder_backfill_status() if status is None else status.copy().fillna("")
    cache_data = read_major_holder_cache() if cache is None else _with_columns(cache)
    stock_total = int(len(master)) if master is not None and not master.empty else 0
    history_done = int((status_data["status"].astype(str) == "ok").sum()) if not status_data.empty and "status" in status_data.columns else 0
    latest_only = int((status_data["status"].astype(str) == "latest_only").sum()) if not status_data.empty and "status" in status_data.columns else 0
    latest_cache_date = ""
    if not cache_data.empty and "date" in cache_data.columns:
        dates = pd.to_datetime(cache_data["date"], errors="coerce").dropna()
        if not dates.empty:
            latest_cache_date = dates.max().strftime("%Y-%m-%d")
    history_pending = max(0, stock_total - history_done)
    estimated_seconds_per_stock = 30
    estimated_remaining_seconds = history_pending * estimated_seconds_per_stock
    return {
        "stock_total": stock_total,
        "status_rows": int(len(status_data)),
        "history_done": history_done,
        "latest_only": latest_only,
        "history_pending": history_pending,
        "cache_rows": int(len(cache_data)),
        "latest_cache_date": latest_cache_date,
        "history_done_pct": round(history_done / stock_total * 100, 2) if stock_total else 0.0,
        "latest_coverage_pct": round((history_done + latest_only) / max(stock_total, 1) * 100, 2) if stock_total else 0.0,
        "estimated_seconds_per_stock": estimated_seconds_per_stock,
        "estimated_remaining_seconds": estimated_remaining_seconds,
        "estimated_remaining_minutes": round(estimated_remaining_seconds / 60),
        "estimated_remaining_hours": round(estimated_remaining_seconds / 3600, 2),
    }


def _ids_from_frame(data: pd.DataFrame | None) -> list[str]:
    if data is None or data.empty or "stock_id" not in data.columns:
        return []
    ids: list[str] = []
    for value in data["stock_id"].dropna().astype(str):
        clean = normalize_stock_id(value)
        if clean and clean not in ids:
            ids.append(clean)
    return ids


def select_priority_major_holder_targets(
    stock_master: pd.DataFrame,
    *,
    status: pd.DataFrame | None = None,
    holdings: pd.DataFrame | None = None,
    watchlist: pd.DataFrame | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    limit: int | None = None,
    today: str | date | None = None,
    stale_days: int = 7,
) -> list[dict[str, str]]:
    base_targets = select_major_holder_backfill_targets(
        stock_master,
        status=status,
        resume=True,
        stale_days=stale_days,
        limit=None,
        today=today,
    )
    if not base_targets:
        return []
    target_lookup = {item["stock_id"]: item for item in base_targets}
    ordered_ids: list[tuple[str, str, float]] = []

    for stock_id in _ids_from_frame(holdings):
        ordered_ids.append((stock_id, "持股", 300.0))
    for stock_id in _ids_from_frame(watchlist):
        ordered_ids.append((stock_id, "觀察名單", 200.0))
    for row in recommendations or []:
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        if stock_id:
            ordered_ids.append((stock_id, "每日推薦", 100.0 + _safe_float(row.get("adjusted_score", row.get("ai_score", 0)))))
    for item in base_targets:
        ordered_ids.append((item["stock_id"], "一般補資料", 0.0))

    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    # Preserve source group ordering while still allowing recommendation score within its group.
    source_rank = {"持股": 0, "觀察名單": 1, "每日推薦": 2, "一般補資料": 3}
    for stock_id, source, score in sorted(ordered_ids, key=lambda item: (source_rank.get(item[1], 9), -item[2])):
        if stock_id in seen or stock_id not in target_lookup:
            continue
        payload = dict(target_lookup[stock_id])
        payload["priority_source"] = source
        selected.append(payload)
        seen.add(stock_id)
        if limit is not None and len(selected) >= int(limit):
            break
    return selected


def build_major_holder_backfill_queue(
    targets: list[dict[str, Any]],
    *,
    status: pd.DataFrame | None = None,
    today: str | date | None = None,
    stale_days: int = 7,
    limit: int | None = None,
) -> pd.DataFrame:
    columns = ["priority_rank", "stock_id", "stock_name", "priority_source", "queue_status", "last_status", "last_updated_at", "reason"]
    if not targets:
        return pd.DataFrame(columns=columns)
    status_data = read_major_holder_backfill_status() if status is None else status.copy().fillna("")
    if not status_data.empty:
        for column in MAJOR_HOLDER_BACKFILL_COLUMNS:
            if column not in status_data.columns:
                status_data[column] = ""
        status_data["stock_id"] = status_data["stock_id"].astype(str).map(normalize_stock_id)
        status_lookup = {
            str(row.get("stock_id", "")): row
            for _, row in status_data.iterrows()
            if str(row.get("stock_id", "")).strip()
        }
    else:
        status_lookup = {}

    today_ts = pd.to_datetime(today or date.today(), errors="coerce")
    if pd.isna(today_ts):
        today_ts = pd.Timestamp.today()
    cutoff = today_ts.normalize() - pd.Timedelta(days=max(0, int(stale_days)))
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for target in targets:
        stock_id = normalize_stock_id(target.get("stock_id", ""))
        if not stock_id or stock_id in seen:
            continue
        seen.add(stock_id)
        latest = status_lookup.get(stock_id)
        last_status = str(latest.get("status", "")) if latest is not None else ""
        last_updated = str(latest.get("updated_at", "")) if latest is not None else ""
        parsed_updated = pd.to_datetime(last_updated, errors="coerce")
        if last_status == "ok" and pd.notna(parsed_updated) and parsed_updated >= cutoff:
            continue
        reason = "尚未補資料" if latest is None else "資料過期或上次未成功"
        rows.append(
            {
                "priority_rank": len(rows) + 1,
                "stock_id": stock_id,
                "stock_name": str(target.get("stock_name", "") or stock_id),
                "priority_source": str(target.get("priority_source", "一般補資料") or "一般補資料"),
                "queue_status": "pending",
                "last_status": last_status or "none",
                "last_updated_at": last_updated,
                "reason": reason,
            }
        )
        if limit is not None and len(rows) >= int(limit):
            break
    return pd.DataFrame(rows, columns=columns).fillna("")


def summarize_major_holder_backfill_progress(
    queue: pd.DataFrame | None,
    *,
    status: pd.DataFrame | None = None,
    batch_targets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """彙總 400 張大戶分批補資料進度，供 UI 進度條與失敗重跑使用。"""

    if queue is None or queue.empty:
        return {
            "status": "empty",
            "total_count": 0,
            "success_count": 0,
            "failed_count": 0,
            "remaining_count": 0,
            "progress_pct": 0.0,
            "failed_targets": [],
            "batch_count": len(batch_targets or []),
            "message": "目前沒有 400 張大戶補資料佇列。",
        }
    work = queue.copy().fillna("")
    for column in ["stock_id", "stock_name"]:
        if column not in work.columns:
            work[column] = ""
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    status_data = read_major_holder_backfill_status() if status is None else status.copy().fillna("")
    if not status_data.empty:
        for column in MAJOR_HOLDER_BACKFILL_COLUMNS:
            if column not in status_data.columns:
                status_data[column] = ""
        status_data["stock_id"] = status_data["stock_id"].astype(str).map(normalize_stock_id)
        status_lookup = {str(row.get("stock_id", "")): row for _, row in status_data.iterrows()}
    else:
        status_lookup = {}

    success_status = {"ok", "latest_only"}
    failed_status = {"error", "failed", "empty", "warning"}
    success_count = 0
    failed_targets: list[dict[str, Any]] = []
    for _, row in work.iterrows():
        stock_id = str(row.get("stock_id", ""))
        latest = status_lookup.get(stock_id)
        last_status = str(latest.get("status", "") if latest is not None else row.get("last_status", "")).strip()
        if last_status in success_status:
            success_count += 1
        elif last_status in failed_status:
            failed_targets.append(
                {
                    "stock_id": stock_id,
                    "stock_name": str(row.get("stock_name", "") or stock_id),
                    "last_status": last_status,
                    "message": str(latest.get("message", "") if latest is not None else row.get("reason", "")),
                }
            )
    total = int(len(work))
    failed_count = len(failed_targets)
    remaining_count = max(0, total - success_count - failed_count)
    progress_pct = round(success_count / total * 100, 2) if total else 0.0
    return {
        "status": "ok",
        "total_count": total,
        "success_count": success_count,
        "failed_count": failed_count,
        "remaining_count": remaining_count,
        "progress_pct": progress_pct,
        "failed_targets": failed_targets,
        "batch_count": len(batch_targets or []),
        "message": f"400 張大戶補資料進度：成功 {success_count}、失敗 {failed_count}、剩餘 {remaining_count}。",
    }


def select_failed_major_holder_backfill_targets(
    *,
    status: pd.DataFrame | None = None,
    limit: int | None = None,
) -> list[dict[str, str]]:
    status_data = read_major_holder_backfill_status() if status is None else status.copy().fillna("")
    if status_data is None or status_data.empty:
        return []
    for column in MAJOR_HOLDER_BACKFILL_COLUMNS:
        if column not in status_data.columns:
            status_data[column] = ""
    failed = status_data[status_data["status"].astype(str).isin(["error", "failed", "empty", "warning"])].copy()
    if failed.empty:
        return []
    failed["_updated_at"] = pd.to_datetime(failed["updated_at"], errors="coerce")
    failed = failed.sort_values(["_updated_at", "stock_id"], ascending=[True, True])
    if limit is not None:
        failed = failed.head(max(0, int(limit)))
    return [
        {
            "stock_id": normalize_stock_id(row.get("stock_id", "")),
            "stock_name": str(row.get("stock_name", "") or row.get("stock_id", "")),
            "priority_source": "失敗重跑",
            "last_status": str(row.get("status", "")),
            "message": str(row.get("message", "")),
        }
        for _, row in failed.iterrows()
        if normalize_stock_id(row.get("stock_id", ""))
    ]


def build_scheduled_major_holder_batch_plan(
    stock_master: pd.DataFrame | None = None,
    *,
    status: pd.DataFrame | None = None,
    batch_size: int = 20,
    today: str | date | None = None,
    stale_days: int = 7,
    retry_failed_first: bool = True,
) -> dict[str, Any]:
    from modules.stock_master import read_stock_master

    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    status_data = read_major_holder_backfill_status() if status is None else status.copy().fillna("")
    clean_batch_size = max(1, int(batch_size))
    failed_targets = select_failed_major_holder_backfill_targets(status=status_data, limit=clean_batch_size) if retry_failed_first else []
    if len(failed_targets) < clean_batch_size:
        resume_targets = select_major_holder_backfill_targets(
            master,
            status=status_data,
            resume=True,
            stale_days=stale_days,
            limit=clean_batch_size * 2,
            today=today,
        )
        seen = {item["stock_id"] for item in failed_targets}
        for item in resume_targets:
            stock_id = item.get("stock_id", "")
            if stock_id and stock_id not in seen:
                failed_targets.append({**item, "priority_source": item.get("priority_source", "排程續跑")})
                seen.add(stock_id)
            if len(failed_targets) >= clean_batch_size:
                break
    queue = build_major_holder_backfill_queue(
        failed_targets,
        status=status_data,
        today=today,
        stale_days=stale_days,
        limit=clean_batch_size,
    )
    batch = select_major_holder_backfill_batch(queue, batch_size=clean_batch_size)
    progress = summarize_major_holder_backfill_progress(queue, status=status_data, batch_targets=batch)
    return {
        "status": "ok" if batch else "empty",
        "batch_size": clean_batch_size,
        "targets": batch,
        "queue": queue,
        "progress": progress,
        "message": f"已建立 400 張大戶排程批次：{len(batch)} 檔。" if batch else "目前沒有需要排程補資料的股票。",
    }


def select_major_holder_backfill_batch(queue: pd.DataFrame | None, *, batch_size: int = 5) -> list[dict[str, str]]:
    """從補資料佇列取出本次要執行的股票。

    只挑 `pending` 項目，並依 `priority_rank` 排序；回傳簡單 dict，方便 CLI 或 UI 按鈕直接交給補資料流程。
    """

    if queue is None or queue.empty:
        return []
    work = queue.copy().fillna("")
    for column in ["priority_rank", "stock_id", "stock_name", "queue_status"]:
        if column not in work.columns:
            work[column] = ""
    work["priority_rank"] = pd.to_numeric(work["priority_rank"], errors="coerce").fillna(9999)
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    work = work[(work["stock_id"] != "") & (work["queue_status"].astype(str).eq("pending"))].copy()
    if work.empty:
        return []
    work = work.sort_values(["priority_rank", "stock_id"]).head(max(0, int(batch_size)))
    return [
        {
            "stock_id": str(row.get("stock_id", "")),
            "stock_name": str(row.get("stock_name", "") or row.get("stock_id", "")),
        }
        for _, row in work.iterrows()
    ]


def execute_major_holder_backfill_batch(
    queue: pd.DataFrame | None,
    *,
    batch_size: int = 5,
    lookback_days: int = 95,
    sleep_seconds: float = 0.0,
    refresh_func: Any | None = None,
) -> dict[str, Any]:
    """執行本批 400 張大戶補資料。

    UI 會先用 `build_major_holder_backfill_queue` 建立可續跑佇列，再由這個 helper
    只取前 N 檔執行，避免一次觸發全市場慢流程。
    """

    targets = select_major_holder_backfill_batch(queue, batch_size=batch_size)
    if not targets:
        return {
            "status": "empty",
            "target_count": 0,
            "updated_count": 0,
            "failed_count": 0,
            "message": "目前沒有 pending 的 400 張大戶補資料目標。",
            "targets": [],
        }
    refresh = refresh_func or refresh_tdcc_major_holder_history_for_stocks
    stock_names = {item["stock_id"]: item.get("stock_name", item["stock_id"]) for item in targets}
    try:
        _data, result = refresh(
            [item["stock_id"] for item in targets],
            stock_names=stock_names,
            write_cache=True,
            lookback_days=lookback_days,
            sleep_seconds=sleep_seconds,
        )
    except TypeError:
        _data, result = refresh([item["stock_id"] for item in targets])
    except Exception as exc:
        return {
            "status": "error",
            "target_count": len(targets),
            "updated_count": 0,
            "failed_count": len(targets),
            "message": f"400 張大戶本批補資料失敗：{type(exc).__name__}",
            "targets": targets,
        }
    return {
        "status": str(result.get("status", "ok") or "ok"),
        "target_count": len(targets),
        "updated_count": int(result.get("updated_count", result.get("ok", 0)) or 0),
        "failed_count": int(result.get("failed_count", result.get("failed", 0)) or 0),
        "message": str(result.get("message", "400 張大戶本批補資料完成。")),
        "targets": targets,
        "raw_result": result,
    }


def backfill_major_holders_for_market(
    *,
    stock_master: pd.DataFrame | None = None,
    limit: int | None = None,
    batch_size: int = 50,
    sleep_seconds: float = 0.5,
    resume: bool = True,
    lookback_days: int = 95,
    max_retry: int = 2,
    refresh_tdcc_current: bool = False,
) -> dict[str, Any]:
    import time

    from modules.finmind_client import fetch_finmind_dataset
    from modules.stock_master import read_stock_master

    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    tdcc_status: dict[str, Any] = {}
    if refresh_tdcc_current:
        stock_names: dict[str, str] = {}
        if master is not None and not master.empty and {"stock_id", "stock_name"}.issubset(master.columns):
            stock_names = {
                normalize_stock_id(row.get("stock_id", "")): str(row.get("stock_name", "") or "")
                for _, row in master.fillna("").iterrows()
            }
        _, tdcc_status = refresh_tdcc_current_major_holder_cache(stock_names=stock_names, write_cache=True)
    targets = select_major_holder_backfill_targets(master, resume=resume, limit=limit)
    existing = read_major_holder_cache()
    refreshed_rows: list[pd.DataFrame] = []
    status_rows: list[dict[str, Any]] = []
    processed = ok = failed = 0
    quota_limited = False
    start_date = (date.today() - timedelta(days=max(30, int(lookback_days)))).isoformat()
    end_date = date.today().isoformat()
    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for target in targets:
        processed += 1
        stock_id = target["stock_id"]
        stock_name = target.get("stock_name", stock_id)
        raw = pd.DataFrame()
        status = {"status": "empty", "message": "尚未執行"}
        for attempt in range(max(1, int(max_retry))):
            raw, status = fetch_finmind_dataset(
                "TaiwanStockHoldingSharesPer",
                data_id=stock_id,
                start_date=start_date,
                end_date=end_date,
            )
            if status.get("status") in {"ok", "empty", "quota_limited"}:
                break
            if attempt < max_retry - 1 and sleep_seconds > 0:
                time.sleep(min(sleep_seconds, 2))
        normalized = normalize_finmind_major_holder_rows(raw, stock_name=stock_name)
        if not normalized.empty:
            refreshed_rows.append(normalized)
            ok += 1
            latest_date = str(normalized["date"].max())
            row_status = "ok"
            message = f"已補齊近三個月 400 張大戶資料 {len(normalized)} 筆。"
        else:
            failed += 1
            latest_date = ""
            row_status = str(status.get("status") or "empty")
            message = str(status.get("message") or "沒有取得資料")
        status_rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "status": row_status,
                "row_count": int(len(normalized)),
                "latest_date": latest_date,
                "updated_at": now_text,
                "message": message,
            }
        )
        if status.get("status") == "quota_limited":
            quota_limited = True
            break
        if processed % max(1, int(batch_size)) == 0:
            update_major_holder_backfill_status(status_rows)
            status_rows = []
            if refreshed_rows:
                combined = pd.concat([existing, *refreshed_rows], ignore_index=True)
                combined = _with_columns(combined)
                combined = combined.drop_duplicates(subset=["stock_id", "date"], keep="last").sort_values(["stock_id", "date"]).reset_index(drop=True)
                combined = _recalculate_major_holder_changes(combined)
                save_csv_safe(combined, major_holder_cache_path())
                existing = combined
                refreshed_rows = []
        if sleep_seconds > 0:
            time.sleep(float(sleep_seconds))
    if status_rows:
        update_major_holder_backfill_status(status_rows)
    if refreshed_rows:
        combined = pd.concat([existing, *refreshed_rows], ignore_index=True)
        combined = _with_columns(combined)
        combined = combined.drop_duplicates(subset=["stock_id", "date"], keep="last").sort_values(["stock_id", "date"]).reset_index(drop=True)
        combined = _recalculate_major_holder_changes(combined)
        save_csv_safe(combined, major_holder_cache_path())
        existing = combined
    return {
        "status": "quota_limited" if quota_limited else "ok" if processed else "empty",
        "processed": processed,
        "ok": ok,
        "failed": failed,
        "pending": max(0, len(targets) - processed),
        "lookback_days": lookback_days,
        "tdcc_status": tdcc_status,
        "message": (
            f"FinMind 配額已達上限，已停止；本次處理 {processed} 檔，成功 {ok} 檔。"
            if quota_limited
            else f"400 張大戶近三個月補資料完成：處理 {processed} 檔，成功 {ok} 檔，失敗/無資料 {failed} 檔。"
        ),
    }


def build_major_holder_theme_rankings(
    *,
    holder_data: pd.DataFrame | None = None,
    stock_master: pd.DataFrame | None = None,
) -> pd.DataFrame:
    from modules.chip_data import classify_capital_rotation_theme
    from modules.stock_master import read_stock_master

    source = read_major_holder_cache() if holder_data is None else _with_columns(holder_data)
    if source.empty:
        return pd.DataFrame(
            columns=[
                "sub_industry",
                "theme_group",
                "stock_count",
                "increasing_count",
                "decreasing_count",
                "total_holder_change",
                "avg_holder_change",
                "avg_holder_change_pct",
                "top_increase_stock",
                "top_decrease_stock",
                "latest_date",
                "status",
            ]
        )
    work = source.copy().fillna("")
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    work["_date"] = pd.to_datetime(work["date"], errors="coerce")
    work["holders_400_lot_change"] = pd.to_numeric(work["holders_400_lot_change"], errors="coerce").fillna(0)
    work["holders_400_lot_change_pct"] = pd.to_numeric(work["holders_400_lot_change_pct"], errors="coerce").fillna(0)
    latest = work.sort_values("_date").drop_duplicates(subset=["stock_id"], keep="last").copy()

    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    if master is not None and not master.empty:
        master = master.copy().fillna("")
        master["stock_id"] = master["stock_id"].astype(str).map(normalize_stock_id)
        keep_cols = [col for col in ["stock_id", "stock_name", "industry", "market"] if col in master.columns]
        latest = latest.merge(master[keep_cols], on="stock_id", how="left", suffixes=("", "_master"))
        if "stock_name_master" in latest.columns:
            latest["stock_name"] = latest["stock_name"].where(latest["stock_name"].astype(str).str.strip() != "", latest["stock_name_master"])
    for column in ["stock_name", "industry"]:
        if column not in latest.columns:
            latest[column] = ""
    themes = [
        classify_capital_rotation_theme(str(row.get("stock_id", "")), str(row.get("stock_name", "")), str(row.get("industry", "")))
        for _, row in latest.iterrows()
    ]
    latest["sub_industry"] = [item.get("sub_industry", "未分類") for item in themes]
    latest["theme_group"] = [item.get("theme_group", "未分類") for item in themes]

    rows: list[dict[str, Any]] = []
    for (sub_industry, theme_group), group in latest.groupby(["sub_industry", "theme_group"], dropna=False):
        group = group.copy()
        up = group[group["holders_400_lot_change"] > 0]
        down = group[group["holders_400_lot_change"] < 0]
        top_up = group.sort_values("holders_400_lot_change", ascending=False).iloc[0]
        top_down = group.sort_values("holders_400_lot_change", ascending=True).iloc[0]
        latest_date = group["_date"].dropna().max()
        rows.append(
            {
                "sub_industry": str(sub_industry or "未分類"),
                "theme_group": str(theme_group or "未分類"),
                "stock_count": int(len(group)),
                "increasing_count": int(len(up)),
                "decreasing_count": int(len(down)),
                "total_holder_change": round(float(group["holders_400_lot_change"].sum()), 2),
                "avg_holder_change": round(float(group["holders_400_lot_change"].mean()), 2),
                "avg_holder_change_pct": round(float(group["holders_400_lot_change_pct"].mean()), 4),
                "top_increase_stock": f"{top_up.get('stock_id', '')} {top_up.get('stock_name', '')}".strip(),
                "top_decrease_stock": f"{top_down.get('stock_id', '')} {top_down.get('stock_name', '')}".strip(),
                "latest_date": latest_date.strftime("%Y-%m-%d") if pd.notna(latest_date) else "",
                "status": "ok",
            }
        )
    result = pd.DataFrame(rows)
    if result.empty:
        return result
    return result.sort_values(["total_holder_change", "stock_count"], ascending=[False, False]).reset_index(drop=True)


def get_major_holder_history(
    stock_id: str,
    *,
    data: pd.DataFrame | None = None,
) -> pd.DataFrame:
    clean_id = normalize_stock_id(stock_id)
    source = read_major_holder_cache() if data is None else _with_columns(data)
    if source.empty or not clean_id:
        return pd.DataFrame(columns=MAJOR_HOLDER_HISTORY_COLUMNS)
    work = source.copy().fillna("")
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    matched = work[work["stock_id"] == clean_id].copy()
    if matched.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_HISTORY_COLUMNS)
    matched["_date"] = pd.to_datetime(matched["date"], errors="coerce")
    matched = matched.dropna(subset=["_date"]).sort_values("_date").copy()
    if matched.empty:
        return pd.DataFrame(columns=MAJOR_HOLDER_HISTORY_COLUMNS)
    for column in ["holders_400_lot", "holders_400_lot_change", "holders_400_lot_change_pct"]:
        matched[column] = pd.to_numeric(matched[column], errors="coerce").fillna(0)
    matched["date"] = matched["_date"].dt.strftime("%Y-%m-%d")
    return matched[MAJOR_HOLDER_HISTORY_COLUMNS].reset_index(drop=True)


def major_holder_streak(history: pd.DataFrame, *, min_streak: int = 2) -> dict[str, Any]:
    if history is None or history.empty or "holders_400_lot_change" not in history.columns:
        return {"status": "資料不足", "direction": "none", "streak_count": 0, "message": "400 張大戶歷史資料不足。", "tone": "tone-muted"}
    work = history.copy()
    work["date"] = pd.to_datetime(work.get("date"), errors="coerce")
    work["holders_400_lot_change"] = pd.to_numeric(work["holders_400_lot_change"], errors="coerce").fillna(0)
    work = work.dropna(subset=["date"]).sort_values("date")
    if work.empty:
        return {"status": "資料不足", "direction": "none", "streak_count": 0, "message": "400 張大戶有效日期不足。", "tone": "tone-muted"}
    last_sign = 0
    streak = 0
    for value in reversed(work["holders_400_lot_change"].tolist()):
        sign = 1 if value > 0 else -1 if value < 0 else 0
        if sign == 0:
            break
        if last_sign == 0:
            last_sign = sign
            streak = 1
        elif sign == last_sign:
            streak += 1
        else:
            break
    if last_sign > 0 and streak >= min_streak:
        return {"status": "大戶連續增加", "direction": "increase", "streak_count": streak, "message": f"400 張大戶已連續 {streak} 期增加。", "tone": "tone-up"}
    if last_sign < 0 and streak >= min_streak:
        return {"status": "大戶連續減少", "direction": "decrease", "streak_count": streak, "message": f"400 張大戶已連續 {streak} 期減少。", "tone": "tone-down"}
    return {"status": "大戶未連續", "direction": "neutral", "streak_count": streak, "message": "400 張大戶尚未形成連續增減。", "tone": "tone-muted"}


def major_holder_recommendation_adjustment(
    stock_id: str,
    *,
    data: pd.DataFrame | None = None,
) -> dict[str, Any]:
    history = get_major_holder_history(stock_id, data=data)
    signal = major_holder_streak(history)
    direction = signal.get("direction")
    streak_count = int(signal.get("streak_count") or 0)
    if direction == "increase":
        score_delta = 4 + (2 if streak_count >= 3 else 0)
        return {
            "score_delta": score_delta,
            "status": signal.get("status", "大戶連續增加"),
            "message": signal.get("message", "400 張大戶連續增加，推薦排序小幅加分。"),
        }
    if direction == "decrease":
        score_delta = -5 - (2 if streak_count >= 3 else 0)
        return {
            "score_delta": score_delta,
            "status": signal.get("status", "大戶連續減少"),
            "message": signal.get("message", "400 張大戶連續減少，推薦排序降權。"),
        }
    return {
        "score_delta": 0,
        "status": signal.get("status", "資料不足"),
        "message": signal.get("message", "400 張大戶尚未形成明確連續訊號。"),
    }


def major_holder_price_reaction_signal(
    history: pd.DataFrame,
    price_data: pd.DataFrame | None,
    *,
    min_streak: int = 2,
) -> dict[str, Any]:
    holder_signal = major_holder_streak(history, min_streak=min_streak)
    direction = str(holder_signal.get("direction", "none"))
    if direction in {"none", "neutral"}:
        return {
            "status": holder_signal.get("status", "資料不足"),
            "tone": holder_signal.get("tone", "tone-muted"),
            "price_change_pct": "",
            "message": holder_signal.get("message", "400 張大戶尚未形成連續增減，暫不判讀股價反應。"),
        }
    if price_data is None or price_data.empty or "close" not in price_data.columns:
        return {
            "status": "股價資料不足",
            "tone": "tone-muted",
            "price_change_pct": "",
            "message": "收盤價資料不足，暫無法判斷大戶變化後股價是否跟進。",
        }
    prices = price_data.copy()
    prices["date"] = pd.to_datetime(prices.get("date"), errors="coerce")
    prices["close"] = pd.to_numeric(prices["close"], errors="coerce")
    prices = prices.dropna(subset=["date", "close"]).sort_values("date")
    if len(prices) < 2:
        return {
            "status": "股價資料不足",
            "tone": "tone-muted",
            "price_change_pct": "",
            "message": "有效收盤價資料點不足，暫無法建立大戶與股價對照。",
        }
    first_close = float(prices.iloc[0]["close"])
    last_close = float(prices.iloc[-1]["close"])
    if first_close <= 0:
        price_change_pct = 0.0
    else:
        price_change_pct = (last_close - first_close) / first_close * 100
    if direction == "increase" and price_change_pct >= 0:
        status = "大戶與股價同步轉強"
        tone = "tone-up"
        message = f"400 張大戶連續增加，區間收盤價同步上漲 {price_change_pct:+.2f}%。"
    elif direction == "increase":
        status = "大戶加碼但股價未跟"
        tone = "tone-warn"
        message = f"400 張大戶連續增加，但區間收盤價下跌 {price_change_pct:+.2f}%，需觀察是否仍在整理。"
    elif direction == "decrease" and price_change_pct < 0:
        status = "大戶與股價同步偏弱"
        tone = "tone-down"
        message = f"400 張大戶連續減少，區間收盤價也下跌 {price_change_pct:+.2f}%。"
    else:
        status = "大戶減碼但股價抗跌"
        tone = "tone-warn"
        message = f"400 張大戶連續減少，但區間收盤價仍上漲 {price_change_pct:+.2f}%，需確認是否為短線資金支撐。"
    return {
        "status": status,
        "tone": tone,
        "price_change_pct": round(price_change_pct, 2),
        "holder_status": holder_signal.get("status", "資料不足"),
        "message": message,
    }


def _holder_signal_from_chip_context(history: pd.DataFrame, chip: dict[str, Any], min_streak: int) -> dict[str, Any]:
    direction = str(chip.get("major_holder_direction", "") or "").strip().lower()
    streak_count = int(_safe_float(chip.get("major_holder_streak_count"), 0))
    if direction in {"increase", "decrease"} and streak_count >= min_streak:
        status = "大戶連續增加" if direction == "increase" else "大戶連續減少"
        tone = "tone-up" if direction == "increase" else "tone-down"
        return {
            "status": status,
            "direction": direction,
            "streak_count": streak_count,
            "message": f"400 張大戶已連續 {streak_count} 期{'增加' if direction == 'increase' else '減少'}。",
            "tone": tone,
        }
    return major_holder_streak(history, min_streak=min_streak)


def major_holder_composite_chip_signal(
    history: pd.DataFrame,
    chip: dict[str, Any] | pd.Series | None,
    *,
    min_streak: int = 2,
) -> dict[str, Any]:
    chip_data = dict(chip) if chip is not None else {}
    holder_signal = _holder_signal_from_chip_context(history, chip_data, min_streak)
    direction = str(holder_signal.get("direction", "none"))
    institutional_net = _safe_float(chip_data.get("institutional_net"), 0)
    margin_change = _safe_float(chip_data.get("margin_change"), 0)
    short_change = _safe_float(chip_data.get("short_change"), 0)
    base = {
        "holder_status": holder_signal.get("status", "資料不足"),
        "holder_direction": direction,
        "holder_streak_count": int(holder_signal.get("streak_count") or 0),
        "institutional_net": institutional_net,
        "margin_change": margin_change,
        "short_change": short_change,
    }
    if direction not in {"increase", "decrease"}:
        return {
            **base,
            "risk_light": "黃燈",
            "quality_label": "籌碼資料不足",
            "score_delta": 0,
            "red_light_category": "",
            "message": holder_signal.get("message", "400 張大戶尚未形成連續訊號，籌碼燈號維持觀察。"),
            "tone": "tone-muted",
        }
    if direction == "increase" and institutional_net > 0 and margin_change <= 0:
        return {
            **base,
            "risk_light": "綠燈",
            "quality_label": "大戶法人同步",
            "score_delta": 3,
            "red_light_category": "",
            "message": "400 張大戶連續增加，法人同步偏多，且融資未明顯升溫。",
            "tone": "tone-up",
        }
    if direction == "decrease" and (institutional_net < 0 or margin_change > 0 or short_change > 0):
        return {
            **base,
            "risk_light": "紅燈",
            "quality_label": "籌碼同步偏弱",
            "score_delta": -8,
            "red_light_category": "大戶與法人同步偏弱",
            "message": "400 張大戶連續減少，法人或信用籌碼也偏弱，主動提醒需降級。",
            "tone": "tone-down",
        }
    if direction == "increase" and institutional_net < 0:
        return {
            **base,
            "risk_light": "黃燈",
            "quality_label": "大戶法人分歧",
            "score_delta": 0,
            "red_light_category": "",
            "message": "400 張大戶增加但法人賣超，籌碼來源分歧，需回看量價與新聞。",
            "tone": "tone-warn",
        }
    if direction == "decrease" and institutional_net > 0:
        return {
            **base,
            "risk_light": "黃燈",
            "quality_label": "法人買大戶減",
            "score_delta": -2,
            "red_light_category": "",
            "message": "法人買超但 400 張大戶減少，需確認是否只是短線資金。",
            "tone": "tone-warn",
        }
    return {
        **base,
        "risk_light": "黃燈",
        "quality_label": "籌碼觀察",
        "score_delta": 0,
        "red_light_category": "",
        "message": "400 張大戶、法人與信用籌碼尚未形成明確同步方向。",
        "tone": "tone-muted",
    }


def major_holder_chip_cross_signal(
    history: pd.DataFrame,
    chip: dict[str, Any] | pd.Series | None,
    *,
    min_streak: int = 2,
) -> dict[str, Any]:
    holder_signal = major_holder_streak(history, min_streak=min_streak)
    holder_direction = str(holder_signal.get("direction", "none"))
    chip_data = dict(chip or {})
    institutional_net = _safe_float(chip_data.get("institutional_net"), 0)
    trust_net = _safe_float(chip_data.get("trust_net"), 0)
    if holder_direction in {"none", "neutral"}:
        return {
            "status": "資料不足" if holder_direction == "none" else "籌碼未同步",
            "tone": "tone-muted",
            "holder_status": holder_signal.get("status", "資料不足"),
            "institutional_net": institutional_net,
            "message": holder_signal.get("message", "400 張大戶資料不足，暫無交叉判讀。"),
        }
    if holder_direction == "increase" and institutional_net > 0:
        extra = "，投信也同步偏多" if trust_net > 0 else ""
        return {
            "status": "籌碼同步轉強",
            "tone": "tone-up",
            "holder_status": holder_signal.get("status", "大戶連續增加"),
            "institutional_net": institutional_net,
            "message": f"400 張大戶連續增加，三大法人同步買超{extra}。",
        }
    if holder_direction == "increase" and institutional_net < 0:
        return {
            "status": "大戶增、法人賣",
            "tone": "tone-warn",
            "holder_status": holder_signal.get("status", "大戶連續增加"),
            "institutional_net": institutional_net,
            "message": "400 張大戶增加但法人賣超，籌碼分歧，需回看量價與新聞。",
        }
    if holder_direction == "decrease" and institutional_net < 0:
        return {
            "status": "籌碼同步偏弱",
            "tone": "tone-down",
            "holder_status": holder_signal.get("status", "大戶連續減少"),
            "institutional_net": institutional_net,
            "message": "400 張大戶連續減少，三大法人也賣超，籌碼偏弱。",
        }
    if holder_direction == "decrease" and institutional_net > 0:
        return {
            "status": "法人買、大戶減",
            "tone": "tone-warn",
            "holder_status": holder_signal.get("status", "大戶連續減少"),
            "institutional_net": institutional_net,
            "message": "法人買超但 400 張大戶減少，籌碼來源分歧，需觀察是否只是短線資金。",
        }
    return {
        "status": "籌碼未同步",
        "tone": "tone-muted",
        "holder_status": holder_signal.get("status", "資料不足"),
        "institutional_net": institutional_net,
        "message": "400 張大戶與法人尚未形成同步方向。",
    }


def build_major_holder_chip_cross_rows(
    *,
    holder_data: pd.DataFrame | None = None,
    chip_data: pd.DataFrame | None = None,
    stock_master: pd.DataFrame | None = None,
) -> pd.DataFrame:
    from modules.chip_data import classify_capital_rotation_theme, read_chip_cache
    from modules.stock_master import read_stock_master

    holders = read_major_holder_cache() if holder_data is None else _with_columns(holder_data)
    chips = read_chip_cache() if chip_data is None else chip_data.copy()
    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    columns = [
        "stock_id",
        "stock_name",
        "industry",
        "sub_industry",
        "theme_group",
        "cross_status",
        "holder_status",
        "holders_400_lot_change",
        "institutional_net",
        "trust_net",
        "message",
        "latest_holder_date",
        "chip_trade_date",
    ]
    if holders.empty:
        return pd.DataFrame(columns=columns)

    holders = holders.copy().fillna("")
    holders["stock_id"] = holders["stock_id"].astype(str).map(normalize_stock_id)
    holders["_date"] = pd.to_datetime(holders["date"], errors="coerce")
    holders["holders_400_lot_change"] = pd.to_numeric(holders["holders_400_lot_change"], errors="coerce").fillna(0)

    if chips is None or chips.empty:
        chips = pd.DataFrame(columns=["stock_id", "institutional_net", "trust_net", "trade_date"])
    chips = chips.copy().fillna("")
    if "stock_id" in chips.columns:
        chips["stock_id"] = chips["stock_id"].astype(str).map(normalize_stock_id)
    for column in ["institutional_net", "trust_net"]:
        if column not in chips.columns:
            chips[column] = 0
        chips[column] = pd.to_numeric(chips[column], errors="coerce").fillna(0)
    if "trade_date" not in chips.columns:
        chips["trade_date"] = ""
    latest_chips = chips.drop_duplicates(subset=["stock_id"], keep="last").set_index("stock_id") if "stock_id" in chips.columns else pd.DataFrame()

    if master is None or master.empty:
        master = pd.DataFrame(columns=["stock_id", "stock_name", "industry"])
    master = master.copy().fillna("")
    if "stock_id" in master.columns:
        master["stock_id"] = master["stock_id"].astype(str).map(normalize_stock_id)
    master_map = master.drop_duplicates(subset=["stock_id"], keep="last").set_index("stock_id") if "stock_id" in master.columns else pd.DataFrame()

    rows: list[dict[str, Any]] = []
    for stock_id, group in holders.groupby("stock_id", dropna=False):
        if not stock_id:
            continue
        history = get_major_holder_history(str(stock_id), data=holders)
        if history.empty:
            continue
        latest_holder = history.iloc[-1].to_dict()
        chip_row = latest_chips.loc[stock_id].to_dict() if not latest_chips.empty and stock_id in latest_chips.index else {}
        master_row = master_map.loc[stock_id].to_dict() if not master_map.empty and stock_id in master_map.index else {}
        stock_name = str(latest_holder.get("stock_name") or master_row.get("stock_name") or stock_id)
        industry = str(master_row.get("industry") or "")
        theme = classify_capital_rotation_theme(str(stock_id), stock_name, industry)
        signal = major_holder_chip_cross_signal(history, chip_row)
        rows.append(
            {
                "stock_id": str(stock_id),
                "stock_name": stock_name,
                "industry": industry,
                "sub_industry": theme.get("sub_industry", "未分類"),
                "theme_group": theme.get("theme_group", "未分類"),
                "cross_status": signal.get("status", "資料不足"),
                "holder_status": signal.get("holder_status", "資料不足"),
                "holders_400_lot_change": _safe_float(latest_holder.get("holders_400_lot_change"), 0),
                "institutional_net": _safe_float(chip_row.get("institutional_net"), 0),
                "trust_net": _safe_float(chip_row.get("trust_net"), 0),
                "message": signal.get("message", ""),
                "latest_holder_date": latest_holder.get("date", ""),
                "chip_trade_date": chip_row.get("trade_date", ""),
            }
        )
    if not rows:
        return pd.DataFrame(columns=columns)
    result = pd.DataFrame(rows)
    status_order = {"籌碼同步轉強": 0, "籌碼同步偏弱": 1, "大戶增、法人賣": 2, "法人買、大戶減": 3}
    result["_order"] = result["cross_status"].map(status_order).fillna(9)
    result["_abs_inst"] = pd.to_numeric(result["institutional_net"], errors="coerce").abs().fillna(0)
    result = result.sort_values(["_order", "_abs_inst", "holders_400_lot_change"], ascending=[True, False, False])
    return result[columns].reset_index(drop=True)


def build_major_holder_alert_rows(
    *,
    holder_data: pd.DataFrame | None = None,
    stock_master: pd.DataFrame | None = None,
    min_streak: int = 2,
) -> pd.DataFrame:
    from modules.chip_data import classify_capital_rotation_theme
    from modules.stock_master import read_stock_master

    holders = read_major_holder_cache() if holder_data is None else _with_columns(holder_data)
    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    columns = [
        "stock_id",
        "stock_name",
        "industry",
        "sub_industry",
        "theme_group",
        "holder_status",
        "direction",
        "streak_count",
        "latest_change",
        "latest_date",
        "message",
        "tone",
    ]
    if holders.empty:
        return pd.DataFrame(columns=columns)
    master = master.copy().fillna("") if master is not None else pd.DataFrame()
    if not master.empty and "stock_id" in master.columns:
        master["stock_id"] = master["stock_id"].astype(str).map(normalize_stock_id)
        master_map = master.drop_duplicates(subset=["stock_id"], keep="last").set_index("stock_id")
    else:
        master_map = pd.DataFrame()
    rows: list[dict[str, Any]] = []
    work = _with_columns(holders)
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    for stock_id, _group in work.groupby("stock_id", dropna=False):
        if not stock_id:
            continue
        history = get_major_holder_history(str(stock_id), data=work)
        signal = major_holder_streak(history, min_streak=min_streak)
        if signal.get("direction") not in {"increase", "decrease"}:
            continue
        latest = history.iloc[-1].to_dict() if not history.empty else {}
        master_row = master_map.loc[stock_id].to_dict() if not master_map.empty and stock_id in master_map.index else {}
        stock_name = str(latest.get("stock_name") or master_row.get("stock_name") or stock_id)
        industry = str(master_row.get("industry") or "")
        theme = classify_capital_rotation_theme(str(stock_id), stock_name, industry)
        rows.append(
            {
                "stock_id": str(stock_id),
                "stock_name": stock_name,
                "industry": industry,
                "sub_industry": theme.get("sub_industry", "未分類"),
                "theme_group": theme.get("theme_group", "未分類"),
                "holder_status": signal.get("status", "資料不足"),
                "direction": signal.get("direction", "none"),
                "streak_count": int(signal.get("streak_count") or 0),
                "latest_change": _safe_float(latest.get("holders_400_lot_change"), 0),
                "latest_date": latest.get("date", ""),
                "message": signal.get("message", ""),
                "tone": signal.get("tone", "tone-muted"),
            }
        )
    if not rows:
        return pd.DataFrame(columns=columns)
    result = pd.DataFrame(rows)
    result["_direction_order"] = result["direction"].map({"increase": 0, "decrease": 1}).fillna(9)
    result["_abs_change"] = pd.to_numeric(result["latest_change"], errors="coerce").abs().fillna(0)
    result = result.sort_values(["_direction_order", "streak_count", "_abs_change"], ascending=[True, False, False])
    return result[columns].reset_index(drop=True)


def build_major_holder_theme_signal_rankings(
    *,
    holder_data: pd.DataFrame | None = None,
    chip_data: pd.DataFrame | None = None,
    stock_master: pd.DataFrame | None = None,
) -> pd.DataFrame:
    from modules.chip_data import classify_capital_rotation_theme, read_chip_cache
    from modules.stock_master import read_stock_master

    holders = read_major_holder_cache() if holder_data is None else _with_columns(holder_data)
    chips = read_chip_cache() if chip_data is None else chip_data.copy()
    master = read_stock_master(auto_refresh=False) if stock_master is None else stock_master.copy()
    columns = [
        "sub_industry",
        "theme_group",
        "stock_count",
        "green_count",
        "yellow_count",
        "red_count",
        "avg_score_delta",
        "representative_green",
        "representative_red",
        "latest_date",
    ]
    if holders.empty:
        return pd.DataFrame(columns=columns)
    holders = holders.copy().fillna("")
    holders["stock_id"] = holders["stock_id"].astype(str).map(normalize_stock_id)
    if chips is None or chips.empty:
        chips = pd.DataFrame(columns=["stock_id", "institutional_net", "margin_change", "short_change"])
    chips = chips.copy().fillna("")
    if "stock_id" in chips.columns:
        chips["stock_id"] = chips["stock_id"].astype(str).map(normalize_stock_id)
    latest_chips = chips.drop_duplicates(subset=["stock_id"], keep="last").set_index("stock_id") if "stock_id" in chips.columns and not chips.empty else pd.DataFrame()
    master = master.copy().fillna("") if master is not None else pd.DataFrame()
    if "stock_id" in master.columns and not master.empty:
        master["stock_id"] = master["stock_id"].astype(str).map(normalize_stock_id)
        master_map = master.drop_duplicates(subset=["stock_id"], keep="last").set_index("stock_id")
    else:
        master_map = pd.DataFrame()

    rows: list[dict[str, Any]] = []
    for stock_id, _group in holders.groupby("stock_id", dropna=False):
        if not stock_id:
            continue
        history = get_major_holder_history(str(stock_id), data=holders)
        if history.empty:
            continue
        chip_row = latest_chips.loc[stock_id].to_dict() if not latest_chips.empty and stock_id in latest_chips.index else {}
        signal = major_holder_composite_chip_signal(history, chip_row)
        master_row = master_map.loc[stock_id].to_dict() if not master_map.empty and stock_id in master_map.index else {}
        latest = history.iloc[-1].to_dict()
        stock_name = str(latest.get("stock_name") or master_row.get("stock_name") or stock_id)
        industry = str(master_row.get("industry") or "")
        theme = classify_capital_rotation_theme(str(stock_id), stock_name, industry)
        rows.append(
            {
                "stock_id": str(stock_id),
                "stock_name": stock_name,
                "sub_industry": theme.get("sub_industry", "未分類"),
                "theme_group": theme.get("theme_group", "未分類"),
                "risk_light": signal.get("risk_light", "黃燈"),
                "score_delta": _safe_float(signal.get("score_delta"), 0),
                "latest_date": latest.get("date", ""),
            }
        )
    if not rows:
        return pd.DataFrame(columns=columns)
    data = pd.DataFrame(rows)
    grouped = (
        data.groupby(["sub_industry", "theme_group"], dropna=False)
        .agg(
            stock_count=("stock_id", "nunique"),
            green_count=("risk_light", lambda item: int((item == "綠燈").sum())),
            yellow_count=("risk_light", lambda item: int((item == "黃燈").sum())),
            red_count=("risk_light", lambda item: int((item == "紅燈").sum())),
            avg_score_delta=("score_delta", "mean"),
            latest_date=("latest_date", "max"),
        )
        .reset_index()
    )
    representatives = {}
    for (sub_industry, theme_group), group in data.groupby(["sub_industry", "theme_group"], dropna=False):
        green = group[group["risk_light"] == "綠燈"]
        red = group[group["risk_light"] == "紅燈"]
        representatives[(sub_industry, theme_group)] = {
            "representative_green": "" if green.empty else f"{green.iloc[0]['stock_id']} {green.iloc[0]['stock_name']}",
            "representative_red": "" if red.empty else f"{red.iloc[0]['stock_id']} {red.iloc[0]['stock_name']}",
        }
    for column in ["representative_green", "representative_red"]:
        grouped[column] = grouped.apply(lambda row: representatives.get((row["sub_industry"], row["theme_group"]), {}).get(column, ""), axis=1)
    grouped["_score"] = grouped["green_count"] - grouped["red_count"]
    grouped = grouped.sort_values(["_score", "stock_count", "avg_score_delta"], ascending=[False, False, False])
    return grouped[columns].reset_index(drop=True)


def build_major_holder_history_chart(history: pd.DataFrame, price_data: pd.DataFrame | None = None):
    if history is None or history.empty:
        return None, {"status": "empty", "message": "400 張大戶歷史資料不足。"}
    work = history.copy().fillna("")
    if len(work) < 2:
        return None, {"status": "insufficient", "message": "400 張大戶資料點不足，暫無趨勢圖。"}
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    work = work.dropna(subset=["date"]).sort_values("date")
    if len(work) < 2:
        return None, {"status": "insufficient", "message": "400 張大戶有效日期不足，暫無趨勢圖。"}
    work["holders_400_lot"] = pd.to_numeric(work["holders_400_lot"], errors="coerce").fillna(0)
    work["holders_400_lot_change"] = pd.to_numeric(work["holders_400_lot_change"], errors="coerce").fillna(0)
    bar_colors = ["#ef4444" if value > 0 else "#16a34a" if value < 0 else "#94a3b8" for value in work["holders_400_lot_change"]]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=work["date"],
            y=work["holders_400_lot"],
            name="400張以上大戶人數",
            marker_color="#60a5fa",
            opacity=0.86,
            hovertemplate="%{x|%Y-%m-%d}<br>大戶人數 %{y:,.0f}<extra></extra>",
        ),
        secondary_y=False,
    )
    price_overlay = "none"
    if price_data is not None and not price_data.empty and "close" in price_data.columns:
        prices = price_data.copy()
        prices["date"] = pd.to_datetime(prices["date"], errors="coerce")
        prices["close"] = pd.to_numeric(prices["close"], errors="coerce")
        prices = prices.dropna(subset=["date", "close"]).sort_values("date")
        if not prices.empty:
            fig.add_trace(
                go.Scatter(
                    x=prices["date"],
                    y=prices["close"],
                    mode="lines",
                    name="收盤價",
                    line=dict(color="#f59e0b", width=2, dash="dot"),
                    hovertemplate="%{x|%Y-%m-%d}<br>收盤價 %{y:,.2f}<extra></extra>",
                ),
                secondary_y=True,
            )
            price_overlay = "ok"
    fig.add_trace(
        go.Bar(
            x=work["date"],
            y=work["holders_400_lot_change"],
            name="近一期增減",
            marker_color=bar_colors,
            opacity=0.72,
            hovertemplate="%{x|%Y-%m-%d}<br>增減 %{y:+,.0f}<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title="400 張以上大戶人數連續柱狀圖",
        barmode="group",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=20, r=20, t=70, b=30),
    )
    fig.update_yaxes(title_text="大戶人數", secondary_y=False)
    fig.update_yaxes(title_text="增減 / 收盤價", secondary_y=True)
    latest = work.iloc[-1]
    return fig, {
        "status": "ok",
        "message": "400 張大戶趨勢圖已建立。",
        "price_overlay": price_overlay,
        "latest_date": latest["date"].strftime("%Y-%m-%d"),
        "latest_holders": float(latest["holders_400_lot"]),
        "latest_change": float(latest["holders_400_lot_change"]),
    }


def trend_label(change: Any) -> str:
    value = _safe_float(change, 0)
    if value > 0:
        return "大戶增加"
    if value < 0:
        return "大戶減少"
    return "持平"


def get_major_holder_summary(
    stock_id: str,
    *,
    data: pd.DataFrame | None = None,
) -> dict[str, Any]:
    clean_id = normalize_stock_id(stock_id)
    source = read_major_holder_cache() if data is None else _with_columns(data)
    if source.empty:
        return {
            "status": "empty",
            "stock_id": clean_id,
            "stock_name": clean_id,
            "trend_label": "資料不足",
            "holders_400_lot": "",
            "holders_400_lot_change": "",
            "holders_400_lot_change_pct": "",
            "date": "",
            "source": "major_holder_cache.csv",
            "updated_at": "",
            "message": "400 張大戶資料不足，尚未建立快取。",
        }
    work = source.copy()
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    matched = work[work["stock_id"] == clean_id].copy()
    if matched.empty:
        return {
            "status": "missing",
            "stock_id": clean_id,
            "stock_name": clean_id,
            "trend_label": "資料不足",
            "holders_400_lot": "",
            "holders_400_lot_change": "",
            "holders_400_lot_change_pct": "",
            "date": "",
            "source": "major_holder_cache.csv",
            "updated_at": "",
            "message": f"{clean_id} 目前沒有 400 張大戶快取。",
        }
    matched["_date"] = pd.to_datetime(matched["date"], errors="coerce")
    row = matched.sort_values("_date", ascending=False).iloc[0].fillna("")
    change = _safe_float(row.get("holders_400_lot_change"))
    pct = _safe_float(row.get("holders_400_lot_change_pct"))
    status = str(row.get("status", "") or "ok").strip() or "ok"
    return {
        "status": status,
        "stock_id": clean_id,
        "stock_name": str(row.get("stock_name", "") or clean_id),
        "trend_label": trend_label(change),
        "holders_400_lot": _safe_float(row.get("holders_400_lot")),
        "holders_400_lot_change": change,
        "holders_400_lot_change_pct": pct,
        "date": str(row.get("date", "") or ""),
        "source": str(row.get("source", "") or "major_holder_cache.csv"),
        "updated_at": str(row.get("updated_at", "") or ""),
        "message": str(row.get("message", "") or "400 張大戶資料已讀取。"),
    }
