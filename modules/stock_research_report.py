from __future__ import annotations

import contextlib
import io
from datetime import datetime
from typing import Any

import pandas as pd

from modules.csv_manager import normalize_stock_id
from modules.data_loader import fetch_stock_price, read_csv_safe
from modules.financial_metrics import financial_summary_for_stock, read_financial_metrics
from modules.fundamentals import read_monthly_revenue, revenue_status_for_stock
from modules.news_analyzer import analyze_news_items, read_news_analysis_results
from modules.news_fetcher import read_news_items
from modules.stock_master import lookup_stock, read_stock_master, resolve_stock_name

try:
    import yfinance as yf
except Exception:  # pragma: no cover
    yf = None


DISCLAIMER = "本報告僅供研究參考，不構成投資建議；資料不足處會明確標示，不保證完整或即時。"


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _safe_float(value: Any) -> float | None:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return None
    return float(number)


def _fmt_missing(value: Any, suffix: str = "") -> str:
    if value is None or value == "":
        return "資料暫時無法取得"
    number = _safe_float(value)
    if number is None:
        text = str(value).strip()
        return text if text else "資料暫時無法取得"
    if abs(number) >= 1_000_000_000:
        return f"{number / 1_000_000_000:,.2f} 十億{suffix}"
    if abs(number) >= 10_000:
        return f"{number:,.0f}{suffix}"
    return f"{number:,.2f}{suffix}"


def _status_tone(status: str) -> str:
    text = str(status or "")
    if any(keyword in text for keyword in ["偏強", "轉強", "正向", "良好", "高"]):
        return "tone-up"
    if any(keyword in text for keyword in ["轉弱", "風險", "不足", "偏弱", "負"]):
        return "tone-warn"
    return "tone-accent"


def _looks_foreign_symbol(query: str) -> bool:
    text = str(query or "").strip()
    if not text:
        return False
    if lookup_stock(text):
        return False
    return any("A" <= char.upper() <= "Z" for char in text)


def _normalize_price_frame(data: pd.DataFrame) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    normalized = data.reset_index().copy()
    normalized.columns = [str(column).lower().replace(" ", "_") for column in normalized.columns]
    if "datetime" in normalized.columns and "date" not in normalized.columns:
        normalized = normalized.rename(columns={"datetime": "date"})
    required = ["date", "open", "high", "low", "close", "volume"]
    for column in required:
        if column not in normalized.columns:
            normalized[column] = ""
    normalized = normalized[required].copy()
    normalized["date"] = pd.to_datetime(normalized["date"], errors="coerce")
    for column in ["open", "high", "low", "close", "volume"]:
        normalized[column] = pd.to_numeric(normalized[column], errors="coerce")
    return normalized.dropna(subset=["date", "close"]).sort_values("date").reset_index(drop=True)


def _price_summary(price_df: pd.DataFrame) -> dict[str, Any]:
    if price_df is None or price_df.empty:
        return {
            "current_price": "",
            "change": "",
            "change_pct": "",
            "latest_date": "",
            "price_source": "資料暫時無法取得",
        }
    latest = price_df.iloc[-1]
    previous = price_df.iloc[-2] if len(price_df) > 1 else latest
    close = _safe_float(latest.get("close"))
    prev_close = _safe_float(previous.get("close")) or close
    change = close - prev_close if close is not None and prev_close is not None else None
    change_pct = change / prev_close * 100 if change is not None and prev_close else None
    return {
        "current_price": close,
        "change": change,
        "change_pct": change_pct,
        "latest_date": str(pd.to_datetime(latest.get("date")).date()) if pd.notna(latest.get("date")) else "",
        "price_source": price_df.attrs.get("source_status") or price_df.attrs.get("source") or "本機行情資料",
    }


def _financial_metric_row(stock_id: str) -> dict[str, Any]:
    cache = read_financial_metrics()
    clean_id = normalize_stock_id(stock_id)
    if cache.empty:
        return {}
    matched = cache[cache["stock_id"].astype(str) == clean_id]
    if matched.empty:
        return {}
    return matched.iloc[-1].to_dict()


