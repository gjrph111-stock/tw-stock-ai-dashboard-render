from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from modules.chip_data import get_chip_summary, read_chip_cache, refresh_chip_cache
from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price, get_data_path, get_price_cache_path, read_csv_safe, save_csv_safe
from modules.financial_metrics import financial_summary_for_stock, read_financial_metrics, refresh_financial_metrics_for_stocks
from modules.fundamentals import read_monthly_revenue, refresh_monthly_revenue, revenue_status_for_stock
from modules.stock_analyzer import analyze_single_stock
from modules.stock_master import read_stock_master, refresh_stock_master
from modules.valuation import calculate_dcf_valuation


COVERAGE_COLUMNS = [
    "stock_id",
    "stock_name",
    "market",
    "industry",
    "price_status",
    "price_date",
    "price_source",
    "financial_status",
    "revenue_status",
    "chip_status",
    "quality_status",
    "profile_status",
    "overall_status",
    "retry_count",
    "last_error",
    "updated_at",
]

PROFILE_COLUMNS = [
    "stock_id",
    "stock_name",
    "market",
    "industry",
    "close",
    "price_date",
    "price_source",
    "technical_score",
    "total_score",
    "action_gate",
    "data_quality_status",
    "eps_ttm",
    "operating_margin_pct",
    "free_cashflow",
    "financial_status",
    "financial_updated_at",
    "revenue_status",
    "revenue_message",
    "revenue_month",
    "chip_status",
    "chip_message",
    "dcf_status",
    "dcf_fair_value",
    "dcf_upside_pct",
    "dcf_message",
    "profile_status",
    "profile_message",
    "updated_at",
]


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def coverage_path() -> Path:
    return get_data_path("full_market_coverage.csv")


def profiles_path() -> Path:
    return get_data_path("full_market_stock_profiles.csv")


def _num(value: Any) -> float | None:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return None
    return float(number)


def _text(value: Any, default: str = "") -> str:
    text = str(value or "").strip()
    return text if text else default


def read_full_market_coverage() -> pd.DataFrame:
    data = read_csv_safe(coverage_path())
    for column in COVERAGE_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    if "retry_count" in data.columns:
        data["retry_count"] = pd.to_numeric(data["retry_count"], errors="coerce").fillna(0).astype(int)
    return data[COVERAGE_COLUMNS].fillna("")


def read_full_market_profiles() -> pd.DataFrame:
    data = read_csv_safe(profiles_path())
    for column in PROFILE_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[PROFILE_COLUMNS].fillna("")


def _price_cache_ids(period: str = "6mo") -> set[str]:
    cache_dir = get_data_path("price_cache")
    if not cache_dir.exists():
        return set()
    suffix = f"_{period}.csv"
    ids: set[str] = set()
    for path in cache_dir.glob(f"*{suffix}"):
        ids.add(normalize_stock_id(path.name[: -len(suffix)]))
    return {stock_id for stock_id in ids if stock_id}


