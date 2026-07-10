from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.stock_master import read_stock_master, resolve_stock_name
from modules.chip_data import classify_capital_rotation_theme

RADAR_COLUMNS = [
    "stock_id",
    "stock_name",
    "market",
    "industry",
    "sub_industry",
    "theme_group",
    "price",
    "change_pct",
    "volume",
    "amount",
    "volume_ratio",
    "snapshot_time",
    "source",
]

PRIVATE_FIELD_KEYWORDS = {
    "token",
    "chat_id",
    "broker",
    "account",
    "cost",
    "shares",
    "portfolio",
    "avg_price",
    "pnl",
}

THEME_FILTERS = {
    "半導體": {"industry_keywords": ["半導體"], "stock_keywords": []},
    "AI": {"industry_keywords": ["半導體", "電子零組件", "其他電子", "電腦及週邊"], "stock_keywords": ["AI", "伺服器", "散熱", "PCB"]},
    "電子零組件": {"industry_keywords": ["電子零組件"], "stock_keywords": []},
    "PCB": {"industry_keywords": ["電子零組件"], "stock_keywords": ["PCB", "載板", "印刷電路板"]},
    "記憶體": {"industry_keywords": [], "stock_keywords": ["記憶體", "DRAM", "Flash"], "sub_industries": ["記憶體"]},
    "晶圓代工": {"industry_keywords": [], "stock_keywords": ["晶圓代工", "台積電", "聯電", "力積電", "世界"], "sub_industries": ["晶圓代工"]},
    "IC 設計": {"industry_keywords": [], "stock_keywords": ["IC 設計", "IC設計", "聯發科", "瑞昱", "創意", "世芯"], "sub_industries": ["IC 設計"]},
    "AI 伺服器": {"industry_keywords": [], "stock_keywords": ["AI 伺服器", "AI伺服器", "廣達", "緯創", "英業達", "鴻海"], "sub_industries": ["AI 伺服器"]},
    "散熱": {"industry_keywords": [], "stock_keywords": ["散熱", "奇鋐", "雙鴻", "建準", "健策"], "sub_industries": ["散熱"]},
    "光通訊": {"industry_keywords": [], "stock_keywords": ["光通訊", "光聖", "聯鈞", "上詮", "波若威"], "sub_industries": ["光通訊"]},
    "金融": {"industry_keywords": ["金融"], "stock_keywords": []},
    "ETF": {"industry_keywords": ["ETF"], "stock_keywords": []},
    "持股": {"industry_keywords": [], "stock_keywords": []},
    "觀察名單": {"industry_keywords": [], "stock_keywords": []},
}


def market_radar_snapshot_path() -> Path:
    return get_data_path("market_radar_snapshot.csv")


def _now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _num(value: Any, default: float = 0.0) -> float:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return default
    return float(number)


def _master_lookup(master: pd.DataFrame | None = None) -> dict[str, dict[str, Any]]:
    data = master if master is not None else read_stock_master(auto_refresh=False)
    if data is None or data.empty:
        return {}
    work = data.copy().fillna("")
    for column in ["stock_id", "stock_name", "market", "industry"]:
        if column not in work.columns:
            work[column] = ""
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    return {row["stock_id"]: row for row in work[["stock_id", "stock_name", "market", "industry"]].to_dict("records") if row.get("stock_id")}


def validate_public_radar_frame(data: pd.DataFrame) -> None:
    columns = {str(column).lower() for column in data.columns}
    for column in columns:
        for keyword in PRIVATE_FIELD_KEYWORDS:
            if keyword in column:
                raise ValueError(f"市場雷達公開快取不得包含敏感欄位：{column}")


def _finalize(data: pd.DataFrame) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame(columns=RADAR_COLUMNS)
    work = data.copy()
    for column in RADAR_COLUMNS:
        if column not in work.columns:
            work[column] = ""
    work = work[RADAR_COLUMNS].fillna("")
    for column in ["price", "change_pct", "volume", "amount", "volume_ratio"]:
        work[column] = pd.to_numeric(work[column], errors="coerce").fillna(0)
    work["stock_id"] = work["stock_id"].astype(str).map(normalize_stock_id)
    work["stock_name"] = work.apply(lambda row: row["stock_name"] or resolve_stock_name(row["stock_id"], row["stock_id"]), axis=1)
    work["industry"] = work["industry"].replace("", "未分類")
    work["market"] = work["market"].replace("", "未知市場")
    for column in ["sub_industry", "theme_group"]:
        work[column] = work[column].fillna("").astype(str)
    missing_theme = (work["sub_industry"] == "") | (work["theme_group"] == "")
    if missing_theme.any():
        classified = work[missing_theme].apply(
            lambda row: classify_capital_rotation_theme(row.get("stock_id", ""), row.get("stock_name", ""), row.get("industry", "")),
            axis=1,
        )
        work.loc[missing_theme, "sub_industry"] = [item.get("sub_industry", "未分類") for item in classified]
        work.loc[missing_theme, "theme_group"] = [item.get("theme_group", "未分類") for item in classified]
    work = work[work["stock_id"].astype(str).str.len() > 0].drop_duplicates("stock_id", keep="last").reset_index(drop=True)
    validate_public_radar_frame(work)
    return work


