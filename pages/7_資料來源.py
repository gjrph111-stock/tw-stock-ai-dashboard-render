import streamlit as st

from modules.ui_components import apply_theme, render_record_card, render_top_nav, section_header


st.set_page_config(page_title="資料來源", layout="wide")
apply_theme()
render_top_nav("市場雷達")

st.title("資料來源已整併")
st.caption("資料來源比較已整併到市場雷達頁的「資料來源」分頁。研究輔助，不構成投資建議。")

section_header("新的使用位置", "避免同一份資料來源狀態散落在多個頁面。")
render_record_card(
    "資料來源比較",
    "已整併到市場雷達",
    {
        "新的頁面": "市場雷達",
        "新的分頁": "資料來源",
        "內容": "Shioaji、FinMind、yfinance、cache 的最新日期、狀態、快取時間與說明。",
    },
    badges=["已整併", "市場雷達"],
)

if st.button("前往市場雷達", type="primary", width="stretch"):
    st.switch_page("pages/6_市場雷達.py")
