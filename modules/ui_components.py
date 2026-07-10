import html
from urllib.parse import quote
from typing import Any, Iterable

import pandas as pd
import plotly.graph_objects as go
import streamlit as st


def apply_theme() -> None:
    st.markdown(
        """
<style>
:root {
  --bg: #f8fafc;
  --panel: #ffffff;
  --panel-2: #eef6ff;
  --panel-3: #ecfdf5;
  --line: rgba(148, 163, 184, 0.28);
  --line-strong: rgba(14, 165, 233, 0.38);
  --text: #0f172a;
  --muted: #475569;
  --muted-2: #64748b;
  --accent: #2563eb;
  --accent-2: #0f766e;
  --up: #e11d48;
  --down: #059669;
  --warn: #f59e0b;
  --glow: rgba(14, 165, 233, 0.14);
}

[data-testid="stAppViewContainer"] {
  background:
    radial-gradient(circle at top left, rgba(59, 130, 246, 0.10), transparent 28rem),
    radial-gradient(circle at top right, rgba(20, 184, 166, 0.10), transparent 28rem),
    linear-gradient(180deg, #f8fafc 0%, #ffffff 48%, #f8fafc 100%),
    var(--bg);
  color: var(--text);
}

[data-testid="stSidebar"] {
  display: none;
}

[data-testid="collapsedControl"],
[data-testid="stSidebarNav"],
[data-testid="stSidebarContent"],
[data-testid="stToolbar"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
.stDeployButton,
#MainMenu,
footer {
  display: none !important;
}

[data-testid="stHeader"] { background: rgba(255, 255, 255, 0.48); height: 0; }
.block-container { max-width: 1540px; padding-top: 0.65rem; padding-bottom: 3rem; }
h1, h2, h3, h4, p, label, span, div { color: var(--text); }
.stMarkdown, .stCaption, [data-testid="stCaptionContainer"], [data-testid="stMarkdownContainer"] {
  color: var(--text) !important;
}

.si-topnav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  margin-bottom: 0.7rem;
  padding: 0.74rem 0.95rem;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 14px 36px rgba(15, 23, 42, 0.08);
  position: sticky;
  top: 0.25rem;
  z-index: 50;
}
.si-brand { display: flex; align-items: center; gap: 0.7rem; font-weight: 800; }
.si-logo {
  width: 2.35rem;
  height: 2.35rem;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  color: #ffffff;
  font-weight: 900;
}
.si-navlinks { display: flex; flex-wrap: wrap; gap: 0.2rem; align-items: center; }
.si-navpill {
  padding: 0.48rem 0.72rem;
  border: 1px solid transparent;
  border-radius: 9px;
  color: var(--muted);
  font-size: 0.86rem;
  text-decoration: none !important;
  display: inline-flex;
  align-items: center;
  min-height: 2.1rem;
}
.si-navpill:hover { background: rgba(37, 99, 235, 0.08); color: var(--text); }
.si-navpill.active { color: #1d4ed8; background: rgba(219, 234, 254, 0.92); border-color: rgba(37, 99, 235, 0.24); font-weight: 800; }
.si-navbutton-spacer { height: 0.15rem; }

.si-searchbar {
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  gap: 0.6rem;
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 0.72rem 0.85rem;
  background: rgba(255, 255, 255, 0.92);
}
.si-searchbar .hint { color: var(--muted); font-size: 0.86rem; }
.si-kbd {
  border: 1px solid var(--line);
  border-radius: 7px;
  padding: 0.12rem 0.38rem;
  color: var(--muted);
  font-size: 0.75rem;
}

.si-ticker {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 0.55rem;
  margin: 0.7rem 0 1rem;
}
.si-ticker-item {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 0.7rem 0.78rem;
  background: rgba(255, 255, 255, 0.88);
}
.si-ticker-name { color: var(--muted); font-size: 0.78rem; }
.si-ticker-value { font-weight: 900; margin-top: 0.2rem; font-size: 1.06rem; }
.si-ticker-delta { margin-top: 0.1rem; font-size: 0.78rem; }

.si-hero {
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 1.15rem;
  background:
    linear-gradient(135deg, rgba(255, 255, 255, 0.98), rgba(239, 246, 255, 0.86)),
    radial-gradient(circle at top right, rgba(20, 184, 166, 0.12), transparent 18rem);
  box-shadow: 0 22px 46px rgba(15, 23, 42, 0.08);
  margin-bottom: 1rem;
}
.si-eyebrow { color: var(--accent); font-size: 0.82rem; font-weight: 800; letter-spacing: 0; margin-bottom: 0.35rem; }
.si-title { font-size: 1.85rem; line-height: 1.15; font-weight: 900; margin: 0; }
.si-subtitle { color: var(--muted); margin-top: 0.55rem; max-width: 860px; }

.si-section-title {
  display: flex;
  align-items: end;
  justify-content: space-between;
  gap: 1rem;
  margin: 1.35rem 0 0.65rem;
}
.si-section-title h2 { margin: 0; font-size: 1.12rem; color: #0f172a !important; }
.si-section-title p { margin: 0.2rem 0 0; color: #475569 !important; font-size: 0.9rem; }
.si-action { color: var(--accent); font-size: 0.86rem; }

.si-card, .si-metric, .si-rank, .si-note, .si-market-card, .si-kpi-card, .si-record, .si-bullet-card, .si-action-card {
  border: 1px solid var(--line);
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.98), rgba(248, 250, 252, 0.96)),
    linear-gradient(135deg, rgba(37, 99, 235, 0.05), transparent 45%);
  border-radius: 12px;
  padding: 1rem;
  box-shadow: 0 16px 34px rgba(15, 23, 42, 0.07), inset 0 1px 0 rgba(255, 255, 255, 0.82);
  backdrop-filter: blur(10px);
}
.si-card:hover, .si-record:hover, .si-rank:hover, .si-bullet-card:hover, .si-action-card:hover {
  border-color: var(--line-strong);
  box-shadow: 0 18px 40px rgba(15, 23, 42, 0.10), 0 0 0 1px rgba(14, 165, 233, 0.08);
}
.si-metric { min-height: 7.1rem; }
.si-kpi-card, .si-market-card {
  min-height: 8.65rem;
  display: grid;
  grid-template-rows: auto 1fr auto;
  gap: 0.52rem;
  border-color: rgba(148, 163, 184, 0.22);
  background:
    linear-gradient(110deg, rgba(255, 255, 255, 0.98), rgba(239, 246, 255, 0.82) 58%, rgba(236, 253, 245, 0.68)),
    var(--panel);
  box-shadow: 0 14px 30px rgba(15, 23, 42, 0.07), inset 0 1px 0 rgba(255, 255, 255, 0.90);
}
.si-kpi-card.tone-up, .si-market-card.tone-up {
  background:
    linear-gradient(110deg, rgba(255, 255, 255, 0.98), rgba(255, 241, 242, 0.72) 58%, rgba(254, 242, 242, 0.66)),
    var(--panel);
}
.si-kpi-card.tone-down, .si-market-card.tone-down {
  background:
    linear-gradient(110deg, rgba(255, 255, 255, 0.97), rgba(236, 253, 245, 0.84) 58%, rgba(240, 253, 250, 0.72)),
    var(--panel);
}
.si-kpi-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 2.35rem;
  gap: 0.55rem;
  align-items: start;
}
.si-kpi-title { color: #1f2937; font-size: 0.92rem; font-weight: 900; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.si-kpi-source { color: #64748b; font-size: 0.78rem; line-height: 1.3; margin-top: 0.22rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.si-kpi-icon {
  width: 2.2rem;
  height: 2.2rem;
  border-radius: 999px;
  display: grid;
  place-items: center;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: 0 8px 18px rgba(15, 23, 42, 0.08);
  font-weight: 900;
}
.si-kpi-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.7rem;
  align-items: end;
}
.si-kpi-value {
  color: #0f172a;
  font-size: clamp(1.35rem, 1.7vw, 1.82rem);
  line-height: 1.04;
  font-weight: 950;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.si-kpi-delta {
  text-align: right;
  font-size: 0.88rem;
  line-height: 1.28;
  font-weight: 900;
  white-space: nowrap;
}
.si-kpi-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 0.42rem;
  min-height: 1.55rem;
  align-items: center;
}
.si-kpi-pill {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  border-radius: 999px;
  padding: 0.22rem 0.52rem;
  background: rgba(255, 255, 255, 0.68);
  color: #64748b;
  font-size: 0.75rem;
  line-height: 1.15;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.si-market-card .si-label { color: #475569 !important; font-size: 0.84rem; font-weight: 800; }
.si-label { color: #475569; font-size: 0.82rem; font-weight: 700; }
.si-value {
  font-size: 1.62rem;
  font-weight: 900;
  line-height: 1.18;
  margin-top: 0.32rem;
  overflow-wrap: normal;
  word-break: keep-all;
}
.si-metric .si-value {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.si-market-value {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 1.52rem;
  letter-spacing: 0;
  text-shadow: none;
}
.si-delta {
  margin-top: 0.28rem;
  font-size: 0.86rem;
  line-height: 1.38;
}
.si-metric .si-delta {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.si-market-meta {
  color: #475569;
  font-size: 0.8rem;
  line-height: 1.5;
}
.si-market-meta strong { color: #0f172a; font-weight: 900; }
.tone-up { color: var(--up); font-weight: 800; }
.tone-down { color: var(--down); font-weight: 800; }
.tone-warn { color: var(--warn); font-weight: 800; }
.tone-accent { color: var(--accent); font-weight: 800; }
.tone-muted { color: var(--muted); }

.si-rank {
  display: grid;
  grid-template-columns: 2.1rem minmax(0, 1fr) auto;
  align-items: center;
  gap: 0.75rem;
  margin-bottom: 0.55rem;
}
.si-rank-num {
  width: 2rem;
  height: 2rem;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: rgba(37, 99, 235, 0.08);
  color: var(--accent);
  font-weight: 900;
}
.si-rank-name { font-weight: 850; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.si-rank-meta { color: var(--muted); font-size: 0.82rem; margin-top: 0.18rem; }
.si-rank-score { text-align: right; font-weight: 900; font-size: 1.05rem; }

.si-record {
  margin-bottom: 0.7rem;
}
.si-record-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.85rem;
  margin-bottom: 0.72rem;
}
.si-record-title { font-weight: 900; font-size: 1.02rem; line-height: 1.35; }
.si-record-subtitle { color: var(--muted); font-size: 0.86rem; margin-top: 0.16rem; line-height: 1.45; }
.si-record-score { font-size: 1.2rem; font-weight: 900; white-space: nowrap; }
.si-record-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 0.42rem;
}
.si-record-grid.fields-1 { grid-template-columns: 1fr; }
.si-record-grid.fields-2 { grid-template-columns: 1fr; }
.si-record-field {
  position: relative;
  border: 0;
  border-radius: 0;
  padding: 0 0 0 1.05rem;
  background: transparent;
  min-height: auto;
}
.si-record-field::before {
  content: "■";
  position: absolute;
  left: 0;
  top: 0.08rem;
  color: rgba(37, 99, 235, 0.58);
  font-size: 0.54rem;
  line-height: 1;
}
.si-record-field-label { color: var(--muted-2); display: inline; font-size: 0.8rem; font-weight: 850; margin-bottom: 0; }
.si-record-field-label::after { content: "："; }
.si-record-field-value { color: var(--text); display: inline; font-weight: 720; line-height: 1.48; overflow-wrap: anywhere; word-break: keep-all; }
.si-record-foot { margin-top: 0.7rem; color: var(--muted); font-size: 0.85rem; line-height: 1.55; }

.si-entry-card {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 0.86rem 0.9rem;
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.98), rgba(248, 250, 252, 0.96)),
    linear-gradient(135deg, rgba(20, 184, 166, 0.07), transparent 46%);
  min-height: 8.1rem;
}
.si-entry-title { font-size: 1.02rem; font-weight: 900; color: #0f172a; margin-bottom: 0.28rem; }
.si-entry-subtitle {
  color: var(--muted);
  font-size: 0.86rem;
  line-height: 1.45;
  min-height: 2.55rem;
}
.si-entry-route {
  display: inline-flex;
  margin-top: 0.65rem;
  padding: 0.32rem 0.62rem;
  border-radius: 999px;
  border: 1px solid rgba(14, 165, 233, 0.32);
  color: var(--accent);
  background: rgba(14, 165, 233, 0.08);
  font-size: 0.8rem;
  font-weight: 800;
}

.si-badge {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  border: 1px solid rgba(148, 163, 184, 0.24);
  border-radius: 999px;
  padding: 0.28rem 0.62rem;
  background: rgba(248, 250, 252, 0.92);
  color: var(--text);
  font-size: 0.82rem;
  margin: 0.15rem 0.18rem 0.15rem 0;
}
.si-badge.good { border-color: rgba(20, 184, 166, 0.34); color: var(--accent-2); }
.si-badge.warn { border-color: rgba(245, 158, 11, 0.36); color: var(--warn); }
.si-badge.bad { border-color: rgba(248, 113, 113, 0.42); color: var(--up); }

.si-bullet-card, .si-action-card { margin-bottom: 0.72rem; min-height: 10rem; }
.si-bullet-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.8rem;
  margin-bottom: 0.58rem;
}
.si-bullet-title { font-size: 1rem; line-height: 1.28; font-weight: 900; color: var(--text); }
.si-bullet-subtitle { color: var(--muted); font-size: 0.84rem; line-height: 1.35; margin-top: 0.16rem; }
.si-bullet-score { font-size: 1.08rem; line-height: 1; font-weight: 950; white-space: nowrap; }
.si-bullet-badges { margin: 0.28rem 0 0.2rem; }
.si-bullet-list { list-style: none; margin: 0.45rem 0 0; padding: 0; display: grid; gap: 0.42rem; }
.si-bullet-list li {
  display: block;
  position: relative;
  padding: 0 0 0 1rem;
  background: transparent;
  border: 0;
  border-radius: 0;
}
.si-bullet-list li::before {
  content: "■";
  position: absolute;
  left: 0;
  top: 0.08rem;
  width: auto;
  height: auto;
  border-radius: 0;
  background: transparent;
  color: rgba(37, 99, 235, 0.58);
  font-size: 0.54rem;
  line-height: 1;
}
.si-bullet-label { color: var(--muted-2); font-size: 0.8rem; font-weight: 850; white-space: nowrap; }
.si-bullet-label::after { content: "："; }
.si-bullet-text { color: var(--text); font-size: 0.88rem; font-weight: 730; line-height: 1.45; word-break: keep-all; overflow-wrap: anywhere; }
.si-health-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.72rem; }
.si-health-cell { min-height: 10rem; }
.si-empty { border: 1px dashed rgba(148, 163, 184, 0.36); border-radius: 16px; padding: 1rem; color: var(--muted); }
[data-testid="stMetric"] {
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 0.85rem;
  background: rgba(255, 255, 255, 0.92);
}
.stTextInput input, .stSelectbox div[data-baseweb="select"] > div, .stMultiSelect div[data-baseweb="select"] > div, .stTextArea textarea {
  background: #ffffff !important;
  color: var(--text) !important;
  border-color: rgba(148, 163, 184, 0.32) !important;
}
.stNumberInput input, .stDateInput input {
  background: #ffffff !important;
  color: var(--text) !important;
  border-color: rgba(148, 163, 184, 0.32) !important;
}
.stTextInput input::placeholder, .stTextArea textarea::placeholder {
  color: #64748b !important;
  opacity: 1 !important;
}
div[data-baseweb="select"] span, div[data-baseweb="select"] div {
  color: var(--text) !important;
}
div[data-baseweb="tag"],
span[data-baseweb="tag"] {
  background: rgba(239, 246, 255, 0.94) !important;
  border: 1px solid rgba(14, 165, 233, 0.28) !important;
  border-radius: 999px !important;
  color: #0f172a !important;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.18) !important;
}
div[data-baseweb="tag"] span,
div[data-baseweb="tag"] div,
div[data-baseweb="tag"] svg,
div[data-baseweb="tag"] path,
span[data-baseweb="tag"] span,
span[data-baseweb="tag"] div,
span[data-baseweb="tag"] svg,
span[data-baseweb="tag"] path {
  color: #0f172a !important;
  fill: #0f172a !important;
  background: transparent !important;
}
div[data-baseweb="tag"] span,
span[data-baseweb="tag"] span {
  color: #0f172a !important;
  font-weight: 750 !important;
}
div[data-baseweb="tag"]:hover,
span[data-baseweb="tag"]:hover {
  background: rgba(14, 165, 233, 0.12) !important;
  border-color: rgba(14, 165, 233, 0.42) !important;
}
div[data-baseweb="popover"], div[data-baseweb="popover"] * {
  background-color: #ffffff !important;
  color: #0f172a !important;
}
ul[role="listbox"], div[role="listbox"] {
  background-color: #ffffff !important;
  border: 1px solid rgba(148, 163, 184, 0.32) !important;
}
li[role="option"], div[role="option"] {
  background-color: #ffffff !important;
  color: #0f172a !important;
}
li[role="option"]:hover, div[role="option"]:hover {
  background-color: rgba(14, 165, 233, 0.10) !important;
  color: #0f172a !important;
}
li[aria-selected="true"], div[aria-selected="true"],
li[role="option"][aria-selected="true"], div[role="option"][aria-selected="true"] {
  background-color: rgba(14, 165, 233, 0.14) !important;
  color: #0f172a !important;
}
div[data-baseweb="select"] svg, div[data-baseweb="calendar"] svg {
  color: #0f172a !important;
  fill: #0f172a !important;
}
div[data-baseweb="calendar"], div[data-baseweb="calendar"] * {
  background-color: #ffffff !important;
  color: #0f172a !important;
}
.stButton button, .stFormSubmitButton button {
  border-radius: 999px;
  border: 1px solid rgba(37, 99, 235, 0.22) !important;
  background: linear-gradient(135deg, rgba(255, 255, 255, 0.98), rgba(239, 246, 255, 0.94)) !important;
  color: #0f172a !important;
  font-weight: 850;
  box-shadow: 0 8px 18px rgba(15, 23, 42, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.82) !important;
}
.stButton button:hover, .stFormSubmitButton button:hover {
  border-color: rgba(14, 165, 233, 0.42) !important;
  background: linear-gradient(135deg, rgba(239, 246, 255, 0.98), rgba(236, 253, 245, 0.96)) !important;
  color: #1d4ed8 !important;
}
.stButton button:focus, .stFormSubmitButton button:focus {
  box-shadow: 0 0 0 3px rgba(14, 165, 233, 0.16) !important;
}
[data-testid="stBaseButton-primary"], button[kind="primary"] {
  border-color: rgba(37, 99, 235, 0.28) !important;
  background: linear-gradient(135deg, rgba(219, 234, 254, 0.98), rgba(224, 242, 254, 0.94)) !important;
  color: #1e3a8a !important;
}
.stButton button:disabled, .stFormSubmitButton button:disabled {
  background: #e2e8f0 !important;
  color: #64748b !important;
  border-color: rgba(148, 163, 184, 0.30) !important;
}
[data-testid="stAlert"] {
  color: var(--text) !important;
  background: rgba(255, 255, 255, 0.96) !important;
  border-color: rgba(14, 165, 233, 0.30) !important;
}
[role="radiogroup"] label, [data-baseweb="tab"] p, [data-baseweb="tab"] {
  color: var(--text) !important;
}

@media (max-width: 980px) {
  .si-topnav { position: static; align-items: flex-start; }
  .si-ticker { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .si-hud-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .si-record-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .si-kpi-card, .si-market-card { min-height: 8.2rem; }
  .si-health-grid { grid-template-columns: 1fr; }
}
@media (max-width: 640px) {
  .si-record-grid { grid-template-columns: 1fr; }
  .si-kpi-body { grid-template-columns: 1fr; align-items: start; }
  .si-kpi-delta { text-align: left; }
}
</style>
        """,
        unsafe_allow_html=True,
    )


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def fmt_number(value, digits: int = 2) -> str:
    if value is None or pd.isna(value):
        return "--"
    try:
        return f"{float(value):,.{digits}f}"
    except Exception:
        return str(value)


