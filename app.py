"""CashSight: an AI cash-flow analyst for small businesses.

Run locally:   streamlit run app.py
Needs ANTHROPIC_API_KEY in the environment or in .streamlit/secrets.toml.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from cashsight import data as D
from cashsight import llm
from cashsight.export import build_excel
from cashsight.briefing_doc import build_briefing_docx
from cashsight import planning as PL
from cashsight import recommend as RC
from cashsight.forecast import forecast_cashflow
from cashsight.tools import ToolBox

st.set_page_config(page_title="CashSight", page_icon="💵", layout="wide")

MAX_QUESTIONS_PER_SESSION = 25  # protects the API key on a public link
MAX_AI_CALLS_PER_HOUR = 120      # across all visitors: caps spend if the public link is abused
MAX_QUESTION_CHARS = 600
MAX_FILE_MB = 10
SUGGESTED = [
    "Can we afford a $3,000 espresso machine in March?",
    "Will we be able to cover payroll in January?",
    "Why was October 2026 worse than October 2025?",
    "When is our next estimated tax payment, and how much should we set aside?",
    "Which costs are above typical café levels, and what should we do about them?",
    "What would hiring a part-time barista at $1,800 a month from February do to our cash?",
]
INK, IN_COLOR, OUT_COLOR, ACCENT = "#14231C", "#1E6B46", "#B2362B", "#1E6B46"
MUTED, CARD, LINE = "#5E6B63", "#F4F6F1", "#D5DDD4"

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500..800&family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@500;600&display=swap');
html, body, .stApp, [class*="st-"], button, input, textarea { font-family: 'IBM Plex Sans', system-ui, sans-serif !important; }
[data-testid="stIconMaterial"], .material-symbols-rounded { font-family: 'Material Symbols Rounded' !important; }
.stApp {
  background:
    radial-gradient(1100px 520px at 70% -120px, rgba(30,107,70,0.10), transparent 60%),
    radial-gradient(900px 600px at -10% 110%, rgba(44,90,135,0.06), transparent 60%),
    #E4EBE3;
}
header[data-testid="stHeader"] { background: transparent; }
[data-testid="stAppDeployButton"], [data-testid="stDecoration"] { display: none; }
.block-container { max-width: 1320px; padding-top: 1.6rem; padding-left: 2.2rem; padding-right: 2.2rem; }
[data-testid="stSidebar"] { background:
    radial-gradient(420px 260px at 20% 0%, rgba(255,255,255,0.55), transparent 70%),
    radial-gradient(380px 300px at 100% 100%, rgba(30,107,70,0.10), transparent 70%),
    linear-gradient(180deg, #DCE5DA, #D3DED1);
  border-right: 1px solid rgba(255,255,255,0.6); box-shadow: 1px 0 0 rgba(20,35,28,0.06); }

/* pill tabs */
[role="tablist"] { gap: 8px !important; border-bottom: none !important; box-shadow: none !important;
  margin-bottom: 10px; flex-wrap: wrap; }
[role="tablist"]::after, [role="tablist"]::before { display: none !important; background: transparent !important; }
.react-aria-SelectionIndicator { display: none !important; }
[role="tablist"] { background: linear-gradient(180deg, #F7F9F5, #EBF0E9); border: 1px solid #D3DBD2;
  border-radius: 999px; padding: 5px; width: fit-content; max-width: 100%;
  box-shadow: 0 6px 16px -8px rgba(20,35,28,0.25), inset 0 1px 0 rgba(255,255,255,0.9); }
[role="tab"] { background: transparent !important; border-radius: 999px !important; padding: 8px 16px !important;
  height: auto !important; border: none !important; box-shadow: none !important; transition: all .18s ease; }
[role="tab"] p { color: #5E6B63 !important; font-weight: 600 !important; }
[role="tab"]:hover { background: rgba(20,35,28,0.05) !important; }
[role="tab"]:hover p { color: #14231C !important; }
[role="tab"][aria-selected="true"] { background: linear-gradient(180deg, #2A7D55, #1E6B46) !important;
  box-shadow: 0 4px 16px rgba(30,107,70,0.28), inset 0 1px 0 rgba(255,255,255,0.22) !important; }
[role="tab"][aria-selected="true"] p { color: #FFFFFF !important; }
[data-baseweb="tab-highlight"], [data-baseweb="tab-border"] { display: none; }

/* cards & panels: soft gradient, top highlight, drop shadow */
[data-testid="stMetric"], [data-testid="stVerticalBlockBorderWrapper"], [data-testid="stExpander"] details {
  background: linear-gradient(180deg, #FBFCF9, #F2F5F0) !important;
  border: 1px solid #D3DBD2 !important; border-radius: 20px !important;
  box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), 0 1px 2px rgba(20,35,28,0.10),
              inset 0 1px 0 rgba(255,255,255,0.9) !important; }
[data-testid="stMetric"] { padding: 18px 22px; transition: transform .18s ease, border-color .18s ease; }
[data-testid="stMetric"]:hover { transform: translateY(-2px); border-color: #C3CDC3 !important; }
[data-testid="stVerticalBlockBorderWrapper"] { padding: 6px 8px; }
[data-testid="stMetricLabel"] p { color: #5E6B63 !important; font-weight: 500; font-size: 0.85rem; }
[data-testid="stMetricValue"] { font-weight: 700; letter-spacing: -0.02em; }
[data-testid="stMetricValue"] > div { font-size: clamp(1.35rem, 1.9vw, 2.25rem) !important; overflow: visible !important;
  text-overflow: clip !important; }
[data-testid="stMetricLabel"] p, [data-testid="stMetricDelta"], [data-testid="stMetricDelta"] * {
  white-space: normal !important; overflow: visible !important; text-overflow: clip !important; max-width: 100%;
  height: auto !important; }
.stButton button, .stDownloadButton button { border-radius: 999px; font-weight: 600;
  box-shadow: 0 2px 6px rgba(20,35,28,0.10), inset 0 1px 0 rgba(255,255,255,0.9); }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] { background: linear-gradient(180deg, #2A7D55, #1E6B46) !important;
  color: #FFFFFF !important; border: none !important; padding: 0.6rem 1rem !important;
  box-shadow: 0 6px 20px rgba(30,107,70,0.25), inset 0 1px 0 rgba(255,255,255,0.22) !important; }
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primaryFormSubmit"] p { color: #FFFFFF !important; font-weight: 700; }
[data-testid="stBaseButton-primary"]:hover { filter: brightness(1.06); transform: translateY(-1px); }
[data-testid="stFileUploaderDropzone"] { background: linear-gradient(180deg, #FBFCF9, #F0F3EE); border-radius: 14px;
  border: 1px dashed #C3CDC3; }
[data-testid="stDataFrame"] { border-radius: 14px; overflow: hidden; }
[data-testid="stSidebar"] [data-testid="stAlert"] { border-radius: 14px; }
[data-testid="stPlotlyChart"] { background: transparent; }

/* range pills */
[data-testid="stButtonGroup"] button { border-radius: 999px !important; border: 1px solid #D3DBD2 !important;
  background: transparent !important; color: #5E6B63 !important; font-weight: 600; padding: 4px 14px; }
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[kind*="Active"] {
  background: rgba(30,107,70,0.12) !important; color: #1E6B46 !important; border-color: rgba(30,107,70,0.45) !important;
  box-shadow: 0 0 14px rgba(30,107,70,0.18); }

/* hero */
.hero-label { color: #5E6B63; font-size: 0.95rem; font-weight: 500; margin-bottom: 2px; }
.hero-value { font-size: 3.4rem; font-weight: 800; letter-spacing: -0.035em; line-height: 1.05;
  background: linear-gradient(180deg, #14231C 30%, #14231C); -webkit-background-clip: text; background-clip: text;
  color: transparent; text-shadow: 0 6px 30px rgba(30,107,70,0.10); }
.hero-delta { display: inline-block; font-size: 0.95rem; font-weight: 600; margin-top: 10px; padding: 4px 12px;
  border-radius: 999px; }
.hero-delta span { color: #5E6B63; font-weight: 500; }
.section { font-size: 1.15rem; font-weight: 700; letter-spacing: -0.01em; margin: 6px 0 8px; color: #14231C; }

/* activity feed */
.feed-row { display: flex; justify-content: space-between; align-items: center; padding: 13px 4px;
  border-bottom: 1px solid #DDE4DC; }
.feed-name { font-weight: 600; color: #14231C; }
.feed-sub { color: #5E6B63; font-size: 0.82rem; margin-top: 2px; }
.feed-amt { font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; padding-left: 12px; }

/* full transaction list */
.section-sub { color: #5E6B63; font-size: 0.8rem; font-weight: 500; }
.tx-wrap { -webkit-mask-image: linear-gradient(180deg, #000 92%, transparent);
  mask-image: linear-gradient(180deg, #000 92%, transparent); max-height: 380px; overflow-y: auto; border-radius: 12px; scrollbar-width: thin;
  scrollbar-color: #C3CDC3 transparent; }
table.tx { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
table.tx tr { border-bottom: 1px solid #DDE4DC; transition: background .15s ease; }
table.tx tr:hover { background: rgba(20,35,28,0.04); }
table.tx td { padding: 10px 6px; border: none; vertical-align: middle; }
.tx-date { color: #5E6B63; white-space: nowrap; width: 56px; }
.tx-name { color: #14231C; font-weight: 600; }
.tx-cat { color: #5E6B63; font-size: 0.78rem; margin-top: 1px; }
.tx-amt { text-align: right; font-weight: 700; white-space: nowrap; font-variant-numeric: tabular-nums; }

/* layout scale: wider canvas on large screens / projectors */
@media (min-width: 1600px) { .block-container { max-width: 1480px; } }
.hero-row { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-top: 10px; }
.hero-row .hero-delta { margin-top: 0; }
.hero-note { color: #5E6B63; font-size: 0.85rem; }

/* sidebar */
.brand { font-size: 1.6rem; font-weight: 800; letter-spacing: -0.03em; color: #14231C; line-height: 1.1; }
.brand span { color: #1E6B46; }
.side-tag { color: #5E6B63; font-size: 0.82rem; margin: 4px 0 22px; }
.side-label { color: #6F7C74; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase;
  margin: 18px 0 8px; }
[data-testid="stSidebar"] [data-testid="stRadio"] label p { font-weight: 600; }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p,
[data-testid="stSidebar"] [data-testid="stRadio"] [data-testid="stMarkdownContainer"] + div p { font-size: 0.76rem; }
.side-hint { color: #6F7C74; font-size: 0.74rem; margin-top: -6px; }
.file-chip { background: linear-gradient(180deg, #FBFCF9, #F0F3EE); border: 1px solid #D3DBD2; border-radius: 12px;
  padding: 10px 12px; margin-bottom: 8px; box-shadow: inset 0 1px 0 rgba(20,35,28,0.05); }
.file-name { color: #14231C; font-weight: 600; font-size: 0.85rem; word-break: break-all; }
.file-meta { color: #5E6B63; font-size: 0.74rem; margin-top: 2px; }
.ai-status { display: flex; align-items: center; gap: 8px; color: #33433A; font-size: 0.8rem; margin-top: 26px;
  padding-top: 16px; border-top: 1px solid #DDE4DC; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
.side-foot { color: #8D9991; font-size: 0.72rem; margin-top: 10px; }
.imp { background: linear-gradient(180deg, rgba(30,107,70,0.08), rgba(30,107,70,0.02)); border: 1px solid rgba(30,107,70,0.25);
  border-radius: 14px; padding: 12px 14px; font-size: 0.78rem; color: #33433A; line-height: 1.45; margin-top: 10px; }
.imp-head { display: flex; justify-content: space-between; font-weight: 700; color: #14231C; margin-bottom: 4px; }
.imp-lead { margin-bottom: 4px; }
.imp-row { padding-left: 12px; position: relative; margin-top: 3px; }
.imp-row::before { content: ""; position: absolute; left: 0; top: 7px; width: 5px; height: 5px; border-radius: 50%;
  background: #1E6B46; }
.imp-sep { margin-top: 10px; padding-top: 8px; border-top: 1px solid rgba(20,35,28,0.10); color: #14231C;
  font-weight: 600; }
.imp-rec { display: flex; justify-content: space-between; gap: 8px; margin-top: 3px; }

/* header + pages */
.topbar { display: flex; justify-content: space-between; align-items: center; margin: 0 0 18px; gap: 16px; }
.biz { font-size: 1.5rem; font-weight: 800; letter-spacing: -0.02em; color: #14231C; }
.biz-sub { color: #5E6B63; font-size: 0.85rem; margin-top: 2px; }
.pill { border: 1px solid rgba(30,107,70,0.35); background: rgba(30,107,70,0.08); color: #1E6B46; border-radius: 999px;
  padding: 6px 14px; font-size: 0.8rem; font-weight: 600; white-space: nowrap; max-width: 45%; overflow: hidden;
  text-overflow: ellipsis; }
.page-head { margin: 4px 0 18px; }
.page-title { font-size: 1.6rem; font-weight: 800; letter-spacing: -0.02em; color: #14231C; }
.page-sub { color: #5E6B63; font-size: 0.88rem; margin-top: 4px; max-width: 900px; line-height: 1.5; }
.meta-line { color: #6F7C74; font-size: 0.78rem; margin-top: 10px; }
.body-muted { color: #5E6B63; font-size: 0.9rem; line-height: 1.55; }
.muted { color: #6F7C74; }
.empty { margin: 48px auto; max-width: 640px; text-align: center; padding: 40px 36px; border-radius: 22px;
  background: linear-gradient(180deg, #FBFCF9, #F2F5F0); border: 1px solid #D3DBD2;
  box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), 0 1px 2px rgba(20,35,28,0.10), inset 0 1px 0 rgba(255,255,255,0.9); }
.empty-title { font-size: 1.35rem; font-weight: 800; color: #14231C; letter-spacing: -0.01em; }
.empty-body { color: #5E6B63; font-size: 0.92rem; margin-top: 10px; line-height: 1.6; }
.empty-body b { color: #14231C; }
.offline { display: flex; align-items: center; gap: 10px; color: #33433A; font-size: 0.86rem; padding: 12px 16px;
  border: 1px solid #D3DBD2; border-radius: 14px; background: #F0F3EE; margin-bottom: 14px; }

/* data tables */
table.dtable { width: 100%; border-collapse: collapse; font-size: 0.88rem; font-variant-numeric: tabular-nums; }
table.dtable th { color: #6F7C74; font-weight: 600; font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.05em;
  text-align: right; padding: 8px 10px; border-bottom: 1px solid #D3DBD2; white-space: nowrap; }
table.dtable td { text-align: right; padding: 11px 10px; border-bottom: 1px solid #E2E8E0; color: #2A3A31;
  white-space: nowrap; }
table.dtable tr:last-child td { border-bottom: none; }
table.dtable tbody tr:hover { background: rgba(20,35,28,0.035); }
table.dtable.fl th:first-child, table.dtable.fl td:first-child { text-align: left; color: #14231C; white-space: normal; }
table.dtable.kf td:first-child { white-space: nowrap; }
table.dtable.kf td, table.dtable.kf th { padding-left: 6px; padding-right: 6px; }

/* forecast vs actual */
.fva { display: flex; gap: 28px; align-items: center; justify-content: space-between; flex-wrap: wrap;
  padding: 22px 26px; border-radius: 20px; border: 1px solid rgba(30,107,70,0.28);
  background: radial-gradient(600px 160px at 85% 0%, rgba(30,107,70,0.10), transparent 70%),
              linear-gradient(180deg, #FBFCF9, #F2F5F0);
  box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), 0 1px 2px rgba(20,35,28,0.10), inset 0 1px 0 rgba(255,255,255,0.9); }
.fva-k { color: #5E6B63; font-size: 0.78rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
.fva-nums { display: flex; gap: 36px; margin-top: 10px; flex-wrap: wrap; }
.fva-l { color: #5E6B63; font-size: 0.8rem; }
.fva-v { font-size: 2rem; font-weight: 800; letter-spacing: -0.02em; color: #14231C; font-variant-numeric: tabular-nums; }
.fva-v.sm { font-size: 1.4rem; color: #33433A; margin-top: 6px; }
.fva-right { min-width: 300px; flex: 1; max-width: 440px; }
.fva-badge { display: inline-block; border: 1px solid; border-radius: 999px; padding: 5px 14px; font-weight: 700;
  font-size: 0.85rem; margin-bottom: 16px; }
.fva-track { position: relative; height: 10px; border-radius: 999px; background: #E2E8E0; }
.fva-band { position: absolute; inset: 0; border-radius: 999px;
  background: linear-gradient(90deg, rgba(30,107,70,0.10), rgba(30,107,70,0.35), rgba(30,107,70,0.10)); }
.fva-tick { position: absolute; top: -5px; width: 2px; height: 20px; background: #5E6B63; transform: translateX(-1px); }
.fva-dot { position: absolute; top: 50%; width: 18px; height: 18px; border-radius: 50%; transform: translate(-50%, -50%);
  border: 3px solid #FBFCF9; box-shadow: 0 0 16px rgba(30,107,70,0.6); }
.fva-scale { display: flex; justify-content: space-between; color: #6F7C74; font-size: 0.76rem; margin-top: 8px; }

/* what CashSight found */
.found { padding: 20px 22px; border-radius: 20px; border: 1px solid #D3DBD2;
  background: radial-gradient(700px 160px at 0% 0%, rgba(30,107,70,0.07), transparent 70%),
              linear-gradient(180deg, #FBFCF9, #F2F5F0);
  box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), 0 1px 2px rgba(20,35,28,0.10), inset 0 1px 0 rgba(255,255,255,0.9); }
.found-k { color: #5E6B63; font-size: 0.74rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase;
  margin-bottom: 12px; }
.found-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; }
.found-item { padding: 4px 4px 4px 14px; border-left: 3px solid var(--tone); }
.found-kicker { color: var(--tone); font-size: 0.74rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; }
.found-head { color: #14231C; font-size: 1.05rem; font-weight: 700; margin: 4px 0 4px; letter-spacing: -0.01em; }
.found-body { color: #5E6B63; font-size: 0.84rem; line-height: 1.5; }
.reco { display: flex; gap: 12px; align-items: baseline; padding: 14px 18px; border-radius: 14px; margin: -4px 0 18px;
  font-size: 0.92rem; color: #2A3A31; line-height: 1.5; }
.reco.warn { background: rgba(168,101,15,0.08); border: 1px solid rgba(168,101,15,0.35); }
.reco.ok { background: rgba(30,107,70,0.07); border: 1px solid rgba(30,107,70,0.30); }
.reco-k { flex: none; font-size: 0.72rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; }
.reco.warn .reco-k { color: #A8650F; }
.reco.ok .reco-k { color: #1E6B46; }

/* safe to spend + alerts */
.sts { height: 100%; padding: 20px 22px; border-radius: 20px; border: 1px solid #D3DBD2;
  background: linear-gradient(180deg, #FBFCF9, #F2F5F0);
  box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), 0 1px 2px rgba(20,35,28,0.10), inset 0 1px 0 rgba(255,255,255,0.9); }
.sts-val { font-size: 2.8rem; font-weight: 800; letter-spacing: -0.03em; line-height: 1.05;
  font-variant-numeric: tabular-nums; }
.sts-eq { color: #33433A; font-size: 0.84rem; margin-top: 6px; }
.sts-note { color: #5E6B63; font-size: 0.8rem; margin: 6px 0 14px; line-height: 1.45; }
.pk { margin-top: 8px; }
.pk-due { color: #6F7C74; font-weight: 500; font-size: 0.76rem; margin-left: 6px; }
.sts-cash { color: #5E6B63; font-size: 0.82rem; margin-top: 4px; }
.sts-cash b { color: #33433A; font-variant-numeric: tabular-nums; }
.sts-i { display: inline-flex; align-items: center; justify-content: center; width: 15px; height: 15px;
  border-radius: 50%; border: 1px solid #9AA59D; color: #5E6B63; font-size: 0.62rem; font-weight: 700;
  margin-left: 6px; cursor: help; text-transform: none; letter-spacing: 0; vertical-align: 1px; }
.sts-eq { margin-bottom: 8px; }
/* benchmarks */
.bm-track { position: relative; height: 8px; border-radius: 999px; background: #E2E8E0; min-width: 160px; }
.bm-range { position: absolute; top: 0; bottom: 0; border-radius: 999px; background: rgba(30,107,70,0.28); }
.bm-dot { position: absolute; top: 50%; width: 12px; height: 12px; border-radius: 50%;
  transform: translate(-50%, -50%); border: 2px solid #FBFCF9; }
.bm-pill { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 700; }
.pk-top { display: flex; justify-content: space-between; font-size: 0.86rem; }
.pk-name { color: #14231C; font-weight: 600; }
.pk-amt { color: #14231C; font-weight: 700; font-variant-numeric: tabular-nums; }
.pk-est { color: #5E6B63; font-size: 0.68rem; font-weight: 600; border: 1px solid #C3CDC3; border-radius: 6px;
  padding: 0 5px; margin-left: 4px; vertical-align: 1px; }
.pk-bar { height: 6px; border-radius: 999px; background: #E2E8E0; margin: 5px 0 3px; overflow: hidden; }
.pk-bar > div { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #1E6B46, #3B8F63); }
.pk-sub { color: #6F7C74; font-size: 0.74rem; }
.al { display: flex; gap: 12px; padding: 12px 0; border-bottom: 1px solid #E2E8E0; }
.al:last-child { border-bottom: none; }
.al-dot { flex: none; width: 9px; height: 9px; border-radius: 50%; margin-top: 6px; }
.al-main { flex: 1; min-width: 0; }
.al-top { display: flex; justify-content: space-between; gap: 10px; }
.al-title { color: #14231C; font-weight: 700; font-size: 0.92rem; }
.al-imp { color: #14231C; font-weight: 700; font-size: 0.86rem; white-space: nowrap; font-variant-numeric: tabular-nums; }
.al-detail { color: #5E6B63; font-size: 0.8rem; margin-top: 3px; line-height: 1.45; }
.al-act { color: #33433A; font-size: 0.8rem; margin-top: 4px; line-height: 1.45; }
.al-act::before { content: "→ "; color: #1E6B46; font-weight: 700; }

/* cost recommendations */
.rc-k { color: var(--tone); font-size: 0.72rem; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase; }
.rc-top { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.rc-head { color: #14231C; font-size: 1.02rem; font-weight: 700; letter-spacing: -0.01em; margin: 6px 0 8px; line-height: 1.35; }
.rc-imp { color: #14231C; font-weight: 700; font-size: 0.86rem; white-space: nowrap; font-variant-numeric: tabular-nums; }
.rc-ev { color: #5E6B63; font-size: 0.82rem; line-height: 1.5; margin: 0 0 10px; padding-left: 16px; }
.rc-ev li { margin: 2px 0; font-size: 0.82rem !important; line-height: 1.5; }
.rc-sub { color: #6F7C74; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase; margin-top: 4px; }
.rc-act { color: #2A3A31; font-size: 0.84rem; line-height: 1.5; margin: 6px 0 8px; padding-left: 18px; }
.rc-act li { margin: 4px 0; font-size: 0.84rem !important; line-height: 1.5; }
.rc-act li::marker { color: #1E6B46; font-weight: 700; }
.rc-src { color: #6F7C74; font-size: 0.74rem; margin-top: 6px; }
.rc-ok { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px 22px; margin-top: 2px; }
.rc-ok-item { padding: 2px 0 2px 12px; border-left: 3px solid #1E6B46; }
.rc-ok-t { color: #14231C; font-weight: 700; font-size: 0.9rem; }
.rc-ok-b { color: #5E6B63; font-size: 0.8rem; margin-top: 2px; }
[data-testid="stColumn"] > div > [data-testid="stVerticalBlock"] > div:has(.sts) { height: 100%; }

/* loading: no grey placeholder blocks */
[data-testid="stSkeleton"], .stSkeleton { background: transparent !important; opacity: 0 !important; }
[data-testid="stPlotlyChart"] > div { background: transparent !important; }

/* how it works */
.steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; }
.step { padding: 20px; border-radius: 18px; border: 1px solid #D3DBD2;
  background: linear-gradient(180deg, #FBFCF9, #F2F5F0);
  box-shadow: 0 12px 26px -14px rgba(20,35,28,0.26), inset 0 1px 0 rgba(255,255,255,0.9); }
.step-n { color: #1E6B46; font-weight: 800; font-size: 0.8rem; letter-spacing: 0.08em; }
.step-t { color: #14231C; font-weight: 700; font-size: 1.1rem; margin: 6px 0 8px; }
.step-b { color: #5E6B63; font-size: 0.85rem; line-height: 1.55; }

/* ---- type: characterful headline face, readable body ---- */
.brand, .biz, .page-title, .section, .found-head, .empty-title, .step-t, .hero-value, .sts-val, .fva-v,
.lp-h1, .lp-h2, .lp-stat-v { font-family: 'Bricolage Grotesque', 'IBM Plex Sans', sans-serif !important; }
.hero-value, .sts-val, .fva-v { font-weight: 700 !important; letter-spacing: -0.03em; }
.hero-value { color: #14231C; text-shadow: none; }
.pk-amt, .tx-amt, .feed-amt, .al-imp, table.dtable td { font-variant-numeric: tabular-nums; }
.stApp { background:
    radial-gradient(1200px 700px at 0% -10%, rgba(255,255,255,0.75), transparent 60%),
    #E4EBE3 !important; }
[data-testid="stSidebar"] .brand span, .brand span { color: #1E6B46; }


/* bordered containers (Streamlit 1.67 markup) read as paper cards */
[data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] {
  background: linear-gradient(180deg, #FBFCF9, #F2F5F0) !important; border: 1px solid #D3DBD2 !important;
  border-radius: 20px !important; padding: 18px 20px !important;
  box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), 0 1px 2px rgba(20,35,28,0.10), inset 0 1px 0 #FFFFFF !important; }
.reco.warn { background: #FBF4E8 !important; }
.reco.ok { background: #EEF5F0 !important; }

table.dtable, table.dtable th, table.dtable td { border-left: 0 !important; border-right: 0 !important; border-top: 0 !important; }
table.dtable { border: 0 !important; }
table.dtable th { background: transparent !important; color: #6F7C74 !important; }
[data-testid="stMarkdownContainer"]:has(> table.dtable) { overflow-x: auto; }

/* ---- landing hero ---- */
.lp { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 6fr); gap: 40px; align-items: center;
  margin: 0 0 8px; min-height: 520px; }
.lp-eyebrow { display: inline-flex; align-items: center; gap: 8px; color: #1E6B46; font-weight: 600;
  font-size: 0.86rem; letter-spacing: 0.02em; margin-bottom: 18px; }
.lp-eyebrow::before { content: ""; width: 22px; height: 2px; background: #1E6B46; border-radius: 2px; }
.lp-h1 { font-size: clamp(2.6rem, 4.6vw, 4.4rem); line-height: 1.0; font-weight: 750; letter-spacing: -0.02em;
  color: #14231C; margin: 0; font-variation-settings: "opsz" 96; }
.lp-h1 em { font-style: normal; color: #1E6B46; }
.lp-sub { color: #33433A; font-size: 1.08rem; line-height: 1.6; margin: 22px 0 28px; max-width: 470px; }
.lp-cta { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
.lp-btn { display: inline-block; background: linear-gradient(180deg, #2A7D55, #1E6B46); color: #FFFFFF !important;
  text-decoration: none !important; font-weight: 600; padding: 12px 22px; border-radius: 999px;
  box-shadow: 6px 10px 22px -10px rgba(20,35,28,0.55), inset 0 1px 0 rgba(255,255,255,0.22); }
.lp-btn:hover { filter: brightness(1.08); }
.lp-meta { color: #5E6B63; font-size: 0.84rem; }

/* scene: far (blurred dashboard), middle (screen on the counter), near (the alert slip) */
.lp-scene { position: relative; height: 500px; border-radius: 26px; overflow: hidden; isolation: isolate;
  background: linear-gradient(160deg, #F3F6F1 0%, #DCE4DA 70%); box-shadow: inset 0 0 0 1px #D3DBD2; }
.lp-far { position: absolute; inset: -30px -40px 30% 10%; background-size: cover; background-position: left top;
  filter: blur(7px) saturate(0.7); opacity: 0.45; transform: scale(1.05); z-index: 0; }
.lp-far::after { content: ""; position: absolute; inset: 0;
  background: linear-gradient(120deg, rgba(243,246,241,0.95) 0%, rgba(243,246,241,0.35) 45%, rgba(220,228,218,0.6) 100%); }
.lp-light { position: absolute; inset: 0; z-index: 1; pointer-events: none;
  background: radial-gradient(520px 380px at 8% 0%, rgba(255,255,255,0.75), transparent 70%); }
.lp-counter { position: absolute; left: 0; right: 0; bottom: 0; height: 30%; z-index: 2;
  background: linear-gradient(178deg, #C9D3C7 0%, #B3BFB1 8%, #A3B0A1 100%);
  box-shadow: inset 0 2px 0 rgba(255,255,255,0.65), inset 0 -40px 60px -30px rgba(20,35,28,0.35); }
.lp-counter::before { content: ""; position: absolute; inset: 0; opacity: 0.35;
  background: repeating-linear-gradient(90deg, transparent 0 46px, rgba(255,255,255,0.18) 46px 47px); }
.lp-screen { position: absolute; z-index: 3; left: 12%; right: 3%; bottom: 24%; margin: 0;
  background: #17231C; padding: 9px; border-radius: 16px;
  box-shadow: 0 1px 0 rgba(255,255,255,0.25) inset, 22px 26px 40px -16px rgba(20,35,28,0.55); }
.lp-screen img { display: block; width: 100%; border-radius: 9px; }
.lp-screen::after { content: ""; position: absolute; left: 4%; right: -2%; bottom: -16px; height: 22px; z-index: -1;
  background: radial-gradient(closest-side, rgba(20,35,28,0.55), transparent); filter: blur(3px);
  transform: translateX(10px); }
.lp-slip { position: absolute; z-index: 4; left: 4%; bottom: 7%; width: 236px; padding: 16px 18px 20px;
  background: #FFFFFF; border-radius: 6px; transform: rotate(-3deg);
  font-family: 'IBM Plex Mono', monospace !important; font-size: 0.78rem; color: #14231C;
  box-shadow: 0 1px 1px rgba(20,35,28,0.12), 14px 18px 26px -10px rgba(20,35,28,0.45);
  background-image: linear-gradient(135deg, rgba(255,255,255,1) 0%, rgba(240,243,238,1) 100%); }
.lp-slip * { font-family: 'IBM Plex Mono', monospace !important; }
.lp-slip-k { display: flex; align-items: center; gap: 8px; color: #B2362B; font-weight: 600; font-size: 0.72rem;
  letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 10px; }
.lp-slip-k::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: #B2362B;
  box-shadow: 0 0 0 3px rgba(178,54,43,0.15); }
.lp-slip-r { display: flex; justify-content: space-between; gap: 10px; padding: 4px 0; }
.lp-slip-r span:first-child { color: #5E6B63; }
.lp-slip-r b { font-weight: 600; }
.lp-slip-hr { border-top: 1px dashed #B8C3B9; margin: 8px 0 6px; }
.lp-slip-r.tot b { color: #B2362B; }

/* detail: the tightest-month warning, close up */
.lp-thread { width: 2px; height: 70px; margin: 6px auto 6px; border-radius: 2px;
  background: linear-gradient(180deg, transparent, #1E6B46); transform-origin: top; }
.lp-detail { display: grid; grid-template-columns: 1fr; gap: 26px;
  padding: 30px; border-radius: 26px; background: linear-gradient(180deg, #FBFCF9, #F2F5F0);
  border: 1px solid #D3DBD2; box-shadow: 0 14px 30px -14px rgba(20,35,28,0.28), inset 0 1px 0 #FFFFFF; }
.lp-detail-copy { display: grid; grid-template-columns: minmax(0, 6fr) minmax(0, 5fr); gap: 36px; align-items: end; }
.lp-h2 { font-size: clamp(1.6rem, 2.6vw, 2.3rem); line-height: 1.05; font-weight: 750; letter-spacing: -0.03em;
  color: #14231C; margin: 8px 0 14px; }
.lp-p { color: #33433A; font-size: 0.98rem; line-height: 1.6; margin-bottom: 20px; }
.lp-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.lp-stat { padding-left: 12px; border-left: 3px solid var(--c, #1E6B46); }
.lp-stat-v { font-size: 1.45rem; font-weight: 700; color: #14231C; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
.lp-stat-l { color: #5E6B63; font-size: 0.76rem; margin-top: 2px; line-height: 1.35; }
.lp-next { text-align: center; color: #5E6B63; font-size: 0.84rem; font-weight: 600; margin: 26px 0 14px; }

@media (max-width: 900px) {
  .lp { grid-template-columns: 1fr; gap: 24px; }
  .lp { min-height: 0; }
  .lp-scene { height: 380px; }
  .lp-screen { left: 8%; right: 4%; }
  .lp-slip { width: 200px; font-size: 0.7rem; }
  .lp-detail-copy { grid-template-columns: 1fr; gap: 18px; }
}


/* welcome page */
[role="dialog"] [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] { background: none !important;
  border: none !important; box-shadow: none !important; padding: 0 !important; }
.wl-top { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; margin: -0.6rem 0 28px; }
.wl-top .brand { font-size: 1.45rem; }
.wl-tag { color: #5E6B63; font-size: 0.84rem; }
.lp-meta { margin-top: 10px; }
.lp-detail-copy { margin-top: 6px; }
.side-user { color: #5E6B63; font-size: 0.78rem; margin: 18px 0 8px; padding-top: 14px; border-top: 1px solid #D3DBD2; }
.side-user b { color: #14231C; }

/* scroll motion: the screen recedes, the thread draws, the chart zooms to the tight month */
@supports (animation-timeline: view()) {
  @media (prefers-reduced-motion: no-preference) {
    .lp-screen { animation: lp-recede linear both; animation-timeline: view(); animation-range: exit 0% exit 90%; }
    .lp-slip { animation: lp-lift linear both; animation-timeline: view(); animation-range: exit 0% exit 90%; }
    .lp-thread { animation: lp-draw linear both; animation-timeline: view(); animation-range: entry 0% cover 50%; }
    .st-key-lp_detail { animation: lp-rise linear both; animation-timeline: view(); animation-range: entry 0% entry 70%; }
  }
}
@keyframes lp-recede { to { transform: translateY(-24px) scale(0.95); filter: blur(1.5px); } }
@keyframes lp-lift { to { transform: rotate(-3deg) translate(30px, -60px); } }
@keyframes lp-draw { from { transform: scaleY(0); } to { transform: scaleY(1); } }
@keyframes lp-rise { from { opacity: 0.25; transform: translateY(40px); } to { opacity: 1; transform: none; } }
@keyframes lp-fade { from { opacity: 0; } to { opacity: 1; } }

/* ---- glass navigation (sidebar on desktop and tablet, a swipeable row on phones) ---- */
.st-key-sidenav { gap: 8px !important; margin-top: 4px; }
.st-key-sidenav .stButton button, .st-key-mnav .stButton button {
  justify-content: flex-start !important; text-align: left; gap: 12px;
  min-height: 50px; padding: 12px 16px !important; border-radius: 16px !important;
  background: linear-gradient(135deg, rgba(255,255,255,0.62), rgba(255,255,255,0.28)) !important;
  border: 1px solid rgba(255,255,255,0.75) !important;
  -webkit-backdrop-filter: blur(14px) saturate(150%); backdrop-filter: blur(14px) saturate(150%);
  box-shadow: 0 10px 24px -14px rgba(20,35,28,0.35), 0 1px 2px rgba(20,35,28,0.06),
              inset 0 1px 0 rgba(255,255,255,0.95), inset 0 -1px 0 rgba(20,35,28,0.04) !important;
  color: #33433A !important; cursor: pointer;
  transition: transform .18s ease, box-shadow .18s ease, background .18s ease, color .18s ease; }
.st-key-sidenav .stButton button p, .st-key-mnav .stButton button p { font-weight: 600 !important; font-size: 0.95rem;
  color: inherit !important; text-align: left; }
.st-key-sidenav .stButton button [data-testid="stIconMaterial"], .st-key-mnav .stButton button [data-testid="stIconMaterial"] {
  color: #1E6B46; font-size: 1.25rem; }
.st-key-sidenav .stButton button > div, .st-key-mnav .stButton button > div { justify-content: flex-start !important; width: 100%; }
.st-key-sidenav .stButton button:hover, .st-key-mnav .stButton button:hover {
  background: linear-gradient(135deg, rgba(255,255,255,0.85), rgba(255,255,255,0.45)) !important;
  color: #14231C !important; transform: translateX(2px);
  box-shadow: 0 14px 28px -14px rgba(20,35,28,0.40), inset 0 1px 0 #FFFFFF !important; }
.st-key-sidenav .stButton button:focus-visible, .st-key-mnav .stButton button:focus-visible {
  outline: 2px solid rgba(30,107,70,0.55); outline-offset: 2px; }
.st-key-sidenav .stButton button[kind="primary"], .st-key-mnav .stButton button[kind="primary"],
.st-key-sidenav [data-testid="stBaseButton-primary"], .st-key-mnav [data-testid="stBaseButton-primary"] {
  background: linear-gradient(135deg, rgba(48,140,96,0.95), rgba(26,96,63,0.95)) !important;
  border: 1px solid rgba(255,255,255,0.35) !important; color: #FFFFFF !important;
  box-shadow: 0 12px 26px -10px rgba(30,107,70,0.55), inset 0 1px 0 rgba(255,255,255,0.35) !important; }
.st-key-sidenav [data-testid="stBaseButton-primary"] [data-testid="stIconMaterial"],
.st-key-mnav [data-testid="stBaseButton-primary"] [data-testid="stIconMaterial"] { color: #FFFFFF; }
.st-key-sidenav [data-testid="stBaseButton-primary"]:hover { transform: translateX(2px); filter: brightness(1.05); }
.nav-sep { height: 1px; margin: 10px 4px 2px; background: linear-gradient(90deg, transparent, rgba(20,35,28,0.14), transparent); }
.nav-label { color: #6F7C74; font-size: 0.68rem; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase;
  margin: 6px 4px 0; }
[data-testid="stSidebar"] .side-tag { margin-bottom: 16px; }
[data-testid="stSidebar"] .ai-status { margin-top: 18px; }
/* phone row: hidden while the sidebar is on screen */
.st-key-mnav { display: none !important; }
/* clickable dataset pill in the header */
.st-key-ds_pill button { border-radius: 999px !important; border: 1px solid rgba(30,107,70,0.35) !important;
  background: rgba(30,107,70,0.08) !important; color: #1E6B46 !important; padding: 6px 14px !important;
  min-height: 0 !important; box-shadow: none !important; }
.st-key-ds_pill button p { color: #1E6B46 !important; font-size: 0.8rem !important; font-weight: 600 !important; }
.st-key-ds_pill button:hover { background: rgba(30,107,70,0.14) !important; }
.st-key-topbar { align-items: center; margin-bottom: 14px; }
.st-key-topbar .topbar { margin: 0; }
/* data & uploads page */
.ds-t { font-weight: 700; color: #14231C; font-size: 1.02rem; }
.ds-b { color: #5E6B63; font-size: 0.84rem; margin: 4px 0 12px; line-height: 1.45; min-height: 2.4em; }
.ds-on { display: inline-block; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
  color: #1E6B46; background: rgba(30,107,70,0.10); border-radius: 999px; padding: 2px 10px; margin-left: 8px;
  vertical-align: middle; }

/* ---- tablet and phone: narrow screens, plus touch tablets in landscape (mouse desktops are unchanged) ---- */
@media (max-width: 1024px), (hover: none) and (pointer: coarse) and (max-width: 1400px) {
  .block-container { padding-left: 1.4rem; padding-right: 1.4rem; }
  /* columns wrap onto a new row instead of squeezing below a readable width */
  [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; }
  [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { min-width: min(100%, 230px) !important; }
  /* tabs: one swipeable row instead of a stretched multi-line pill */
  [role="tablist"] { flex-wrap: nowrap !important; overflow-x: auto; overflow-y: hidden; width: auto; max-width: 100%;
    scrollbar-width: none; -webkit-overflow-scrolling: touch; overscroll-behavior-x: contain; }
  [role="tablist"]::-webkit-scrollbar { display: none; }
  [role="tab"] { flex: none !important; padding: 8px 14px !important; }
  [role="tab"] p { white-space: nowrap; }
  [data-testid="stMetricValue"] > div { font-size: clamp(1.35rem, 3.2vw, 2rem) !important; }
  .hero-value { font-size: 2.8rem; }
  .fva-right { min-width: 0; max-width: none; flex-basis: 100%; }
  .lp-slip { animation: none !important; }
}
@media (max-width: 640px) {
  .block-container { padding: 1.2rem 1rem 3rem; }
  .st-key-mnav { display: flex !important; flex-wrap: nowrap !important; overflow-x: auto; gap: 8px !important;
    margin: 22px -1rem 8px; padding: 4px 1rem 10px; scrollbar-width: none; -webkit-overflow-scrolling: touch;
    overscroll-behavior-x: contain; }
  .st-key-mnav::-webkit-scrollbar { display: none; }
  .st-key-mnav > div { flex: none !important; width: auto !important; }
  .st-key-mnav .stButton button { min-height: 42px; padding: 8px 14px !important; border-radius: 999px !important; }
  .st-key-mnav .stButton button p { white-space: nowrap; font-size: 0.88rem; }
  .st-key-mnav .stButton button:hover { transform: none; }
  .topbar { flex-wrap: wrap; align-items: flex-start; gap: 10px; margin-bottom: 14px; }
  .pill { max-width: 100%; }
  .biz, .page-title { font-size: 1.35rem; }
  [role="tab"] { padding: 7px 12px !important; }
  [data-testid="stMetric"] { padding: 14px 16px; }
  [data-testid="stMetricValue"] > div { font-size: 1.6rem !important; }
  .hero-value, .sts-val { font-size: 2.3rem; }
  .fva { padding: 18px; gap: 18px; }
  .fva-nums { gap: 22px; }
  .fva-v { font-size: 1.6rem; }
  .found, .sts { padding: 16px; }
  .found-grid, .rc-ok, .steps { grid-template-columns: 1fr; }
  .reco { flex-direction: column; gap: 4px; padding: 12px 14px; }
  .empty { margin: 24px auto; padding: 28px 20px; }
  [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] { padding: 14px 14px !important; }
  table.dtable { font-size: 0.82rem; }
  table.dtable th, table.dtable td { padding-left: 6px; padding-right: 6px; }
  .wl-top { margin-bottom: 18px; }
  .lp-sub { font-size: 1rem; margin: 16px 0 22px; }
  .lp-scene { height: 300px; border-radius: 20px; }
  .lp-screen { left: 6%; right: 3%; bottom: 26%; padding: 6px; border-radius: 12px; }
  .lp-slip { width: 196px; padding: 11px 12px 13px; font-size: 0.64rem; bottom: 5%; left: 3%; }
  .lp-slip-r span, .lp-slip-r b { white-space: nowrap; }
  .lp-slip-k { font-size: 0.6rem; margin-bottom: 6px; }
  .lp-slip-r { padding: 2px 0; }
  .lp-detail { padding: 18px; }
  .lp-stats { grid-template-columns: 1fr; gap: 10px; }
  .lp-thread { height: 44px; }
  [data-testid="stChatMessage"] { padding: 0.6rem 0.4rem; }
}
</style>
""", unsafe_allow_html=True)


