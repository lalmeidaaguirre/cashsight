"""Excel export: a styled workbook with a Dashboard sheet (KPI tiles + native Excel charts) and data sheets."""

from __future__ import annotations

import io
import numbers
from datetime import datetime

import pandas as pd

# the app's "ledger paper" palette: banknote green, ink, paper and hairline rules
GREEN, RED, INK, MUTED = "#1E6B46", "#B2362B", "#14231C", "#5E6B63"
PAPER, CARD, LINE, BAND, GRID = "#E4EBE3", "#F7F9F5", "#D3DBD2", "#F1F5EF", "#E6ECE5"
GREEN_SOFT, RED_SOFT = "#E3EFE7", "#F6E6E3"
FONT = "Calibri"
MONEY = '$#,##0;[Red]-$#,##0'  # negatives in red ([Color10], used before, is green in Excel)
MONEY2 = '$#,##0.00;[Red]-$#,##0.00'


def build_excel(df: pd.DataFrame, hist: pd.DataFrame, table: pd.DataFrame, method: str = "", title: str = "CashSight") -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter", datetime_format="mmm d, yyyy", date_format="mmm d, yyyy",
                        # bank descriptions are untrusted text: never let "=..." become a live formula or link
                        engine_kwargs={"options": {"strings_to_formulas": False, "strings_to_urls": False}}) as xw:
        wb = xw.book
        wb.set_properties({"title": f"{title} cash-flow report", "author": "CashSight"})
        dash = wb.add_worksheet("Dashboard")  # created first so it is the first tab
        def fmt(**kw):
            return wb.add_format({"font_name": FONT, "font_color": INK, **kw})

        tile = {"bg_color": CARD, "left": 1, "right": 1, "border_color": LINE, "indent": 1}
        f = {
            "title": fmt(bold=True, font_size=22, bg_color=PAPER, valign="vcenter"),
            "accent": fmt(bold=True, font_size=22, font_color=GREEN, bg_color=PAPER, valign="vcenter"),
            "title_rest": fmt(font_size=14, font_color=MUTED, bg_color=PAPER, valign="vcenter"),
            "band": fmt(bg_color=PAPER),
            "rule": fmt(bg_color=PAPER, bottom=2, bottom_color=GREEN),
            "sub": fmt(font_color=MUTED, bg_color=PAPER, font_size=10, valign="top"),
            "kpi_lbl": fmt(font_color=MUTED, font_size=9, bold=True, top=1, **tile),
            "kpi_val": fmt(bold=True, font_size=18, num_format=MONEY, align="left", **tile),
            "kpi_note_up": fmt(font_color=GREEN, font_size=9, bottom=1, **tile),
            "kpi_note_dn": fmt(font_color=RED, font_size=9, bottom=1, **tile),
            "kpi_note": fmt(font_color=MUTED, font_size=9, bottom=1, **tile),
            "h2": fmt(bold=True, font_size=13),
            "note": fmt(font_color=MUTED, font_size=9),
            "head": fmt(bold=True, font_color="#FFFFFF", bg_color=GREEN, border=1, border_color=GREEN,
                        valign="vcenter"),
            "head_r": fmt(bold=True, font_color="#FFFFFF", bg_color=GREEN, border=1, border_color=GREEN,
                          valign="vcenter", align="right"),
            "head_c": fmt(bold=True, font_color="#FFFFFF", bg_color=GREEN, border=1, border_color=GREEN,
                          valign="vcenter", align="center"),
            "text": fmt(),
            "money": fmt(num_format=MONEY),
            "money2": fmt(num_format=MONEY2),
            "month": fmt(num_format="mmm yyyy", align="left"),
            "date": fmt(num_format="mmm d, yyyy", align="left"),
            "muted": fmt(font_color=MUTED),
            "muted_c": fmt(font_color=MUTED, align="center"),
            "band_row": wb.add_format({"bg_color": BAND}),
        }

        # ---------------- data sheets
        monthly = pd.DataFrame({
            "Month": [pd.Timestamp(i).to_pydatetime() for i in hist.index],
            "Money in": hist["inflow"].round(2).values, "Money out": hist["outflow"].round(2).values,
            "Net": hist["net"].round(2).values, "End balance": hist["end_balance"].round(2).values})
        fc = pd.DataFrame({
            "Month": [pd.Timestamp(i).to_pydatetime() for i in table.index],
            "Money in": table["inflow"].round(2).values, "Money out": table["outflow"].round(2).values,
            "Net": table["net"].round(2).values, "Balance": table["balance"].round(2).values,
            "Balance (low)": table["balance_low"].round(2).values, "Balance (high)": table["balance_high"].round(2).values})

        months = sorted(df["month"].unique())
        spend = df[df["amount"] < 0]
        last3 = -spend[spend["month"].isin(months[-3:])].groupby("category")["amount"].sum()
        last12 = -spend[spend["month"].isin(months[-12:])].groupby("category")["amount"].sum()
        cats = (pd.DataFrame({"Last 3 months": last3, "Last 12 months": last12}).fillna(0).round(2)
                .sort_values("Last 3 months", ascending=False).reset_index(names="Category"))

        how = {"rule": "Rule", "llm": "AI", "fallback": "Other"}
        tx = df.iloc[::-1][["date", "merchant", "category", "amount", "balance", "categorized_by", "description"]].copy()
        tx["date"] = tx["date"].dt.to_pydatetime()
        tx["categorized_by"] = tx["categorized_by"].map(how).fillna("")
        tx.columns = ["Date", "Merchant", "Category", "Amount", "Balance", "Labelled by", "Bank description"]

        def table_sheet(name: str, data: pd.DataFrame, widths: dict, fmts: dict, title: str) -> None:
            """A ledger-style sheet: title line, green header row, banded rows, filters, frozen header."""
            top = 2  # title on row 0, a blank row, then the table
            ws = wb.add_worksheet(name)
            # cells are written one by one so every column keeps its own format, and text is always plain text
            for r, row in enumerate(data.itertuples(index=False), start=top):
                for c, v in enumerate(row):
                    cf = fmts.get(data.columns[c], f["text"])
                    if v is None or (isinstance(v, float) and pd.isna(v)):
                        ws.write_blank(r, c, None, cf)
                    elif isinstance(v, (datetime, pd.Timestamp)):
                        ws.write_datetime(r, c, pd.Timestamp(v).to_pydatetime(), cf)
                    elif isinstance(v, numbers.Number) and not isinstance(v, bool):
                        ws.write_number(r, c, float(v), cf)
                    else:
                        ws.write_string(r, c, str(v), cf)
            ws.hide_gridlines(2)
            ws.set_tab_color(GREEN if name != "Transactions" else MUTED)
            ws.write(0, 0, title, f["h2"])
            ws.set_row(0, 22)
            numeric = {c for c in data.columns if pd.api.types.is_numeric_dtype(data[c])}
            for i, c in enumerate(data.columns):
                hf = f["head_r"] if c in numeric else f["head_c"] if fmts.get(c) is f["muted_c"] else f["head"]
                ws.write(top - 1, i, c, hf)
                ws.set_column(i, i, widths.get(c, 15), fmts.get(c, f["text"]))
            ws.set_row(top - 1, 20)
            last = top - 1 + len(data)
            if len(data):
                ws.autofilter(top - 1, 0, last, len(data.columns) - 1)
                ws.conditional_format(top, 0, last, len(data.columns) - 1,
                                      {"type": "formula", "criteria": f"=MOD(ROW(),2)=0", "format": f["band_row"]})
            ws.freeze_panes(top, 0)
            ws.set_landscape()
            ws.fit_to_pages(1, 0)
            ws.repeat_rows(top - 1)

        m = f["money"]
        table_sheet("Monthly", monthly, {"Month": 12}, {"Month": f["month"], "Money in": m, "Money out": m, "Net": m,
                                                       "End balance": m}, "Monthly cash flow")
        table_sheet("Forecast", fc, {"Month": 12, "Balance (low)": 16, "Balance (high)": 16},
                    {"Month": f["month"], **{c: m for c in fc.columns[1:]}},
                    "Six-month forecast · low and high = 80% range")
        table_sheet("Categories", cats, {"Category": 26, "Last 3 months": 16, "Last 12 months": 16},
                    {"Last 3 months": m, "Last 12 months": m}, "Spending by category")
        table_sheet("Transactions", tx, {"Date": 14, "Merchant": 30, "Category": 22, "Bank description": 48,
                                         "Labelled by": 13, "Amount": 14, "Balance": 14},
                    {"Date": f["date"], "Amount": f["money2"], "Balance": f["money2"],
                     "Labelled by": f["muted_c"], "Bank description": f["muted"]}, "All transactions · newest first")

        # ---------------- dashboard sheet
        ws = dash
        ws.activate()
        ws.hide_gridlines(2)
        ws.set_zoom(90)
        ws.set_tab_color(GREEN)
        ws.set_landscape()
        ws.fit_to_pages(1, 1)
        ws.set_margins(left=0.4, right=0.4, top=0.4, bottom=0.4)
        ws.set_column("A:A", 2)
        ws.set_column("B:Q", 11)
        for r in range(0, 4):
            ws.set_row(r, {0: 14, 1: 36, 2: 20, 3: 8}[r], f["rule"] if r == 3 else f["band"])
        ws.write_rich_string("B2", f["title"], "Cash", f["accent"], "Sight", f["title_rest"],
                             "   Cash-flow report", f["title"])
        ws.write("B3", f"Data through {df['date'].max():%B %d, %Y}  ·  Generated {datetime.now():%b %d, %Y %I:%M %p}  ·  "
                       f"Not tax or financial advice", f["sub"])

        last12h = hist.tail(12)
        prev12h = hist.iloc[-24:-12] if len(hist) >= 24 else None
        worst = table["balance_low"].idxmin()

        def yoy(col):
            if prev12h is None or not prev12h[col].sum():
                return None
            return (last12h[col].sum() / prev12h[col].sum() - 1) * 100

        tiles = [
            ("Bank balance", float(df["balance"].iloc[-1]), f"as of {df['date'].max():%b %d, %Y}", None),
            ("Money in · 12 mo", float(last12h["inflow"].sum()), yoy("inflow"), True),
            ("Money out · 12 mo", float(last12h["outflow"].sum()), yoy("outflow"), False),
            ("Net · 12 mo", float(last12h["net"].sum()), "in the green" if last12h["net"].sum() >= 0 else "in the red", None),
            ("Tightest forecast month", float(table.loc[worst, "balance_low"]), f"low case, {pd.Timestamp(worst):%b %Y}", None),
        ]
        ws.set_row(4, 8)
        ws.set_row(5, 18)
        ws.set_row(6, 30)
        ws.set_row(7, 18)
        for i, (lbl, val, note, higher_good) in enumerate(tiles):
            c0 = 1 + i * 3
            ws.merge_range(5, c0, 5, c0 + 2, lbl.upper(), f["kpi_lbl"])
            ws.merge_range(6, c0, 6, c0 + 2, val, f["kpi_val"])
            if isinstance(note, float):
                good = (note >= 0) == higher_good
                ws.merge_range(7, c0, 7, c0 + 2, f"{'▲' if note >= 0 else '▼'} {abs(note):.1f}% vs prior year",
                               f["kpi_note_up"] if good else f["kpi_note_dn"])
            else:
                fmt = f["kpi_note"]
                if note in ("in the green",):
                    fmt = f["kpi_note_up"]
                elif note in ("in the red",):
                    fmt = f["kpi_note_dn"]
                ws.merge_range(7, c0, 7, c0 + 2, note or "", fmt)

        n_m, n_f, n_c = len(monthly), len(fc), min(len(cats), 10)

        def base(chart, name):
            chart.set_title({"name": name, "overlay": False,
                             "name_font": {"size": 12, "bold": True, "color": INK, "name": FONT}})
            chart.set_chartarea({"border": {"color": LINE}, "fill": {"color": CARD}})
            chart.set_plotarea({"fill": {"color": CARD}})
            chart.set_legend({"position": "bottom", "font": {"color": MUTED, "size": 9, "name": FONT}})
            return chart

        bal = base(wb.add_chart({"type": "area"}), "Bank balance (end of month)")
        bal.add_series({"name": "End balance", "categories": ["Monthly", 2, 0, n_m + 1, 0], "values": ["Monthly", 2, 4, n_m + 1, 4],
                        "fill": {"color": GREEN, "transparency": 82}, "line": {"color": GREEN, "width": 2.25}})
        bal.set_x_axis({"date_axis": True, "num_format": "mmm yy", "line": {"color": LINE},
                        "num_font": {"color": MUTED, "size": 9}})
        bal.set_y_axis({"num_format": "$#,##0", "major_gridlines": {"visible": True, "line": {"color": GRID}},
                        "line": {"none": True}, "num_font": {"color": MUTED, "size": 9}})
        bal.set_legend({"none": True})
        bal.set_size({"width": 760, "height": 300})
        ws.insert_chart("B10", bal, {"x_offset": 0, "y_offset": 6})

        flow = base(wb.add_chart({"type": "column"}), "Monthly money in vs money out")
        flow.add_series({"name": "Money in", "categories": ["Monthly", 2, 0, n_m + 1, 0], "values": ["Monthly", 2, 1, n_m + 1, 1],
                         "fill": {"color": GREEN}, "border": {"none": True}, "gap": 60})
        flow.add_series({"name": "Money out", "categories": ["Monthly", 2, 0, n_m + 1, 0], "values": ["Monthly", 2, 2, n_m + 1, 2],
                         "fill": {"color": RED}, "border": {"none": True}})
        flow.set_x_axis({"date_axis": True, "num_format": "mmm yy", "line": {"color": LINE},
                         "num_font": {"color": MUTED, "size": 9}})
        flow.set_y_axis({"num_format": "$#,##0", "major_gridlines": {"visible": True, "line": {"color": GRID}},
                         "line": {"none": True}, "num_font": {"color": MUTED, "size": 9}})
        flow.set_size({"width": 760, "height": 300})
        ws.insert_chart("B26", flow, {"y_offset": 6})

        catc = base(wb.add_chart({"type": "bar"}), "Spending by category · last 3 months")
        catc.add_series({"name": "Last 3 months", "categories": ["Categories", 2, 0, n_c + 1, 0],
                         "values": ["Categories", 2, 1, n_c + 1, 1], "fill": {"color": RED}, "border": {"none": True},
                         "gap": 50, "data_labels": {"value": True, "num_format": "$#,##0",
                                                    "font": {"size": 8, "color": INK}}})
        catc.set_y_axis({"reverse": True, "num_font": {"color": INK, "size": 9}, "line": {"color": LINE}})
        catc.set_x_axis({"visible": False, "major_gridlines": {"visible": False}})
        catc.set_legend({"none": True})
        catc.set_size({"width": 430, "height": 300})
        ws.insert_chart("L10", catc, {"x_offset": 40, "y_offset": 6})

        fcc = base(wb.add_chart({"type": "line"}), "Forecast balance · next 6 months")
        for col, name, color, dash, width in [(4, "Forecast", GREEN, "solid", 2.5), (5, "Low case", RED, "dash", 1.25),
                                             (6, "High case", MUTED, "dash", 1.25)]:
            fcc.add_series({"name": name, "categories": ["Forecast", 2, 0, n_f + 1, 0], "values": ["Forecast", 2, col, n_f + 1, col],
                            "line": {"color": color, "width": width, "dash_type": dash},
                            "marker": {"type": "circle", "size": 4, "fill": {"color": color}, "border": {"color": color}}
                            if col == 4 else {"type": "none"}})
        fcc.set_x_axis({"date_axis": True, "num_format": "mmm yy", "line": {"color": LINE},
                        "num_font": {"color": MUTED, "size": 9}})
        fcc.set_y_axis({"num_format": "$#,##0", "major_gridlines": {"visible": True, "line": {"color": GRID}},
                        "line": {"none": True}, "num_font": {"color": MUTED, "size": 9}})
        fcc.set_size({"width": 430, "height": 300})
        ws.insert_chart("L26", fcc, {"x_offset": 40, "y_offset": 6})

        ws.write("B43", "Sheets in this workbook", f["h2"])
        notes = ["Monthly: money in, money out, net and end-of-month balance for every month.",
                 f"Forecast: next 6 months with low/high (80%) range. Model: {method}." if method else
                 "Forecast: next 6 months with low/high (80%) range.",
                 "Categories: spending by category for the last 3 and 12 months.",
                 "Transactions: every transaction, newest first, with filters on each column."]
        for i, n in enumerate(notes):
            ws.write(43 + i, 1, "•  " + n, f["note"])
    return buf.getvalue()