def fmt_int(value) -> str:
    if value is None or pd.isna(value):
        return "--"
    try:
        return f"{int(float(value)):,}"
    except Exception:
        return str(value)


def tone_for_number(value) -> str:
    try:
        number = float(value)
    except Exception:
        return "tone-muted"
    if number > 0:
        return "tone-up"
    if number < 0:
        return "tone-down"
    return "tone-muted"


def href_for_page(label: str) -> str:
    page_map = {
        "首頁": "/",
        "市場雷達": f"/{quote('市場雷達')}",
        "持股管理": f"/{quote('持股管理')}",
        "觀察名單": f"/{quote('觀察名單')}",
        "分析師共振": f"/{quote('分析師共振')}",
        "新聞快訊": f"/{quote('分析師共振')}",
        "操盤雷達": f"/{quote('分析師共振')}",
        "新聞分析": f"/{quote('分析師共振')}",
        "新聞事件雷達": f"/{quote('分析師共振')}",
        "個股分析": f"/{quote('個股分析')}",
        "分析師資源管理": f"/{quote('分析師資源管理')}",
        "新聞事件中心": f"/{quote('分析師資源管理')}",
        "資料來源": f"/{quote('市場雷達')}",
        "提醒規則": f"/{quote('持股管理')}",
        "交易檢討": f"/{quote('持股管理')}",
    }
    return page_map.get(label, "/")


