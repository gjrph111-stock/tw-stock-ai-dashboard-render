from __future__ import annotations

from typing import Any

import pandas as pd


def _num(value: Any) -> float | None:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return None
    return float(number)


def _pct(value: Any, default: float) -> float:
    number = _num(value)
    if number is None:
        return default
    return number / 100 if abs(number) > 1 else number


def _fmt_price(value: float | None) -> str:
    if value is None:
        return "資料不足"
    return f"{value:,.2f}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "資料不足"
    return f"{value:+.2f}%"


def _dcf_value(eps: float, growth_1_5: float, growth_6_10: float, discount: float, terminal_growth: float) -> float:
    present_value = 0.0
    projected_eps = eps
    for year in range(1, 11):
        projected_eps *= 1 + (growth_1_5 if year <= 5 else growth_6_10)
        present_value += projected_eps / ((1 + discount) ** year)
    terminal_value = projected_eps * (1 + terminal_growth) / (discount - terminal_growth)
    return present_value + terminal_value / ((1 + discount) ** 10)


def _status_from_upside(upside_pct: float) -> tuple[str, str]:
    if upside_pct >= 25:
        return "估值偏低", "tone-up"
    if upside_pct >= 5:
        return "接近合理偏低", "tone-accent"
    if upside_pct <= -20:
        return "估值偏高", "tone-warn"
    return "接近合理", "tone-accent"


def calculate_dcf_valuation(
    current_price: Any,
    eps_ttm: Any,
    growth_1_5_pct: Any = 8.0,
    growth_6_10_pct: Any = 3.0,
    discount_rate_pct: Any = 10.0,
    terminal_growth_pct: Any = 2.0,
    operating_margin_pct: Any = None,
    free_cashflow: Any = None,
    source_updated_at: Any = "",
    price_date: Any = "",
    price_source: Any = "",
    eps_source: Any = "",
    source_status: Any = "",
) -> dict[str, Any]:
    """二階段 EPS DCF 估值，僅供研究輔助，不作為買賣建議。"""
    price = _num(current_price)
    eps = _num(eps_ttm)
    operating_margin = _num(operating_margin_pct)
    cashflow = _num(free_cashflow)
    growth_1_5 = _pct(growth_1_5_pct, 0.08)
    growth_6_10 = _pct(growth_6_10_pct, 0.03)
    discount = _pct(discount_rate_pct, 0.10)
    terminal_growth = _pct(terminal_growth_pct, 0.02)

    assumptions = {
        "1-5 年 EPS 成長率": f"{growth_1_5 * 100:.1f}%",
        "6-10 年 EPS 成長率": f"{growth_6_10 * 100:.1f}%",
        "折現率": f"{discount * 100:.1f}%",
        "永續成長率": f"{terminal_growth * 100:.1f}%",
    }
    data_meta = {
        "price_date": str(price_date or "資料不足"),
        "price_source": str(price_source or "資料不足"),
        "eps_updated_at": str(source_updated_at or "資料不足"),
        "eps_source": str(eps_source or "資料不足"),
        "source_status": str(source_status or "資料不足"),
    }
    if price is None or price <= 0:
        return {
            "status": "資料不足",
            "tone": "tone-warn",
            "fair_value": None,
            "fair_value_text": "資料不足",
            "upside_pct": None,
            "upside_text": "資料不足",
            "scenarios": [],
            "data_meta": data_meta,
            "message": "缺少有效現價，無法估算合理價。",
            "assumptions": assumptions,
            "risk_note": "估值只作研究排序，不能取代技術、籌碼與風控。",
        }
    if eps is None or eps <= 0:
        return {
            "status": "EPS 不適用",
            "tone": "tone-warn",
            "fair_value": None,
            "fair_value_text": "資料不足",
            "upside_pct": None,
            "upside_text": "資料不足",
            "scenarios": [],
            "data_meta": data_meta,
            "message": "EPS 為空或小於等於 0，暫不使用 DCF 推估。",
            "assumptions": assumptions,
            "risk_note": "虧損或 EPS 不穩定公司不適合用簡化 EPS DCF 直接判斷。",
        }
    quality_notes = []
    if operating_margin is not None and operating_margin < 0:
        quality_notes.append(f"營益率 {operating_margin:.2f}% 為負")
    if cashflow is not None and cashflow < 0:
        quality_notes.append("自由現金流為負")
    if quality_notes:
        return {
            "status": "DCF 不適用",
            "tone": "tone-warn",
            "fair_value": None,
            "fair_value_text": "僅能觀察",
            "upside_pct": None,
            "upside_text": "不適用",
            "scenarios": [],
            "data_meta": data_meta,
            "message": "財報品質不足，" + "、".join(quality_notes) + "，不使用簡化 DCF 當主要估值結論。",
            "assumptions": assumptions,
            "risk_note": "循環股、虧損轉折股或現金流偏弱公司，DCF 容易失真；本區僅作風險提示，不構成投資建議。",
        }
    if discount <= terminal_growth:
        return {
            "status": "參數異常",
            "tone": "tone-warn",
            "fair_value": None,
            "fair_value_text": "資料不足",
            "upside_pct": None,
            "upside_text": "資料不足",
            "scenarios": [],
            "data_meta": data_meta,
            "message": "折現率必須大於永續成長率。",
            "assumptions": assumptions,
            "risk_note": "請調高折現率或降低永續成長率後再估算。",
        }

    scenario_inputs = [
        ("保守", max(growth_1_5 - 0.03, -0.05), max(growth_6_10 - 0.02, -0.03), discount + 0.02, max(terminal_growth - 0.01, 0.0)),
        ("基準", growth_1_5, growth_6_10, discount, terminal_growth),
        ("樂觀", growth_1_5 + 0.03, growth_6_10 + 0.02, max(discount - 0.01, terminal_growth + 0.01), terminal_growth + 0.005),
    ]
    scenarios = []
    for name, g1, g2, dr, tg in scenario_inputs:
        value = _dcf_value(eps, g1, g2, dr, tg)
        upside = (value - price) / price * 100
        scenarios.append(
            {
                "name": name,
                "fair_value": round(value, 2),
                "fair_value_text": _fmt_price(value),
                "upside_pct": round(upside, 2),
                "upside_text": _fmt_pct(upside),
                "growth_1_5": f"{g1 * 100:.1f}%",
                "growth_6_10": f"{g2 * 100:.1f}%",
                "discount": f"{dr * 100:.1f}%",
                "terminal_growth": f"{tg * 100:.1f}%",
            }
        )
    base = next(item for item in scenarios if item["name"] == "基準")
    fair_value = float(base["fair_value"])
    upside_pct = (fair_value - price) / price * 100
    status, tone = _status_from_upside(upside_pct)

    return {
        "status": status,
        "tone": tone,
        "fair_value": round(fair_value, 2),
        "fair_value_text": _fmt_price(fair_value),
        "upside_pct": round(upside_pct, 2),
        "upside_text": f"{upside_pct:+.2f}%",
        "scenarios": scenarios,
        "data_meta": data_meta,
        "message": f"基準情境以 EPS {eps:.2f} 與二階段成長假設估算，合理價約 {_fmt_price(fair_value)}。",
        "assumptions": assumptions,
        "risk_note": "DCF 對成長率、折現率與 EPS 穩定度很敏感，只能當估值輔助，不構成投資建議。",
    }
