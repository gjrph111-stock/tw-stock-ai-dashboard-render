from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from modules.backup_manager import backup_data_file
from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.shioaji_client import get_shioaji_status, login_shioaji, redact_secret
from modules.stock_master import resolve_stock_name


POSITION_COLUMNS = [
    "fetched_at",
    "source",
    "account_label",
    "unit",
    "stock_id",
    "stock_name",
    "direction",
    "quantity",
    "shares",
    "avg_price",
    "last_price",
    "pnl",
    "yd_quantity",
    "cond",
    "status",
]

ACCOUNT_COLUMNS = ["fetched_at", "metric", "value", "status", "note"]


def broker_positions_path():
    return get_data_path("broker_positions_cache.csv")


def broker_account_path():
    return get_data_path("broker_account_cache.csv")


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _safe_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "value"):
        return getattr(value, "value")
    if hasattr(value, "name"):
        return getattr(value, "name")
    return str(value)


def _safe_int(value: Any) -> int:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return 0
    return int(number)


def _safe_float(value: Any) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return 0.0
    return float(number)


def _obj_value(obj: Any, *names: str) -> Any:
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj.get(name)
        if hasattr(obj, name):
            return getattr(obj, name)
    return None


def _obj_to_dict(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return {str(key): _safe_value(value) for key, value in obj.items()}
    for method in ["dict", "model_dump"]:
        if hasattr(obj, method):
            try:
                data = getattr(obj, method)()
                return {str(key): _safe_value(value) for key, value in dict(data).items()}
            except Exception:
                pass
    data = {}
    for key in dir(obj):
        if key.startswith("_"):
            continue
        try:
            value = getattr(obj, key)
        except Exception:
            continue
        if callable(value):
            continue
        if key.lower() in {"person_id", "password", "api_key", "secret_key"}:
            continue
        data[key] = _safe_value(value)
    return data


def friendly_error(exc: Exception | str) -> str:
    text = redact_secret(str(exc))
    if "Token doesn't have permission" in text or "StatusCode: 401" in text:
        return "Token 尚未開通帳務權限或目前為模擬模式，無法讀取這項帳務資料。"
    if "SessionNotEstablished" in text or "NotReady" in text:
        return "Shioaji 帳務連線尚未就緒或目前為模擬端點，請稍後重試或確認 SJ_SIMULATION 設定。"
    if "No account" in text or "stock_account" in text:
        return "目前沒有可用股票帳戶，請確認永豐帳戶權限。"
    return redact_secret(text)


def mask_account(account: Any) -> str:
    broker_id = str(_obj_value(account, "broker_id") or "").strip()
    account_id = str(_obj_value(account, "account_id") or "").strip()
    if not broker_id and not account_id:
        raw = str(account or "")
        return f"***{raw[-4:]}" if raw else "未提供"
    masked_id = f"***{account_id[-4:]}" if account_id else "未提供"
    return f"{broker_id}-{masked_id}" if broker_id else masked_id


def _read_list(name: str, reader) -> tuple[str, list[Any], str]:
    try:
        value = reader()
        if value is None:
            return "ok", [], ""
        if isinstance(value, list):
            return "ok", value, ""
        if isinstance(value, tuple):
            return "ok", list(value), ""
        return "ok", [value], ""
    except Exception as exc:
        return "error", [], friendly_error(exc)


def _read_single(name: str, reader) -> tuple[str, dict[str, Any], str]:
    try:
        value = reader()
        return "ok", _obj_to_dict(value), ""
    except Exception as exc:
        return "error", {}, friendly_error(exc)


def _position_rows(items: list[Any], account_label: str, unit: str, fetched_at: str) -> list[dict[str, Any]]:
    rows = []
    for item in items:
        data = _obj_to_dict(item)
        stock_id = normalize_stock_id(data.get("code") or data.get("stock_id") or "")
        if not stock_id:
            continue
        quantity = int(pd.to_numeric(data.get("quantity", 0), errors="coerce") or 0)
        shares = quantity if unit == "零股" else quantity * 1000
        stock_name = resolve_stock_name(stock_id, stock_id)
        rows.append(
            {
                "fetched_at": fetched_at,
                "source": "shioaji",
                "account_label": account_label,
                "unit": unit,
                "stock_id": stock_id,
                "stock_name": stock_name,
                "direction": _safe_value(data.get("direction")),
                "quantity": quantity,
                "shares": shares,
                "avg_price": pd.to_numeric(data.get("price"), errors="coerce"),
                "last_price": pd.to_numeric(data.get("last_price"), errors="coerce"),
                "pnl": pd.to_numeric(data.get("pnl"), errors="coerce"),
                "yd_quantity": pd.to_numeric(data.get("yd_quantity"), errors="coerce"),
                "cond": _safe_value(data.get("cond")),
                "status": "ok",
            }
        )
    return rows


def normalize_broker_positions(positions: pd.DataFrame | None) -> pd.DataFrame:
    """統一券商庫存單位；Share 模式已是總股數，不可再與整股張數相加。"""
    if positions is None or positions.empty:
        return pd.DataFrame(columns=POSITION_COLUMNS)

    data = positions.copy().fillna("")
    for column in POSITION_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data["stock_id"] = data["stock_id"].map(normalize_stock_id)
    data["shares"] = pd.to_numeric(data["shares"], errors="coerce").fillna(0)
    data = data[(data["stock_id"] != "") & (data["shares"] > 0)]
    if data.empty:
        return pd.DataFrame(columns=POSITION_COLUMNS)

    rows: list[dict[str, Any]] = []
    for _, group in data.groupby("stock_id", sort=True):
        share_rows = group[group["unit"].astype(str).isin(["零股", "總股數"])]
        if not share_rows.empty:
            # Shioaji Unit.Share 回傳的是整體持股股數，不是只有零股部位。
            selected = share_rows.sort_values("shares", ascending=False).iloc[0].to_dict()
            selected["unit"] = "總股數"
            rows.append(selected)
            continue

        selected = group.iloc[0].to_dict()
        total_shares = int(group["shares"].sum())
        selected["shares"] = total_shares
        selected["quantity"] = total_shares
        selected["unit"] = "總股數"
        rows.append(selected)
    return pd.DataFrame(rows, columns=POSITION_COLUMNS).fillna("")


def _profit_loss_rows(items: list[Any], fetched_at: str) -> list[dict[str, Any]]:
    rows = []
    for item in items:
        data = _obj_to_dict(item)
        stock_id = normalize_stock_id(data.get("code") or data.get("stock_id") or "")
        rows.append(
            {
                "fetched_at": fetched_at,
                "stock_id": stock_id,
                "stock_name": resolve_stock_name(stock_id, stock_id) if stock_id else "",
                "pnl": pd.to_numeric(data.get("pnl") or data.get("profit_loss"), errors="coerce"),
                "raw_status": "ok",
            }
        )
    return rows


def fetch_broker_account_snapshot(write_cache: bool = True) -> dict[str, Any]:
    fetched_at = _now_text()
    login = login_shioaji(activate_ca=True)
    result = {
        "status": "error",
        "fetched_at": fetched_at,
        "simulation": "",
        "message": redact_secret(login.get("message", "")),
        "account_label": "未登入",
        "account_count": 0,
        "positions": pd.DataFrame(columns=POSITION_COLUMNS),
        "profit_loss": pd.DataFrame(),
        "session_trades": pd.DataFrame(),
        "account_metrics": pd.DataFrame(columns=ACCOUNT_COLUMNS),
        "gaps": [],
    }
    if not login.get("ok") or login.get("api") is None:
        result["gaps"].append(result["message"] or "Shioaji 尚未登入。")
        return result

    api = login["api"]
    status_meta = get_shioaji_status(check_login=False)
    simulation = bool(status_meta.get("simulation", True))
    result["simulation"] = str(simulation)
    account = getattr(api, "stock_account", None)
    account_label = mask_account(account)
    result["account_label"] = account_label
    ca_ok = bool(login.get("ca_ok"))
    ca_message = str(login.get("ca_message", "CA 狀態未知。"))
    if not ca_ok:
        result["gaps"].append(f"CA 狀態：{ca_message}")

    metrics = [
        {"fetched_at": fetched_at, "metric": "API 狀態", "value": "登入成功", "status": "ok", "note": result["message"]},
        {"fetched_at": fetched_at, "metric": "CA 狀態", "value": "啟用成功" if ca_ok else "啟用失敗", "status": "ok" if ca_ok else "error", "note": ca_message},
        {"fetched_at": fetched_at, "metric": "環境", "value": "模擬" if simulation else "正式", "status": "ok", "note": "只讀帳務，不提供下單"},
        {"fetched_at": fetched_at, "metric": "股票帳戶", "value": account_label, "status": "ok" if account else "warning", "note": "帳號已遮蔽"},
    ]

    account_status, accounts, account_error = _read_list("list_accounts", api.list_accounts)
    result["account_count"] = len(accounts)
    metrics.append({"fetched_at": fetched_at, "metric": "帳戶數", "value": len(accounts), "status": account_status, "note": account_error})

    balance_status, balance, balance_error = _read_single("account_balance", api.account_balance)
    metrics.append({"fetched_at": fetched_at, "metric": "帳戶餘額", "value": "可讀" if balance_status == "ok" else "不可讀", "status": balance_status, "note": balance_error or "已取得帳戶餘額摘要"})
    for key, value in balance.items():
        if key.lower() in {"account_id", "broker_id", "person_id"}:
            continue
        if isinstance(value, (int, float)) or str(value).strip():
            metrics.append({"fetched_at": fetched_at, "metric": f"餘額_{key}", "value": value, "status": balance_status, "note": "Shioaji account_balance"})

    settlement_status, settlements, settlement_error = _read_list("list_settlements", lambda: api.list_settlements(account=account))
    metrics.append({"fetched_at": fetched_at, "metric": "交割款", "value": f"{len(settlements)} 筆" if settlement_status == "ok" else "不可讀", "status": settlement_status, "note": settlement_error or "已取得交割款摘要"})
    for index, item in enumerate(settlements[:5], start=1):
        data = _obj_to_dict(item)
        amount = data.get("amount") or data.get("T") or data.get("t")
        metrics.append({"fetched_at": fetched_at, "metric": f"交割款_{index}", "value": amount if amount != "" else "可讀", "status": settlement_status, "note": "只顯示前 5 筆摘要"})

    position_rows: list[dict[str, Any]] = []
    if ca_ok:
        common_status, common_positions, common_error = _read_list("list_positions_common", lambda: api.list_positions(account=account))
    else:
        common_status, common_positions, common_error = "error", [], ca_message
    if common_status == "ok":
        position_rows.extend(_position_rows(common_positions, account_label, "整股", fetched_at))
    else:
        result["gaps"].append(f"整股庫存：{common_error}")
    metrics.append({"fetched_at": fetched_at, "metric": "整股庫存", "value": f"{len(common_positions)} 筆" if common_status == "ok" else "不可讀", "status": common_status, "note": common_error})

    try:
        from shioaji import Unit

        if ca_ok:
            share_status, share_positions, share_error = _read_list("list_positions_share", lambda: api.list_positions(account=account, unit=Unit.Share))
        else:
            share_status, share_positions, share_error = "error", [], ca_message
        if share_status == "ok":
            position_rows.extend(_position_rows(share_positions, account_label, "零股", fetched_at))
        else:
            result["gaps"].append(f"零股庫存：{share_error}")
        metrics.append({"fetched_at": fetched_at, "metric": "零股庫存", "value": f"{len(share_positions)} 筆" if share_status == "ok" else "不可讀", "status": share_status, "note": share_error})
    except Exception as exc:
        message = friendly_error(exc)
        result["gaps"].append(f"零股庫存：{message}")
        metrics.append({"fetched_at": fetched_at, "metric": "零股庫存", "value": "不可讀", "status": "error", "note": message})

    if ca_ok:
        pl_status, profit_loss, pl_error = _read_list("list_profit_loss", lambda: api.list_profit_loss(account=account))
    else:
        pl_status, profit_loss, pl_error = "error", [], ca_message
    if pl_status != "ok":
        result["gaps"].append(f"已實現損益：{pl_error}")
    metrics.append({"fetched_at": fetched_at, "metric": "已實現損益", "value": f"{len(profit_loss)} 筆" if pl_status == "ok" else "不可讀", "status": pl_status, "note": pl_error})

    trade_status, session_trades, trade_error = _read_list("list_trades", api.list_trades)
    metrics.append({"fetched_at": fetched_at, "metric": "API session 委託成交", "value": f"{len(session_trades)} 筆" if trade_status == "ok" else "不可讀", "status": trade_status, "note": trade_error or "只代表目前 API session，不等於完整歷史交易紀錄"})

    positions_df = normalize_broker_positions(pd.DataFrame(position_rows, columns=POSITION_COLUMNS))
    account_df = pd.DataFrame(metrics, columns=ACCOUNT_COLUMNS).fillna("")
    result["positions"] = positions_df
    result["profit_loss"] = pd.DataFrame(_profit_loss_rows(profit_loss, fetched_at))
    result["session_trades"] = pd.DataFrame([_obj_to_dict(item) for item in session_trades]).fillna("") if session_trades else pd.DataFrame()
    result["account_metrics"] = account_df
    result["status"] = "ok" if not result["gaps"] else "partial"
    result["message"] = "永豐帳務讀取完成。" if result["status"] == "ok" else "永豐帳務部分資料不可讀，已保留可用摘要。"

    if write_cache:
        positions_cache = positions_df.copy()
        account_cache = account_df.copy()
        if "account_label" in positions_cache.columns:
            positions_cache["account_label"] = "已遮蔽帳戶"
        if not account_cache.empty and "metric" in account_cache.columns and "value" in account_cache.columns:
            account_cache.loc[account_cache["metric"].astype(str) == "股票帳戶", "value"] = "已遮蔽帳戶"
        save_csv_safe(positions_cache, broker_positions_path())
        save_csv_safe(account_cache, broker_account_path())
    return result


def read_broker_positions_cache() -> pd.DataFrame:
    data = read_csv_safe(broker_positions_path())
    if data.empty:
        return pd.DataFrame(columns=POSITION_COLUMNS)
    for column in POSITION_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data = data[POSITION_COLUMNS].fillna("")
    if {"stock_id", "stock_name"}.issubset(data.columns):
        fixed_names = []
        for _, row in data.iterrows():
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            stock_name = str(row.get("stock_name", "")).strip()
            if not stock_name or stock_name == stock_id:
                stock_name = resolve_stock_name(stock_id, stock_id)
            fixed_names.append(stock_name)
        data["stock_name"] = fixed_names
    return data


def read_broker_account_cache() -> pd.DataFrame:
    data = read_csv_safe(broker_account_path())
    if data.empty:
        return pd.DataFrame(columns=ACCOUNT_COLUMNS)
    for column in ACCOUNT_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[ACCOUNT_COLUMNS].fillna("")


def compare_local_and_broker_positions(local_holdings: pd.DataFrame, broker_positions: pd.DataFrame) -> pd.DataFrame:
    local_rows = []
    if local_holdings is not None and not local_holdings.empty:
        for _, row in local_holdings.iterrows():
            stock_id = normalize_stock_id(row.get("stock_id", ""))
            if not stock_id:
                continue
            local_rows.append(
                {
                    "stock_id": stock_id,
                    "stock_name": str(row.get("stock_name", stock_id)).strip() or stock_id,
                    "local_shares": _safe_int(row.get("shares", 0)),
                    "local_cost": _safe_float(row.get("cost_price", 0)),
                }
            )
    local_df = pd.DataFrame(local_rows)
    if local_df.empty:
        local_df = pd.DataFrame(columns=["stock_id", "stock_name", "local_shares", "local_cost"])

    broker_df = normalize_broker_positions(broker_positions)
    if broker_df.empty:
        broker_df = pd.DataFrame(columns=["stock_id", "stock_name", "shares", "avg_price", "last_price", "pnl"])
    broker_df["stock_id"] = broker_df.get("stock_id", "").map(normalize_stock_id)
    broker_summary = (
        broker_df.groupby("stock_id", as_index=False)
        .agg(
            broker_stock_name=("stock_name", "first"),
            broker_shares=("shares", lambda value: int(pd.to_numeric(value, errors="coerce").fillna(0).sum())),
            broker_avg_price=("avg_price", lambda value: float(pd.to_numeric(value, errors="coerce").fillna(0).mean()) if len(value) else 0),
            broker_last_price=("last_price", lambda value: float(pd.to_numeric(value, errors="coerce").fillna(0).max()) if len(value) else 0),
            broker_pnl=("pnl", lambda value: float(pd.to_numeric(value, errors="coerce").fillna(0).sum())),
        )
        if not broker_df.empty
        else pd.DataFrame(columns=["stock_id", "broker_stock_name", "broker_shares", "broker_avg_price", "broker_last_price", "broker_pnl"])
    )

    merged = local_df.merge(broker_summary, on="stock_id", how="outer").fillna("")
    rows = []
    for _, row in merged.iterrows():
        local_shares = _safe_int(row.get("local_shares", 0))
        broker_shares = _safe_int(row.get("broker_shares", 0))
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        raw_name = row.get("stock_name") or row.get("broker_stock_name") or ""
        stock_name = resolve_stock_name(stock_id, stock_id) if not raw_name or str(raw_name).strip() == stock_id else raw_name
        if local_shares == broker_shares:
            status = "✅ 一致"
            action = "本機與券商庫存一致，暫不需同步。"
        elif local_shares == 0 and broker_shares > 0:
            status = "⚠️ 券商有，本機沒有"
            action = "建議人工確認後，建立本機初始買進或補交易紀錄。"
        elif local_shares > 0 and broker_shares == 0:
            status = "⚠️ 本機有，券商沒有"
            action = "可能已賣出但本機未記錄，請補賣出紀錄或標記為非永豐庫存。"
        else:
            status = "⚠️ 股數不同"
            action = "建議比對成交明細後補正 trades.csv。"
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "local_shares": local_shares,
                "broker_shares": broker_shares,
                "share_diff": broker_shares - local_shares,
                "local_cost": row.get("local_cost", ""),
                "broker_avg_price": row.get("broker_avg_price", ""),
                "broker_last_price": row.get("broker_last_price", ""),
                "broker_pnl": row.get("broker_pnl", ""),
                "status": status,
                "suggested_action": action,
            }
        )
    return pd.DataFrame(rows)