def coverage_summary() -> dict[str, Any]:
    stock_master = read_stock_master(auto_refresh=False)
    master_ids = (
        {normalize_stock_id(value) for value in stock_master["stock_id"].astype(str)}
        if not stock_master.empty and "stock_id" in stock_master.columns
        else set()
    )
    master_ids = {stock_id for stock_id in master_ids if stock_id}
    total = len(master_ids)
    coverage = read_full_market_coverage()
    profiles = read_full_market_profiles()
    financial = read_financial_metrics()
    revenue = read_monthly_revenue(auto_refresh=False)
    chip = read_chip_cache()
    price_ids = _price_cache_ids("6mo") & master_ids if master_ids else _price_cache_ids("6mo")
    financial_ids = {normalize_stock_id(value) for value in financial["stock_id"].astype(str)} & master_ids if not financial.empty and master_ids else set()
    revenue_ids = {normalize_stock_id(value) for value in revenue["stock_id"].astype(str)} & master_ids if not revenue.empty and master_ids else set()
    chip_ids = {normalize_stock_id(value) for value in chip["stock_id"].astype(str)} & master_ids if not chip.empty and master_ids else set()
    profile_ids = {normalize_stock_id(value) for value in profiles["stock_id"].astype(str)} & master_ids if not profiles.empty and master_ids else set()

    complete_count = int((coverage["overall_status"].astype(str) == "完成").sum()) if not coverage.empty else 0
    error_count = int(coverage["last_error"].astype(str).str.strip().astype(bool).sum()) if not coverage.empty else 0
    pending_count = max(total - complete_count, 0) if total else 0

    def pct(count: int) -> float:
        return round(count / total * 100, 1) if total else 0.0

    latest_updated_at = ""
    if not coverage.empty:
        latest_updated_at = str(coverage["updated_at"].dropna().astype(str).max() or "")

    return {
        "generated_at": now_text(),
        "total": total,
        "coverage_rows": int(len(coverage)),
        "complete_count": complete_count,
        "pending_count": pending_count,
        "error_count": error_count,
        "price_count": len(price_ids),
        "financial_count": len(financial_ids),
        "revenue_count": len(revenue_ids),
        "chip_count": len(chip_ids),
        "profile_count": len(profile_ids),
        "price_pct": pct(len(price_ids)),
        "financial_pct": pct(len(financial_ids)),
        "revenue_pct": pct(len(revenue_ids)),
        "chip_pct": pct(len(chip_ids)),
        "profile_pct": pct(len(profile_ids)),
        "complete_pct": pct(complete_count),
        "latest_updated_at": latest_updated_at,
        "status": "尚未建立全市場覆蓋率" if coverage.empty else "補齊中" if pending_count else "完成",
    }


def refresh_base_market_sources() -> list[dict[str, str]]:
    steps: list[tuple[str, Any]] = [
        ("股票主檔", refresh_stock_master),
        ("月營收", refresh_monthly_revenue),
        ("籌碼", refresh_chip_cache),
    ]
    results: list[dict[str, str]] = []
    for name, func in steps:
        try:
            data, statuses = func()
            results.append({"name": name, "status": "ok", "message": f"{len(data)} 筆；{statuses}"})
        except Exception as exc:
            results.append({"name": name, "status": "error", "message": f"{type(exc).__name__}: {exc}"})
    return results


def _stock_universe(limit: int | None, resume: bool, coverage: pd.DataFrame) -> pd.DataFrame:
    master = read_stock_master(auto_refresh=True)
    if master.empty:
        return pd.DataFrame(columns=["stock_id", "stock_name", "market", "industry"])
    for column in ["stock_id", "stock_name", "market", "industry"]:
        if column not in master.columns:
            master[column] = ""
    universe = master[["stock_id", "stock_name", "market", "industry"]].copy().fillna("")
    universe["stock_id"] = universe["stock_id"].map(normalize_stock_id)
    universe = universe[universe["stock_id"].astype(str).str.len() > 0].drop_duplicates("stock_id").sort_values("stock_id")
    if resume and not coverage.empty:
        done_ids = set(coverage.loc[coverage["overall_status"].astype(str) == "完成", "stock_id"].astype(str))
        if done_ids:
            universe = universe[~universe["stock_id"].astype(str).isin(done_ids)]
    if limit is not None and limit > 0:
        universe = universe.head(limit)
    return universe.reset_index(drop=True)


def _write_period_caches(stock_id: str, price_data: pd.DataFrame) -> None:
    if price_data is None or price_data.empty:
        return
    data = price_data.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    data = data.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    if data.empty:
        return
    latest = data["date"].max()
    periods = {"6mo": 190, "3mo": 100, "1mo": 35}
    for period, days in periods.items():
        sliced = data[data["date"] >= latest - pd.Timedelta(days=days)].copy()
        if sliced.empty:
            sliced = data.tail(min(len(data), 30)).copy()
        cache_path = get_price_cache_path(stock_id, period)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        sliced[["date", "open", "high", "low", "close", "volume"]].to_csv(cache_path, index=False, encoding="utf-8-sig")


def _chip_status(stock_id: str) -> dict[str, Any]:
    try:
        summary = get_chip_summary(stock_id, allow_refresh=False)
        return {
            "status": summary.get("status", "資料不足"),
            "message": summary.get("message") or summary.get("tone") or summary.get("status", ""),
        }
    except Exception as exc:
        return {"status": "資料不足", "message": f"{type(exc).__name__}"}