def _select_related_news(stock_id: str, stock_name: str, limit: int = 6) -> list[dict[str, str]]:
    analysis = read_news_analysis_results()
    if analysis.empty:
        items = read_news_items()
        analysis = analyze_news_items(items) if not items.empty else pd.DataFrame()
    if analysis.empty:
        return []

    keywords = [str(stock_id or "").strip(), str(stock_name or "").strip()]
    keywords = [keyword for keyword in keywords if keyword and keyword != "資料暫時無法取得"]
    if not keywords:
        return []

    combined = analysis.fillna("").astype(str).agg(" ".join, axis=1)
    mask = pd.Series(False, index=analysis.index)
    for keyword in keywords:
        mask = mask | combined.str.contains(keyword, regex=False, na=False)
    related = analysis[mask].copy()
    if related.empty:
        return []

    rows: list[dict[str, str]] = []
    for _, row in related.head(limit).fillna("").iterrows():
        risk = str(row.get("risk_keywords", "") or "")
        positive = str(row.get("positive_keywords", "") or "")
        theme = str(row.get("theme_keywords", "") or "")
        if risk and risk not in {"未偵測", "未評估"}:
            sentiment = "偏風險"
            impact = f"需檢查風險詞：{risk}"
        elif positive and positive not in {"未偵測", "未評估"}:
            sentiment = "偏正向"
            impact = f"正向線索：{positive}"
        elif theme and theme != "未偵測":
            sentiment = "中性偏題材"
            impact = f"題材關聯：{theme}"
        else:
            sentiment = "中性"
            impact = "僅作背景資訊，不形成操作條件。"
        rows.append(
            {
                "title": str(row.get("title", "") or "未命名新聞"),
                "source": str(row.get("source_name", "") or "資料暫時無法取得"),
                "date": str(row.get("published", "") or row.get("analyzed_at", "") or ""),
                "summary": str(row.get("summary", "") or row.get("analysis_note", "") or "沒有摘要"),
                "impact": impact,
                "sentiment": sentiment,
                "url": str(row.get("url", "") or ""),
            }
        )
    return rows


def build_competitor_comparison(stock_id: str, industry: str) -> pd.DataFrame:
    clean_id = normalize_stock_id(stock_id)
    master = read_stock_master(auto_refresh=True)
    columns = [
        "stock_id",
        "stock_name",
        "market",
        "industry",
        "eps_ttm",
        "gross_margin_pct",
        "operating_margin_pct",
        "dividend_yield_pct",
        "free_cashflow",
        "position_note",
    ]
    if master.empty or not str(industry or "").strip():
        return pd.DataFrame(columns=columns)

    peers = master[
        (master["industry"].astype(str) == str(industry))
        & (master["stock_id"].astype(str) != clean_id)
    ].head(6)
    if peers.empty:
        return pd.DataFrame(columns=columns)

    rows: list[dict[str, Any]] = []
    financial_cache = read_financial_metrics()
    for _, peer in peers.iterrows():
        peer_id = str(peer.get("stock_id", "") or "")
        metric = {}
        if not financial_cache.empty:
            matched = financial_cache[financial_cache["stock_id"].astype(str) == peer_id]
            if not matched.empty:
                metric = matched.iloc[-1].to_dict()
        rows.append(
            {
                "stock_id": peer_id,
                "stock_name": str(peer.get("stock_name", "") or ""),
                "market": str(peer.get("market", "") or ""),
                "industry": str(peer.get("industry", "") or industry),
                "eps_ttm": metric.get("eps_ttm", "資料不足"),
                "gross_margin_pct": metric.get("gross_margin_pct", "資料不足"),
                "operating_margin_pct": metric.get("operating_margin_pct", "資料不足"),
                "dividend_yield_pct": metric.get("dividend_yield_pct", "資料不足"),
                "free_cashflow": metric.get("free_cashflow", "資料不足"),
                "position_note": "同產業比較，第一版以本機主檔與財務快取為準。",
            }
        )
    return pd.DataFrame(rows, columns=columns)


