from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import get_data_path, read_csv_safe, save_csv_safe
from modules.stock_master import lookup_stock, resolve_stock_name

try:
    import requests
except Exception:  # pragma: no cover
    requests = None


CHIP_COLUMNS = [
    "stock_id",
    "stock_name",
    "market",
    "trade_date",
    "foreign_net",
    "trust_net",
    "dealer_net",
    "institutional_net",
    "margin_balance",
    "margin_change",
    "short_balance",
    "short_change",
    "status",
    "source",
    "updated_at",
]

CAPITAL_ROTATION_COLUMNS = [
    "industry",
    "sub_industry",
    "theme_group",
    "foreign_net",
    "trust_net",
    "dealer_net",
    "institutional_net",
    "buy_count",
    "sell_count",
    "watch_count",
    "holding_count",
    "rotation_score",
    "rotation_status",
    "top_stocks",
    "risk_note",
]


MEMORY_IDS = {"2344", "2408", "2337"}
FOUNDRY_IDS = {"2330", "2303", "6770", "5347"}
IC_DESIGN_IDS = {"2454", "2379", "3034", "3443", "4966", "5274", "6531"}

SUB_INDUSTRY_RULES = [
    ("記憶體", "記憶體", MEMORY_IDS, ["華邦", "南亞科", "旺宏", "記憶體", "DRAM", "NAND", "Flash"]),
    ("晶圓代工", "半導體", FOUNDRY_IDS, ["台積電", "聯電", "力積電", "世界", "晶圓代工"]),
    ("IC 設計", "半導體", IC_DESIGN_IDS, ["聯發科", "瑞昱", "創意", "世芯", "矽力", "原相", "IC設計", "IC 設計"]),
    ("封測", "半導體", set(), ["日月光", "矽格", "京元電", "頎邦", "力成", "南茂", "華泰", "封測"]),
    ("設備材料", "半導體", set(), ["漢唐", "亞翔", "帆宣", "弘塑", "家登", "中砂", "崇越", "辛耘", "設備", "材料"]),
    ("AI 伺服器", "AI 供應鏈", {"2382", "3231", "2356", "2317", "6669", "2376", "2377"}, ["廣達", "緯創", "英業達", "鴻海", "神達", "技嘉", "微星", "AI伺服器", "AI 伺服器"]),
    ("散熱", "AI 供應鏈", set(), ["奇鋐", "雙鴻", "建準", "健策", "散熱"]),
    ("電源", "AI 供應鏈", set(), ["台達電", "光寶科", "康舒", "群電", "電源"]),
    ("光通訊", "AI 供應鏈", set(), ["光聖", "聯鈞", "上詮", "波若威", "華星光", "眾達", "光通訊"]),
    ("PCB / 載板", "AI 供應鏈", set(), ["欣興", "景碩", "南電", "臻鼎", "健鼎", "金像電", "台光電", "PCB", "載板", "印刷電路板"]),
]


def classify_capital_rotation_theme(stock_id: str, stock_name: str = "", industry: str = "") -> dict[str, str]:
    clean_id = normalize_stock_id(stock_id)
    name_text = str(stock_name or "")
    industry_text = str(industry or "")
    search_text = f"{clean_id} {name_text} {industry_text}"
    for sub_industry, theme_group, stock_ids, keywords in SUB_INDUSTRY_RULES:
        if clean_id in stock_ids or any(keyword and keyword in search_text for keyword in keywords):
            return {"sub_industry": sub_industry, "theme_group": theme_group}
    if "金融" in industry_text:
        return {"sub_industry": "金融", "theme_group": "金融"}
    if clean_id.startswith("00") or "ETF" in industry_text.upper() or "ETF" in name_text.upper():
        return {"sub_industry": "ETF", "theme_group": "ETF"}
    if "電子零組件" in industry_text:
        return {"sub_industry": "電子零組件", "theme_group": "電子"}
    if "電腦" in industry_text or "週邊" in industry_text:
        return {"sub_industry": "電腦週邊", "theme_group": "電子"}
    if "光電" in industry_text:
        return {"sub_industry": "光電", "theme_group": "電子"}
    if "航運" in industry_text:
        return {"sub_industry": "航運", "theme_group": "傳產"}
    if "生技" in industry_text:
        return {"sub_industry": "生技", "theme_group": "生技"}
    if "半導體" in industry_text:
        return {"sub_industry": "半導體其他", "theme_group": "半導體"}
    return {"sub_industry": industry_text or "未分類", "theme_group": industry_text or "未分類"}


