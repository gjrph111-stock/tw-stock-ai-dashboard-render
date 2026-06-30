import pandas as pd


ANALYST_WEIGHTS = {
    "郭哲榮": 5,
    "謝晨彥": 8,
    "楊育華": 5,
    "王倚隆": 6,
    "廖佑璋": 8,
    "吳岳展": 8,
    "王韋閔": 8,
    "雷老闆": 8,
}

GROUPS = {
    "topic_score": {"郭哲榮", "楊育華"},
    "technical_structure_score": {"廖佑璋", "王韋閔"},
    "strategy_risk_score": {"謝晨彥", "王韋閔"},
    "research_teaching_score": {"王倚隆", "吳岳展"},
}


def normalize_analyst_name(name) -> str:
    clean = str(name).strip()
    if clean == "雷老闆":
        return "王韋閔"
    return clean


def view_to_score(view, weight: float) -> float:
    clean_view = str(view).strip().lower()
    if clean_view == "bullish":
        return weight
    if clean_view == "neutral":
        return weight * 0.3
    if clean_view == "bearish":
        return -weight
    return 0


def calculate_analyst_score(df: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "stock_id",
        "stock_name",
        "mentioned_analysts",
        "themes",
        "bullish_count",
        "neutral_count",
        "bearish_count",
        "analyst_score",
        "topic_score",
        "technical_structure_score",
        "strategy_risk_score",
        "research_teaching_score",
        "risk_notes",
    ]
    if df is None or df.empty:
        return pd.DataFrame(columns=columns)

    data = df.copy()
    for required in ["stock_id", "stock_name", "analyst", "view", "theme"]:
        if required not in data.columns:
            data[required] = ""

    data["stock_id"] = data["stock_id"].astype(str).str.strip()
    data["normalized_analyst"] = data["analyst"].apply(normalize_analyst_name)
    data["view"] = data["view"].astype(str).str.lower().str.strip()

    rows = []
    for stock_id, group in data.groupby("stock_id", dropna=False):
        stock_name = str(group["stock_name"].dropna().iloc[-1]) if not group["stock_name"].dropna().empty else ""
        analysts = sorted(set(group["normalized_analyst"].dropna().astype(str)))
        themes = sorted(set(group["theme"].dropna().astype(str)))
        bullish_count = int((group["view"] == "bullish").sum())
        neutral_count = int((group["view"] == "neutral").sum())
        bearish_count = int((group["view"] == "bearish").sum())
        score = 0.0
        group_scores = {key: 0.0 for key in GROUPS}

        # 同一位分析師可重複留存原始紀錄，但分數依每筆觀點加權。
        for _, item in group.iterrows():
            analyst = item["normalized_analyst"]
            weight = ANALYST_WEIGHTS.get(analyst, 0)
            item_score = view_to_score(item.get("view"), weight)
            score += item_score
            for group_name, members in GROUPS.items():
                if analyst in members:
                    group_scores[group_name] += item_score

        if len(analysts) >= 2:
            score += 5
        if bullish_count >= 3:
            score += 10

        risk_notes = []
        if bearish_count > 0:
            risk_notes.append("有分析師偏空")
        original_bearish_names = set(group.loc[group["view"] == "bearish", "analyst"].astype(str))
        normalized_bearish_names = set(group.loc[group["view"] == "bearish", "normalized_analyst"].astype(str))
        if "雷老闆" in original_bearish_names or "王韋閔" in normalized_bearish_names:
            risk_notes.append("雷老闆偏空，注意波段轉弱")

        rows.append(
            {
                "stock_id": stock_id,
                "stock_name": stock_name,
                "mentioned_analysts": "、".join(analysts),
                "themes": "、".join([theme for theme in themes if theme]),
                "bullish_count": bullish_count,
                "neutral_count": neutral_count,
                "bearish_count": bearish_count,
                "analyst_score": round(score, 2),
                "topic_score": round(group_scores["topic_score"], 2),
                "technical_structure_score": round(group_scores["technical_structure_score"], 2),
                "strategy_risk_score": round(group_scores["strategy_risk_score"], 2),
                "research_teaching_score": round(group_scores["research_teaching_score"], 2),
                "risk_notes": "、".join(risk_notes) if risk_notes else "無",
            }
        )

    return pd.DataFrame(rows, columns=columns)