def build_financial_health_summary(report: dict) -> list[dict]:
    financial = report.get("financial", {}) or {}
    revenue = report.get("revenue", {}) or {}
    eps = _safe_float(financial.get("eps_ttm"))
    gross = _safe_float(financial.get("gross_margin_pct"))
    opm = _safe_float(financial.get("operating_margin_pct"))
    free_cashflow = _safe_float(financial.get("free_cashflow"))
    yoy = _safe_float(revenue.get("yoy_pct"))
    mom = _safe_float(revenue.get("mom_pct"))

    if eps is None and gross is None and opm is None:
        profit_status = "資料不足"
        profit_score = 40
        profit_reason = "EPS、毛利率與營益率缺資料，不能判斷獲利品質。"
    elif (eps or 0) > 0 and (opm is None or opm >= 0):
        profit_status = "獲利正常"
        profit_score = 72 if gross is None or gross >= 20 else 64
        profit_reason = f"EPS {_fmt_missing(eps)}，營益率 {_fmt_missing(opm, '%')}。"
    else:
        profit_status = "獲利承壓"
        profit_score = 48
        profit_reason = f"EPS {_fmt_missing(eps)}，營益率 {_fmt_missing(opm, '%')}。"

    if yoy is None and mom is None:
        growth_status = "資料不足"
        growth_score = 40
        growth_reason = "月營收 YoY / MoM 缺資料，成長動能需保守看待。"
    elif (yoy or 0) > 10 and (mom or 0) >= 0:
        growth_status = "成長轉強"
        growth_score = 76
        growth_reason = f"月營收 YoY {yoy:.1f}% / MoM {mom:.1f}%。"
    elif (yoy or 0) < -10:
        growth_status = "成長轉弱"
        growth_score = 45
        growth_reason = f"月營收 YoY {yoy:.1f}% / MoM {mom if mom is not None else 0:.1f}%。"
    else:
        growth_status = "成長觀察"
        growth_score = 60
        growth_reason = f"月營收 YoY {yoy if yoy is not None else 0:.1f}% / MoM {mom if mom is not None else 0:.1f}%。"

    if free_cashflow is None:
        safety_status = "資料不足"
        safety_score = 45
        safety_reason = "自由現金流缺資料，先避免把高成長直接視為低風險。"
    elif free_cashflow >= 0:
        safety_status = "安全性尚可"
        safety_score = 68
        safety_reason = f"自由現金流 {_fmt_missing(free_cashflow)}，需再搭配負債與景氣循環。"
    else:
        safety_status = "現金流承壓"
        safety_score = 46
        safety_reason = f"自由現金流 {_fmt_missing(free_cashflow)}，需提高風險控管。"

    return [
        {
            "title": "獲利能力",
            "status": profit_status,
            "score": profit_score,
            "tone": _status_tone(profit_status),
            "bullets": {
                "重點": profit_reason,
                "風險": "若營益率轉負，估值與題材熱度都要降權。",
                "下一步": "追蹤下一季 EPS 與毛利率是否同步改善。",
            },
        },
        {
            "title": "成長能力",
            "status": growth_status,
            "score": growth_score,
            "tone": _status_tone(growth_status),
            "bullets": {
                "重點": growth_reason,
                "風險": "單月營收不能代表長期趨勢，需看連續性。",
                "下一步": "比較同產業營收與公司法說展望。",
            },
        },
        {
            "title": "財務安全性",
            "status": safety_status,
            "score": safety_score,
            "tone": _status_tone(safety_status),
            "bullets": {
                "重點": safety_reason,
                "風險": "若現金流轉弱，股價反彈也只能先當觀察。",
                "下一步": "補看負債比、庫存與資本支出變化。",
            },
        },
    ]


def _score_from_health(health: list[dict]) -> int:
    if not health:
        return 0
    scores = [_safe_float(item.get("score")) for item in health]
    scores = [score for score in scores if score is not None]
    return int(round(sum(scores) / len(scores))) if scores else 0


