from __future__ import annotations

import os
import sys
import time
import contextlib
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

try:
    import shioaji as sj
except Exception:  # pragma: no cover
    sj = None


_api = None
_login_status: dict[str, Any] | None = None
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CODEX_ROOT = PROJECT_ROOT.parent


def _load_env() -> None:
    if load_dotenv:
        load_dotenv(CODEX_ROOT / ".env", override=False)
        load_dotenv(PROJECT_ROOT / ".env", override=True)


def _bool_env(name: str, default: bool = False) -> bool:
    value = str(os.getenv(name, "")).strip().lower()
    if value == "":
        return default
    return value in {"1", "true", "yes", "y", "on"}


def _secret_values() -> list[str]:
    values = []
    for name in ["SJ_API_KEY", "SJ_SEC_KEY", "SJ_CA_PASSWD"]:
        value = os.getenv(name, "")
        if value:
            values.append(value)
    return values


def redact_secret(text: Any) -> str:
    clean = str(text or "")
    for value in _secret_values():
        if value:
            clean = clean.replace(value, "***")
    return clean


def _safe_error(exc: Exception) -> str:
    return redact_secret(f"{type(exc).__name__}: {exc}")


@contextlib.contextmanager
def _silence_native_output():
    saved: list[tuple[int, int]] = []
    devnull = None
    try:
        devnull = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            try:
                fd = stream.fileno()
                stream.flush()
                saved.append((fd, os.dup(fd)))
                os.dup2(devnull.fileno(), fd)
            except Exception:
                continue
        yield
    finally:
        for fd, backup in reversed(saved):
            try:
                os.dup2(backup, fd)
                os.close(backup)
            except Exception:
                pass
        if devnull is not None:
            try:
                devnull.close()
            except Exception:
                pass


def _quiet_shioaji_call(func, *args, settle_seconds: float = 0.18, **kwargs):
    with _silence_native_output():
        result = func(*args, **kwargs)
        if settle_seconds > 0:
            time.sleep(settle_seconds)
    return result


def _friendly_ca_error(exc: Exception) -> str:
    text = _safe_error(exc)
    if "CaPasswordError" in text or "Password Incorrect" in text:
        return "CA 密碼錯誤，請確認 .env 的 SJ_CA_PASSWD 是否對應目前 Sinopac.pfx。"
    if "FileNotFound" in text or "No such file" in text:
        return "CA 憑證檔不存在，請確認 SJ_CA_PATH。"
    return f"CA 啟用失敗：{text}"


def _env_config() -> dict[str, Any]:
    _load_env()
    ca_path = os.getenv("SJ_CA_PATH", "").strip()
    return {
        "api_key": os.getenv("SJ_API_KEY", "").strip(),
        "secret_key": os.getenv("SJ_SEC_KEY", "").strip(),
        "ca_path": ca_path,
        "ca_passwd": os.getenv("SJ_CA_PASSWD", "").strip(),
        "simulation": _bool_env("SJ_SIMULATION", True),
        "real_trading_enabled": _bool_env("ENABLE_REAL_TRADING", False),
        "ca_exists": bool(ca_path and Path(ca_path).exists()),
    }


def _config_signature(config: dict[str, Any]) -> tuple:
    return (
        bool(config.get("api_key")),
        bool(config.get("secret_key")),
        config.get("simulation"),
        config.get("ca_path"),
        bool(config.get("ca_passwd")),
    )


def _status_base() -> dict[str, Any]:
    config = _env_config()
    return {
        "package_available": sj is not None,
        "configured": bool(config["api_key"] and config["secret_key"]),
        "simulation": config["simulation"],
        "real_trading_enabled": config["real_trading_enabled"],
        "ca_path_configured": bool(config["ca_path"]),
        "ca_available": config["ca_exists"],
        "ca_password_configured": bool(config["ca_passwd"]),
        "ca_ok": False,
        "ca_message": "尚未啟用 CA。",
        "login_ok": False,
        "quote_available": False,
        "source": "shioaji",
        "message": "",
    }


def get_shioaji_status(check_login: bool = True) -> dict[str, Any]:
    status = _status_base()
    if sj is None:
        status["message"] = "尚未安裝 shioaji，已使用 yfinance fallback。"
        return status
    if not status["configured"]:
        status["message"] = "尚未設定 SJ_API_KEY / SJ_SEC_KEY，已使用 yfinance fallback。"
        return status
    if check_login:
        login = login_shioaji()
        ca_status = check_ca_status()
        status.update(
            {
                "login_ok": bool(login.get("ok")),
                "quote_available": bool(login.get("ok")),
                "ca_ok": bool(ca_status.get("ok")),
                "ca_message": ca_status.get("message", ""),
                "message": login.get("message", ""),
            }
        )
    else:
        status["message"] = "Shioaji 套件與環境變數已設定，尚未登入測試。"
    return status