def build_radar_rows_from_profiles(profiles: pd.DataFrame | None = None) -> pd.DataFrame:
    data = profiles if profiles is not None else read_csv_safe(get_data_path("full_market_stock_profiles.csv"))
    if data is None or data.empty:
        return pd.DataFrame(columns=RADAR_COLUMNS)
    rows: list[dict[str, Any]] = []
    work = data.copy().fillna("")
    for _, item in work.iterrows():
        stock_id = normalize_stock_id(item.get("stock_id", ""))
        if not stock_id:
            continue
        price = _num(item.get("close"))
        score = max(_num(item.get("total_score"), 50), 1)
        amount = max(price * score * 1000, 1)
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": item.get("stock_name") or resolve_stock_name(stock_id, stock_id),
                "market": item.get("market", ""),
                "industry": item.get("industry", ""),
                "price": price,
                "change_pct": round((score - 50) / 10, 2),
                "volume": score * 1000,
                "amount": amount,
                "volume_ratio": round(score / 50, 2),
                "snapshot_time": item.get("price_date") or item.get("updated_at") or _now_text(),
                "source": "full_market_stock_profiles",
            }
        )
    return _finalize(pd.DataFrame(rows))


def build_radar_rows_from_realtime_cache() -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    lookup = _master_lookup()
    for path in sorted(get_data_path("").glob("realtime_stock_snapshot_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        stock_id = normalize_stock_id(payload.get("stock_id") or path.stem.replace("realtime_stock_snapshot_", ""))
        if not stock_id:
            continue
        stock = lookup.get(stock_id, {})
        price = _num(payload.get("close"))
        volume = _num(payload.get("total_volume", payload.get("volume", 0)))
        amount = _num(payload.get("amount", payload.get("total_amount", 0))) or price * volume
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock.get("stock_name") or resolve_stock_name(stock_id, stock_id),
                "market": stock.get("market", ""),
                "industry": stock.get("industry", ""),
                "price": price,
                "change_pct": _num(payload.get("change_pct", payload.get("change_rate", 0))),
                "volume": volume,
                "amount": amount,
                "volume_ratio": _num(payload.get("volume_ratio", 0)),
                "snapshot_time": str(payload.get("date") or payload.get("checked_at") or _now_text()),
                "source": "realtime_stock_snapshot",
            }
        )
    return _finalize(pd.DataFrame(rows))


def read_market_radar_snapshot() -> pd.DataFrame:
    return _finalize(read_csv_safe(market_radar_snapshot_path()))


def write_market_radar_snapshot(data: pd.DataFrame) -> bool:
    work = _finalize(data)
    if work.empty:
        return False
    return save_csv_safe(work, market_radar_snapshot_path())