def _build_ai_analysis(report: dict) -> dict[str, Any]:
    overview = report.get("overview", {}) or {}
    financial = report.get("financial", {}) or {}
    revenue = report.get("revenue", {}) or {}
    health = build_financial_health_summary(report)
    score = _score_from_health(health)
    name = overview.get("stock_name") or overview.get("stock_id") or "此公司"
    industry = overview.get("industry") or "產業資料不足"
    revenue_status = revenue.get("status", "資料不足")
    financial_status = financial.get("status", "資料不足")

    highlights = [
        f"{name} 屬於 {industry}，適合先和同產業公司做橫向比較。",
        f"基本面狀態為 {financial_status}，月營收狀態為 {revenue_status}。",
        "第一版報告以本機資料與公開快取整理，資料不足處不推論。",
    ]
    if report.get("news"):
        highlights.append("近期新聞有直接關聯，建議先確認是否為基本面變化或短線題材。")
    if report.get("competitors") is not None and not report.get("competitors").empty:
        highlights.append("已找到同產業比較名單，可用來檢查相對位置。")

    short_risks = ["短線價格仍受大盤、量能與消息影響，不因研究分數直接追價。"]
    mid_risks = ["中期需確認營收 YoY / MoM 是否連續改善，避免單月數字誤判。"]
    long_risks = ["長期需補齊產業景氣、資本支出、現金流與競爭格局資料。"]
    if "轉弱" in str(revenue_status) or "承壓" in str(financial_status):
        short_risks.insert(0, "目前已有轉弱或承壓訊號，部位與停損應優先於題材。")

    conclusion = (
        f"{name} 的研究分數為 {score}/100。此分數只代表資料完整度與財務/成長結構的相對狀態，"
        "不能當成買賣指令；下一步應補看同產業比較、最新法說與個人持股風險。"
    )

    return {
        "company_summary": f"{name} 是 {overview.get('market', '市場資料不足')} {industry} 公司；本報告整合行情、基本面、營收、新聞與競爭對手資料，定位為研究參考。",
        "highlights": highlights[:5],
        "risks": {
            "短期": short_risks,
            "中期": mid_risks,
            "長期": long_risks,
        },
        "overall_score": score,
        "score_items": {
            "獲利": health[0].get("score") if len(health) > 0 else 0,
            "成長": health[1].get("score") if len(health) > 1 else 0,
            "安全": health[2].get("score") if len(health) > 2 else 0,
            "新聞": 65 if report.get("news") else 45,
            "競爭": 65 if report.get("competitors") is not None and not report.get("competitors").empty else 45,
        },
        "objective_conclusion": conclusion,
        "disclaimer": DISCLAIMER,
    }


def _build_foreign_report(query: str) -> dict[str, Any]:
    symbol = str(query or "").strip().upper()
    if not symbol:
        return {"ok": False, "message": "請輸入股票代號或公司名稱。"}
    if yf is None:
        return {"ok": False, "message": "目前缺少 yfinance，無法讀取國外股票基礎資料。"}
    try:
        ticker = yf.Ticker(symbol)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            info = ticker.get_info()
            history = ticker.history(period="1y", auto_adjust=False, raise_errors=False)
    except Exception as exc:
        return {"ok": False, "message": f"國外股票資料讀取失敗：{type(exc).__name__}"}
    if not isinstance(info, dict) or not info:
        return {"ok": False, "message": f"找不到 {symbol} 的基礎資料。"}

    price_df = _normalize_price_frame(history)
    price_df.attrs["source"] = "yfinance"
    price_df.attrs["source_status"] = f"yfinance {symbol}"
    price = _price_summary(price_df)
    overview = {
        "stock_id": symbol,
        "stock_name": info.get("longName") or info.get("shortName") or symbol,
        "market": info.get("exchange") or "海外市場",
        "exchange": info.get("exchange") or "資料暫時無法取得",
        "industry": info.get("industry") or info.get("sector") or "資料暫時無法取得",
        "market_cap": info.get("marketCap") or "",
        "current_price": price.get("current_price") or info.get("currentPrice") or info.get("regularMarketPrice") or "",
        "change": price.get("change"),
        "change_pct": price.get("change_pct"),
        "company_profile": info.get("longBusinessSummary") or "公司簡介暫時無法取得。",
        "latest_date": price.get("latest_date"),
        "updated_at": now_text(),
        "data_scope": "海外股票第一版僅提供 yfinance 基礎資料，不接入本機台股籌碼與月營收。",
    }
    financial = {
        "status": "海外基礎資料",
        "tone": "tone-accent",
        "eps_ttm": info.get("trailingEps") or "",
        "gross_margin_pct": (_safe_float(info.get("grossMargins")) or 0) * 100 if info.get("grossMargins") not in (None, "") else "",
        "operating_margin_pct": (_safe_float(info.get("operatingMargins")) or 0) * 100 if info.get("operatingMargins") not in (None, "") else "",
        "dividend_yield_pct": (_safe_float(info.get("dividendYield")) or 0) * 100 if info.get("dividendYield") not in (None, "") else "",
        "payout_ratio_pct": (_safe_float(info.get("payoutRatio")) or 0) * 100 if info.get("payoutRatio") not in (None, "") else "",
        "free_cashflow": info.get("freeCashflow") or "",
        "source": f"yfinance {symbol}",
        "source_status": "ok",
    }
    report = {
        "ok": True,
        "asset_type": "foreign_stock",
        "stock_id": symbol,
        "stock_name": overview["stock_name"],
        "overview": overview,
        "financial": financial,
        "revenue": {"status": "海外股票暫不支援月營收", "tone": "tone-muted", "message": "海外股票第一版不接台灣月營收資料。"},
        "charts": {"price": price_df, "revenue": pd.DataFrame()},
        "competitors": pd.DataFrame(),
        "news": [],
        "generated_at": now_text(),
        "disclaimer": DISCLAIMER,
    }
    report["financial_health"] = build_financial_health_summary(report)
    report["ai_analysis"] = _build_ai_analysis(report)
    return report


