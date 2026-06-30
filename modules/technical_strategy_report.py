from __future__ import annotations

from typing import Any

import pandas as pd

from modules.chip_data import chip_bias


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or pd.isna(value):
            return default
        return float(value)
    except Exception:
        return default


def _fmt(value: Any, digits: int = 2, default: str = "資料不足") -> str:
    try:
        if value is None or pd.isna(value):
            return default
        return f"{float(value):,.{digits}f}"
    except Exception:
        text = str(value or "").strip()
        return text if text else default


def _text(value: Any, default: str = "資料不足") -> str:
    text = str(value or "").strip()
    return text if text else default


def _tone(status: str) -> str:
    if any(word in status for word in ["偏多", "轉強", "支撐", "突破", "上漲"]):
        return "tone-accent"
    if any(word in status for word in ["偏空", "轉弱", "風險", "跌破", "壓力", "過熱"]):
        return "tone-warn"
    return "tone-muted"


def _latest_news(stock_id: str, news_radar: pd.DataFrame | None) -> dict[str, Any]:
    if news_radar is None or news_radar.empty or "stock_id" not in news_radar.columns:
        return {}
    matched = news_radar[news_radar["stock_id"].astype(str).str.strip() == str(stock_id).strip()]
    if matched.empty:
        return {}
    return matched.iloc[0].to_dict()


def _trade_summary(stock_id: str, trades: pd.DataFrame | None) -> str:
    if trades is None or trades.empty or "stock_id" not in trades.columns:
        return "沒有交易紀錄"
    matched = trades[trades["stock_id"].astype(str).str.strip() == str(stock_id).strip()]
    if matched.empty:
        return "沒有交易紀錄"
    buy_count = int((matched.get("side", pd.Series(dtype=str)).astype(str) == "買進").sum())
    sell_count = int((matched.get("side", pd.Series(dtype=str)).astype(str) == "賣出").sum())
    return f"{len(matched)} 筆交易，買進 {buy_count} 筆、賣出 {sell_count} 筆"


def _card(title: str, status: str, conclusion: str, evidence: str, risk: str, next_step: str, score: str = "") -> dict[str, Any]:
    return {
        "title": title,
        "status": status,
        "conclusion": conclusion,
        "evidence": evidence,
        "risk": risk,
        "next_step": next_step,
        "score": score,
        "tone": _tone(status),
    }