def login_shioaji(activate_ca: bool = False) -> dict[str, Any]:
    global _api, _login_status
    config = _env_config()
    signature = _config_signature(config)
    if _api is not None and _login_status and _login_status.get("ok") and _login_status.get("config_signature") == signature:
        if activate_ca and not _login_status.get("ca_checked"):
            return _activate_ca_for_login(_api, _login_status, config)
        return _login_status

    status = _status_base()
    if sj is None:
        _login_status = {"ok": False, "message": status["message"] or "尚未安裝 shioaji。", "api": None, "config_signature": signature}
        return _login_status

    if not config["api_key"] or not config["secret_key"]:
        _login_status = {"ok": False, "message": "缺少 SJ_API_KEY 或 SJ_SEC_KEY，無法登入 Shioaji。", "api": None, "config_signature": signature}
        return _login_status

    try:
        api = _quiet_shioaji_call(sj.Shioaji, simulation=config["simulation"], settle_seconds=0.05)
        accounts = _quiet_shioaji_call(api.login, api_key=config["api_key"], secret_key=config["secret_key"], settle_seconds=0.9)
        _api = api
        _login_status = {
            "ok": True,
            "message": f"Shioaji 登入成功；帳號數 {len(accounts) if accounts is not None else 0}；模擬模式 {config['simulation']}。",
            "api": api,
            "ca_checked": False,
            "ca_ok": False,
            "ca_message": "尚未啟用 CA。",
            "config_signature": signature,
        }
        if activate_ca:
            return _activate_ca_for_login(api, _login_status, config)
        return _login_status
    except Exception as exc:
        _api = None
        _login_status = {"ok": False, "message": f"Shioaji 登入失敗：{_safe_error(exc)}", "api": None, "config_signature": signature}
        return _login_status