def chip_cache_path():
    return get_data_path("chip_cache.csv")


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_number(value: Any) -> float:
    text = str(value or "").replace(",", "").replace("--", "").strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except Exception:
        return 0.0


def request_json(url: str, timeout: int = 18):
    if requests is None:
        return None, "缺少 requests 套件"
    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            },
        )
        response.raise_for_status()
        return response.json(), "ok"
    except Exception as exc:
        return None, f"抓取失敗：{exc}"


def fetch_twse_t86_recent(max_days: int = 10) -> tuple[pd.DataFrame, str]:
    for offset in range(max_days):
        target = date.today() - timedelta(days=offset)
        ymd = target.strftime("%Y%m%d")
        url = f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ymd}&selectType=ALL&response=json"
        payload, status = request_json(url)
        if status != "ok" or not isinstance(payload, dict) or payload.get("stat") != "OK":
            continue
        fields = payload.get("fields", [])
        data = payload.get("data", [])
        rows = []
        for item in data:
            row = dict(zip(fields, item))
            stock_id = normalize_stock_id(row.get("證券代號", ""))
            if not stock_id:
                continue
            rows.append(
                {
                    "stock_id": stock_id,
                    "stock_name": str(row.get("證券名稱", "")).strip(),
                    "market": "上市",
                    "trade_date": payload.get("date", ymd),
                    "foreign_net": parse_number(row.get("外陸資買賣超股數(不含外資自營商)", 0)),
                    "trust_net": parse_number(row.get("投信買賣超股數", 0)),
                    "dealer_net": parse_number(row.get("自營商買賣超股數", 0)),
                    "institutional_net": parse_number(row.get("三大法人買賣超股數", 0)),
                }
            )
        return pd.DataFrame(rows), "ok"
    return pd.DataFrame(), "TWSE 最近交易日無三大法人資料"


def fetch_tpex_institutional() -> tuple[pd.DataFrame, str]:
    payload, status = request_json("https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading")
    if status != "ok" or not isinstance(payload, list):
        return pd.DataFrame(), status
    rows = []
    for row in payload:
        stock_id = normalize_stock_id(row.get("SecuritiesCompanyCode", ""))
        if not stock_id:
            continue
        foreign_net = parse_number(row.get("Foreign Investors include Mainland Area Investors (Foreign Dealers excluded)-Difference", 0))
        trust_net = parse_number(row.get("Investment Trusts-Difference", row.get("InvestmentTrusts-Difference", 0)))
        dealer_net = parse_number(row.get("Dealers-Difference", row.get("Dealer-Difference", row.get("DealersDifference", 0))))
        institutional_net = parse_number(row.get("Total", row.get("TotalDifference", foreign_net + trust_net + dealer_net)))
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": str(row.get("CompanyName", "")).strip(),
                "market": "上櫃",
                "trade_date": str(row.get("Date", "")).strip(),
                "foreign_net": foreign_net,
                "trust_net": trust_net,
                "dealer_net": dealer_net,
                "institutional_net": institutional_net,
            }
        )
    return pd.DataFrame(rows), "ok"


def fetch_twse_margin() -> tuple[pd.DataFrame, str]:
    payload, status = request_json("https://openapi.twse.com.tw/v1/exchangeReport/MI_MARGN")
    if status != "ok" or not isinstance(payload, list):
        return pd.DataFrame(), status
    rows = []
    for row in payload:
        stock_id = normalize_stock_id(row.get("股票代號", ""))
        if not stock_id:
            continue
        margin_prev = parse_number(row.get("融資前日餘額", 0))
        margin_now = parse_number(row.get("融資今日餘額", 0))
        short_prev = parse_number(row.get("融券前日餘額", 0))
        short_now = parse_number(row.get("融券今日餘額", 0))
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": str(row.get("股票名稱", "")).strip(),
                "market": "上市",
                "margin_balance": margin_now,
                "margin_change": margin_now - margin_prev,
                "short_balance": short_now,
                "short_change": short_now - short_prev,
            }
        )
    return pd.DataFrame(rows), "ok"