def badge_class(text: str) -> str:
    text = str(text)
    if "強烈" in text or "買進" in text or "續抱" in text or "共振" in text or "升溫" in text:
        return "good"
    if "停損" in text or "跌破" in text or "偏空" in text or "禁止" in text:
        return "bad"
    if "觀察" in text or "偏弱" in text or "風險" in text:
        return "warn"
    return ""


def top_nav_items() -> list[tuple[str, str]]:
    return [
        ("首頁", "app.py"),
        ("持股管理", "pages/1_持股管理.py"),
        ("觀察名單", "pages/2_觀察名單.py"),
        ("個股分析", "pages/4_個股分析.py"),
        ("市場雷達", "pages/6_市場雷達.py"),
        ("操盤雷達", "pages/3_分析師共振.py"),
    ]


def render_top_nav(active: str = "首頁") -> None:
    items = top_nav_items()
    st.markdown(
        """
<div class="si-topnav">
  <div class="si-brand"><div class="si-logo">AI</div><div>台股智能研究台<br><span class="si-label">Local MVP</span></div></div>
  <div class="si-label">同頁切換導覽</div>
</div>
        """,
        unsafe_allow_html=True,
    )
    cols = st.columns(len(items))
    for index, (label, target) in enumerate(items):
        with cols[index]:
            button_type = "primary" if label == active or active in {"新聞事件中心", "新聞分析", "新聞快訊", "分析師共振"} and label == "操盤雷達" else "secondary"
            if st.button(label, key=f"top_nav_{label}_{active}", type=button_type, width="stretch"):
                st.switch_page(target)
    st.markdown('<div class="si-navbutton-spacer"></div>', unsafe_allow_html=True)