def styled(fig: go.Figure, height: int, **extra) -> go.Figure:
    """Dark, minimal chart styling shared by every chart."""
    fig.update_layout(
        template="plotly_white", height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="IBM Plex Sans, sans-serif", color=MUTED, size=12), margin=dict(t=10, b=10, l=10, r=10),
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#CBD5CC", font=dict(color=INK, family="IBM Plex Sans")),
        legend=dict(orientation="h", y=-0.12, font=dict(color=MUTED)), barcornerradius=5,
    )
    fig.update_xaxes(showgrid=False, zeroline=False, linecolor=LINE)
    fig.update_yaxes(gridcolor=LINE, zeroline=False)
    fig.update_layout(**extra)
    return fig


CHART_CFG = {"displayModeBar": False}


# --------------------------------------------------------------------------- setup
def api_key() -> str | None:
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:  # no secrets file
        key = None
    return key or os.environ.get("ANTHROPIC_API_KEY")


@st.cache_data(show_spinner=False)
def load_and_label(file_bytes: bytes | None, opening_balance: float, _key_present: bool,
                   append: bool = False) -> tuple[pd.DataFrame, int, dict | None]:
    import io

    report = None
    if file_bytes is not None and len(file_bytes) == 0:
        raise ValueError("That file is empty. Export the statement again from your bank and upload it.")
    if file_bytes and len(file_bytes) > MAX_FILE_MB * 1024 * 1024:
        raise ValueError(f"That file is larger than {MAX_FILE_MB} MB. Export a shorter date range and try again.")
    client = llm.get_client(api_key())

    def column_mapper(columns: list[dict]) -> dict:
        # used only when header names and column contents can't settle the columns; Claude sees the header text
        # and each column's kind (dates / numbers / text), never the transaction values
        if client is None or not ai_budget_left():
            return {}
        count_ai_call()
        return llm.map_columns(client, columns)

    if append and file_bytes:
        base = D.load_csv(D.DEMO_PATH)
        new = D.load_csv(io.BytesIO(file_bytes), column_mapper)
        report = dict(new.attrs.get("import_report", {}))
        overlap = new["date"] <= base["date"].max()
        report["already_in_history"] = int(overlap.sum())
        new = new[~overlap].copy()
        if report.get("bank_opening") is not None and "balance" in new.columns and len(new) \
                and pd.notna(new["balance"].iloc[0]):
            # reconcile from where the new rows start, not from the first (already known) row of the file
            report["bank_opening"] = round(float(new["balance"].iloc[0] - new["amount"].iloc[0]), 2)
        if new.empty:
            raise ValueError("Every transaction in that file is already in the history (nothing newer than "
                             f"{base['date'].max():%b %d, %Y}).")
        # continue the running balance from where the history ends
        new["balance"] = (float(base["balance"].iloc[-1]) + new["amount"].cumsum()).round(2)
        report["added"] = len(new)
        report["date_range"] = (new["date"].min(), new["date"].max())
        report["cs_opening"] = round(float(base["balance"].iloc[-1]), 2)
        report["cs_closing"] = round(float(new["balance"].iloc[-1]), 2)
        raw = pd.concat([base, new], ignore_index=True)
    else:
        raw = D.load_csv(io.BytesIO(file_bytes), column_mapper) if file_bytes is not None else D.load_csv(D.DEMO_PATH)
        if file_bytes:
            report = dict(raw.attrs.get("import_report", {}))
            report["added"] = report.get("kept", len(raw))
    df = D.apply_rules(raw)
    keys = D.uncategorized_keys(df)
    labelled = 0
    if keys and client and ai_budget_left():
        count_ai_call()
        keys = keys[:300]  # bounds the cost of one upload; anything beyond stays Other Income / Other Expense
        sign = {}
        key_series = df["description"].map(D.description_key)
        for k in keys:
            amt = df.loc[key_series == k, "amount"]
            sign[k] = "money in" if amt.sum() > 0 else "money out"
        try:
            labels = llm.categorize_keys(client, sign)
            df = D.apply_llm_labels(df, labels)
            labelled = len(labels)
        except Exception as exc:  # fall back to Other Income / Other Expense
            st.session_state["label_error"] = llm.friendly_error(exc)
    out = D.finalize(df, None if "balance" in raw.columns else opening_balance)
    if report is not None and not append:
        report["cs_opening"] = round(float(out["balance"].iloc[0] - out["amount"].iloc[0]), 2)
        report["cs_closing"] = round(float(out["balance"].iloc[-1]), 2)
    return out, labelled, report