def fetch_tpex_margin() -> tuple[pd.DataFrame, str]:
    payload, status = request_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_margin_balance")
    if status != "ok" or not isinstance(payload, list):
        return pd.DataFrame(), status
    rows = []
    for row in payload:
        stock_id = normalize_stock_id(row.get("SecuritiesCompanyCode", ""))
        if not stock_id:
            continue
        margin_prev = parse_number(row.get("MarginPurchaseBalancePreviousDay", 0))
        margin_now = parse_number(row.get("MarginPurchaseBalance", 0))
        short_prev = parse_number(row.get("ShortSaleBalancePreviousDay", 0))
        short_now = parse_number(row.get("ShortSaleBalance", 0))
        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": str(row.get("CompanyName", "")).strip(),
                "market": "上櫃",
                "margin_balance": margin_now,
                "margin_change": margin_now - margin_prev,
                "short_balance": short_now,
                "short_change": short_now - short_prev,
            }
        )
    return pd.DataFrame(rows), "ok"


def merge_chip_frames(inst: pd.DataFrame, margin: pd.DataFrame, source: str) -> pd.DataFrame:
    if inst.empty and margin.empty:
        return pd.DataFrame(columns=CHIP_COLUMNS)
    if inst.empty:
        data = margin.copy()
    elif margin.empty:
        data = inst.copy()
    else:
        data = pd.merge(inst, margin, on=["stock_id"], how="outer", suffixes=("", "_margin"))
        for column in ["stock_name", "market"]:
            alt = f"{column}_margin"
            if alt in data.columns:
                data[column] = data[column].fillna("").where(data[column].fillna("") != "", data[alt].fillna(""))
                data = data.drop(columns=[alt])

    for column in CHIP_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    data["status"] = "ok"
    data["source"] = source
    data["updated_at"] = now_text()
    numeric_cols = ["foreign_net", "trust_net", "dealer_net", "institutional_net", "margin_balance", "margin_change", "short_balance", "short_change"]
    for column in numeric_cols:
        data[column] = pd.to_numeric(data[column], errors="coerce").fillna(0)
    return data[CHIP_COLUMNS]


def _latest_by_date(data: pd.DataFrame) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame()
    work = data.copy()
    if "date" in work.columns:
        work["_date"] = pd.to_datetime(work["date"], errors="coerce")
        work = work.sort_values("_date")
    return work.tail(1)


def normalize_finmind_chip_rows(
    institutional: pd.DataFrame,
    margin: pd.DataFrame,
    stock_id: str,
    stock_name: str = "",
    market: str = "",
) -> pd.DataFrame:
    clean_id = normalize_stock_id(stock_id)
    if not clean_id:
        return pd.DataFrame(columns=CHIP_COLUMNS)
    stock_name = stock_name or resolve_stock_name(clean_id, clean_id)
    foreign_net = trust_net = dealer_net = 0.0
    trade_date = ""
    if institutional is not None and not institutional.empty:
        inst = institutional.copy().fillna("")
        if "stock_id" in inst.columns:
            inst = inst[inst["stock_id"].astype(str).map(normalize_stock_id) == clean_id]
        if "date" in inst.columns and not inst.empty:
            trade_date = str(inst["date"].iloc[-1])
        for _, row in inst.iterrows():
            name = str(row.get("name", "")).strip().lower()
            net = parse_number(row.get("buy")) - parse_number(row.get("sell"))
            if "foreign" in name:
                foreign_net += net
            elif "investment_trust" in name or "trust" in name:
                trust_net += net
            elif "dealer" in name:
                dealer_net += net
    institutional_net = foreign_net + trust_net + dealer_net

    margin_balance = margin_change = short_balance = short_change = 0.0
    margin_latest = _latest_by_date(margin)
    if margin_latest is not None and not margin_latest.empty:
        row = margin_latest.iloc[-1].to_dict()
        trade_date = trade_date or str(row.get("date", ""))
        margin_balance = parse_number(row.get("MarginPurchaseTodayBalance", row.get("margin_balance", 0)))
        margin_prev = parse_number(row.get("MarginPurchaseYesterdayBalance", row.get("MarginPurchasePreviousBalance", 0)))
        short_balance = parse_number(row.get("ShortSaleTodayBalance", row.get("short_balance", 0)))
        short_prev = parse_number(row.get("ShortSaleYesterdayBalance", row.get("ShortSalePreviousBalance", 0)))
        margin_change = margin_balance - margin_prev if margin_prev else parse_number(row.get("MarginPurchaseChange", row.get("margin_change", 0)))
        short_change = short_balance - short_prev if short_prev else parse_number(row.get("ShortSaleChange", row.get("short_change", 0)))

    data = pd.DataFrame(
        [
            {
                "stock_id": clean_id,
                "stock_name": stock_name,
                "market": market,
                "trade_date": trade_date,
                "foreign_net": foreign_net,
                "trust_net": trust_net,
                "dealer_net": dealer_net,
                "institutional_net": institutional_net,
                "margin_balance": margin_balance,
                "margin_change": margin_change,
                "short_balance": short_balance,
                "short_change": short_change,
                "status": "ok",
                "source": "FinMind chip fallback",
                "updated_at": now_text(),
            }
        ],
        columns=CHIP_COLUMNS,
    )
    return data.fillna("")


