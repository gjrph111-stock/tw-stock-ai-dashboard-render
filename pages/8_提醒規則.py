import streamlit as st

from modules.ui_components import apply_theme, render_record_card, render_top_nav, section_header


st.set_page_config(page_title="提醒規則", layout="wide")
apply_theme()
render_top_nav("持股管理")

st.title("提醒規則已整併")
st.caption("提醒規則已整併到持股管理頁，方便和實際持股風控一起檢查。研究輔助，不構成投資建議。")

section_header("新的使用位置", "提醒規則不再獨立成頁，避免和持股風控分散。")
render_record_card(
    "提醒規則中心",
    "已整併到持股管理",
    {
        "新的頁面": "持股管理",
        "新的區塊": "後台管理：提醒規則",
        "內容": "價格、買進區、停損、成交量放大與資料過期提醒。",
    },
    badges=["已整併", "持股管理"],
)

if st.button("前往持股管理", type="primary", width="stretch"):
    st.switch_page("pages/1_持股管理.py")
