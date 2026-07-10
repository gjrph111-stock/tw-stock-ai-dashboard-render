from __future__ import annotations

import os
from typing import Any

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


BASE_URL = "https://openapi.api.cnyes.com"

REFERENCE_ENDPOINTS = [
    {"name": "分類新聞", "path": "/media/api/v1/newslist/category/{slug}"},
    {"name": "個股新聞", "path": "/media/api/v1/newslist/{symbols}/symbolNews"},
    {"name": "資金流向板塊", "path": "/mi/api/v1/industry/" + "heat" + "map/{inOut}"},
    {"name": "三大法人買賣超", "path": "/mi/api/v2/investors/buysell/{symbol}"},
    {"name": "概念鏈", "path": "/mi/api/v1/conceptChain/{symbol}"},
    {"name": "產業鏈", "path": "/mi/api/v1/industryChain/{symbol}"},
    {"name": "報價", "path": "/ws/api/v2/quote/quotes/{symbols}"},
]


def get_cnyes_api_key() -> str:
    return (
        os.getenv("CNYES_API_KEY")
        or os.getenv("CNYES_OPENAPI_KEY")
        or os.getenv("CNYES_OPENAPI_TOKEN")
        or ""
    ).strip()


def cnyes_openapi_status() -> dict[str, Any]:
    has_key = bool(get_cnyes_api_key())
    return {
        "enabled": has_key,
        "status": "已授權" if has_key else "未授權",
        "message": "OpenAPI 已可用，仍需逐端點驗證欄位。" if has_key else "OpenAPI 未授權，使用公開新聞頁與本機資料。",
        "endpoint_count": len(REFERENCE_ENDPOINTS),
        "endpoints": REFERENCE_ENDPOINTS,
    }


def cnyes_symbol(stock_id: str) -> str:
    return f"TWS:{str(stock_id).strip()}:STOCK"


def fetch_cnyes_openapi_json(path: str, params: dict[str, Any] | None = None, timeout: int = 12) -> dict[str, Any]:
    api_key = get_cnyes_api_key()
    if not api_key:
        return {"ok": False, "status": "未授權", "message": "未設定 CNYES_API_KEY，未呼叫受權限保護的 OpenAPI。"}
    if requests is None:
        return {"ok": False, "status": "缺套件", "message": "缺少 requests 套件。"}
    clean_path = "/" + str(path or "").lstrip("/")
    query = dict(params or {})
    query.setdefault("id", api_key)
    try:
        response = requests.get(
            f"{BASE_URL}{clean_path}",
            params=query,
            timeout=timeout,
            headers={"Authorization": api_key, "Accept": "application/json"},
        )
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        return {"ok": False, "status": "呼叫失敗", "message": str(exc).splitlines()[0]}
    return {"ok": True, "status": "ok", "data": payload}