def refresh_finmind_chip_for_stock(stock_id: str) -> tuple[pd.DataFrame, str]:
    clean_id = normalize_stock_id(stock_id)
    if not clean_id:
        return read_chip_cache(), "股票代號空白"
    try:
        from modules.finmind_client import fetch_finmind_dataset
    except Exception as exc:
        return read_chip_cache(), f"FinMind 模組不可用：{type(exc).__name__}"
    start = (date.today() - timedelta(days=14)).isoformat()
    end = date.today().isoformat()
    institutional, inst_status = fetch_finmind_dataset("TaiwanStockInstitutionalInvestorsBuySell", data_id=clean_id, start_date=start, end_date=end)
    margin, margin_status = fetch_finmind_dataset("TaiwanStockMarginPurchaseShortSale", data_id=clean_id, start_date=start, end_date=end)
    master = lookup_stock(clean_id) or {}
    row = normalize_finmind_chip_rows(
        institutional,
        margin,
        stock_id=clean_id,
        stock_name=resolve_stock_name(clean_id, clean_id),
        market=str(master.get("market", "")),
    )
    has_signal = not row.empty and (
        parse_number(row.iloc[0].get("institutional_net", 0)) != 0
        or parse_number(row.iloc[0].get("margin_balance", 0)) != 0
        or parse_number(row.iloc[0].get("short_balance", 0)) != 0
    )
    if not has_signal:
        return read_chip_cache(), f"FinMind 籌碼無資料：法人={inst_status.get('message', '')}；融資券={margin_status.get('message', '')}"
    existing = read_chip_cache()
    data = pd.concat([existing, row], ignore_index=True)
    data = data.drop_duplicates("stock_id", keep="last").sort_values("stock_id").reset_index(drop=True)
    save_csv_safe(data[CHIP_COLUMNS], chip_cache_path())
    return data[CHIP_COLUMNS], "FinMind 籌碼備援已更新"


def refresh_chip_cache() -> tuple[pd.DataFrame, dict[str, str]]:
    twse_inst, twse_inst_status = fetch_twse_t86_recent()
    tpex_inst, tpex_inst_status = fetch_tpex_institutional()
    twse_margin, twse_margin_status = fetch_twse_margin()
    tpex_margin, tpex_margin_status = fetch_tpex_margin()

    twse = merge_chip_frames(twse_inst, twse_margin, "TWSE T86 + MI_MARGN")
    tpex = merge_chip_frames(tpex_inst, tpex_margin, "TPEx OpenAPI")
    data = pd.concat([twse, tpex], ignore_index=True)
    if not data.empty:
        data = data.drop_duplicates(subset=["stock_id"], keep="last").sort_values("stock_id").reset_index(drop=True)
        save_csv_safe(data, chip_cache_path())
    else:
        data = read_chip_cache()

    return data, {
        "twse_institutional": twse_inst_status,
        "tpex_institutional": tpex_inst_status,
        "twse_margin": twse_margin_status,
        "tpex_margin": tpex_margin_status,
    }