# the report is cached per dataset; the export code's fingerprint is part of the key, so a restyle in
# export.py is picked up after a deploy instead of serving the workbook built by the previous version
EXPORT_VERSION = hashlib.sha1(Path(D.__file__).with_name("export.py").read_bytes()).hexdigest()[:12]


@st.cache_data(show_spinner=False)
def excel_report(data_key: int, _df, _hist, _table, method: str, code_version: str = EXPORT_VERSION) -> bytes:
    return build_excel(_df, _hist, _table, method)


def money(x: float) -> str:
    x = round(float(x))
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def short_money(x: float) -> str:
    a = abs(x)
    s = f"${a / 1e6:.2f}M" if a >= 1e6 else f"${a / 1e3:.1f}K" if a >= 1e4 else f"${a:,.0f}"
    return "-" + s if x < 0 else s


# --------------------------------------------------------------------------- data workspace
# Uploaded files live in session_state (not in the uploader widget), so they survive switching
# datasets, tabs and menus for the whole session.
import html as _html

st.session_state.setdefault("files", {})
st.session_state.setdefault("opening_val", 0.0)
st.session_state.setdefault("workspaces", {})
st.session_state.setdefault("ai_used", 0)  # AI calls this browser session, across every dataset
st.session_state.setdefault("page", "dash")
st.session_state.setdefault("ds_mode", "history")
MODES = {"history": "Sample history", "append": "History + new month", "own": "Own bank export"}
MODE_CAPTIONS = ["Blue Bean Café · Nov 2023 – Oct 2026", "Append a new month to the history",
                 "Analyse a complete export"]