def render_search_shell(placeholder: str = "搜尋代號或名稱", hint: str = "Ctrl K") -> None:
    st.markdown(
        f"""
<div class="si-searchbar">
  <div><span class="tone-accent">智能搜尋</span><span class="hint">　{esc(placeholder)}</span></div>
  <div><span class="si-kbd">{esc(hint)}</span></div>
</div>
        """,
        unsafe_allow_html=True,
    )


def ticker_strip(items: Iterable[dict]) -> None:
    rendered = []
    for item in items:
        tone = item.get("tone") or tone_for_number(item.get("change"))
        rendered.append(
            f"""
<div class="si-ticker-item">
  <div class="si-ticker-name">{esc(item.get('name'))}</div>
  <div class="si-ticker-value">{esc(item.get('value', '--'))}</div>
  <div class="si-ticker-delta {esc(tone)}">{esc(item.get('delta', '--'))}</div>
</div>
            """
        )
    st.markdown(f'<div class="si-ticker">{"".join(rendered)}</div>', unsafe_allow_html=True)


def _split_delta(delta: str) -> tuple[str, str]:
    parts = [part.strip() for part in str(delta or "").replace("/", "｜").split("｜") if part.strip()]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]


def _tone_symbol(tone: str) -> str:
    if tone == "tone-up":
        return "↗"
    if tone == "tone-down":
        return "↘"
    return "→"