def read_chip_cache() -> pd.DataFrame:
    data = read_csv_safe(chip_cache_path())
    for column in CHIP_COLUMNS:
        if column not in data.columns:
            data[column] = ""
    return data[CHIP_COLUMNS].fillna("")


def get_chip_summary(stock_id: str, allow_refresh: bool = True) -> dict[str, Any]:
    stock_id = normalize_stock_id(stock_id)
    data = read_chip_cache()
    if (data.empty or stock_id not in set(data["stock_id"].astype(str))) and allow_refresh:
        data, statuses = refresh_chip_cache()
    else:
        statuses = {}

    matched = data[data["stock_id"].astype(str) == stock_id] if not data.empty else pd.DataFrame()
    master = lookup_stock(stock_id) or {}
    if matched.empty and allow_refresh:
        data, finmind_status = refresh_finmind_chip_for_stock(stock_id)
        statuses["finmind"] = finmind_status
        matched = data[data["stock_id"].astype(str) == stock_id] if not data.empty else pd.DataFrame()
    if matched.empty:
        return {
            "stock_id": stock_id,
            "stock_name": resolve_stock_name(stock_id, stock_id),
            "market": master.get("market", ""),
            "status": "資料不足",
            "message": "目前沒有抓到這檔股票的籌碼資料。",
            "source_status": statuses,
        }
    row = matched.iloc[0].to_dict()
    row["stock_name"] = row.get("stock_name") or resolve_stock_name(stock_id, stock_id)
    row["market"] = row.get("market") or master.get("market", "")
    row["status"] = row.get("status") or "ok"
    row["message"] = "籌碼資料已更新。"
    row["source_status"] = statuses
    return row


def chip_bias(summary: dict[str, Any]) -> str:
    if summary.get("status") != "ok":
        return "資料不足"
    institutional = parse_number(summary.get("institutional_net", 0))
    margin_change = parse_number(summary.get("margin_change", 0))
    short_change = parse_number(summary.get("short_change", 0))
    if institutional > 0 and margin_change <= 0:
        return "法人偏多、籌碼較乾淨"
    if institutional > 0:
        return "法人偏多，但融資同步增加"
    if institutional < 0 and short_change > 0:
        return "法人偏空、融券增加"
    if institutional < 0:
        return "法人偏空"
    return "籌碼中性"


def _stock_id_set(data: pd.DataFrame | None) -> set[str]:
    if data is None or data.empty or "stock_id" not in data.columns:
        return set()
    work = data.copy()
    if "shares" in work.columns:
        shares = pd.to_numeric(work["shares"], errors="coerce").fillna(0)
        work = work[shares > 0].copy()
    return {normalize_stock_id(value) for value in work["stock_id"].fillna("").astype(str) if normalize_stock_id(value)}


def _rotation_status(foreign_net: float, trust_net: float, dealer_net: float, institutional_net: float) -> str:
    if institutional_net == 0 and foreign_net == 0 and trust_net == 0 and dealer_net == 0:
        return "資料不足"
    if institutional_net > 0 and foreign_net > 0 and trust_net > 0:
        return "法人同步流入"
    if trust_net > 0 and institutional_net > 0:
        return "投信主導"
    if foreign_net > 0 and institutional_net > 0:
        return "外資回補"
    if dealer_net > 0 and institutional_net > 0:
        return "自營短打"
    if institutional_net < 0:
        return "資金流出"
    return "資料不足"


