from __future__ import annotations

from typing import Any


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def build_local_daily_report_cards(
    holdings_rows: list[dict[str, Any]],
    trade_summary: dict[str, Any],
    revenue_summary: list[dict[str, Any]],
    realtime_rows: list[dict[str, Any]],
    data_health: dict[str, Any] | None = None,
    watchlist_rows: list[dict[str, Any]] | None = None,
    trade_diagnosis: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if not holdings_rows:
        return [
            {
                "title": "AI 日報",
                "status": "資料不足",
                "fields": {"結論": "目前沒有持股資料。", "下一步": "先同步永豐庫存或匯入交易紀錄。"},
            }
        ]

    risks = [row for row in holdings_rows if any(word in str(row.get("risk_notes", "")) for word in ["停損", "跌破", "偏空"])]
    winners = sorted(holdings_rows, key=lambda row: _num(row.get("profit_loss")), reverse=True)[:3]
    revenue_map = {str(row.get("stock_id")): row for row in revenue_summary or []}
    realtime_risks = [row for row in realtime_rows or [] if any(word in str(row.get("intraday_status", "")) for word in ["🚨", "⚠️"])]
    weak_revenue = [row for row in holdings_rows if revenue_map.get(str(row.get("stock_id")), {}).get("status") == "營收轉弱"]
    strong_revenue = [row for row in holdings_rows if revenue_map.get(str(row.get("stock_id")), {}).get("status") == "營收轉強"]
    priority_watch = sorted(watchlist_rows or [], key=lambda row: _num(row.get("rank_score", row.get("total_score", 0))), reverse=True)[:5]
    first_trade_problem = ""
    for card in trade_diagnosis or []:
        fields = card.get("fields", {})
        if fields.get("主要問題"):
            first_trade_problem = fields.get("主要問題")
            break
        if fields.get("最常犯錯"):
            first_trade_problem = fields.get("最常犯錯")
            break
    health_status = (data_health or {}).get("status", "資料不足")

    next_actions = []
    if risks:
        next_actions.append("先處理跌破或停損風險持股，不因短線反彈加碼。")
    if realtime_risks:
        next_actions.append("盤中若量價轉弱或接近停損，先減少風險曝險。")
    if _num(trade_summary.get("win_rate")) < 50 and trade_summary.get("valid_count", 0):
        next_actions.append("交易勝率低於 50%，下一筆交易必須等技術與量價同時確認。")
    if not next_actions:
        next_actions.append("維持持股檢查，強勢股用移動停利，弱勢股不攤平。")

    return [
        {
            "title": "今日持股總結",
            "status": "可用",
            "fields": {
                "持股檔數": len(holdings_rows),
                "風險持股": len(risks),
                "盤中風險": len(realtime_risks),
                "資料健康": health_status,
                "結論": "風控優先；技術、月營收與交易紀律只做輔助，不自動產生買進訊號。",
            },
        },
        {
            "title": "持股優點",
            "status": "續抱候選" if winners else "資料不足",
            "fields": {
                "損益較佳": "、".join(f"{row.get('stock_id')} {row.get('stock_name')}" for row in winners) or "資料不足",
                "營收轉強": "、".join(f"{row.get('stock_id')} {row.get('stock_name')}" for row in strong_revenue) or "資料不足",
                "判讀": "有成本優勢或基本面輔助的持股，可用移動停利續抱。",
            },
        },
        {
            "title": "持股缺點",
            "status": "需檢查" if risks or weak_revenue else "尚可",
            "fields": {
                "停損風險": "、".join(f"{row.get('stock_id')} {row.get('stock_name')}" for row in risks) or "未偵測",
                "營收轉弱": "、".join(f"{row.get('stock_id')} {row.get('stock_name')}" for row in weak_revenue) or "未偵測",
                "判讀": "弱勢持股先看停損與部位大小，不把短線套牢變長抱。",
            },
        },
        {
            "title": "明日觀察名單",
            "status": "可追蹤" if priority_watch else "資料不足",
            "fields": {
                "前三名": "、".join(f"{row.get('stock_id')} {row.get('stock_name')}" for row in priority_watch[:3]) or "資料不足",
                "排序依據": "技術分、月營收、籌碼、買點距離、停損距離與過熱風險。",
                "進場原則": "只等回測與量價確認，不因新聞或題材直接追價。",
            },
        },
        {
            "title": "交易紀律提醒",
            "status": "需改善" if _num(trade_summary.get("win_rate")) < 50 and trade_summary.get("valid_count", 0) else "持續追蹤",
            "fields": {
                "勝率": f"{_num(trade_summary.get('win_rate')):.1f}%",
                "盈虧比": f"{_num(trade_summary.get('profit_loss_ratio')):.2f}",
                "主要問題": first_trade_problem or "尚未累積明確問題",
                "下次規則": "買進前先確認技術分、停損距離、是否追高與單檔曝險。",
            },
        },
        {
            "title": "明日行動清單",
            "status": "必看",
            "fields": {
                "第一步": next_actions[0],
                "第二步": next_actions[1] if len(next_actions) > 1 else "觀察大盤量能與三大法人是否延續。",
                "第三步": next_actions[2] if len(next_actions) > 2 else "觀察名單只等回測確認，不直接追價。",
            },
        },
    ]