FILE_TYPES = ["csv", "xlsx", "xls"]
PAGES = [("dash", "Dashboard", ":material/space_dashboard:"),
         ("fc", "Forecast", ":material/show_chart:"),
         ("sc", "Scenarios", ":material/tune:"),
         ("cmp", "Compare", ":material/compare_arrows:"),
         ("chat", "Ask CashSight", ":material/forum:"),
         ("brief", "Briefing", ":material/article:"),
         ("how", "How it works", ":material/info:")]
DATA_PAGE = ("data", "Data & uploads", ":material/upload_file:")


def go_to(page: str) -> None:
    st.session_state.page = page


def set_mode(m: str) -> None:
    st.session_state.ds_mode = m


def nav_buttons(prefix: str) -> None:
    """The page menu: big glass buttons, the whole button is the click target."""
    current = st.session_state.page
    for key, label, icon in PAGES + [DATA_PAGE]:
        if key == "data" and prefix == "nav":
            st.markdown("<div class='nav-sep'></div>", unsafe_allow_html=True)
        st.button(label, key=f"{prefix}_{key}", icon=icon, use_container_width=True,
                  type="primary" if key == current else "secondary", on_click=go_to, args=(key,))


def _store_upload(slot: str) -> None:
    f = st.session_state.get(f"up_{slot}")
    if f is not None:
        st.session_state.files[slot] = {"name": f.name, "bytes": f.getvalue()}


def load_error_text(exc: Exception) -> str:
    """A plain message for any file that can't be read (never a raw technical error)."""
    msg = str(exc)
    if isinstance(exc, ValueError) and msg and not any(t in msg for t in ("Error tokenizing", "C error", "codec",
                                                                          "No columns to parse", "positional")):
        return msg
    return ("CashSight couldn't read that file. Upload the CSV or Excel export from your bank's website, "
            "with a date, a description and an amount (or debit and credit) column.")


@st.cache_resource
def _ai_usage() -> dict:
    return {"hour": None, "calls": 0}