def kpi_card(
    title: str,
    value: str,
    source: str = "",
    delta_amount: str = "",
    delta_pct: str = "",
    status: str = "",
    time: str = "",
    tone: str = "tone-accent",
    card_class: str = "si-kpi-card",
) -> None:
    status_html = f'<span class="si-kpi-pill">{esc(status)}</span>' if str(status or "").strip() else ""
    time_html = f'<span class="si-kpi-pill">◷ {esc(time)}</span>' if str(time or "").strip() else ""
    delta_html = ""
    if str(delta_amount or "").strip() or str(delta_pct or "").strip():
        delta_html = (
            f'<div class="si-kpi-delta {esc(tone)}">'
            f"<div>{esc(delta_amount)}</div>"
            f"<div>{esc(delta_pct)}</div>"
            "</div>"
        )
    st.markdown(
        f"""
<div class="{esc(card_class)} {esc(tone)}">
  <div class="si-kpi-head">
    <div>
      <div class="si-kpi-title">{esc(title)}</div>
      <div class="si-kpi-source">{esc(source)}</div>
    </div>
    <div class="si-kpi-icon {esc(tone)}">{esc(_tone_symbol(tone))}</div>
  </div>
  <div class="si-kpi-body">
    <div class="si-kpi-value">{esc(value)}</div>
    {delta_html}
  </div>
  <div class="si-kpi-foot">{status_html}{time_html}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def market_card(name: str, value: str, delta: str, meta: str = "", tone: str = "tone-accent", query_time: str = "", quote_time: str = "") -> None:
    delta_amount, delta_pct = _split_delta(delta)
    status_parts = [part.strip() for part in str(meta or "").split("｜") if part.strip()]
    source = status_parts[0] if status_parts else ""
    status = "｜".join(status_parts[1:]) if len(status_parts) > 1 else ""
    card_time = quote_time or query_time
    kpi_card(
        title=name,
        value=value,
        source=source,
        delta_amount=delta_amount,
        delta_pct=delta_pct,
        status=status or "即時更新",
        time=card_time,
        tone=tone,
        card_class="si-market-card",
    )


def compact_panel_title(title: str, action: str = "") -> None:
    st.markdown(
        f"""
<div class="si-card" style="padding:0.72rem 0.9rem; margin-bottom:0.55rem;">
  <div style="display:flex; justify-content:space-between; gap:0.75rem;">
    <strong>{esc(title)}</strong><span class="si-action">{esc(action)}</span>
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )


