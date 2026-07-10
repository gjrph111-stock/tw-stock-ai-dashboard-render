import streamlit as st

from modules.ui_components import apply_theme, render_record_card, render_top_nav, section_header


st.set_page_config(page_title="交易檢討", layout="wide")
apply_theme()
render_top_nav("持股管理")

st.title("交易檢討已整併")
st.caption("交易檢討已整併到持股管理頁，和交易紀錄、勝率與持股風控一起看。研究輔助，不構成投資建議。")

section_header("新的使用位置", "交易檢討不再獨立成頁，避免和交易維護分散。")
render_record_card(
    "交易檢討中心",
    "已整併到持股管理",
    {
        "新的頁面": "持股管理",
        "新的區塊": "後台管理：交易檢討",
        "內容": "勝率、盈虧比、常見錯誤、下一步與交易紀錄預覽。",
    },
    badges=["已整併", "持股管理"],
)

if st.button("前往持股管理", type="primary", width="stretch"):
    st.switch_page("pages/1_持股管理.py")