def build_stock_research_report(stock_query: str) -> dict:
    query = str(stock_query or "").strip()
    if not query:
        return {"ok": False, "message": "請輸入股票代號或公司名稱。"}

    stock = lookup_stock(query)
    if not stock:
        if _looks_foreign_symbol(query):
            return _build_foreign_report(query)
        return {"ok": False, "message": f"找不到「{query}」對應的股票，請改用股票代號或公司全名查詢。"}

    stock_id = normalize_stock_id(stock.get("stock_id", query))
    stock_name = stock.get("stock_name") or resolve_stock_name(stock_id, stock_id)
    market = stock.get("market", "") or "資料暫時無法取得"
    industry = stock.get("industry", "") or "資料暫時無法取得"

    price_df = fetch_stock_price(stock_id, period="1y", source="auto")
    price = _price_summary(price_df)
    financial = financial_summary_for_stock(stock_id)
    revenue = financial.get("revenue") or revenue_status_for_stock(stock_id)
    revenue_data = read_monthly_revenue(auto_refresh=False)
    revenue_chart = pd.DataFrame()
    if not revenue_data.empty:
        revenue_chart = revenue_data[revenue_data["stock_id"].astype(str) == stock_id].copy()

    competitors = build_competitor_comparison(stock_id, industry)
    news = _select_related_news(stock_id, stock_name)
    market_cap = _financial_metric_row(stock_id).get("market_cap", "")
    company_profile = (
        f"{stock_name} 為 {market} {industry} 類股；第一版以本機股價、月營收、財務快取與新聞快取整理公司輪廓。"
        "若公司簡介資料不足，請搭配公開說明書、法說會與公司官網確認。"
    )
    overview = {
        "stock_id": stock_id,
        "stock_name": stock_name,
        "market": market,
        "exchange": market,
        "industry": industry,
        "market_cap": market_cap,
        "current_price": price.get("current_price"),
        "change": price.get("change"),
        "change_pct": price.get("change_pct"),
        "company_profile": company_profile,
        "latest_date": price.get("latest_date"),
        "price_source": price.get("price_source"),
        "updated_at": now_text(),
        "data_scope": "台股資料優先使用本機快取與公開資料；缺漏欄位不硬編。",
    }
    report = {
        "ok": True,
        "asset_type": "tw_stock",
        "stock_id": stock_id,
        "stock_name": stock_name,
        "overview": overview,
        "financial": financial,
        "revenue": revenue,
        "charts": {"price": price_df, "revenue": revenue_chart},
        "competitors": competitors,
        "news": news,
        "generated_at": now_text(),
        "disclaimer": DISCLAIMER,
    }
    report["financial_health"] = build_financial_health_summary(report)
    report["ai_analysis"] = _build_ai_analysis(report)
    return report