def build_stock_profile(stock_id: str, stock_name: str = "", market: str = "", industry: str = "", price_data: pd.DataFrame | None = None) -> dict[str, Any]:
    clean_id = normalize_stock_id(stock_id)
    display_name = stock_name or clean_id
    updated_at = now_text()
    try:
        analysis = analyze_single_stock(clean_id, display_name, pd.DataFrame(), period="6mo", price_data=price_data)
    except Exception as exc:
        analysis = {"error": f"{type(exc).__name__}: {exc}"}

    financial = financial_summary_for_stock(clean_id, use_finmind=False)
    revenue = revenue_status_for_stock(clean_id, allow_finmind=False)
    chip = _chip_status(clean_id)

    close = analysis.get("close") if "error" not in analysis else None
    data_quality = analysis.get("data_quality", {}) if isinstance(analysis.get("data_quality"), dict) else {}
    dcf = calculate_dcf_valuation(
        current_price=close,
        eps_ttm=financial.get("eps_ttm"),
        operating_margin_pct=financial.get("operating_margin_pct"),
        free_cashflow=financial.get("free_cashflow"),
        source_updated_at=financial.get("updated_at"),
        price_date=data_quality.get("latest_date", ""),
        price_source=analysis.get("price_source_status") or analysis.get("price_source", ""),
        eps_source=financial.get("source", ""),
        source_status=financial.get("source_status", financial.get("status", "")),
    )

    profile_status = "ok" if "error" not in analysis else "error"
    profile_message = analysis.get("action_gate", "") if profile_status == "ok" else analysis.get("error", "分析失敗")
    return {
        "stock_id": clean_id,
        "stock_name": display_name,
        "market": market,
        "industry": industry,
        "close": close if close is not None else "",
        "price_date": data_quality.get("latest_date", ""),
        "price_source": analysis.get("price_source_status") or analysis.get("price_source", ""),
        "technical_score": analysis.get("technical_score", ""),
        "total_score": analysis.get("total_score", ""),
        "action_gate": analysis.get("action_gate", ""),
        "data_quality_status": data_quality.get("status", ""),
        "eps_ttm": financial.get("eps_ttm", ""),
        "operating_margin_pct": financial.get("operating_margin_pct", ""),
        "free_cashflow": financial.get("free_cashflow", ""),
        "financial_status": financial.get("status", "資料不足"),
        "financial_updated_at": financial.get("updated_at", ""),
        "revenue_status": revenue.get("status", "資料不足"),
        "revenue_message": revenue.get("message", ""),
        "revenue_month": revenue.get("revenue_month", ""),
        "chip_status": chip.get("status", "資料不足"),
        "chip_message": chip.get("message", ""),
        "dcf_status": dcf.get("status", ""),
        "dcf_fair_value": dcf.get("fair_value") or "",
        "dcf_upside_pct": dcf.get("upside_pct") if dcf.get("upside_pct") is not None else "",
        "dcf_message": dcf.get("message", ""),
        "profile_status": profile_status,
        "profile_message": profile_message,
        "updated_at": updated_at,
    }


def _row_status(existing: dict[str, Any], stock: dict[str, Any], profile: dict[str, Any], error: str, retry_count: int) -> dict[str, Any]:
    price_ok = bool(profile.get("price_date"))
    financial_status = _text(profile.get("financial_status"), "資料不足")
    revenue_status = _text(profile.get("revenue_status"), "資料不足")
    chip_status = _text(profile.get("chip_status"), "資料不足")
    profile_ok = profile.get("profile_status") == "ok"
    overall = "完成" if price_ok and profile_ok and not error else "待補"
    return {
        "stock_id": stock.get("stock_id", ""),
        "stock_name": stock.get("stock_name", ""),
        "market": stock.get("market", ""),
        "industry": stock.get("industry", ""),
        "price_status": "ok" if price_ok else "資料不足",
        "price_date": profile.get("price_date", ""),
        "price_source": profile.get("price_source", ""),
        "financial_status": financial_status,
        "revenue_status": revenue_status,
        "chip_status": chip_status,
        "quality_status": profile.get("data_quality_status", ""),
        "profile_status": profile.get("profile_status", "error" if error else ""),
        "overall_status": overall,
        "retry_count": retry_count,
        "last_error": error,
        "updated_at": now_text(),
    }