def build_unified_holdings(local_holdings: pd.DataFrame, broker_positions: pd.DataFrame) -> pd.DataFrame:
    normalized_broker = normalize_broker_positions(broker_positions)
    broker_is_authoritative = not normalized_broker.empty
    comparison = compare_local_and_broker_positions(local_holdings, normalized_broker)
    if comparison.empty:
        if local_holdings is not None and not local_holdings.empty:
            data = local_holdings.copy()
            data["source"] = "本機交易"
            data["broker_shares"] = 0
            data["local_shares"] = data.get("shares", 0)
            data["share_diff"] = 0
            data["broker_pnl"] = 0
            data["suggested_action"] = "尚無永豐庫存可比對。"
            return data
        return pd.DataFrame(columns=["stock_id", "stock_name", "shares", "cost_price", "realized_pl", "note"])

    rows: list[dict[str, Any]] = []
    for _, row in comparison.iterrows():
        broker_shares = _safe_int(row.get("broker_shares", 0))
        local_shares = _safe_int(row.get("local_shares", 0))
        if broker_is_authoritative and broker_shares <= 0:
            continue
        use_broker = broker_shares > 0
        stock_id = normalize_stock_id(row.get("stock_id", ""))
        stock_name = row.get("stock_name") or row.get("broker_stock_name") or resolve_stock_name(stock_id, stock_id)
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "shares": broker_shares if use_broker else local_shares,
                "cost_price": _safe_float(row.get("broker_avg_price" if use_broker else "local_cost", 0)),
                "realized_pl": 0,
                "note": "永豐庫存同步" if use_broker else "本機交易推算",
                "source": "永豐庫存" if use_broker else "本機交易",
                "local_shares": local_shares,
                "broker_shares": broker_shares,
                "share_diff": _safe_int(row.get("share_diff", 0)),
                "broker_last_price": _safe_float(row.get("broker_last_price", 0)),
                "broker_pnl": _safe_float(row.get("broker_pnl", 0)),
                "status": "持股中" if use_broker else "本機推算",
                "suggested_action": "",
            }
        )
    return pd.DataFrame(rows)


def sync_holdings_cache_from_broker(local_holdings: pd.DataFrame, broker_positions: pd.DataFrame) -> pd.DataFrame:
    unified = build_unified_holdings(local_holdings, broker_positions)
    if unified.empty:
        return unified
    cache_columns = ["stock_id", "stock_name", "shares", "cost_price", "note"]
    cache = unified.copy()
    for column in cache_columns:
        if column not in cache.columns:
            cache[column] = ""
    backup_data_file("holdings.csv", reason="券商庫存同步前自動備份")
    save_csv_safe(cache[cache_columns], get_data_path("holdings.csv"))
    return unified
