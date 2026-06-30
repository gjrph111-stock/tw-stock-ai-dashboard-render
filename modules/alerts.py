import pandas as pd


def generate_alert(row) -> str:
    alerts = []
    technical_score = row.get("technical_score", 0) or 0
    risk_notes = str(row.get("risk_notes", ""))
    close = row.get("close")
    ma20 = row.get("ma20")
    recent_low = row.get("recent_low")

    if technical_score < 55:
        alerts.append("技術分低於 55，維持觀察")
    if "風險" in risk_notes:
        alerts.append("技術風險升高，注意波段轉弱")
    if close is not None and ma20 is not None and not pd.isna(close) and not pd.isna(ma20) and close < ma20:
        alerts.append("跌破 20MA，波段轉弱")
    if close is not None and recent_low is not None and not pd.isna(close) and not pd.isna(recent_low) and close < recent_low:
        alerts.append("跌破前低，觸發停損風險")
    return "、".join(dict.fromkeys(alerts)) if alerts else "無"