def build_capital_rotation_rows(
    chip_cache: pd.DataFrame,
    stock_master: pd.DataFrame,
    watchlist: pd.DataFrame | None = None,
    holdings: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if chip_cache is None or chip_cache.empty or stock_master is None or stock_master.empty:
        return pd.DataFrame(columns=CAPITAL_ROTATION_COLUMNS)

    chip = chip_cache.copy()
    master = stock_master.copy()
    for column in ["stock_id", "stock_name", "industry"]:
        if column not in master.columns:
            master[column] = ""
    for column in CHIP_COLUMNS:
        if column not in chip.columns:
            chip[column] = 0 if column.endswith("_net") or column in {"margin_change"} else ""
    chip["stock_id"] = chip["stock_id"].astype(str).map(normalize_stock_id)
    master["stock_id"] = master["stock_id"].astype(str).map(normalize_stock_id)
    merged = pd.merge(chip, master[["stock_id", "stock_name", "industry"]], on="stock_id", how="left", suffixes=("", "_master"))
    merged["stock_name"] = merged["stock_name"].fillna("").where(merged["stock_name"].fillna("") != "", merged.get("stock_name_master", "").fillna(""))
    merged["industry"] = merged["industry"].fillna("").replace("", "未分類")
    themes = merged.apply(
        lambda row: classify_capital_rotation_theme(row.get("stock_id", ""), row.get("stock_name", ""), row.get("industry", "")),
        axis=1,
    )
    merged["sub_industry"] = [item.get("sub_industry", "未分類") for item in themes]
    merged["theme_group"] = [item.get("theme_group", "未分類") for item in themes]

    numeric_cols = ["foreign_net", "trust_net", "dealer_net", "institutional_net", "margin_change"]
    for column in numeric_cols:
        merged[column] = pd.to_numeric(merged[column], errors="coerce").fillna(0)
    missing_institutional = merged["institutional_net"] == 0
    component_total = merged["foreign_net"] + merged["trust_net"] + merged["dealer_net"]
    merged.loc[missing_institutional & (component_total != 0), "institutional_net"] = component_total

    watch_ids = _stock_id_set(watchlist)
    holding_ids = _stock_id_set(holdings)
    rows: list[dict[str, Any]] = []
    for group_key, group in merged.groupby(["industry", "sub_industry", "theme_group"], dropna=False):
        industry, sub_industry, theme_group = group_key
        foreign_net = float(group["foreign_net"].sum())
        trust_net = float(group["trust_net"].sum())
        dealer_net = float(group["dealer_net"].sum())
        institutional_net = float(group["institutional_net"].sum())
        margin_change = float(group["margin_change"].sum())
        buy_count = int((group["institutional_net"] > 0).sum())
        sell_count = int((group["institutional_net"] < 0).sum())
        group_ids = set(group["stock_id"].astype(str))
        status = _rotation_status(foreign_net, trust_net, dealer_net, institutional_net)
        score = 50.0
        score += min(max(trust_net / 1_000_000, -20), 25)
        score += min(max(institutional_net / 2_000_000, -25), 30)
        score += min(max(foreign_net / 3_000_000, -15), 18)
        score += min(max(dealer_net / 5_000_000, -8), 8)
        score += min(buy_count * 1.6, 12)
        score -= min(max(margin_change / 2_000_000, 0), 12)
        score += min(len(group_ids & watch_ids) * 2, 8)
        score += min(len(group_ids & holding_ids) * 2, 8)
        top = group.sort_values("institutional_net", ascending=False).head(4)
        top_stocks = "、".join(
            f"{row.get('stock_name') or row.get('stock_id')} {row.get('stock_id')}"
            for row in top.to_dict("records")
            if parse_number(row.get("institutional_net", 0)) > 0
        ) or "無明顯買超個股"
        risk_note = "融資同步增加，追價需保守。" if margin_change > 0 and institutional_net > 0 else "依三大法人與產業資料判讀，仍需回個股確認買點與停損。"
        rows.append(
            {
                "industry": str(industry or "未分類"),
                "sub_industry": str(sub_industry or "未分類"),
                "theme_group": str(theme_group or "未分類"),
                "foreign_net": round(foreign_net, 2),
                "trust_net": round(trust_net, 2),
                "dealer_net": round(dealer_net, 2),
                "institutional_net": round(institutional_net, 2),
                "buy_count": buy_count,
                "sell_count": sell_count,
                "watch_count": len(group_ids & watch_ids),
                "holding_count": len(group_ids & holding_ids),
                "rotation_score": round(max(0, min(100, score)), 2),
                "rotation_status": status,
                "top_stocks": top_stocks,
                "risk_note": risk_note,
            }
        )
    data = pd.DataFrame(rows, columns=CAPITAL_ROTATION_COLUMNS)
    if data.empty:
        return data
    data["_sort"] = pd.to_numeric(data["rotation_score"], errors="coerce").fillna(0)
    return data.sort_values("_sort", ascending=False).drop(columns=["_sort"]).reset_index(drop=True)