def ai_budget_left() -> bool:
    """Shared hourly cap on AI calls across every visitor of the public link."""
    import time
    u, hour = _ai_usage(), int(time.time() // 3600)
    if u["hour"] != hour:
        u["hour"], u["calls"] = hour, 0
    return u["calls"] < MAX_AI_CALLS_PER_HOUR


def count_ai_call() -> None:
    _ai_usage()["calls"] += 1


@st.cache_data(show_spinner=False)
def get_forecast(data_key, _df):
    return forecast_cashflow(_df)


def go_data_button() -> None:
    _, mid, _ = st.columns([2, 1, 2])
    mid.button("Open Data & uploads", key="go_data", type="primary", icon=":material/upload_file:",
               use_container_width=True, on_click=go_to, args=("data",))


def empty_state(title: str, body: str) -> None:
    st.markdown(f"<div class='empty'><div class='empty-title'>{title}</div>"
                f"<div class='empty-body'>{body}</div></div>", unsafe_allow_html=True)


has_key = bool(api_key())

# --------------------------------------------------------------------------- welcome page + login
ASSETS = Path(__file__).parent / "assets"


def img_uri(name: str) -> str:
    """Inline a screenshot from assets/ as a data URI ('' if it is missing)."""
    path = ASSETS / name
    # keyed on the file's size and time too, so a new screenshot shows without rebooting the app
    return _img_uri(name, path.stat().st_mtime_ns if path.exists() else 0, path.stat().st_size if path.exists() else 0)


@st.cache_data(show_spinner=False)
def _img_uri(name: str, mtime: int, size: int) -> str:
    path = ASSETS / name
    if not path.exists():
        return ""
    mime = "image/webp" if path.suffix == ".webp" else "image/jpeg" if path.suffix in (".jpg", ".jpeg") else "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def payroll_month(frame: pd.DataFrame) -> float:
    v = -frame[frame["category"].isin(["Payroll", "Payroll Taxes"])].groupby("month")["amount"].sum().tail(6).mean()
    return float(v) if pd.notna(v) else 0.0


def cash_plan(frame: pd.DataFrame, tab: pd.DataFrame) -> dict:
    """Tightest forecast month vs one month of payroll (facts only: advice comes from Ask CashSight)."""
    worst = tab["balance_low"].idxmin()
    low = float(tab.loc[worst, "balance_low"])
    pay = payroll_month(frame)
    gap = max(pay - low, 0.0)
    if pay <= 0:  # no payroll found in these books: measure against zero instead
        gap = 0.0
        summary = (f"No payroll found in these books. The bad-case balance at the tightest point ({worst:%b %Y}) "
                   f"is {money(low)}" + (", below zero." if low < 0 else "."))
    elif gap <= 0:
        summary = (f"Cash covers a full month of payroll in every month ahead, even in a bad month. "
                   f"Headroom at the tightest point ({worst:%b %Y}): {money(low - pay)}.")
    else:
        summary = f"In a bad month the balance is {money(gap)} short of one month of payroll in {worst:%B %Y}."
    return {"worst": worst, "low": low, "payroll": pay, "gap": gap, "summary": summary}


def forecast_figure(series: list[tuple], height: int = 420) -> go.Figure:
    """series: (history_df, table_df, line_color, band_rgba, label_suffix, history_color)"""
    fig = go.Figure()
    for hist_s, tab_s, color, band, suffix, hcolor, months in series:
        ht = hist_s.tail(months)
        fig.add_scatter(x=ht.index, y=ht["end_balance"], name=f"Actual{suffix}", mode="lines",
                        line=dict(color=hcolor, width=2.4, shape="spline", smoothing=0.4),
                        hovertemplate="%{x|%b %Y}<br><b>%{y:$,.0f}</b><extra></extra>")
        sx, sy = ht.index[-1], ht["end_balance"].iloc[-1]
        if band:
            fig.add_scatter(x=[sx] + list(tab_s.index) + list(tab_s.index[::-1]) + [sx],
                            y=[sy] + list(tab_s["balance_high"]) + list(tab_s["balance_low"][::-1]) + [sy],
                            fill="toself", fillcolor=band, line=dict(width=0), mode="lines",
                            name=f"80% range{suffix}", hoverinfo="skip")
        fig.add_scatter(x=[sx] + list(tab_s.index), y=[sy] + list(tab_s["balance"]), name=f"Forecast{suffix}",
                        mode="lines+markers", marker=dict(size=5, color=color),
                        line=dict(color=color, width=2.4, dash="dot", shape="spline", smoothing=0.4),
                        hovertemplate="%{x|%b %Y}<br><b>%{y:$,.0f}</b><extra></extra>")
    return fig


def auth_users() -> dict[str, str]:
    """Login accounts from Streamlit secrets ([auth.users] name = "password"). Empty when not configured."""
    try:
        users = st.secrets.get("auth", {}).get("users", {})
        return {str(k): str(v) for k, v in dict(users).items()}
    except Exception:  # no secrets file
        return {}


def enter_demo() -> None:
    st.session_state.auth = {"mode": "demo", "name": "Demo"}
    st.session_state.logged_out = False


@st.dialog("Log in to CashSight")
def login_dialog() -> None:
    users = auth_users()
    if not users:
        st.markdown("<div class='body-muted'>Logins aren't set up on this deployment yet. Use <b>Try the demo</b> "
                    "to explore the sample café.</div>", unsafe_allow_html=True)
        if st.button("Try the demo", type="primary", use_container_width=True, key="demo_dialog"):
            enter_demo()
            st.rerun()  # a button inside a dialog only reruns the dialog; this closes it and opens the demo
        return
    with st.form("login", border=False):
        user = st.text_input("Username")
        pw = st.text_input("Password", type="password")
        sent = st.form_submit_button("Log in", type="primary", use_container_width=True)
    if sent:
        expected = users.get(user.strip())
        if expected is not None and hmac.compare_digest(pw.encode(), expected.encode()):
            st.session_state.auth = {"mode": "user", "name": user.strip()}
            st.session_state.logged_out = False
            st.rerun()
        st.error("That username and password don't match.")


def warning_chart(hist_s: pd.DataFrame, tab_s: pd.DataFrame, plan: dict) -> go.Figure:
    """The live forecast with the bad-case band, one month of payroll and the tightest month marked."""
    worst, low, pay = plan["worst"], plan["low"], plan["payroll"]
    fig = forecast_figure([(hist_s, tab_s, IN_COLOR, "rgba(30,107,70,0.14)", "", INK, 9)])
    fig.add_vrect(x0=worst - pd.Timedelta(days=14), x1=worst + pd.Timedelta(days=14),
                  fillcolor="rgba(178,54,43,0.07)", line_width=0, layer="below")
    if pay:
        fig.add_hline(y=pay, line_dash="dot", line_color=OUT_COLOR, line_width=1.2,
                      annotation_text=f"One month of payroll ≈ {money(pay)}", annotation_position="top left",
                      annotation_font_color=OUT_COLOR)
    fig.add_scatter(x=[worst], y=[low], mode="markers", showlegend=False,
                    marker=dict(size=13, color="#FFFFFF", line=dict(color=OUT_COLOR, width=3)),
                    hovertemplate="%{x|%b %Y} bad case<br><b>%{y:$,.0f}</b><extra></extra>")
    fig.add_annotation(x=worst, y=low, text=f"<b>{worst:%b %Y}</b> · bad case {money(low)}", showarrow=True,
                       arrowcolor=OUT_COLOR, arrowwidth=1.4, ax=-120, ay=34, font=dict(color=OUT_COLOR, size=13),
                       bgcolor="rgba(255,255,255,0.92)", bordercolor=OUT_COLOR, borderwidth=1, borderpad=5)
    top = float(max(tab_s["balance_high"].max(), hist_s["end_balance"].tail(9).max(), pay or 0))
    styled(fig, 390, yaxis=dict(tickformat="$~s", range=[0, top * 1.12]), hovermode="x unified",
           legend=dict(orientation="h", y=-0.14, font=dict(color=MUTED)))
    fig.update_xaxes(tickformat="%b %Y")
    return fig


def welcome(frame: pd.DataFrame, fc_) -> None:
    """Landing page shown before the app: headline, the product on a counter, and its early warning, live."""
    st.markdown("<style>[data-testid='stSidebar'], [data-testid='stSidebarCollapsedControl'], "
                "[data-testid='stExpandSidebarButton'] { display: none !important; }</style>", unsafe_allow_html=True)
    tab = fc_.table
    plan = cash_plan(frame, tab)
    worst, low, pay, gap = plan["worst"], plan["low"], plan["payroll"], plan["gap"]
    screen, far = img_uri("hero-forecast.jpg"), img_uri("hero-dashboard.jpg")
    slip_rows = (f"<div class='lp-slip-r'><span>Tightest month</span><b>{worst:%b %Y}</b></div>"
                 f"<div class='lp-slip-r'><span>Bad-case balance</span><b>{money(low)}</b></div>"
                 f"<div class='lp-slip-r'><span>1 month payroll</span><b>{money(pay)}</b></div>"
                 "<div class='lp-slip-hr'></div>"
                 + (f"<div class='lp-slip-r tot'><span>Payroll gap, {worst:%b}</span><b>{money(gap)}</b></div>" if gap
                    else "<div class='lp-slip-r'><span>Payroll</span><b>Covered</b></div>"))
    scene = (
        "<div class='lp-scene'>"
        + (f"<div class='lp-far' style=\"background-image:url('{far}')\"></div>" if far else "")
        + "<div class='lp-light'></div><div class='lp-counter'></div>"
        + (f"<figure class='lp-screen'><img src='{screen}' alt='CashSight forecast for a café'></figure>" if screen else "")
        + f"<div class='lp-slip'><div class='lp-slip-k'>Cash alert</div>{slip_rows}</div></div>")
    st.markdown("<div class='wl-top'><div class='brand'>Cash<span>Sight</span></div></div>", unsafe_allow_html=True)
    left, right = st.columns([5, 6], gap="large", vertical_alignment="center")
    with left:
        st.markdown(
            "<div class='lp-eyebrow'>Cash-flow forecasting for small businesses</div>"
            "<div class='lp-h1'>Know months ahead if you can <em>make payroll.</em></div>"
            "<div class='lp-sub'>Upload your bank export. CashSight cleans it, forecasts the next six months and "
            "tells you which month cash gets tight, while there is still time to fix it.</div>", unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        b1.button("Try the demo", type="primary", on_click=enter_demo, use_container_width=True, key="demo_top")
        if b2.button("Log in", use_container_width=True, key="login_top"):
            login_dialog()
        st.markdown("<div class='lp-meta'>The demo opens Blue Bean Café, a sample café with three years of bank "
                    "data.</div>", unsafe_allow_html=True)
    with right:
        st.markdown(scene, unsafe_allow_html=True)

    if gap:
        h2 = "It spots the tight month before it arrives."
        p = (f"CashSight forecasts every month with a bad-case range and checks it against what payroll costs. "
             f"For Blue Bean, {worst:%B %Y} is the month to watch: in a bad month the bank balance falls to "
             f"{money(low)}, short of one {money(pay)} payroll. Ask CashSight can talk through the options.")
    else:
        h2 = "It checks every month ahead against payroll."
        p = plan["summary"]
    stats = (f"<div class='lp-stat' style='--c:#B2362B'><div class='lp-stat-v'>{money(low)}</div>"
             f"<div class='lp-stat-l'>Bad-case balance, {worst:%b %Y}</div></div>"
             f"<div class='lp-stat' style='--c:#5E6B63'><div class='lp-stat-v'>{money(pay)}</div>"
             "<div class='lp-stat-l'>One month of payroll</div></div>"
             f"<div class='lp-stat'><div class='lp-stat-v'>{money(gap) if gap else 'Covered'}</div>"
             f"<div class='lp-stat-l'>{'Short of one payroll in a bad month' if gap else 'Headroom at the low point'}"
             "</div></div>")
    st.markdown("<div class='lp-thread'></div>", unsafe_allow_html=True)
    with st.container(border=True, key="lp_detail"):
        st.markdown(f"<div class='lp-eyebrow'>Early warning</div><div class='lp-h2'>{h2}</div>", unsafe_allow_html=True)
        st.plotly_chart(warning_chart(fc_.history, tab, plan), use_container_width=True, config=CHART_CFG)
        st.markdown(f"<div class='lp-detail-copy'><div class='lp-p'>{_html.escape(p)}</div>"
                    f"<div class='lp-stats'>{stats}</div></div>", unsafe_allow_html=True)
    st.markdown("<div class='lp-next'>Explore three years of a sample café's books</div>",
                unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1, 1])
    mid.button("Try the demo", type="primary", on_click=enter_demo, use_container_width=True, key="demo_bottom")


# ?demo=1 opens the demo directly, but only until the visitor logs out: otherwise the link would
# sign them straight back in and Log out would appear to do nothing.
if (st.query_params.get("demo") == "1" and not st.session_state.get("auth")
        and not st.session_state.get("logged_out")):
    enter_demo()
if not st.session_state.get("auth"):
    _wdf, _, _ = load_and_label(None, 0.0, has_key, False)
    welcome(_wdf, get_forecast(("history", len(_wdf)), _wdf))
    st.stop()

page = st.session_state.page
mode = st.session_state.ds_mode
slot = None if mode == "history" else mode
with st.sidebar:
    st.markdown("<div class='brand'>Cash<span>Sight</span></div>"
                "<div class='side-tag'>Cash-flow intelligence for small businesses</div>", unsafe_allow_html=True)
    with st.container(key="sidenav"):
        nav_buttons("nav")
    st.markdown(
        "<div class='ai-status'><span class='dot' style='background:{c}'></span>AI analyst · {s}</div>".format(
            c="#1E6B46" if has_key else "#8D9991", s="Connected" if has_key else "Offline (no API key)"),
        unsafe_allow_html=True)
    st.markdown("<div class='side-foot'>Sample data is synthetic. Not tax or financial advice.</div>",
                unsafe_allow_html=True)
    who = st.session_state.auth
    st.markdown("<div class='side-user'>" + ("Demo mode · sample data" if who["mode"] == "demo" else
                f"Signed in as <b>{_html.escape(who['name'])}</b>") + "</div>", unsafe_allow_html=True)
    if st.button("Log out", key="logout", use_container_width=True):
        for k in list(st.session_state.keys()):  # data, chat, scenarios, page: nothing carries over
            if k != "ai_used":  # the per-session AI question limit survives a log out
                del st.session_state[k]
        st.session_state.logged_out = True
        st.query_params.clear()  # drop ?demo=1 so the welcome page stays up
        st.rerun()

# --------------------------------------------------------------------------- load datasets
with st.spinner("Preparing your books..."):
    base_df, base_llm, _ = load_and_label(None, 0.0, has_key, False)
    base_fc = get_forecast(("history", len(base_df)), base_df)

    upd = upd_err = None
    append_file = st.session_state.files.get("append")
    if append_file:
        try:
            upd_df, upd_llm, upd_report = load_and_label(append_file["bytes"], 0.0, has_key, True)
            upd_fc = get_forecast(("append", hash(append_file["bytes"])), upd_df)
            upd = (upd_df, upd_llm, upd_report, upd_fc)
        except Exception as exc:  # any unreadable file gets a plain message, never a traceback
            upd_err = load_error_text(exc)

    import_report = None
    own_err = None
    if mode == "history":
        df, n_llm, fc = base_df, base_llm, base_fc
    elif mode == "append":
        if upd is None:
            if page != "data":
                if upd_err:
                    empty_state("That file couldn't be used", _html.escape(upd_err))
                else:
                    empty_state("Add a new month to the history",
                                "Open <b>Data & uploads</b> and upload the latest bank export. CashSight cleans it, "
                                f"appends it after {base_df['date'].max():%b %d, %Y}, carries the balance forward and "
                                "reconciles it against the bank's own balance. Then use <b>Compare</b> to see what changed.")
                go_data_button()
                st.stop()
            df, n_llm, fc = base_df, base_llm, base_fc
        else:
            df, n_llm, import_report, fc = upd
    else:
        own = st.session_state.files.get("own")
        own_err = None
        if own:
            try:
                # read and categorise once per file; the opening balance is applied afterwards so changing it
                # doesn't re-run the AI categorisation (and its wait) every time
                df, n_llm, import_report = load_and_label(own["bytes"], 0.0, has_key, False)
                if import_report is not None and not import_report.get("has_balance"):
                    opening = float(st.session_state.opening_val)
                    df = df.assign(balance=(df["balance"] + opening).round(2))
                    import_report = {**import_report, "cs_opening": round(import_report["cs_opening"] + opening, 2),
                                     "cs_closing": round(import_report["cs_closing"] + opening, 2)}
                fc = get_forecast(("own", hash(own["bytes"]), float(st.session_state.opening_val)), df)
            except Exception as exc:  # any unreadable file gets a plain message, never a traceback
                own_err = load_error_text(exc)
        if not own or own_err:
            if page != "data":
                if own_err:
                    empty_state("That file couldn't be used", _html.escape(own_err))
                else:
                    empty_state("Analyse your own bank export",
                                "Open <b>Data & uploads</b> and upload a CSV or Excel export with at least three full "
                                "months of transactions. CashSight cleans and categorises it, then builds the "
                                "dashboard, forecast and reports.")
                go_data_button()
                st.stop()
            df, n_llm, fc = base_df, base_llm, base_fc

tb = ToolBox(df, fc)
hist, table = fc.history, fc.table
append = mode == "append"
file_bytes = (st.session_state.files.get(slot) or {}).get("bytes") if slot else None
data_id = hash((mode, file_bytes or b"history", len(df), float(st.session_state.opening_val) if mode == "own" else 0))

report_html = None
if import_report:
    r = import_report
    dr = r.get("date_range")
    lines = [f"<b style='color:#14231C'>{r.get('added', 0):,}</b> transactions imported"
             + ((f" · {dr[0]:%b %d}" + (f", {dr[0]:%Y}" if dr[0].year != dr[1].year else "")
                  + f" – {dr[1]:%b %d, %Y}") if dr else "")]
    fixes = []
    roles = {"date": "Date", "description": "Description", "amount": "Amount", "debit": "Money out",
             "credit": "Money in", "balance": "Balance", "sign": "Debit/credit type"}
    used = r.get("columns_used") or {}
    if used:
        fixes.append("Read " + ", ".join(f"{roles[k]} from \u201c{_html.escape(str(v))}\u201d"
                                         for k, v in sorted(used.items(), key=lambda kv: list(roles).index(kv[0]))))
    if r.get("detected_by") == "ai":
        fixes.append("Columns matched by Claude from the header names (no transaction values were sent)")
    sheets = r.get("sheets") or []
    if r.get("sheets_in_file", 0) > 1 and sheets:
        fixes.append(f"Used {len(sheets)} of {r['sheets_in_file']} sheets: "
                     + ", ".join(f"\u201c{_html.escape(x)}\u201d" for x in sheets[:6])
                     + (f" and {len(sheets) - 6} more" if len(sheets) > 6 else ""))
    if r.get("header_row", 1) > 1:
        fixes.append(f"Skipped {r['header_row'] - 1} title row(s) above the header")
    if r.get("skipped_no_date"):
        fixes.append(f"Dropped {r['skipped_no_date']} row(s) without a usable date (blank, total or footer rows)")
    if r.get("skipped_bad_amount"):
        fixes.append(f"Dropped {r['skipped_bad_amount']} row(s) with an unreadable amount")
    if r.get("skipped_pending"):
        fixes.append(f"Excluded {r['skipped_pending']} pending item(s) worth {money(abs(r['pending_total']))}")
    if r.get("duplicates_removed"):
        fixes.append(f"Removed {r['duplicates_removed']} duplicate row(s)")
    if r.get("already_in_history"):
        fixes.append(f"Ignored {r['already_in_history']} row(s) already in the history")
    if not r.get("has_balance") and not append:
        fixes.append("No complete balance column; balance rebuilt from the amounts")
    body = "".join(f"<div class='imp-row'>{f}</div>" for f in fixes) or \
        "<div class='imp-row'>No cleaning needed.</div>"
    ok_all = True
    if r.get("bank_closing") is not None and r.get("cs_closing") is not None:
        def _rec_row(label, ours, bank):
            ok = abs(ours - bank) < 0.01
            color = "#1E6B46" if ok else "#A8650F"
            tail = "Matches" if ok else f"Off by ${abs(ours - bank):,.2f}"
            return ok, (f"<div class='imp-rec'><span>{label}</span><span style='color:{color};font-weight:600'>"
                        f"${ours:,.2f} · {tail}</span></div>")
        rec = "<div class='imp-sep'>Reconciliation against the bank's balance</div>"
        if r.get("bank_opening") is not None and r.get("cs_opening") is not None:
            ok, row = _rec_row("Opening", r["cs_opening"], r["bank_opening"])
            ok_all &= ok
            rec += row
        ok, row = _rec_row("Closing", r["cs_closing"], r["bank_closing"])
        ok_all &= ok
        body += rec + row
    status = ("<span style='color:#1E6B46'>Reconciled</span>" if ok_all and r.get("bank_closing") is not None
              else "<span style='color:#A8650F'>Review</span>" if not ok_all else "")
    report_html = (f"<div class='imp'><div class='imp-head'><span>Import summary</span>{status}</div>"
                   f"<div class='imp-lead'>{lines[0]}</div>{body}</div>")

# per-dataset workspace: chat and briefing are kept for each dataset separately
ws = st.session_state.workspaces.setdefault(data_id, {"api_messages": [], "chat_log": [], "questions": 0,
                                                       "briefing": None})

# --------------------------------------------------------------------------- header
biz = "Blue Bean Café" if mode != "own" else "Your business"
ds_label = {"history": "Sample history",
            "append": f"History + {df['date'].max():%B %Y}" if upd is not None else "History + new month",
            "own": (st.session_state.files.get("own") or {}).get("name", "Own export")}[mode]
with st.container(key="mnav", horizontal=True, wrap=False):
    nav_buttons("mnav")
with st.container(key="topbar", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
    st.markdown(
        f"<div class='topbar'><div><div class='biz'>{_html.escape(biz)}</div>"
        f"<div class='biz-sub'>{df['date'].min():%b %Y} – {df['date'].max():%b %d, %Y} · {len(df):,} transactions"
        "</div></div></div>", unsafe_allow_html=True)
    st.button(ds_label if len(ds_label) <= 32 else ds_label[:30] + "…", key="ds_pill", icon=":material/database:",
              help="Change the data or upload a bank export", on_click=go_to, args=("data",), width="content")

# --------------------------------------------------------------------------- shared page helpers
def page_head(title: str, sub: str = "") -> None:
    st.markdown(f"<div class='page-head'><div class='page-title'>{title}</div>"
                + (f"<div class='page-sub'>{sub}</div>" if sub else "") + "</div>", unsafe_allow_html=True)


def html_table(header: list[str], rows: list[list[str]], first_left: bool = True) -> str:
    th = "".join(f"<th>{h}</th>" for h in header)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table class='dtable{' fl' if first_left else ''}'><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"


# --------------------------------------------------------------------------- insights
def upcoming_bills(frame: pd.DataFrame, days: int = 30, min_amount: float = 1000.0) -> list[dict]:
    """Project the next date of large recurring payments from their own history (median interval)."""
    end = frame["date"].max()
    out = []
    spend = frame[(frame["amount"] < 0) & (frame["date"] > end - pd.DateOffset(months=6))]
    for name, g in spend.groupby("merchant"):
        if len(g) < 2 or g["category"].iloc[0] in ("Other Expense",):
            continue
        dates = g["date"].drop_duplicates().sort_values()
        gaps = dates.diff().dt.days.dropna()
        if gaps.empty:
            continue
        step = float(gaps.median())
        amt = float(-g["amount"].median())
        if not (6 <= step <= 100) or amt < min_amount:
            continue
        nxt = dates.iloc[-1] + pd.Timedelta(days=round(step))
        while nxt <= end:
            nxt += pd.Timedelta(days=round(step))
        if nxt <= end + pd.Timedelta(days=days):
            out.append({"merchant": name, "date": nxt, "amount": amt})
    return sorted(out, key=lambda b: b["date"])


RC_STYLE = {"act": ("#A8650F", "rgba(168,101,15,0.12)", "Priority"),
            "watch": ("#2C5A87", "rgba(44,90,135,0.12)", "Watch"),
            "ok": (IN_COLOR, "rgba(30,107,70,0.12)", "On track")}
RC_QUESTIONS = {
    "Labour": "Labour is above the typical café range. What should we change, and what is it worth to us?",
    "Cost of goods": "Supplier costs are rising. How should we approach suppliers, spoilage and shelf life?",
    "Rent": "How can we keep rent and occupancy costs under control?",
    "Utilities": "Where can we save on utilities?",
}


def reco_card(r: RC.Recommendation) -> str:
    """One cost area: status, the business's own evidence, and the playbook actions."""
    col, bg, lbl = RC_STYLE[r.priority]
    ev = "".join(f"<li>{_html.escape(e)}</li>" for e in r.evidence)
    acts = "".join(f"<li>{_html.escape(a)}</li>" for a in r.actions)
    return (f"<div style='--tone:{col}'><div class='rc-top'><span class='rc-k'>{_html.escape(r.label)}</span>"
            f"<span class='bm-pill' style='color:{col};background:{bg}'>{lbl}</span></div>"
            f"<div class='rc-head'>{_html.escape(r.headline)}</div><ul class='rc-ev'>{ev}</ul>"
            + (f"<div class='rc-sub'>Options to consider</div><ol class='rc-act'>{acts}</ol>" if acts else "")
            + (f"<div class='rc-src'>Playbook source · {_html.escape(RC.source_name(r.source))}</div>"
               if r.source else "") + "</div>")


def findings(frame: pd.DataFrame, h: pd.DataFrame, tab: pd.DataFrame) -> list[tuple[str, str, str, str]]:
    """Three headline findings: (kicker, headline, detail, tone)."""
    res = []
    plan = cash_plan(frame, tab)
    res.append(("Cash outlook",
                f"Tightest month: {plan['worst']:%b %Y}",
                (f"Bad-case balance {money(plan['low'])} vs {money(plan['payroll'])} for one month of payroll. "
                 if plan["payroll"] else "")
                + (f"{money(plan['gap'])} short in a bad month." if plan["gap"] else
                   "Covered, even in a bad month." if plan["payroll"] else
                   f"Bad-case balance {money(plan['low'])}" + (", below zero." if plan["low"] < 0 else
                                                              ", above zero (no payroll found in these books).")),
                "warn" if plan["gap"] or plan["low"] < 0 else "good"))
    last_m = f"{h.index[-1]:%Y-%m}"
    prior = sorted(m for m in frame["month"].unique() if m < last_m)[-12:]
    by = frame[frame["amount"] < 0].groupby(["month", "category"])["amount"].sum().unstack(fill_value=0)
    if last_m in by.index and prior:
        typical = -by.loc[by.index.isin(prior)].mean()
        now = -by.loc[last_m]
        # operating costs only: payroll, taxes, draws and loans are timing-driven, not cost changes
        diff = (now - typical).drop(labels=["Payroll", "Payroll Taxes", "Income Tax", "Sales Tax", "Owner Draw",
                                            "Loan Payments"], errors="ignore")
        if len(diff):
            c = diff.abs().idxmax()
            d = float(diff[c])
            res.append(("Biggest cost change",
                        f"{c} {'up' if d > 0 else 'down'} {money(abs(d))}",
                        f"{money(now[c])} in {h.index[-1]:%B} vs {money(typical[c])} in a typical month "
                        "(operating costs).", "warn" if d > 0 else "good"))
    bills = upcoming_bills(frame)
    if bills:
        b = bills[0]
        total = sum(x["amount"] for x in bills)
        res.append(("Next big bill",
                    f"{b['merchant']} ≈ {money(b['amount'])} on {b['date']:%b %d}",
                    f"{len(bills)} large recurring payments due in the next 30 days, about {money(total)} in total.",
                    "neutral"))
    return res


# --------------------------------------------------------------------------- dashboard
if page == "dash":
    import html as _html

    _tone = {"warn": "#A8650F", "good": IN_COLOR, "neutral": "#2C5A87"}

    # ---- safe to spend + alerts (computed from the books only; no AI needed)
    sts = PL.safe_to_spend(df)
    s_col, a_col = st.columns([5, 6], gap="medium")
    with s_col:
        safe_c = IN_COLOR if sts.safe >= 0 else OUT_COLOR
        rows = sts.pockets + [PL.Pocket("Safety buffer", sts.buffer, "always", "3 days of average spending",
                                        estimate=True)]
        top = max([p.amount for p in rows] + [1.0])
        bars = "".join(
            f"<div class='pk' title='{_html.escape(p.note)}'><div class='pk-top'><span class='pk-name'>"
            f"{_html.escape(p.name)}{' <span class=pk-est>est.</span>' if p.estimate else ''}"
            f"<span class='pk-due'>· {_html.escape(p.due)}</span></span>"
            f"<span class='pk-amt'>{money(p.amount)}</span></div>"
            f"<div class='pk-bar'><div style='width:{max(p.amount / top * 100, 2):.1f}%'></div></div></div>"
            for p in rows)
        tip = ("The big number includes expected sales for the next 14 days, based on each weekday's average "
               "takings over the last 8 weeks. The cash-only figure counts today's bank balance only.")
        st.markdown(
            f"<div class='sts'><div class='found-k'>Safe to spend · next {sts.days} days "
            f"<span class='sts-i' title=\"{_html.escape(tip)}\">i</span></div>"
            f"<div class='sts-val' style='color:{safe_c}'>{money(sts.safe)}</div>"
            f"<div class='sts-cash'>Cash only, before expected sales: <b>{money(sts.cash_only)}</b></div>"
            f"<div class='sts-eq'>{money(sts.balance)} in the bank + {money(sts.expected_in)} expected sales "
            f"<span class='pk-est'>est.</span> − {money(sts.set_aside)} set aside</div>"
            f"<div class='pk-list'>{bars}</div></div>", unsafe_allow_html=True)
    with a_col:
        al = PL.alerts(df)
        sev_c = {"high": OUT_COLOR, "medium": "#A8650F", "low": "#2C5A87"}
        per_year = {"price", "recurring"}
        items = "".join(
            f"<div class='al'><div class='al-dot' style='background:{sev_c[a.severity]}'></div><div class='al-main'>"
            f"<div class='al-top'><span class='al-title'>{_html.escape(a.title)}</span>"
            f"<span class='al-imp'>{money(a.impact)}{' / yr' if a.kind in per_year else ''}</span></div>"
            f"<div class='al-detail'>{_html.escape(a.detail)}</div></div></div>" for a in al) or \
            "<div class='body-muted'>Nothing needs attention right now.</div>"
        st.markdown(f"<div class='sts'><div class='found-k'>Alerts · {len(al)} to review</div>{items}</div>",
                    unsafe_allow_html=True)
    st.write("")

    st.markdown(
        "<div class='found'><div class='found-k'>What CashSight found</div><div class='found-grid'>" + "".join(
            f"<div class='found-item' style='--tone:{_tone[t]}'><div class='found-kicker'>{_html.escape(k)}</div>"
            f"<div class='found-head'>{_html.escape(hd)}</div><div class='found-body'>{_html.escape(bd)}</div></div>"
            for k, hd, bd, t in findings(df, hist, table)) + "</div></div>", unsafe_allow_html=True)
    st.write("")

    # ---- café benchmarks (share of sales vs typical café ranges)
    rev12, bms, bm_period = PL.cafe_benchmarks(df)
    if rev12 > 0:
        st_c = {"within": (IN_COLOR, "rgba(30,107,70,0.12)", "Within range"),
                "above": ("#A8650F", "rgba(168,101,15,0.12)", "Above range"),
                "below": ("#2C5A87", "rgba(44,90,135,0.12)", "Below range")}
        bm_rows = []
        for b in bms:
            scale = max(b.high * 1.5, b.pct * 1.1)
            col, bg, lbl = st_c[b.status]
            track = (f"<div class='bm-track'><div class='bm-range' style='left:{b.low / scale * 100:.1f}%;"
                     f"width:{(b.high - b.low) / scale * 100:.1f}%'></div><div class='bm-dot' style='left:"
                     f"{min(b.pct / scale, 1) * 100:.1f}%;background:{col}'></div></div>")
            bm_rows.append([f"<b>{b.name}</b><div class='tx-cat'>{_html.escape(b.basis)}</div>",
                            f"<b>{b.pct:.1f}%</b>", f"{b.low:.0f}–{b.high:.0f}%", track,
                            f"<span class='bm-pill' style='color:{col};background:{bg}'>{lbl}</span>",
                            f"{money(b.gap)}/yr" if b.gap else "<span class='muted'>—</span>"])
        with st.container(border=True):
            st.markdown(f"<div class='section'>Café benchmarks <span class='section-sub'>· share of sales, "
                        f"{bm_period} · sales {short_money(rev12)}</span></div>", unsafe_allow_html=True)
            st.markdown(html_table(["", "Blue Bean" if mode != "own" else "Yours", "Typical café", "",
                                    "Status", "Gap to typical"], bm_rows), unsafe_allow_html=True)
            if mode == "own":
                st.markdown("<div class='meta-line' style='color:#A8650F'>These ranges are for independent cafés. "
                            "If your business isn't a café, its typical cost shares can be quite different, so read "
                            "this table as a reference only.</div>", unsafe_allow_html=True)
            st.markdown("<div class='meta-line'>Typical ranges are rules of thumb for independent cafés from industry "
                        "sources (7shifts, Hospitality Growth Advisors, Bzz café benchmarks, FreshCup, ENERGY STAR). "
                        "Gap to typical = cost above the top of the range, per year at current sales. Full cost "
                        "playbooks and recommendations are in Ask CashSight.</div>", unsafe_allow_html=True)
        st.write("")

    last12 = hist.tail(12)
    daily = df.groupby(df["date"].dt.normalize())["balance"].last()
    hero_box = st.container(border=True)
    with hero_box:
        hero_ph, chart_ph = st.empty(), st.empty()
        span_months = (daily.index.max() - daily.index.min()).days / 30.44
        # only offer ranges shorter than the data, otherwise they look identical to ALL
        ranges = {k: v for k, v in {"1M": 1, "3M": 3, "6M": 6, "1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60}.items()
                  if v < span_months - 1}
        ranges["ALL"] = None
        rng = st.segmented_control("Range", list(ranges), default="3M", label_visibility="collapsed") or "3M"
    months_back = ranges[rng]
    window = daily if months_back is None else daily[daily.index > daily.index.max() - pd.DateOffset(months=months_back)]
    start_bal, end_bal = float(window.iloc[0]), float(window.iloc[-1])
    change = end_bal - start_bal
    up = change >= 0
    tone = IN_COLOR if up else OUT_COLOR
    period = {"1M": "past month", "3M": "past 3 months", "6M": "past 6 months", "1Y": "past year",
              "2Y": "past 2 years", "3Y": "past 3 years", "5Y": "past 5 years", "ALL": "since " +
              f"{daily.index.min():%b %Y}"}[rng]
    swing = float(hist["net"].tail(24).abs().median()) if len(hist) else 0.0
    hero_ph.markdown(
        f"<div class='hero-label'>Bank balance · {df['date'].max():%b %d, %Y}</div>"
        f"<div class='hero-value'>{money(end_bal)}</div>"
        f"<div class='hero-row'><div class='hero-delta' style='color:{tone};"
        f"background:{'rgba(30,107,70,0.10)' if up else 'rgba(178,54,43,0.10)'};"
        f"box-shadow:inset 0 0 0 1px {'rgba(30,107,70,0.25)' if up else 'rgba(178,54,43,0.25)'}'>"
        f"{'▲' if up else '▼'} {money(abs(change))} <span>{period}</span></div>"
        f"<div class='hero-note'>Typical monthly swing ±{short_money(swing) if swing >= 1e4 else money(swing)}</div>"
        f"</div>", unsafe_allow_html=True)

    line = go.Figure(go.Scatter(
        x=window.index, y=window.values, mode="lines", line=dict(color=tone, width=2.4, shape="spline", smoothing=0.4),
        fill="tozeroy", fillgradient=dict(type="vertical", colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(30,107,70,0.22)" if up else "rgba(178,54,43,0.22)"]]),
        hovertemplate="%{x|%b %d, %Y}<br><b>%{y:$,.0f}</b><extra></extra>"))
    lo, hi = float(window.min()), float(window.max())
    pad = (hi - lo) * 0.15 or 1000
    styled(line, 300, showlegend=False, hovermode="x unified")
    line.update_xaxes(visible=False)
    line.update_yaxes(visible=False, range=[lo - pad, hi + pad])
    chart_ph.plotly_chart(line, use_container_width=True, config=CHART_CFG)

    prev12 = hist.iloc[-24:-12] if len(hist) >= 24 else None

    def vs_prev(col: str) -> str | None:
        if prev12 is None or not prev12[col].sum():
            return None
        return f"{(last12[col].sum() / prev12[col].sum() - 1) * 100:+.1f}% vs prior 12 months"

    c1, c2, c3 = st.columns(3)
    c1.metric("Money in · last 12 months", short_money(last12["inflow"].sum()), vs_prev("inflow"))
    c2.metric("Money out · last 12 months", short_money(last12["outflow"].sum()), vs_prev("outflow"),
              delta_color="inverse")
    net = last12["net"].sum()
    prev_net = float(prev12["net"].sum()) if prev12 is not None else None
    c3.metric("Net cash flow · last 12 months", money(net),
              None if prev_net is None else f"{'+' if net - prev_net >= 0 else '-'}{money(abs(net - prev_net))} "
                                            "vs prior 12 months")

    st.write("")
    flow_box = st.container(border=True)
    flow_box.markdown("<div class='section'>Monthly cash flow</div>", unsafe_allow_html=True)
    fig = go.Figure()
    fig.add_bar(x=hist.index, y=hist["inflow"], name="Money in", marker_color=IN_COLOR,
                hovertemplate="%{x|%b %Y}<br>In: %{y:$,.0f}<extra></extra>")
    fig.add_bar(x=hist.index, y=-hist["outflow"], name="Money out", marker_color=OUT_COLOR,
                hovertemplate="%{x|%b %Y}<br>Out: %{customdata:$,.0f}<extra></extra>", customdata=hist["outflow"])
    styled(fig, 320, barmode="relative", bargap=0.35)
    fig.update_yaxes(tickformat="$~s")
    flow_box.plotly_chart(fig, use_container_width=True, config=CHART_CFG)

    st.write("")
    left_col, right_col = st.columns([3, 2], gap="medium")
    left, right = left_col.container(border=True), right_col.container(border=True)
    with left:
        st.markdown("<div class='section'>Where the money went</div>", unsafe_allow_html=True)
        months = sorted(df["month"].unique())
        periods = {f"{pd.Period(months[-1], 'M').strftime('%b %Y')}": 1, "Last 3 months": 3, "Last 12 months": 12,
                   "All time": len(months)}
        pick = st.segmented_control("Period", list(periods), default="Last 3 months", key="cat_period",
                                    label_visibility="collapsed") or "Last 3 months"
        chosen = months[-periods[pick]:]
        sel = df[df["month"].isin(chosen) & (df["amount"] < 0)]
        cat = (-sel.groupby("category")["amount"].sum()).sort_values()
        shades = [f"rgba(178,54,43,{0.35 + 0.65 * i / max(len(cat) - 1, 1):.2f})" for i in range(len(cat))]
        bar = go.Figure(go.Bar(x=cat.values, y=cat.index, orientation="h", marker_color=shades,
                               text=[money(v) for v in cat.values], textposition="outside",
                               textfont=dict(color=INK), cliponaxis=False, hovertemplate="%{y}: %{x:$,.0f}<extra></extra>"))
        styled(bar, 440, xaxis=dict(visible=False, range=[0, float(cat.max()) * 1.25 if len(cat) else 1]))
        bar.update_yaxes(showgrid=False, tickfont=dict(color=INK))
        st.plotly_chart(bar, use_container_width=True, config=CHART_CFG)
    with right:
        st.markdown("<div class='section'>Recent activity <span class='section-sub'>· latest 200</span></div>",
                    unsafe_allow_html=True)
        how = {"rule": "Rule", "llm": "AI", "fallback": "—"}
        body = []
        for _, r in df.tail(200).iloc[::-1].iterrows():
            pos = r["amount"] > 0
            body.append(
                f"<tr><td class='tx-date'>{r['date']:%b %d}</td>"
                f"<td><div class='tx-name'>{_html.escape(str(r['merchant']))}</div>"
                f"<div class='tx-cat'>{_html.escape(str(r['category']))} · {how.get(r['categorized_by'], '—')}</div></td>"
                f"<td class='tx-amt' style='color:{IN_COLOR if pos else INK}'>"
                f"{'+' if pos else '−'}${abs(r['amount']):,.2f}</td></tr>")
        st.markdown(f"<div class='tx-wrap' style='max-height:530px'><table class='tx'>{''.join(body)}</table></div>",
                    unsafe_allow_html=True)
    n_all = max(len(df), 1)
    n_rule = int((df["categorized_by"] == "rule").sum())
    n_ai = int((df["categorized_by"] == "llm").sum())
    n_other = int((df["categorized_by"] == "fallback").sum())
    st.markdown(
        f"<div class='meta-line'>Categorisation · {n_rule / n_all:.0%} merchant rules · {n_ai / n_all:.0%} AI"
        f" · {n_other / n_all:.0%} uncategorised</div>", unsafe_allow_html=True)
    if st.session_state.get("label_error"):
        st.markdown(f"<div class='meta-line'>AI categorisation unavailable: "
                    f"{_html.escape(st.session_state['label_error'])}</div>", unsafe_allow_html=True)

    # ----------------------------------------------------------------------- export
    st.write("")
    with st.container(border=True):
        ex_l, ex_r = st.columns([3, 1], vertical_alignment="center")
        with ex_l:
            st.markdown("<div class='section'>Excel report</div>", unsafe_allow_html=True)
            st.markdown(
                "<div class='body-muted'>Dashboard with live charts, monthly summary, six-month forecast, "
                f"spending by category and all {len(df):,} transactions.</div>", unsafe_allow_html=True)
        with ex_r:
            xlsx = excel_report(data_id, df, hist, table, fc.method, EXPORT_VERSION)
            st.download_button("Download report", xlsx, type="primary", use_container_width=True,
                               file_name=f"cashsight-report-{df['date'].max():%Y-%m-%d}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# --------------------------------------------------------------------------- forecast

if page == "fc":
    bt = fc.backtest
    sub = fc.method
    if bt.get("months"):
        sub += (f" · backtested on {bt['start']} – {bt['end']}: average error {bt['inflow_mape']}% on money in, "
                f"{bt['outflow_mape']}% on money out")
    page_head("Six-month cash forecast", sub)

    worst = table["balance_low"].idxmin()
    payroll = -df[df["category"].isin(["Payroll", "Payroll Taxes"])].groupby("month")["amount"].sum().tail(6).mean()
    k1, k2, k3 = st.columns(3)
    proj_chg = float(table["balance"].iloc[-1] - hist["end_balance"].iloc[-1])
    has_payroll = pd.notna(payroll) and payroll > 0
    low_fc = float(table.loc[worst, "balance_low"])
    short_cover = low_fc < payroll if has_payroll else low_fc < 0
    k1.metric(f"Projected balance · {table.index[-1]:%b %Y}", money(table["balance"].iloc[-1]),
              f"{money(proj_chg)} vs today", delta_arrow="up" if proj_chg >= 0 else "down",
              delta_color="green" if proj_chg >= 0 else "red")
    k2.metric(f"Lowest bad case · {worst:%b %Y}", money(table.loc[worst, "balance_low"]),
              ("Below one month of payroll" if short_cover else "Covers one month of payroll") if has_payroll else
              ("Below zero" if short_cover else "Stays above zero"),
              delta_arrow="down" if short_cover else "up", delta_color="red" if short_cover else "green")
    k3.metric("Projected net · 6 months", money(table["net"].sum()),
              f"{money(table['net'].mean())} per month on average", delta_color="off", delta_arrow="off")

    st.write("")
    f2 = forecast_figure([(hist, table, IN_COLOR, "rgba(30,107,70,0.12)", "", INK, 12)])
    if pd.notna(payroll) and payroll > 0:
        f2.add_hline(y=payroll, line_dash="dot", line_color=OUT_COLOR, line_width=1,
                     annotation_text=f"One month of payroll ≈ {money(payroll)}",
                     annotation_position="top left", annotation_font_color=OUT_COLOR)
    styled(f2, 400, yaxis=dict(tickformat="$~s", rangemode="tozero"), hovermode="x unified")
    with st.container(border=True):
        st.markdown("<div class='section'>End-of-month bank balance</div>", unsafe_allow_html=True)
        st.plotly_chart(f2, use_container_width=True, config=CHART_CFG)

    st.write("")
    with st.container(border=True):
        st.markdown("<div class='section'>Monthly projection</div>", unsafe_allow_html=True)
        rows = []
        for idx, row in table.iterrows():
            rows.append([f"{idx:%b %Y}", money(row["inflow"]), money(row["outflow"]),
                         f"<span style='color:{IN_COLOR if row['net'] >= 0 else OUT_COLOR}'>{money(row['net'])}</span>",
                         f"<b>{money(row['balance'])}</b>", money(row["balance_low"]), money(row["balance_high"])])
        st.markdown(html_table(["Month", "Money in", "Money out", "Net", "Balance", "Bad case", "Good case"], rows),
                    unsafe_allow_html=True)

# --------------------------------------------------------------------------- scenarios
SC_KEYS = {"sc_hire_on": False, "sc_hire_cost": 1800.0, "sc_hire_month": 1,
           "sc_buy_on": False, "sc_buy_amt": 3000.0, "sc_buy_month": 2,
           "sc_price": 0, "sc_draw": 0,
           "sc_defer_on": False, "sc_defer_bill": 0, "sc_defer_month": 2}


for _k in list(SC_KEYS) + ["sc_name"]:
    if _k in st.session_state:  # widget values would otherwise be dropped while another page is open
        st.session_state[_k] = st.session_state[_k]


def _load_scenario(params: dict) -> None:
    for k, v in params.items():
        st.session_state[k] = v


def _reset_scenario() -> None:
    _load_scenario(SC_KEYS)


if page == "sc":
    page_head("Scenario planner",
              "Test a decision before you make it. Changes apply on top of the six-month forecast; the same "
              "calculation answers what-if questions in Ask CashSight.")
    for k, v in SC_KEYS.items():
        st.session_state.setdefault(k, v)
    st.session_state.setdefault("saved_scenarios", {})
    saved = st.session_state.saved_scenarios.setdefault(data_id, [])
    f_months = list(table.index)
    m_label = lambda i: f"{f_months[min(int(i), len(f_months) - 1)]:%b %Y}"  # noqa: E731
    draw_m = PL.owner_draw_monthly(df)
    bills = {}
    for b in PL.bill_schedule(df, 62):
        if b.category in ("Rent", "Sales Tax", "Payroll") and b.category not in bills:
            bills[b.category] = b
    bill_list = list(bills.values())
    pay_m = PL.monthly_payroll(df)

    ctrl, res = st.columns([4, 7], gap="medium")
    with ctrl:
        with st.container(border=True):
            st.markdown("<div class='section'>Decisions</div>", unsafe_allow_html=True)
            if saved:
                names = [s["name"] for s in saved]
                c1, c2 = st.columns([3, 2])
                pick = c1.selectbox("Saved scenarios", ["—"] + names, key="sc_pick", label_visibility="collapsed")
                if pick != "—":
                    c2.button("Load", use_container_width=True, on_click=_load_scenario,
                              args=(next(s["params"] for s in saved if s["name"] == pick),))
            st.toggle("Hire", key="sc_hire_on")
            if st.session_state.sc_hire_on:
                h1, h2 = st.columns(2)
                h1.number_input("Monthly cost", min_value=0.0, step=100.0, key="sc_hire_cost", format="%.0f",
                                help="Wages plus payroll taxes, per month.")
                h2.selectbox("Starting", range(len(f_months)), format_func=m_label, key="sc_hire_month")
            st.toggle("One-off purchase", key="sc_buy_on")
            if st.session_state.sc_buy_on:
                b1, b2 = st.columns(2)
                b1.number_input("Amount", min_value=0.0, step=250.0, key="sc_buy_amt", format="%.0f")
                b2.selectbox("Month", range(len(f_months)), format_func=m_label, key="sc_buy_month")
            st.slider("Price change on sales", -10, 15, key="sc_price", format="%d%%",
                      help="Applied to forecast sales from the first month. Assumes customer numbers stay the same.")
            if draw_m > 0:
                st.slider(f"Pause owner draw ({money(draw_m)}/month)", 0, len(f_months), key="sc_draw",
                          format="%d months")
            if bill_list:
                st.toggle("Defer a payment by one month", key="sc_defer_on")
                if st.session_state.sc_defer_on:
                    d1, d2 = st.columns(2)
                    d1.selectbox("Payment", range(len(bill_list)), key="sc_defer_bill",
                                 format_func=lambda i: f"{bill_list[i].category} · {money(bill_list[i].amount)}")
                    d2.selectbox("From", range(len(f_months) - 1), format_func=m_label, key="sc_defer_month")
            st.write("")
            n1, n2 = st.columns([3, 2])
            sc_name = n1.text_input("Scenario name", placeholder="Name this scenario", label_visibility="collapsed",
                                    key="sc_name")
            if n2.button("Save", use_container_width=True, disabled=not sc_name.strip()):
                params = {k: st.session_state[k] for k in SC_KEYS}
                saved[:] = [s for s in saved if s["name"] != sc_name.strip()][-2:] + \
                    [{"name": sc_name.strip(), "params": params}]
                st.rerun()
            st.button("Reset", on_click=_reset_scenario, use_container_width=True)

    def build_items(p: dict) -> tuple[list[dict], list[str]]:
        items, labels = [], []
        if p["sc_hire_on"] and p["sc_hire_cost"] > 0:
            items.append({"type": "expense", "amount": p["sc_hire_cost"], "recurring": True,
                          "month": f"{f_months[p['sc_hire_month']]:%Y-%m}"})
            labels.append(f"Hire at {money(p['sc_hire_cost'])}/month from {m_label(p['sc_hire_month'])}")
        if p["sc_buy_on"] and p["sc_buy_amt"] > 0:
            items.append({"type": "expense", "amount": p["sc_buy_amt"], "recurring": False,
                          "month": f"{f_months[p['sc_buy_month']]:%Y-%m}"})
            labels.append(f"Buy for {money(p['sc_buy_amt'])} in {m_label(p['sc_buy_month'])}")
        if p["sc_price"]:
            items.append({"type": "price", "pct": p["sc_price"]})
            labels.append(f"Prices {p['sc_price']:+d}%")
        if p["sc_draw"] and draw_m > 0:
            items.append({"type": "pause_draw", "months": p["sc_draw"]})
            labels.append(f"Owner draw paused {p['sc_draw']} month{'s' if p['sc_draw'] > 1 else ''}")
        if p["sc_defer_on"] and bill_list:
            b = bill_list[min(p["sc_defer_bill"], len(bill_list) - 1)]
            items.append({"type": "defer", "amount": b.amount, "month": f"{f_months[p['sc_defer_month']]:%Y-%m}"})
            labels.append(f"{b.category} deferred from {m_label(p['sc_defer_month'])}")
        return items, labels

    current = {k: st.session_state[k] for k in SC_KEYS}
    items, labels = build_items(current)
    sc = PL.apply_scenario(table, df, items)

    with res:
        b_w, s_w = table["balance_low"].idxmin(), sc["balance_low"].idxmin()
        k1, k2, k3 = st.columns(3)
        d_end = float(sc["balance"].iloc[-1] - table["balance"].iloc[-1])
        k1.metric(f"Balance · {table.index[-1]:%b %Y}", money(sc["balance"].iloc[-1]),
                  f"{money(d_end)} vs base" if items else "Base forecast", delta_arrow="off" if not items else
                  ("up" if d_end >= 0 else "down"), delta_color="off" if not items else ("green" if d_end >= 0 else "red"))
        low = float(sc.loc[s_w, "balance_low"])
        floor = pay_m if pay_m > 0 else 0.0  # no payroll in these books: measure against zero
        ok_low = low >= floor
        k2.metric(f"Tightest month · {s_w:%b %Y}", money(low),
                  ("Covers payroll" if ok_low else f"{money(pay_m - low)} below payroll") if pay_m > 0 else
                  ("Stays above zero" if ok_low else "Below zero"),
                  delta_arrow="up" if ok_low else "down", delta_color="green" if ok_low else "red")
        k3.metric("Six-month net cash flow", money(sc["net"].sum()),
                  f"{money(sc['net'].sum() - table['net'].sum())} vs base" if items else "Base forecast",
                  delta_arrow="off", delta_color="off")
        st.write("")
        with st.container(border=True):
            st.markdown("<div class='section'>Base vs scenario <span class='section-sub'>· end-of-month balance"
                        "</span></div>", unsafe_allow_html=True)
            ht = hist.tail(6)
            sx, sy = ht.index[-1], ht["end_balance"].iloc[-1]
            fig = go.Figure()
            fig.add_scatter(x=ht.index, y=ht["end_balance"], name="Actual", mode="lines",
                            line=dict(color=INK, width=2.4, shape="spline", smoothing=0.4),
                            hovertemplate="%{x|%b %Y}<br><b>%{y:$,.0f}</b><extra></extra>")
            fig.add_scatter(x=[sx] + list(table.index), y=[sy] + list(table["balance"]), name="Base forecast",
                            mode="lines+markers", marker=dict(size=4, color="#5E6B63"),
                            line=dict(color="#5E6B63", width=2, dash="dot", shape="spline", smoothing=0.4),
                            hovertemplate="%{x|%b %Y}<br>Base <b>%{y:$,.0f}</b><extra></extra>")
            if items:
                fig.add_scatter(x=[sx] + list(sc.index) + list(sc.index[::-1]) + [sx],
                                y=[sy] + list(sc["balance_high"]) + list(sc["balance_low"][::-1]) + [sy],
                                fill="toself", fillcolor="rgba(30,107,70,0.10)", line=dict(width=0), mode="lines",
                                name="Scenario 80% range", hoverinfo="skip")
                fig.add_scatter(x=[sx] + list(sc.index), y=[sy] + list(sc["balance"]), name="Scenario",
                                mode="lines+markers", marker=dict(size=6, color=IN_COLOR),
                                line=dict(color=IN_COLOR, width=3, shape="spline", smoothing=0.4),
                                hovertemplate="%{x|%b %Y}<br>Scenario <b>%{y:$,.0f}</b><extra></extra>")
            if pay_m > 0:
                fig.add_hline(y=pay_m, line_dash="dot", line_color=OUT_COLOR, line_width=1,
                              annotation_text=f"One month of payroll ≈ {money(pay_m)}", annotation_position="top left",
                              annotation_font_color=OUT_COLOR)
            styled(fig, 340, yaxis=dict(tickformat="$~s", rangemode="tozero"), hovermode="x unified")
            st.plotly_chart(fig, use_container_width=True, config=CHART_CFG)
            st.markdown("<div class='meta-line'>" + (" · ".join(_html.escape(x) for x in labels) if labels else
                        "No changes yet: switch on a decision on the left.") + "</div>", unsafe_allow_html=True)

        if saved:
            st.write("")
            with st.container(border=True):
                st.markdown("<div class='section'>Saved scenarios</div>", unsafe_allow_html=True)
                rows = [["Base forecast", money(table["balance"].iloc[-1]),
                         f"{b_w:%b %Y} · {money(table.loc[b_w, 'balance_low'])}", "—", "No changes"]]
                for s in saved:
                    it, lb = build_items(s["params"])
                    t2 = PL.apply_scenario(table, df, it)
                    w2 = t2["balance_low"].idxmin()
                    dd = float(t2["balance"].iloc[-1] - table["balance"].iloc[-1])
                    rows.append([f"<b>{_html.escape(s['name'])}</b>", money(t2["balance"].iloc[-1]),
                                 f"{w2:%b %Y} · {money(t2.loc[w2, 'balance_low'])}",
                                 f"<span style='color:{IN_COLOR if dd >= 0 else OUT_COLOR}'>{'+' if dd >= 0 else '−'}"
                                 f"{money(abs(dd))}</span>",
                                 _html.escape("; ".join(lb) or "No changes")])
                st.markdown(html_table(["Scenario", f"Balance {table.index[-1]:%b %Y}", "Tightest (bad case)",
                                        "vs base", "Decisions"], rows).replace("<td>", "<td>", 1),
                            unsafe_allow_html=True)

# --------------------------------------------------------------------------- compare
if page == "cmp":
    if upd is None:
        if upd_err:
            empty_state("Comparison unavailable", _html.escape(upd_err))
        else:
            empty_state("Compare before and after a new month",
                        "Open <b>Data & uploads</b>, choose <b>History + new month</b> and upload the latest bank export. "
                        "This view then sets the books to "
                        f"{base_df['date'].max():%b %d, %Y} beside the updated books: balances, cash flow, "
                        "forecast accuracy and what changed.")
    else:
        a_df, _, a_rep, a_fc = upd
        b_df = base_df
        b_fc = base_fc
        cut = b_df["date"].max()
        new_rows = a_df[a_df["date"] > cut]
        new_month = pd.Timestamp(a_fc.history.index[-1])
        first_new = pd.Timestamp(b_fc.table.index[0]) if len(b_fc.table) else new_month
        n_new = len([m for m in a_fc.history.index if m >= first_new])
        if n_new == 0:  # only part of a month so far: name the days, not the last full month
            d0, d1 = new_rows["date"].min(), new_rows["date"].max()
            added = f"{d0:%b %d} – {d1:%b %d, %Y}"
            a_lbl = f"With {d0:%b %d}–{d1:%d} added"
        else:
            added = f"{first_new:%b %Y} – {new_month:%b %Y}" if n_new > 1 else f"{new_month:%B %Y}"
            a_lbl = f"With {new_month:%B} added" if n_new == 1 else f"With {first_new:%b}–{new_month:%b} added"
        b_lbl = f"Books to {cut:%b %d}"
        page_head(f"Before and after {added}",
                  f"{len(new_rows):,} new transactions appended to the history and reconciled to the bank")

        # ---- forecast vs actual (the old books' forecast for the first month that has now happened)
        f_row = b_fc.table.iloc[0] if len(b_fc.table) else None
        act = a_fc.history.loc[first_new] if first_new in a_fc.history.index else None
        if f_row is not None and act is not None:
            inside = f_row["net_low"] <= act["net"] <= f_row["net_high"]
            err = act["net"] - f_row["net"]
            span = f_row["net_high"] - f_row["net_low"]
            pos = min(max((act["net"] - f_row["net_low"]) / span, 0), 1) * 100 if span else 50
            fpos = min(max((f_row["net"] - f_row["net_low"]) / span, 0), 1) * 100 if span else 50
            verdict_c = IN_COLOR if inside else "#A8650F"
            st.markdown(
                f"<div class='fva'>"
                f"<div class='fva-left'><div class='fva-k'>Forecast vs actual · {first_new:%B %Y} net cash flow</div>"
                f"<div class='fva-nums'><div><div class='fva-l'>Forecast · {b_lbl}</div>"
                f"<div class='fva-v'>{'+' if f_row['net'] >= 0 else '−'}{money(abs(f_row['net']))}</div></div>"
                f"<div><div class='fva-l'>Actual</div><div class='fva-v' style='color:{verdict_c}'>"
                f"{'+' if act['net'] >= 0 else '−'}{money(abs(act['net']))}</div></div>"
                f"<div><div class='fva-l'>Difference</div><div class='fva-v sm'>{'+' if err >= 0 else '−'}"
                f"{money(abs(err))}</div></div></div></div>"
                f"<div class='fva-right'><div class='fva-badge' style='color:{verdict_c};border-color:{verdict_c}55;"
                f"background:{verdict_c}14'>{'Within' if inside else 'Outside'} the 80% forecast range</div>"
                f"<div class='fva-track'><div class='fva-band'></div>"
                f"<div class='fva-tick' style='left:{fpos:.1f}%'></div>"
                f"<div class='fva-dot' style='left:{pos:.1f}%;background:{verdict_c}'></div></div>"
                f"<div class='fva-scale'><span>{money(f_row['net_low'])}</span><span>{money(f_row['net_high'])}</span></div>"
                f"</div></div>", unsafe_allow_html=True)
            st.write("")

        # ---- side-by-side KPIs
        def k12(h):
            t = h.tail(12)
            return float(t["inflow"].sum()), float(t["outflow"].sum()), float(t["net"].sum())

        bi, bo, bn = k12(b_fc.history)
        ai_, ao, an = k12(a_fc.history)
        bw, aw = b_fc.table["balance_low"].idxmin(), a_fc.table["balance_low"].idxmin()

        def delta(after, before, good_up=True):
            d = after - before
            if abs(d) < 0.5:
                return "<span class='muted'>—</span>"
            good = (d > 0) == good_up
            return (f"<span style='color:{IN_COLOR if good else OUT_COLOR}'>{'+' if d > 0 else '−'}"
                    f"{money(abs(d))}</span>")

        rows = [
            ["Closing bank balance", money(b_df["balance"].iloc[-1]), money(a_df["balance"].iloc[-1]),
             delta(a_df["balance"].iloc[-1], b_df["balance"].iloc[-1])],
            ["Money in · 12 months", money(bi), money(ai_), delta(ai_, bi)],
            ["Money out · 12 months", money(bo), money(ao), delta(ao, bo, good_up=False)],
            ["Net cash flow · 12 months", money(bn), money(an), delta(an, bn)],
            ["Tightest forecast month", f"{bw:%b %Y}", f"{aw:%b %Y}",
             "<span class='muted'>Same</span>" if bw == aw else "<span class='muted'>Moved</span>"],
            ["Bad-case balance then", money(b_fc.table.loc[bw, "balance_low"]),
             money(a_fc.table.loc[aw, "balance_low"]),
             delta(a_fc.table.loc[aw, "balance_low"], b_fc.table.loc[bw, "balance_low"])],
            # the same month in both forecasts: the last month the old forecast covers
            [f"Projected balance · {pm:%b %Y}", money(b_fc.table.loc[pm, "balance"]),
             money(a_fc.table.loc[pm, "balance"]), delta(a_fc.table.loc[pm, "balance"], b_fc.table.loc[pm, "balance"])]
            if (pm := b_fc.table.index[-1]) in a_fc.table.index else
            [f"Projected balance · {a_fc.table.index[-1]:%b %Y}", "—", money(a_fc.table["balance"].iloc[-1]), ""],
        ]
        cl, cr = st.columns([1, 1], gap="medium")
        with cl:
            with st.container(border=True):
                st.markdown("<div class='section'>Key figures</div>", unsafe_allow_html=True)
                st.markdown(html_table(["", f"To {cut:%b %d}", f"To {a_df['date'].max():%b %d}", "Change"], rows)
                            .replace("<table class='dtable fl'>", "<table class='dtable fl kf'>"),
                            unsafe_allow_html=True)
                if n_new:
                    st.markdown(f"<div class='meta-line'>12-month figures are rolling: adding {added} drops "
                                + (f"{first_new - pd.DateOffset(years=1):%b %Y} – " if n_new > 1 else "")
                                + f"{new_month - pd.DateOffset(years=1):%b %Y} from the window.</div>",
                                unsafe_allow_html=True)
                else:
                    st.markdown("<div class='meta-line'>The new rows cover only part of a month. Monthly figures "
                                "and the forecast include it once the month is complete.</div>",
                                unsafe_allow_html=True)
        with cr:
            with st.container(border=True):
                st.markdown("<div class='section'>Forecast before and after</div>", unsafe_allow_html=True)
                fig = forecast_figure([
                    (b_fc.history, b_fc.table, "#5E6B63", None, f" · {b_lbl}", "#8D9991", 9),
                    (a_fc.history, a_fc.table, IN_COLOR, "rgba(30,107,70,0.10)", f" · {a_lbl}", INK, 9),
                ])
                fig.add_vrect(x0=new_month - pd.Timedelta(days=15), x1=new_month + pd.Timedelta(days=15),
                              fillcolor="rgba(30,107,70,0.06)", line_width=0)
                styled(fig, 360, yaxis=dict(tickformat="$~s", rangemode="tozero"), hovermode="x unified",
                       legend=dict(orientation="h", y=-0.18, font=dict(color=MUTED, size=11)))
                st.plotly_chart(fig, use_container_width=True, config=CHART_CFG)

        # ---- what changed in the new month
        st.write("")
        m_key = f"{new_month:%Y-%m}"
        base_months = sorted(b_df["month"].unique())[-12:]
        typical = (b_df[b_df["month"].isin(base_months)].groupby(["month", "category"])["amount"].sum()
                   .unstack(fill_value=0).mean())
        ly_key = f"{new_month - pd.DateOffset(years=1):%Y-%m}"
        last_year = b_df[b_df["month"] == ly_key].groupby("category")["amount"].sum()
        this = a_df[a_df["month"] == m_key].groupby("category")["amount"].sum()
        cats = pd.DataFrame({"this": this, "typical": typical, "ly": last_year}).fillna(0)
        cats["diff"] = cats["this"] - cats["typical"]
        top = cats.reindex(cats["diff"].abs().sort_values(ascending=False).index).head(6)

        c1, c2 = st.columns([6, 5], gap="medium")
        with c1:
            with st.container(border=True):
                st.markdown(f"<div class='section'>Biggest category changes <span class='section-sub'>· "
                            + (f"{new_month:%B} vs a typical month" if n_new else "waiting for a full month")
                            + "</span></div>", unsafe_allow_html=True)
                if not n_new:
                    top = top.iloc[0:0]
                    st.markdown("<div class='body-muted'>No complete new month yet, so there is nothing to compare."
                                "</div>", unsafe_allow_html=True)
                rows = []
                for cat_name, r in top.iterrows():
                    rows.append([_html.escape(str(cat_name)), money(r["this"]), money(r["typical"]),
                                 money(r["ly"]) if ly_key in set(b_df["month"]) else "—",
                                 f"<span style='color:{IN_COLOR if r['diff'] >= 0 else OUT_COLOR}'>"
                                 f"{'+' if r['diff'] >= 0 else '−'}{money(abs(r['diff']))}</span>"])
                if rows:
                    st.markdown(html_table(["Category", f"{new_month:%b %Y}", "Typical month",
                                            f"{new_month - pd.DateOffset(years=1):%b %Y}", "vs typical"], rows),
                                unsafe_allow_html=True)
                if n_new:
                    st.markdown("<div class='meta-line'>Typical month = average of the 12 months to "
                                f"{cut:%B %Y}. Negative values are money out.</div>", unsafe_allow_html=True)
        with c2:
            with st.container(border=True):
                known = set(b_df["description"].map(D.description_key))
                nm = new_rows[~new_rows["description"].map(D.description_key).isin(known)]
                nm = (nm.groupby("merchant").agg(amount=("amount", "sum"), n=("amount", "size"),
                                                 category=("category", "first"))
                      .reindex(nm.groupby("merchant")["amount"].sum().abs().sort_values(ascending=False).index))
                st.markdown(f"<div class='section'>New merchants <span class='section-sub'>· {len(nm)} not seen "
                            "before</span></div>", unsafe_allow_html=True)
                if nm.empty:
                    st.markdown("<div class='body-muted'>Every merchant this month already appears in the history."
                                "</div>", unsafe_allow_html=True)
                else:
                    rows = []
                    for name, r in nm.head(8).iterrows():
                        rows.append([f"<b>{_html.escape(str(name))}</b>", _html.escape(str(r["category"])),
                                     f"<span style='color:{IN_COLOR if r['amount'] > 0 else INK}'>"
                                     f"{'+' if r['amount'] > 0 else '−'}${abs(r['amount']):,.2f}</span>"])
                    st.markdown(html_table(["Merchant", "Category", "Amount"], rows), unsafe_allow_html=True)
                    if (nm["category"].isin(["Other Expense", "Other Income"])).any() and not has_key:
                        st.markdown("<div class='meta-line'>Uncategorised merchants are labelled automatically when "
                                    "the AI analyst is connected.</div>", unsafe_allow_html=True)

# --------------------------------------------------------------------------- chat
OFFLINE_NOTE = ("<div class='offline'><span class='dot' style='background:#8D9991'></span>The AI analyst is offline. "
                "Set an Anthropic API key to enable questions and briefings.</div>")

AVATARS = {"user": ":material/person:", "assistant": ":material/insights:"}

if page == "chat":
    page_head("Ask CashSight",
              "Answers are computed from your books and forecast, with official IRS, Texas Comptroller and SBA "
              "guidance and sourced cost playbooks. Every figure comes from your own books, never a guess. "
              "Recommendations are suggestions to weigh, not tax, legal or investment advice.")
    if not has_key:
        st.markdown(OFFLINE_NOTE, unsafe_allow_html=True)

    # ---- cost recommendations: deterministic, so they show with or without the AI
    recs = RC.recommendations(df)
    reco_clicked = None
    if recs:
        focus = [r for r in recs if r.priority != "ok"]
        calm = [r for r in recs if r.priority == "ok"]
        n_act, n_watch = sum(r.priority == "act" for r in recs), sum(r.priority == "watch" for r in recs)
        summary = " · ".join(x for x in (f"{n_act} priority" if n_act else "",
                                          f"{n_watch} to watch" if n_watch else "") if x) or "all on track"
        # closed until the owner opens it: recommendations only appear when asked for
        with st.expander(f"Cost recommendations · {summary}", expanded=False):
            st.markdown("<div class='meta-line' style='margin:0 0 12px'>Each cost as a share of sales over the last "
                        "12 months against typical café ranges, with actions from the matching cost playbook.</div>",
                        unsafe_allow_html=True)
            if focus:
                for col, r in zip(st.columns(len(focus)), focus):
                    with col, st.container(border=True):
                        st.markdown(reco_card(r), unsafe_allow_html=True)
                        if st.button(f"Ask about {r.label.lower()}", key=f"rc_{r.area}", disabled=not has_key,
                                     use_container_width=True):
                            reco_clicked = RC_QUESTIONS[r.area]
            if calm:
                st.markdown("<div class='rc-sub' style='margin:14px 0 8px'>On track</div><div class='rc-ok'>" + "".join(
                    f"<div class='rc-ok-item'><div class='rc-ok-t'>{_html.escape(r.label)}</div>"
                    f"<div class='rc-ok-b'>{_html.escape(r.headline)}</div></div>" for r in calm) + "</div>",
                    unsafe_allow_html=True)
        st.write("")

    for turn in ws["chat_log"]:
        with st.chat_message(turn["role"], avatar=AVATARS[turn["role"]]):
            st.markdown(turn["text"])

    if not ws["chat_log"]:
        st.markdown("<div class='side-label' style='margin-top:6px'>Suggested questions</div>",
                    unsafe_allow_html=True)
    cols = st.columns(3)
    clicked = None
    suggested = SUGGESTED
    if mode == "own":  # the café questions don't fit someone else's business or dates
        fm, last_m = list(table.index), hist.index[-1]
        suggested = [
            f"Can we afford a $3,000 equipment purchase in {fm[min(2, len(fm) - 1)]:%B}?",
            f"Will we be able to cover our bills in {fm[0]:%B}?",
            f"Why was {last_m:%B %Y} different from {(last_m - pd.DateOffset(months=1)):%B %Y}?",
            "When is our next estimated tax payment, and how much should we set aside?",
            "Which costs have grown the most over the last year?",
            f"What would hiring someone at $1,800 a month from {fm[min(1, len(fm) - 1)]:%B} do to our cash?",
        ]
    for i, q in enumerate(suggested):
        if cols[i % 3].button(q, key=f"sugg{i}", use_container_width=True, disabled=not has_key):
            clicked = q
    typed = st.container().chat_input("Ask about cash flow, spending, the forecast or a decision", disabled=not has_key,
                          max_chars=MAX_QUESTION_CHARS)
    question = typed or clicked or reco_clicked

    if question:
        question = question.strip()[:MAX_QUESTION_CHARS]
        if st.session_state.ai_used >= MAX_QUESTIONS_PER_SESSION:
            st.markdown("<div class='offline'>This session has reached its limit of AI questions. The dashboard, "
                        "forecast and scenarios remain available.</div>", unsafe_allow_html=True)
        elif not ai_budget_left():
            st.markdown("<div class='offline'>The AI analyst is busy right now. Try again in a few minutes; the "
                        "dashboard, forecast and scenarios remain available.</div>", unsafe_allow_html=True)
        else:
            st.session_state.ai_used += 1
            count_ai_call()
            ws["chat_log"].append({"role": "user", "text": question})
            n_before = len(ws["api_messages"])
            ws["api_messages"].append({"role": "user", "content": question})
            # show the question at once, with the analyst working underneath it
            with st.chat_message("user", avatar=AVATARS["user"]):
                st.markdown(question)
            with st.chat_message("assistant", avatar=AVATARS["assistant"]):
                with st.spinner("Analysing the books..."):
                    try:
                        result = llm.chat(llm.get_client(api_key()), tb, ws["api_messages"])
                        ws["chat_log"].append({"role": "assistant", "text": result.text,
                                               "tools": result.tool_calls})
                    except Exception as exc:
                        # drop the unanswered turn so the conversation history stays valid
                        del ws["api_messages"][n_before:]
                        ws["chat_log"].append({"role": "assistant", "text": llm.friendly_error(exc)})
            st.rerun()

    if ws["chat_log"] and st.button("Clear conversation"):
        ws.update(api_messages=[], chat_log=[])
        st.rerun()

# --------------------------------------------------------------------------- briefing
if page == "brief":
    last_month = hist.index[-1].strftime("%B %Y")
    page_head(f"Monthly briefing · {last_month}",
              "A one-page review of the last month and the next three, with three recommended actions. "
              "All figures come from the books and the forecast.")
    if not has_key:
        st.markdown(OFFLINE_NOTE, unsafe_allow_html=True)
    if st.button("Generate briefing", type="primary", disabled=not has_key):
        if st.session_state.ai_used >= MAX_QUESTIONS_PER_SESSION or not ai_budget_left():
            st.markdown("<div class='offline'>The AI analyst is busy right now. Try again in a few minutes.</div>",
                        unsafe_allow_html=True)
        else:
            st.session_state.ai_used += 1
            count_ai_call()
            with st.spinner("Preparing the briefing..."):
                try:
                    ws["briefing"] = llm.briefing(llm.get_client(api_key()), tb)
                except Exception as exc:
                    st.error(llm.friendly_error(exc))
    if ws.get("briefing"):
        text, used = ws["briefing"]
        with st.container(border=True):
            st.markdown(text)
        st.download_button("Download briefing (Word)", build_briefing_docx(text, last_month),
                           file_name=f"cashsight-briefing-{hist.index[-1]:%Y-%m}.docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

# --------------------------------------------------------------------------- how it works
if page == "how":
    page_head("How CashSight works", "From a raw bank export to a forecast and decisions in five steps.")
    steps = [
        ("01", "Clean", "Any bank export (CSV or Excel) is normalised: header detection, mixed date formats, "
                        "currency text, pending items, totals and duplicates. The result is reconciled to the "
                        "bank's own balance."),
        ("02", "Categorise", "Known merchants are matched by rules. Unfamiliar merchants are sent to Claude once "
                             "each, with reference numbers stripped, and returned as a clean name and category."),
        ("03", "Forecast", "Money in and money out are forecast separately with Holt-Winters exponential "
                           "smoothing (trend and 12-month seasonality), backtested before use, with an 80% range."),
        ("04", "Ask", "Claude answers questions by calling analysis tools on the books: spending, comparisons, "
                      "forecast, what-if scenarios, unusual charges, recurring bills and cost recommendations "
                      "drawn from sourced playbooks. It never invents a number."),
        ("05", "Brief", "Each month the same data produces a one-page briefing with three concrete actions, "
                        "plus an Excel report with live charts."),
    ]
    st.markdown("<div class='steps'>" + "".join(
        f"<div class='step'><div class='step-n'>{n}</div><div class='step-t'>{t}</div><div class='step-b'>{b}</div>"
        "</div>" for n, t, b in steps) + "</div>", unsafe_allow_html=True)
    st.markdown("<div class='meta-line' style='margin-top:18px'>Privacy · Uploaded files are held in memory for the "
                "session only and never saved. Only merchant descriptions, calculation results and, when a file's "
                "columns can't be matched on their own, its column headers are sent to the AI.</div>", unsafe_allow_html=True)

# --------------------------------------------------------------------------- data & uploads
if page == "data":
    page_head("Data & uploads",
              "Choose which books CashSight analyses. Uploaded files stay in memory for this session only and are "
              "never saved.")
    ds_info = {"history": ("Sample history", "Blue Bean Café · three years of bank transactions, Nov 2023 – Oct 2026.",
                           ":material/storefront:"),
               "append": ("History + new month", f"Add the latest month to the history. CashSight appends it after "
                          f"{base_df['date'].max():%b %d, %Y} and reconciles it to the bank.", ":material/add_chart:"),
               "own": ("Own bank export", "Analyse your own business from a complete CSV or Excel bank export.",
                       ":material/account_balance:")}
    for col, (m, (title, blurb, icon)) in zip(st.columns(3, gap="small"), ds_info.items()):
        with col, st.container(border=True, key=f"ds_{m}"):
            on = m == mode
            st.markdown(f"<div class='ds-t'>{title}" + ("<span class='ds-on'>In use</span>" if on else "")
                        + f"</div><div class='ds-b'>{_html.escape(blurb)}</div>", unsafe_allow_html=True)
            st.button("Selected" if on else "Use this", key=f"use_{m}", icon=icon, use_container_width=True,
                      type="primary" if on else "secondary", disabled=on, on_click=set_mode, args=(m,))

    if slot:
        st.write("")
        up_col, rep_col = st.columns([3, 2], gap="medium")
        with up_col, st.container(border=True):
            st.markdown(f"<div class='section'>{'Upload the new month' if slot == 'append' else 'Upload your bank export'}"
                        "</div>", unsafe_allow_html=True)
            stored = st.session_state.files.get(slot)
            if stored:
                st.markdown(f"<div class='file-chip'><div class='file-name'>{_html.escape(stored['name'])}</div>"
                            f"<div class='file-meta'>{len(stored['bytes']) / 1024:.1f} KB · kept for this session</div>"
                            "</div>", unsafe_allow_html=True)
                if st.button("Remove file", key=f"rm_{slot}", icon=":material/delete:"):
                    st.session_state.files.pop(slot, None)
                    st.rerun()
            else:
                st.file_uploader(
                    "Upload", type=FILE_TYPES, key=f"up_{slot}", on_change=_store_upload, args=(slot,),
                    label_visibility="collapsed",
                    help="Any bank's CSV or Excel export with a date, a description and either an amount column or "
                         "money in / money out columns. CashSight finds the right sheet, the header row and the "
                         "columns on its own, whatever they are called. Title rows, mixed date formats, currency "
                         "symbols, pending items, totals and duplicates are handled automatically.")
                st.markdown(f"<div class='side-hint' style='margin-top:4px'>CSV or Excel, up to {MAX_FILE_MB} MB · "
                            "stays in memory for this session only</div>", unsafe_allow_html=True)
            if slot == "own":
                st.session_state.opening_val = st.number_input(
                    "Opening balance", value=float(st.session_state.opening_val), step=500.0, format="%.2f",
                    help="Used only when the export has no running balance column.")
        with rep_col:
            err = upd_err if slot == "append" else own_err
            if err:
                st.markdown(f"<div class='offline'>{_html.escape(err)}</div>", unsafe_allow_html=True)
            elif report_html:
                st.markdown(report_html, unsafe_allow_html=True)
                st.button("See the dashboard", key="to_dash", icon=":material/space_dashboard:", type="primary",
                          use_container_width=True, on_click=go_to, args=("dash",))
            else:
                st.markdown("<div class='imp'><div class='imp-head'><span>What happens next</span></div>"
                            "<div class='imp-row'>CashSight cleans the file: title rows, date formats, pending items, "
                            "totals and duplicates</div><div class='imp-row'>Merchants are named and categorised</div>"
                            "<div class='imp-row'>The balance is reconciled against the bank's own balance</div>"
                            "<div class='imp-row'>The dashboard, forecast and Ask CashSight update to the new books"
                            "</div></div>", unsafe_allow_html=True)
