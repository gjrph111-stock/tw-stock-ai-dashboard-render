import streamlit as st

from modules.news_fetcher import read_news_items, read_news_sources
from modules.ui_components import apply_theme, metric_card, render_hero, render_record_card, render_top_nav, section_header


st.set_page_config(page_title="操盤雷達", layout="wide")
apply_theme()
render_top_nav("操盤雷達")
render_hero(
    "操盤雷達已整合",
    "此頁保留舊網址相容；事件資訊目前只做中性排序，不做利多利空定論。",
    "Compatibility route",
)

sources = read_news_sources()
items = read_news_items()

section_header("目前狀態", "主要功能請使用上方「操盤雷達」。")
cols = st.columns(3)
with cols[0]:
    metric_card("新聞來源", str(len(sources)), "來源設定已移到操盤雷達", "tone-accent")
with cols[1]:
    metric_card("新聞候選", str(len(items)), "公開列表 / RSS metadata", "tone-accent")
with cols[2]:
    metric_card("評分狀態", "已停用", "新聞不參與總分與風險", "tone-muted")

render_record_card(
    "請改用操盤雷達",
    "上方導覽已只保留單一事件入口",
    {
        "主要入口": "點上方「操盤雷達」",
        "已整合內容": "更新事件、原始事件列表、可能股票、可能題材、來源設定",
        "已移除": "事件分、利多利空、受影響股票排行、新聞自動加入觀察名單",
        "保留原因": "避免舊網址或目前瀏覽器頁面失效",
    },
    badges=["操盤雷達", "舊網址相容"],
)