def generate_technical_strategy_cards(
    stock_id: str,
    stock_name: str,
    indicator_df: pd.DataFrame,
    result: dict[str, Any],
    chip: dict[str, Any] | None = None,
    news_radar: pd.DataFrame | None = None,
    trades: pd.DataFrame | None = None,
) -> list[dict[str, Any]]:
    if indicator_df is None or indicator_df.empty:
        return [
            _card(
                "技術策略資料",
                "資料不足",
                "目前沒有足夠股價資料可分析。",
                "技術策略需要 OHLCV 價格與成交量資料。",
                "資料不足時不產生任何買賣判斷。",
                "請確認股票代號或稍後重新抓取資料。",
            )
        ]

    latest = indicator_df.iloc[-1]
    previous = indicator_df.iloc[-2] if len(indicator_df) > 1 else latest
    close = _num(latest.get("close"))
    technical_score = _num(result.get("technical_score"))
    risk_notes = _text(result.get("risk_notes"), "無")
    alert = _text(result.get("alert"), "無")
    chip_text = chip_bias(chip) if chip and chip.get("status") == "ok" else "籌碼資料不足"
    trade_text = _trade_summary(stock_id, trades)

    ma5 = _num(latest.get("ma5"))
    ma20 = _num(latest.get("ma20"))
    ma60 = _num(latest.get("ma60"))
    ema12 = _num(latest.get("ema12"))
    ema26 = _num(latest.get("ema26"))
    ema50 = _num(latest.get("ema50"))
    ema200 = _num(latest.get("ema200"))
    trend_status = "趨勢偏多" if close > ma20 > ma60 and ema12 >= ema26 else "趨勢偏空" if close < ma20 and ema12 < ema26 else "趨勢整理"
    trend_conclusion = (
        "價格站上中期均線，短線均線排列偏正向，可列入趨勢觀察。"
        if trend_status == "趨勢偏多"
        else "價格跌破中期均線或短期 EMA 轉弱，先以反彈看待。"
        if trend_status == "趨勢偏空"
        else "均線尚未形成明確排列，適合等待突破或回測確認。"
    )

    rsi = _num(latest.get("rsi"), 50)
    macd = _num(latest.get("macd"))
    macd_signal = _num(latest.get("macd_signal"))
    macd_hist = _num(latest.get("macd_hist"))
    kdj_k = _num(latest.get("kdj_k"))
    kdj_d = _num(latest.get("kdj_d"))
    stoch_k = _num(latest.get("stoch_k"))
    momentum_status = "動能偏多" if rsi >= 55 and macd >= macd_signal and kdj_k >= kdj_d else "動能過熱" if rsi >= 70 or stoch_k >= 80 else "動能偏空" if rsi < 45 and macd < macd_signal else "動能中性"
    momentum_conclusion = (
        "RSI、MACD 與 KDJ 大致同向，短線動能較有延續性。"
        if momentum_status == "動能偏多"
        else "RSI 或 Stochastic 已接近高檔，追價前要等拉回或量價確認。"
        if momentum_status == "動能過熱"
        else "動能指標偏弱，反彈若無量容易失敗。"
        if momentum_status == "動能偏空"
        else "動能尚未同步，單一指標訊號不宜獨立使用。"
    )

    bb_width = _num(latest.get("bb_width"))
    bb_position = _num(latest.get("bb_position"), 50)
    std20 = _num(latest.get("std20"))
    prev_bb_width = _num(previous.get("bb_width"))
    volatility_status = "波動擴張" if bb_width > prev_bb_width * 1.12 and bb_width > 0 else "波動壓縮" if bb_width < prev_bb_width * 0.88 else "波動穩定"
    volatility_conclusion = (
        "布林通道寬度擴大，代表價格波動正在放大，要避免用過近停損。"
        if volatility_status == "波動擴張"
        else "布林通道壓縮，後續若放量突破，容易出現方向選擇。"
        if volatility_status == "波動壓縮"
        else "目前波動沒有明顯擴張，區間操作要更重視支撐壓力。"
    )

    support = _num(latest.get("support"))
    resistance = _num(latest.get("resistance"))
    fib_38 = _num(latest.get("fib_38_2"))
    fib_50 = _num(latest.get("fib_50_0"))
    fib_61 = _num(latest.get("fib_61_8"))
    support_status = "接近壓力" if resistance and close >= resistance * 0.98 else "接近支撐" if support and close <= support * 1.03 else "區間中段"
    support_conclusion = (
        "價格接近近期壓力，不適合只因題材追高。"
        if support_status == "接近壓力"
        else "價格接近支撐區，需觀察是否出現止跌 K 線與量縮。"
        if support_status == "接近支撐"
        else "價格位於區間中段，風報比不如靠近支撐或突破壓力時明確。"
    )

    adx = _num(latest.get("adx"))
    plus_di = _num(latest.get("plus_di"))
    minus_di = _num(latest.get("minus_di"))
    strength_status = "多方趨勢強" if adx >= 25 and plus_di > minus_di else "空方趨勢強" if adx >= 25 and minus_di > plus_di else "趨勢不明"
    strength_conclusion = (
        "ADX 高於 25 且 +DI 大於 -DI，多方趨勢強度較明確。"
        if strength_status == "多方趨勢強"
        else "ADX 高於 25 且 -DI 大於 +DI，空方趨勢強度較明確。"
        if strength_status == "空方趨勢強"
        else "ADX 未顯示明確趨勢，震盪盤容易出現假突破。"
    )

    candle_type = _text(latest.get("candle_type"))
    volume_status = _text(latest.get("volume_status"))
    price_volume_status = _text(latest.get("price_volume_status"))
    candle_status = "量價轉強" if price_volume_status == "放量上漲" and close > resistance * 0.98 else "量價轉弱" if price_volume_status == "放量下跌" or close < support else "K線觀察"
    candle_conclusion = (
        "出現放量上漲且接近突破條件，後續要看能否站穩壓力之上。"
        if candle_status == "量價轉強"
        else "放量下跌或跌破支撐時，優先檢查停損，不用急著猜底。"
        if candle_status == "量價轉弱"
        else "K 線與量能尚未給出明確方向，需搭配均線與支撐壓力判斷。"
    )

    conservative = technical_score < 55 or any(word in f"{risk_notes} {alert}" for word in ["停損", "跌破", "轉弱"]) or strength_status == "空方趨勢強"
    summary_status = "保守觀察" if conservative else "可列入觀察"
    summary_conclusion = (
        "目前風險訊號優先，技術分或趨勢強度不足，不把反彈當成買進訊號。"
        if conservative
        else "技術條件尚可，但仍需等價格接近買點區、突破站穩或回測不破。"
    )

    return [
        _card(
            "趨勢判讀",
            trend_status,
            trend_conclusion,
            f"收盤 {_fmt(close)}；MA5 {_fmt(ma5)}、MA20 {_fmt(ma20)}、MA60 {_fmt(ma60)}；EMA12 {_fmt(ema12)}、EMA26 {_fmt(ema26)}、EMA50 {_fmt(ema50)}、EMA200 {_fmt(ema200)}。",
            "均線是落後指標，盤整盤容易頻繁翻多翻空。",
            "觀察收盤是否連續站穩 MA20，且 EMA12 是否持續高於 EMA26。",
            _fmt(technical_score, 0),
        ),
        _card(
            "動能判讀",
            momentum_status,
            momentum_conclusion,
            f"RSI {_fmt(rsi)}；MACD {_fmt(macd)} / Signal {_fmt(macd_signal)} / Hist {_fmt(macd_hist)}；KDJ K {_fmt(kdj_k)}、D {_fmt(kdj_d)}；Stochastic K {_fmt(stoch_k)}。",
            "震盪盤中動能指標容易鈍化，不能只看單一交叉。",
            "若動能偏多但價格接近壓力，等待拉回不破或突破後回測。",
        ),
        _card(
            "波動判讀",
            volatility_status,
            volatility_conclusion,
            f"布林上緣 {_fmt(latest.get('bb_high'))}、中線 {_fmt(latest.get('bb_mid'))}、下緣 {_fmt(latest.get('bb_low'))}；Band width {_fmt(bb_width)}%；位置 {_fmt(bb_position)}%；20 日標準差 {_fmt(std20)}。",
            "波動擴張代表風險與機會同時放大，停損過近容易被洗掉。",
            "波動壓縮後，等待放量方向；波動擴張時，先控制部位大小。",
        ),
        _card(
            "支撐壓力",
            support_status,
            support_conclusion,
            f"支撐 {_fmt(support)}、壓力 {_fmt(resistance)}；Fibonacci 38.2% {_fmt(fib_38)}、50% {_fmt(fib_50)}、61.8% {_fmt(fib_61)}；穩健買點 {_text(result.get('stable_zone'))}。",
            "靠近壓力追價，風報比通常較差；跌破支撐要先看停損。",
            f"短線停損 {_text(result.get('short_stop'))}；波段停損 {_text(result.get('swing_stop'))}；最終停損 {_text(result.get('hard_stop'))}。",
        ),
        _card(
            "趨勢強度",
            strength_status,
            strength_conclusion,
            f"ADX {_fmt(adx)}；+DI {_fmt(plus_di)}；-DI {_fmt(minus_di)}；一目均衡表轉換線 {_fmt(latest.get('ichimoku_tenkan'))}、基準線 {_fmt(latest.get('ichimoku_kijun'))}。",
            "ADX 只說明趨勢強度，不代表方向一定有利；方向需看 +DI / -DI 與價格位置。",
            "ADX 低於 25 時降低突破訊號信任度；ADX 高且 -DI 領先時優先控風險。",
        ),
        _card(
            "K 線與量價",
            candle_status,
            candle_conclusion,
            f"K 線型態：{candle_type}；量能：{volume_status}；量價狀態：{price_volume_status}；20 日量比 {_fmt(latest.get('volume_ratio20'))}。",
            "單日 K 線不能獨立判斷趨勢，必須搭配位置、成交量與均線。",
            "若出現上影壓力或放量下跌，隔日需觀察是否失守前低或 MA20。",
        ),
        _card(
            "綜合交易說明",
            summary_status,
            summary_conclusion,
            f"技術分 {_fmt(technical_score, 0)}；風險：{risk_notes}；提醒：{alert}；籌碼：{chip_text}；交易紀錄：{trade_text}。",
            "籌碼與交易紀錄只作輔助，不能覆蓋停損與技術轉弱訊號。",
            "下一步以買點區、支撐不破、突破站穩、停損價位四件事做決策檢查。",
            _fmt(technical_score, 0),
        ),
    ]
