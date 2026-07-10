from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None


FINMIND_API_BASE = "https://api.finmindtrade.com/api/v4"
FINMIND_USER_INFO_URL = "https://api.web.finmindtrade.com/v2/user_info"
TOKEN_ENV_NAME = "FINMIND_API_TOKEN"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CODEX_ROOT = PROJECT_ROOT.parent
_ENV_LOADED = False


def _load_finmind_env() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    if load_dotenv is None:
        return
    # 先讀 D:\CODEX\.env，再讓專案本機 .env 覆蓋；不輸出任何 secret。
    load_dotenv(CODEX_ROOT / ".env", override=False)
    load_dotenv(PROJECT_ROOT / ".env", override=True)


def _token() -> str:
    _load_finmind_env()
    return os.getenv(TOKEN_ENV_NAME, "").strip()


def _headers() -> dict[str, str]:
    token = _token()
    headers = {
        "User-Agent": "tw-stock-ai-dashboard/finmind-fallback",
        "Accept": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _safe_message(message: Any) -> str:
    text = str(message or "").strip()
    token = _token()
    if token:
        text = text.replace(token, "***")
    for word in ["Bearer ", "api_token=", "FINMIND_API_TOKEN="]:
        text = text.replace(word, "")
    return text[:300]


def _status(status: str, message: str, dataset: str = "") -> dict[str, Any]:
    return {
        "status": status,
        "message": _safe_message(message),
        "dataset": dataset,
        "token_configured": bool(_token()),
        "source": "FinMind",
    }


def fetch_finmind_dataset(
    dataset: str,
    data_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    timeout: int = 20,
    session: Any | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if requests is None and session is None:
        return pd.DataFrame(), _status("error", "缺少 requests 套件", dataset)
    params: dict[str, str] = {"dataset": str(dataset or "").strip()}
    if data_id:
        params["data_id"] = str(data_id).strip()
    if start_date:
        params["start_date"] = str(start_date)
    if end_date:
        params["end_date"] = str(end_date)
    if not params["dataset"]:
        return pd.DataFrame(), _status("error", "dataset 空白", dataset)

    client = session or requests.Session()
    try:
        response = client.get(f"{FINMIND_API_BASE}/data", params=params, headers=_headers(), timeout=timeout)
        status_code = int(getattr(response, "status_code", 0) or 0)
        try:
            payload = response.json()
        except Exception:
            payload = {}
        if status_code == 402 or payload.get("status") == 402:
            return pd.DataFrame(), _status("quota_limited", "FinMind API 配額已達上限，保留既有資料。", dataset)
        if status_code >= 400:
            return pd.DataFrame(), _status("error", f"FinMind HTTP {status_code}", dataset)
        if not isinstance(payload, dict):
            return pd.DataFrame(), _status("error", "FinMind 回傳格式不是 JSON object", dataset)
        api_status = payload.get("status")
        if api_status not in {None, 200, "200"}:
            return pd.DataFrame(), _status("error", payload.get("msg") or f"FinMind status {api_status}", dataset)
        rows = payload.get("data", [])
        if not isinstance(rows, list) or not rows:
            return pd.DataFrame(), _status("empty", "FinMind 無資料", dataset)
        data = pd.DataFrame(rows)
        return data, _status("ok", f"FinMind {dataset} {len(data)} 筆", dataset)
    except Exception as exc:
        return pd.DataFrame(), _status("error", f"FinMind 抓取失敗：{type(exc).__name__}", dataset)


def finmind_status(check_usage: bool = False, session: Any | None = None) -> dict[str, Any]:
    token_configured = bool(_token())
    if not token_configured:
        return {
            "enabled": False,
            "token_configured": False,
            "status": "未設定",
            "message": "FinMind token 未設定，僅使用既有資料源或公開可用資料。",
            "source": "FINMIND_API_TOKEN",
        }
    if not check_usage:
        return {
            "enabled": True,
            "token_configured": True,
            "status": "已設定",
            "message": "FinMind token 已設定；首頁不主動查詢配額。",
            "source": "FINMIND_API_TOKEN",
        }
    if requests is None and session is None:
        return {"enabled": True, "token_configured": True, "status": "部分可用", "message": "缺少 requests 套件", "source": "FINMIND_API_TOKEN"}
    client = session or requests.Session()
    try:
        response = client.get(FINMIND_USER_INFO_URL, headers=_headers(), timeout=12)
        if int(getattr(response, "status_code", 0) or 0) >= 400:
            return {"enabled": True, "token_configured": True, "status": "查詢失敗", "message": f"FinMind user_info HTTP {response.status_code}", "source": "FINMIND_API_TOKEN"}
        payload = response.json()
        limit = payload.get("api_request_limit", "")
        used = payload.get("user_count", "")
        return {
            "enabled": True,
            "token_configured": True,
            "status": "正常",
            "message": f"FinMind 配額使用 {used}/{limit}",
            "user_count": used,
            "api_request_limit": limit,
            "source": "FINMIND_API_TOKEN",
        }
    except Exception as exc:
        return {"enabled": True, "token_configured": True, "status": "查詢失敗", "message": f"FinMind 狀態查詢失敗：{type(exc).__name__}", "source": "FINMIND_API_TOKEN"}


def normalize_finmind_price(raw: pd.DataFrame) -> pd.DataFrame:
    if raw is None or raw.empty:
        data = pd.DataFrame()
        data.attrs["source"] = "finmind"
        data.attrs["source_status"] = "FinMind 無價格資料"
        return data
    data = raw.copy()
    rename = {}
    for column in data.columns:
        key = str(column).strip().lower()
        if key == "max":
            rename[column] = "high"
        elif key == "min":
            rename[column] = "low"
        elif key == "trading_volume":
            rename[column] = "volume"
    data = data.rename(columns=rename)
    required = ["date", "open", "high", "low", "close", "volume"]
    if not set(required).issubset(data.columns):
        normalized = pd.DataFrame(columns=required)
        normalized.attrs["source"] = "finmind"
        normalized.attrs["source_status"] = "FinMind 價格資料欄位不足"
        return normalized
    normalized = data[required].copy()
    normalized["date"] = pd.to_datetime(normalized["date"], errors="coerce")
    for column in ["open", "high", "low", "close", "volume"]:
        normalized[column] = pd.to_numeric(normalized[column], errors="coerce")
    normalized = normalized.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
    normalized.attrs["source"] = "finmind"
    normalized.attrs["source_status"] = "FinMind TaiwanStockPrice"
    normalized.attrs["allow_open_outside_range"] = True
    from modules.data_loader import _apply_ohlc_quality_checks

    return _apply_ohlc_quality_checks(normalized)


def _period_start(period: str) -> str:
    days = {"1mo": 35, "3mo": 100, "6mo": 190, "1y": 370, "2y": 740}.get(str(period).lower(), 190)
    return (date.today() - timedelta(days=days)).isoformat()


def fetch_finmind_price(stock_id: str, period: str = "6mo") -> pd.DataFrame:
    end_date = date.today().isoformat()
    raw, status = fetch_finmind_dataset("TaiwanStockPrice", data_id=stock_id, start_date=_period_start(period), end_date=end_date)
    data = normalize_finmind_price(raw)
    data.attrs["source"] = "finmind"
    data.attrs["source_status"] = status.get("message", "")
    data.attrs["finmind_status"] = status.get("status", "")
    return data


def fetch_finmind_per(stock_id: str, start_date: str | None = None, end_date: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    raw, status = fetch_finmind_dataset(
        "TaiwanStockPER",
        data_id=stock_id,
        start_date=start_date or (date.today() - timedelta(days=120)).isoformat(),
        end_date=end_date or date.today().isoformat(),
    )
    if raw.empty:
        return {}, status
    data = raw.copy()
    data["date"] = pd.to_datetime(data.get("date"), errors="coerce")
    data = data.dropna(subset=["date"]).sort_values("date")
    if data.empty:
        return {}, _status("empty", "FinMind PER 無有效日期", "TaiwanStockPER")
    latest = data.iloc[-1].to_dict()
    return {
        "per": latest.get("PER", latest.get("per", "")),
        "pbr": latest.get("PBR", latest.get("pbr", "")),
        "dividend_yield_pct": latest.get("dividend_yield", latest.get("dividend_yield_pct", "")),
        "valuation_date": latest.get("date", ""),
    }, status