def render_hero(title: str, subtitle: str, eyebrow: str = "AI 台股研究") -> None:
    st.markdown(
        f"""
<div class="si-hero">
  <div class="si-eyebrow">{esc(eyebrow)}</div>
  <h1 class="si-title">{esc(title)}</h1>
  <div class="si-subtitle">{esc(subtitle)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def section_header(title: str, subtitle: str = "", action: str = "") -> None:
    st.markdown(
        f"""
<div class="si-section-title">
  <div><h2>{esc(title)}</h2><p>{esc(subtitle)}</p></div>
  <div class="si-action">{esc(action)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def metric_card(label: str, value: str, delta: str = "", tone: str = "tone-accent") -> None:
    kpi_card(label, value, source=delta, status="即時摘要", tone=tone)


def render_entry_card(title: str, subtitle: str, route_label: str, badge_text: str = "") -> None:
    badge_html = badge(badge_text) if str(badge_text or "").strip() else ""
    st.markdown(
        f"""
<div class="si-entry-card">
  <div class="si-entry-title">{esc(title)}</div>
  <div class="si-entry-subtitle">{esc(subtitle)}</div>
  <div>{badge_html}</div>
  <div class="si-entry-route">{esc(route_label)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def badge(text: str) -> str:
    return f'<span class="si-badge {badge_class(text)}">{esc(text)}</span>'


def render_badges(items: Iterable[str]) -> None:
    html_items = "".join(badge(item) for item in items if str(item).strip())
    st.markdown(html_items or '<div class="si-empty">目前沒有訊號</div>', unsafe_allow_html=True)


def rank_card(rank: int, name: str, code: str, meta: str, score: str, tone: str = "tone-accent") -> None:
    st.markdown(
        f"""
<div class="si-rank">
  <div class="si-rank-num">{rank}</div>
  <div><div class="si-rank-name">{esc(name)} <span class="si-label">{esc(code)}</span></div><div class="si-rank-meta">{esc(meta)}</div></div>
  <div class="si-rank-score {esc(tone)}">{esc(score)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def empty_state(message: str) -> None:
    st.markdown(f'<div class="si-empty">{esc(message)}</div>', unsafe_allow_html=True)


def note_card(title: str, body: str) -> None:
    st.markdown(
        f"""
<div class="si-note">
  <div class="si-label">{esc(title)}</div>
  <div style="margin-top:0.4rem;">{esc(body)}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def _truncate_text(value: Any, max_chars: int = 58) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars].rstrip()}..."


def _normalize_bullets(bullets: Any) -> list[tuple[str, str, str]]:
    normalized: list[tuple[str, str, str]] = []
    if isinstance(bullets, dict):
        iterator = bullets.items()
    else:
        iterator = bullets or []
    for item in iterator:
        if isinstance(item, tuple) and len(item) >= 2:
            label, text = item[0], item[1]
        elif isinstance(item, dict):
            label, text = item.get("label", ""), item.get("text", "")
        else:
            label, text = "", item
        full_text = " ".join(str(text or "").split())
        if not full_text:
            continue
        normalized.append((str(label or "重點"), _truncate_text(full_text), full_text))
        if len(normalized) >= 3:
            break
    return normalized


def bullet_card(
    title: str,
    subtitle: str,
    bullets: Any,
    badges: Iterable[str] | None = None,
    score: str | int | float | None = None,
    tone: str = "tone-accent",
) -> None:
    bullet_html = ""
    for label, text, full_text in _normalize_bullets(bullets):
        bullet_html += (
            f'<li title="{esc(full_text)}">'
            f'<span class="si-bullet-label">{esc(label)}</span>'
            f'<span class="si-bullet-text">{esc(text)}</span>'
            f"</li>"
        )
    if not bullet_html:
        bullet_html = '<li><span class="si-bullet-label">狀態</span><span class="si-bullet-text">目前沒有需要特別處理的訊號。</span></li>'
    badge_html = "".join(badge(item) for item in (badges or []) if str(item).strip())
    score_html = f'<div class="si-bullet-score {esc(tone)}">{esc(score)}</div>' if score not in (None, "") else ""
    st.markdown(
        f"""
<div class="si-bullet-card">
  <div class="si-bullet-head">
    <div>
      <div class="si-bullet-title">{esc(title)}</div>
      <div class="si-bullet-subtitle">{esc(subtitle)}</div>
    </div>
    {score_html}
  </div>
  <div class="si-bullet-badges">{badge_html}</div>
  <ul class="si-bullet-list">{bullet_html}</ul>
</div>
        """,
        unsafe_allow_html=True,
    )


def action_card(
    stock_id: str,
    stock_name: str,
    status: str,
    reasons: Iterable[str] | None,
    next_steps: Iterable[str] | None,
    score: str | int | float | None,
    tone: str,
) -> None:
    reasons_list = [str(item) for item in (reasons or []) if str(item).strip()]
    next_list = [str(item) for item in (next_steps or []) if str(item).strip()]
    risk_text = reasons_list[1] if len(reasons_list) > 1 else (reasons_list[0] if reasons_list else "無明確風險訊號")
    bullets = {
        "原因": reasons_list[0] if reasons_list else "目前依持股風控摘要追蹤。",
        "風險": risk_text,
        "下一步": next_list[0] if next_list else "照既定停損與部位紀律追蹤。",
    }
    title = f"{stock_name} {stock_id}".strip() or "未命名持股"
    bullet_card(title, status, bullets, badges=[status], score=score, tone=tone)


def render_record_card(
    title: str,
    subtitle: str = "",
    fields: dict[str, Any] | None = None,
    badges: Iterable[str] | None = None,
    score: str = "",
    score_tone: str = "tone-accent",
    footer: str = "",
    field_style: str = "bullets",
) -> None:
    field_html = ""
    for label, value in (fields or {}).items():
        full_value = " ".join(str(value or "").split())
        display_value = _truncate_text(full_value, 92)
        field_html += (
            f'<div class="si-record-field" title="{esc(full_value)}">'
            f'<div class="si-record-field-label">{esc(label)}</div>'
            f'<div class="si-record-field-value">{esc(display_value)}</div>'
            f"</div>"
        )
    badge_html = "".join(badge(item) for item in (badges or []) if str(item).strip())
    score_html = f'<div class="si-record-score {esc(score_tone)}">{esc(score)}</div>' if score else ""
    footer_html = f'<div class="si-record-foot">{esc(footer)}</div>' if footer else ""
    grid_class = f"si-record-grid fields-{min(max(len(fields or {}), 1), 3)} style-{esc(field_style)}"
    st.markdown(
        f"""
<div class="si-record">
  <div class="si-record-head">
    <div>
      <div class="si-record-title">{esc(title)}</div>
      <div class="si-record-subtitle">{esc(subtitle)}</div>
      <div>{badge_html}</div>
    </div>
    {score_html}
  </div>
  <div class="{grid_class}">{field_html}</div>
  {footer_html}
</div>
        """,
        unsafe_allow_html=True,
    )


def render_record_cards(rows: Iterable[dict[str, Any]], title_key: str, field_map: dict[str, str], empty: str = "目前沒有資料。") -> None:
    rendered = False
    for row in rows:
        title = str(row.get(title_key, "") or row.get("stock_name", "") or row.get("video_title", "") or "未命名")
        subtitle = str(row.get("subtitle", "") or row.get("stock_id", "") or row.get("source_name", ""))
        fields = {label: row.get(key, "") for key, label in field_map.items() if key in row}
        render_record_card(title, subtitle, fields)
        rendered = True
    if not rendered:
        empty_state(empty)


def go_to_stock_analysis_button(stock_id: str, stock_name: str = "", key: str = "") -> None:
    clean_id = str(stock_id or "").strip()
    if not clean_id:
        return
    label = f"查看個股 {stock_name}" if stock_name else "查看個股"
    if st.button(label, key=key or f"go_stock_{clean_id}", width="stretch"):
        clean_name = str(stock_name or "").strip()
        st.session_state["pending_stock_analysis_id"] = clean_id
        st.session_state["pending_stock_analysis_name"] = clean_name
        st.session_state["selected_stock_id"] = clean_id
        st.session_state["stock_analysis_input"] = clean_id
        st.session_state["stock_analysis_query_source"] = clean_id
        st.query_params["stock_id"] = clean_id
        st.switch_page("pages/4_個股分析.py")


def render_stock_signal_card(rank: int, row: dict[str, Any], include_note: bool = True, show_action: bool = False, action_key: str = "") -> None:
    score = row.get("total_score", row.get("event_score", row.get("analyst_score", "")))
    stock_id = row.get("stock_id", "")
    stock_name = row.get("stock_name", stock_id)
    fields = {
        "現價": fmt_number(row.get("close"), 2),
        "技術分": fmt_number(row.get("technical_score"), 0),
        "總分": fmt_number(row.get("total_score"), 0),
        "買點": row.get("stable_zone") or row.get("aggressive_zone") or "資料不足",
        "停損": row.get("short_stop") or row.get("risk_notes") or "資料不足",
        "風險": row.get("risk_notes") or row.get("alert") or "無明確警示",
    }
    if include_note:
        fields["備註"] = row.get("note") or row.get("theme") or row.get("themes") or ""
    render_record_card(
        f"#{rank} {stock_name}",
        str(stock_id),
        fields,
        badges=[row.get("status", ""), row.get("buy_watch", ""), row.get("operation", "")],
        score=fmt_number(score, 0) if score != "" else "",
        score_tone="tone-warn" if "停損" in str(row.get("risk_notes", "")) else "tone-accent",
    )
    if show_action:
        go_to_stock_analysis_button(str(stock_id), str(stock_name), key=action_key or f"stock_signal_{rank}_{stock_id}")


def dark_plotly_layout(fig: go.Figure, height: int = 560) -> go.Figure:
    current_title = getattr(getattr(fig.layout, "title", None), "text", "") or ""
    if str(current_title).strip().lower() == "undefined":
        current_title = ""
    fig.update_layout(
        template="plotly_white",
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(255,255,255,0.96)",
        font={"color": "#0f172a", "family": "Inter, Segoe UI, Microsoft JhengHei, sans-serif", "size": 13},
        title=dict(text=current_title, font=dict(color="#0f172a", size=18)),
        margin=dict(l=20, r=20, t=40, b=20),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            font=dict(color="#0f172a", size=12),
            bgcolor="rgba(255, 255, 255, 0.88)",
            bordercolor="rgba(148, 163, 184, 0.26)",
            borderwidth=1,
        ),
        hoverlabel=dict(bgcolor="#ffffff", bordercolor="rgba(14,165,233,0.34)", font=dict(color="#0f172a")),
        xaxis_rangeslider_visible=False,
    )
    fig.update_xaxes(gridcolor="rgba(148,163,184,0.18)", linecolor="rgba(148,163,184,0.34)", tickfont=dict(color="#475569", size=12), title_font=dict(color="#0f172a"))
    fig.update_yaxes(gridcolor="rgba(148,163,184,0.18)", linecolor="rgba(148,163,184,0.34)", tickfont=dict(color="#475569", size=12), title_font=dict(color="#0f172a"))
    fig.update_traces(textfont=dict(color="#0f172a"), selector=dict(type="pie"))
    fig.update_polars(
        bgcolor="rgba(0,0,0,0)",
        radialaxis=dict(tickfont=dict(color="#0f172a"), gridcolor="rgba(148,163,184,0.20)", linecolor="rgba(148,163,184,0.34)"),
        angularaxis=dict(tickfont=dict(color="#0f172a"), gridcolor="rgba(148,163,184,0.20)", linecolor="rgba(148,163,184,0.34)"),
    )
    return fig