def _save_tables(coverage_rows: dict[str, dict[str, Any]], profile_rows: dict[str, dict[str, Any]]) -> None:
    coverage_df = pd.DataFrame(coverage_rows.values(), columns=COVERAGE_COLUMNS)
    profile_df = pd.DataFrame(profile_rows.values(), columns=PROFILE_COLUMNS)
    if not coverage_df.empty:
        coverage_df = coverage_df.sort_values("stock_id").reset_index(drop=True)
    if not profile_df.empty:
        profile_df = profile_df.sort_values("stock_id").reset_index(drop=True)
    save_csv_safe(coverage_df, coverage_path())
    save_csv_safe(profile_df, profiles_path())


def run_full_market_backfill(
    limit: int | None = None,
    batch_size: int = 60,
    sleep_seconds: float = 1.5,
    period: str = "6mo",
    resume: bool = True,
    max_retry: int = 3,
    refresh_base: bool = False,
) -> dict[str, Any]:
    base_results = refresh_base_market_sources() if refresh_base else []
    coverage = read_full_market_coverage()
    profiles = read_full_market_profiles()
    coverage_rows = {str(row.get("stock_id", "")): row for row in coverage.to_dict("records") if str(row.get("stock_id", "")).strip()}
    profile_rows = {str(row.get("stock_id", "")): row for row in profiles.to_dict("records") if str(row.get("stock_id", "")).strip()}

    universe = _stock_universe(limit=limit, resume=resume, coverage=coverage)
    processed = 0
    ok_count = 0
    failed_count = 0
    skipped_count = 0

    for _, stock_row in universe.iterrows():
        stock = stock_row.to_dict()
        stock_id = normalize_stock_id(stock.get("stock_id", ""))
        if not stock_id:
            continue
        existing = coverage_rows.get(stock_id, {})
        retry_count = int(_num(existing.get("retry_count")) or 0)
        if retry_count >= max_retry and existing.get("overall_status") != "完成":
            skipped_count += 1
            continue

        error = ""
        try:
            price_data = fetch_stock_price(stock_id, period=period, source="auto")
            if price_data is not None and not price_data.empty:
                _write_period_caches(stock_id, price_data)
            else:
                error = "價格資料不足"
            try:
                refresh_financial_metrics_for_stocks([stock_id], use_finmind=False)
            except Exception as exc:
                error = f"{error}；財務更新失敗 {type(exc).__name__}".strip("；")
            profile = build_stock_profile(
                stock_id=stock_id,
                stock_name=_text(stock.get("stock_name"), stock_id),
                market=_text(stock.get("market")),
                industry=_text(stock.get("industry")),
                price_data=price_data,
            )
            if profile.get("profile_status") != "ok":
                error = f"{error}；{profile.get('profile_message', 'profile error')}".strip("；")
            retry = retry_count + (1 if error else 0)
            coverage_rows[stock_id] = _row_status(existing, stock, profile, error, retry)
            profile_rows[stock_id] = profile
            processed += 1
            if error:
                failed_count += 1
            else:
                ok_count += 1
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            coverage_rows[stock_id] = {
                **{column: "" for column in COVERAGE_COLUMNS},
                "stock_id": stock_id,
                "stock_name": _text(stock.get("stock_name"), stock_id),
                "market": _text(stock.get("market")),
                "industry": _text(stock.get("industry")),
                "overall_status": "待補",
                "profile_status": "error",
                "retry_count": retry_count + 1,
                "last_error": error,
                "updated_at": now_text(),
            }
            failed_count += 1
            processed += 1

        if processed % max(int(batch_size), 1) == 0:
            _save_tables(coverage_rows, profile_rows)
        if sleep_seconds > 0:
            time.sleep(float(sleep_seconds))

    _save_tables(coverage_rows, profile_rows)
    return {
        "processed": processed,
        "ok": ok_count,
        "failed": failed_count,
        "skipped": skipped_count,
        "base_results": base_results,
        "summary": coverage_summary(),
    }