def choose_radar_fallback(cached: pd.DataFrame, realtime: pd.DataFrame, profiles: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    if cached is not None and not cached.empty:
        return _finalize(cached), {
            "status": "cache",
            "source": "market_radar_snapshot.csv",
            "message": "使用既有市場雷達快取。",
        }
    if realtime is not None and not realtime.empty:
        return _finalize(realtime), {
            "status": "fallback",
            "source": "realtime_stock_snapshot",
            "message": "使用本機個股即時快取重建市場雷達。",
        }
    if profiles is not None and not profiles.empty:
        return _finalize(profiles), {
            "status": "fallback",
            "source": "full_market_stock_profiles.csv",
            "message": "使用全市場摘要快取重建市場雷達。",
        }
    return pd.DataFrame(columns=RADAR_COLUMNS), {
        "status": "empty",
        "source": "none",
        "message": "沒有可用的市場雷達資料來源。",
    }


def build_market_radar_snapshot(write_cache: bool = True) -> tuple[pd.DataFrame, dict[str, Any]]:
    cached = read_market_radar_snapshot()
    if not cached.empty:
        return cached, {"status": "cache", "source": "market_radar_snapshot.csv", "message": "使用市場雷達快取。"}

    realtime = build_radar_rows_from_realtime_cache()
    profiles = build_radar_rows_from_profiles()
    data, fallback_status = choose_radar_fallback(cached, realtime, profiles)
    if write_cache and not data.empty and fallback_status.get("source") != "market_radar_snapshot.csv":
        write_market_radar_snapshot(data)
    return data, fallback_status


def theme_filter_options() -> list[str]:
    return list(THEME_FILTERS.keys())


def filter_radar_by_theme(data: pd.DataFrame, theme: str, ids: set[str] | None = None) -> pd.DataFrame:
    work = _finalize(data)
    clean_theme = str(theme or "").strip()
    if work.empty or clean_theme in {"", "全部", "全市場"}:
        return work
    if clean_theme in {"持股", "觀察名單"}:
        return work[work["stock_id"].astype(str).isin({normalize_stock_id(item) for item in ids or set()})].reset_index(drop=True)
    setting = THEME_FILTERS.get(clean_theme, {})
    mask = pd.Series(False, index=work.index)
    for keyword in setting.get("sub_industries", []):
        keyword_text = str(keyword)
        mask = mask | work["sub_industry"].astype(str).str.contains(keyword_text, case=False, na=False)
        mask = mask | work["theme_group"].astype(str).str.contains(keyword_text, case=False, na=False)
    for keyword in setting.get("industry_keywords", []):
        mask = mask | work["industry"].astype(str).str.contains(str(keyword), case=False, na=False)
    for keyword in setting.get("stock_keywords", []):
        mask = mask | work["stock_name"].astype(str).str.contains(str(keyword), case=False, na=False)
    return work[mask].reset_index(drop=True)


def filter_radar_rows(data: pd.DataFrame, scope: str = "全市場", ids: set[str] | None = None, exclude_etf: bool = True, industry: str = "") -> pd.DataFrame:
    work = _finalize(data)
    if work.empty:
        return work
    clean_scope = str(scope or "全市場")
    if clean_scope in {"上市", "上櫃", "ETF"}:
        work = work[work["market"].astype(str).str.contains(clean_scope, na=False)]
    if ids is not None:
        work = work[work["stock_id"].astype(str).isin({normalize_stock_id(item) for item in ids})]
    if exclude_etf:
        work = work[~work["stock_id"].astype(str).str.startswith("00")]
        work = work[~work["industry"].astype(str).str.upper().eq("ETF")]
        work = work[~work["market"].astype(str).str.upper().eq("ETF")]
    if industry:
        work = work[work["industry"].astype(str) == str(industry)]
    return work.reset_index(drop=True)


def summarize_market_radar(data: pd.DataFrame) -> dict[str, Any]:
    work = _finalize(data)
    if work.empty:
        return {
            "status": "資料不足",
            "top_industry": "資料不足",
            "weak_industry": "資料不足",
            "industry_rows": [],
            "volume_leaders": [],
            "extreme_rows": [],
            "updated_at": "",
            "up_count": 0,
            "down_count": 0,
            "flat_count": 0,
        }
    industry = work.groupby("industry", as_index=False).agg(
        weighted_change=("change_pct", lambda series: float(series.mean())),
        amount=("amount", "sum"),
        count=("stock_id", "count"),
    )
    industry = industry.sort_values(["weighted_change", "amount"], ascending=[False, False]).reset_index(drop=True)
    theme = work.groupby(["sub_industry", "theme_group"], as_index=False).agg(
        weighted_change=("change_pct", lambda series: float(series.mean())),
        total_amount=("amount", "sum"),
        count=("stock_id", "count"),
    )
    theme = theme.sort_values(["weighted_change", "total_amount"], ascending=[False, False]).reset_index(drop=True)
    weak_industry_frame = industry.sort_values(["weighted_change", "amount"], ascending=[True, False]).reset_index(drop=True)
    volume_leaders = work.sort_values("volume_ratio", ascending=False).head(8).to_dict("records")
    strong = work.sort_values("change_pct", ascending=False).head(5)
    weak = work.sort_values("change_pct", ascending=True).head(5)
    changes = pd.to_numeric(work["change_pct"], errors="coerce").fillna(0)
    return {
        "status": "ok",
        "top_industry": str(industry.iloc[0]["industry"]) if not industry.empty else "資料不足",
        "weak_industry": str(weak_industry_frame.iloc[0]["industry"]) if not weak_industry_frame.empty else "資料不足",
        "industry_rows": industry.to_dict("records"),
        "theme_rows": theme.to_dict("records"),
        "volume_leaders": volume_leaders,
        "extreme_rows": pd.concat([strong, weak], ignore_index=True).drop_duplicates("stock_id").to_dict("records"),
        "updated_at": str(work["snapshot_time"].dropna().astype(str).max() or ""),
        "up_count": int((changes > 0).sum()),
        "down_count": int((changes < 0).sum()),
        "flat_count": int((changes == 0).sum()),
    }


def _public_peer_records(data: pd.DataFrame, limit: int = 12) -> list[dict[str, Any]]:
    allowed = [
        "stock_id",
        "stock_name",
        "market",
        "industry",
        "sub_industry",
        "theme_group",
        "price",
        "change_pct",
        "volume",
        "amount",
        "volume_ratio",
        "snapshot_time",
        "source",
    ]
    safe = data.copy()
    for column in allowed:
        if column not in safe.columns:
            safe[column] = ""
    return safe[allowed].head(limit).to_dict("records")


def summarize_theme_comparison(data: pd.DataFrame, theme: str, limit: int = 12) -> dict[str, Any]:
    topic = str(theme or "全市場").strip() or "全市場"
    work = filter_radar_by_theme(data, topic)
    if work.empty:
        return {
            "topic": topic,
            "status": "資料不足",
            "stock_count": 0,
            "avg_change_pct": 0.0,
            "total_amount": 0.0,
            "avg_volume_ratio": 0.0,
            "representative": "資料不足",
            "peer_rows": [],
            "strong_rows": [],
            "weak_rows": [],
            "volume_rows": [],
        }
    changes = pd.to_numeric(work["change_pct"], errors="coerce").fillna(0)
    amounts = pd.to_numeric(work["amount"], errors="coerce").fillna(0)
    volume_ratio = pd.to_numeric(work["volume_ratio"], errors="coerce").fillna(0)
    representative_row = work.sort_values("amount", ascending=False).head(1)
    representative = "資料不足" if representative_row.empty else f"{representative_row.iloc[0].get('stock_id')} {representative_row.iloc[0].get('stock_name')}"
    peers = work.sort_values(["amount", "change_pct"], ascending=[False, False])
    strong = work.sort_values(["change_pct", "amount"], ascending=[False, False])
    weak = work.sort_values(["change_pct", "amount"], ascending=[True, False])
    volume = work.sort_values(["volume_ratio", "amount"], ascending=[False, False])
    return {
        "topic": topic,
        "status": "ok",
        "stock_count": int(len(work)),
        "avg_change_pct": round(float(changes.mean()), 2),
        "total_amount": round(float(amounts.sum()), 2),
        "avg_volume_ratio": round(float(volume_ratio.mean()), 2),
        "representative": representative,
        "peer_rows": _public_peer_records(peers, limit=limit),
        "strong_rows": _public_peer_records(strong, limit=limit),
        "weak_rows": _public_peer_records(weak, limit=limit),
        "volume_rows": _public_peer_records(volume, limit=limit),
    }


def stock_industry_radar(stock_id: str, data: pd.DataFrame | None = None) -> dict[str, Any]:
    work = _finalize(data if data is not None else read_market_radar_snapshot())
    clean_id = normalize_stock_id(stock_id)
    if work.empty or not clean_id:
        return {"status": "資料不足", "message": "尚無市場雷達快取。"}
    matched = work[work["stock_id"].astype(str) == clean_id]
    if matched.empty:
        return {"status": "資料不足", "message": "市場雷達尚未涵蓋此股票。"}
    row = matched.iloc[-1].to_dict()
    industry = str(row.get("industry") or "未分類")
    sub_industry = str(row.get("sub_industry") or "未分類")
    theme_group = str(row.get("theme_group") or "未分類")
    peers = work[work["industry"].astype(str) == industry]
    theme_peers = work[work["sub_industry"].astype(str) == sub_industry]
    avg_change = float(pd.to_numeric(peers["change_pct"], errors="coerce").fillna(0).mean()) if not peers.empty else 0.0
    rank = int((pd.to_numeric(peers["change_pct"], errors="coerce").fillna(-999) > _num(row.get("change_pct"))).sum() + 1)
    theme_rank = int((pd.to_numeric(theme_peers["change_pct"], errors="coerce").fillna(-999) > _num(row.get("change_pct"))).sum() + 1) if not theme_peers.empty else 1
    theme_avg_change = float(pd.to_numeric(theme_peers["change_pct"], errors="coerce").fillna(0).mean()) if not theme_peers.empty else 0.0
    return {
        "status": "ok",
        "stock_id": clean_id,
        "stock_name": row.get("stock_name", clean_id),
        "industry": industry,
        "sub_industry": sub_industry,
        "theme_group": theme_group,
        "stock_change_pct": _num(row.get("change_pct")),
        "industry_avg_change_pct": round(avg_change, 2),
        "industry_rank": rank,
        "industry_count": int(len(peers)),
        "theme_avg_change_pct": round(theme_avg_change, 2),
        "theme_rank": theme_rank,
        "theme_count": int(len(theme_peers)),
        "source": row.get("source", ""),
        "snapshot_time": row.get("snapshot_time", ""),
        "message": f"{industry} / {sub_industry} 平均 {theme_avg_change:+.2f}%，同族群排名 {theme_rank}/{len(theme_peers)}。",
    }