def _activate_ca_for_login(api, login_status: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    if not config["ca_path"] or not config["ca_passwd"]:
        login_status.update(
            {
                "ca_checked": True,
                "ca_ok": False,
                "ca_message": "未設定 CA 憑證路徑或密碼；帳務可部分讀取，但完整帳務/下單不可用。",
            }
        )
        return login_status
    if not config["ca_exists"]:
        login_status.update(
            {
                "ca_checked": True,
                "ca_ok": False,
                "ca_message": "CA 憑證檔不存在，請確認 SJ_CA_PATH。",
            }
        )
        return login_status
    try:
        _quiet_shioaji_call(api.activate_ca, ca_path=config["ca_path"], ca_passwd=config["ca_passwd"], settle_seconds=0.15)
        login_status.update(
            {
                "ca_checked": True,
                "ca_ok": True,
                "ca_message": "CA 啟用成功。",
                "message": f"{login_status.get('message', 'Shioaji 登入成功。')} CA 啟用成功。",
            }
        )
    except Exception as exc:
        login_status.update(
            {
                "ca_checked": True,
                "ca_ok": False,
                "ca_message": _friendly_ca_error(exc),
            }
        )
    return login_status


def check_ca_status() -> dict[str, Any]:
    login = login_shioaji(activate_ca=True)
    return {
        "ok": bool(login.get("ca_ok")),
        "message": login.get("ca_message", "CA 狀態未知。"),
    }


def _contract_candidates(api, stock_id: str) -> list[Any]:
    stocks = getattr(getattr(api, "Contracts", None), "Stocks", None)
    if stocks is None:
        return []
    candidates = []
    try:
        candidates.append(stocks[stock_id])
    except Exception:
        pass
    for market, prefix in [("TSE", "TSE"), ("OTC", "OTC")]:
        try:
            market_contracts = getattr(stocks, market)
            candidates.append(getattr(market_contracts, f"{prefix}{stock_id}"))
        except Exception:
            pass
    return [item for item in candidates if item is not None]


def _get_contract(api, stock_id: str):
    candidates = _contract_candidates(api, str(stock_id).strip())
    return candidates[0] if candidates else None


def _obj_value(obj: Any, *names: str):
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj.get(name)
        if hasattr(obj, name):
            return getattr(obj, name)
    return None


def _snapshot_to_dict(snapshot: Any, stock_id: str) -> dict[str, Any]:
    ts = _obj_value(snapshot, "ts", "datetime", "time")
    if isinstance(ts, (pd.Timestamp, datetime)):
        ts_value = ts.isoformat()
    elif isinstance(ts, (int, float)) and ts:
        try:
            ts_value = pd.to_datetime(ts, unit="ns").tz_localize("Asia/Taipei").isoformat()
        except Exception:
            ts_value = str(ts or "")
    else:
        ts_value = str(ts or "")
    close = _obj_value(snapshot, "close", "Close", "price")
    buy_price = _obj_value(snapshot, "buy_price", "buy", "bid_price")
    sell_price = _obj_value(snapshot, "sell_price", "sell", "ask_price")
    change_price = _obj_value(snapshot, "change_price")
    change_rate = _obj_value(snapshot, "change_rate")
    change_type = str(_obj_value(snapshot, "change_type") or "")
    if change_price is not None:
        try:
            sign = -1 if "Down" in change_type or "跌" in change_type else 1
            change_price = sign * abs(float(change_price))
        except Exception:
            pass
    if change_rate is not None:
        try:
            sign = -1 if "Down" in change_type or "跌" in change_type else 1
            change_rate = sign * abs(float(change_rate))
        except Exception:
            pass
    return {
        "status": "ok",
        "source": "shioaji",
        "stock_id": stock_id,
        "date": ts_value,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "open": _obj_value(snapshot, "open", "Open"),
        "high": _obj_value(snapshot, "high", "High"),
        "low": _obj_value(snapshot, "low", "Low"),
        "close": close,
        "volume": _obj_value(snapshot, "volume", "Volume", "total_volume"),
        "total_volume": _obj_value(snapshot, "total_volume", "Volume", "volume"),
        "amount": _obj_value(snapshot, "amount"),
        "total_amount": _obj_value(snapshot, "total_amount"),
        "average_price": _obj_value(snapshot, "average_price"),
        "change": change_price,
        "change_pct": change_rate,
        "buy_price": buy_price,
        "buy_volume": _obj_value(snapshot, "buy_volume"),
        "sell_price": sell_price,
        "sell_volume": _obj_value(snapshot, "sell_volume"),
        "message": "Shioaji snapshot",
    }


def _kbars_to_frame(kbars: Any) -> pd.DataFrame:
    converters = [
        lambda value: pd.DataFrame({key: item for key, item in value.items()}),
        lambda value: pd.DataFrame(value),
        lambda value: pd.DataFrame(getattr(value, "__dict__", {})),
    ]
    for converter in converters:
        try:
            data = converter(kbars)
            if data is not None and not data.empty:
                return data
        except Exception:
            continue
    return pd.DataFrame()


def get_snapshot(stock_id: str) -> dict[str, Any]:
    login = login_shioaji()
    if not login.get("ok"):
        return {"status": "error", "source": "shioaji", "stock_id": stock_id, "message": login.get("message", "Shioaji 未登入")}
    api = login.get("api")
    try:
        contract = _get_contract(api, stock_id)
        if contract is None:
            return {"status": "error", "source": "shioaji", "stock_id": stock_id, "message": f"找不到 Shioaji 股票合約：{stock_id}"}
        snapshots = _quiet_shioaji_call(api.snapshots, [contract], settle_seconds=0.15)
        if not snapshots:
            return {"status": "error", "source": "shioaji", "stock_id": stock_id, "message": "Shioaji snapshot 無資料"}
        return _snapshot_to_dict(snapshots[0], stock_id)
    except Exception as exc:
        return {"status": "error", "source": "shioaji", "stock_id": stock_id, "message": f"Shioaji snapshot 失敗：{_safe_error(exc)}"}


def get_kbars(stock_id: str, start: str | date, end: str | date) -> pd.DataFrame:
    login = login_shioaji()
    if not login.get("ok"):
        data = pd.DataFrame()
        data.attrs["source"] = "shioaji"
        data.attrs["source_status"] = login.get("message", "Shioaji 未登入")
        return data
    api = login.get("api")
    try:
        contract = _get_contract(api, stock_id)
        if contract is None:
            data = pd.DataFrame()
            data.attrs["source"] = "shioaji"
            data.attrs["source_status"] = f"找不到 Shioaji 股票合約：{stock_id}"
            return data
        kbars = _quiet_shioaji_call(api.kbars, contract, start=str(start), end=str(end), settle_seconds=0.15)
        raw = _kbars_to_frame(kbars)
        if raw.empty:
            data = pd.DataFrame()
            data.attrs["source"] = "shioaji"
            data.attrs["source_status"] = "Shioaji kbars 無資料"
            return data
        rename_map = {
            "ts": "date",
            "Time": "date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
        raw = raw.rename(columns=rename_map)
        if "date" not in raw.columns:
            data = pd.DataFrame()
            data.attrs["source"] = "shioaji"
            data.attrs["source_status"] = "Shioaji kbars 缺少時間欄位"
            return data
        raw["date"] = pd.to_datetime(raw["date"], errors="coerce")
        required = ["date", "open", "high", "low", "close", "volume"]
        for col in required:
            if col not in raw.columns:
                raw[col] = pd.NA
        data = raw[required].copy()
        for col in ["open", "high", "low", "close", "volume"]:
            data[col] = pd.to_numeric(data[col], errors="coerce")
        data = data.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)
        data.attrs["source"] = "shioaji"
        data.attrs["source_status"] = "Shioaji kbars"
        return data
    except Exception as exc:
        data = pd.DataFrame()
        data.attrs["source"] = "shioaji"
        data.attrs["source_status"] = f"Shioaji kbars 失敗：{_safe_error(exc)}"
        return data
