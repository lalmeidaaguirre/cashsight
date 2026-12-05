"""Excel export: a styled workbook with a Dashboard sheet (KPI tiles + native Excel charts) and data sheets."""

from __future__ import annotations

import io
from datetime import datetime

import pandas as pd

GREEN, RED, INK, MUTED, DARK, CARD, LINE = "#00C864", "#E5484D", "#111315", "#6B7280", "#0B0D0F", "#F6F7F9", "#E3E6EA"
MONEY = '$#,##0;[Color10]-$#,##0'  # negatives in red


def build_excel(df: pd.DataFrame, hist: pd.DataFrame, table: pd.DataFrame, method: str = "", title: str = "CashSight") -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="xlsxwriter", datetime_format="mmm d, yyyy", date_format="mmm d, yyyy",
                        # bank descriptions are untrusted text: never let "=..." become a live formula or link
                        engine_kwargs={"options": {"strings_to_formulas": False, "strings_to_urls": False}}) as xw:
        wb = xw.book
        wb.set_properties({"title": f"{title} cash-flow report", "author": "CashSight"})
        dash = wb.add_worksheet("Dashboard")  # created first so it is the first tab
        f = {
            "title": wb.add_format({"bold": True, "font_size": 22, "font_color": "#FFFFFF", "bg_color": DARK,
                                    "valign": "vcenter", "font_name": "Calibri"}),
            "accent": wb.add_format({"bold": True, "font_size": 22, "font_color": GREEN, "bg_color": DARK,
                                     "valign": "vcenter"}),
            "band": wb.add_format({"bg_color": DARK}),
            "sub": wb.add_format({"font_color": "#9BA1A6", "bg_color": DARK, "font_size": 10, "valign": "top"}),
            "kpi_lbl": wb.add_format({"font_color": MUTED, "font_size": 9, "bg_color": CARD, "top": 1,
                                      "left": 1, "right": 1, "border_color": LINE, "indent": 1}),
            "kpi_val": wb.add_format({"bold": True, "font_size": 18, "font_color": INK, "bg_color": CARD,
                                      "num_format": MONEY, "left": 1, "right": 1, "border_color": LINE,
                                      "indent": 1, "align": "left"}),
            "kpi_note_up": wb.add_format({"font_color": GREEN, "font_size": 9, "bg_color": CARD, "bottom": 1,
                                          "left": 1, "right": 1, "border_color": LINE, "indent": 1}),
            "kpi_note_dn": wb.add_format({"font_color": RED, "font_size": 9, "bg_color": CARD, "bottom": 1,
                                          "left": 1, "right": 1, "border_color": LINE, "indent": 1}),
            "kpi_note": wb.add_format({"font_color": MUTED, "font_size": 9, "bg_color": CARD, "bottom": 1,
                                       "left": 1, "right": 1, "border_color": LINE, "indent": 1}),
            "h2": wb.add_format({"bold": True, "font_size": 13, "font_color": INK}),
            "note": wb.add_format({"font_color": MUTED, "font_size": 9, "italic": True}),
            "money": wb.add_format({"num_format": MONEY}),
            "money2": wb.add_format({"num_format": '$#,##0.00;[Color10]-$#,##0.00'}),
            "month": wb.add_format({"num_format": "mmm yyyy"}),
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

        def table_sheet(name: str, data: pd.DataFrame, widths: dict, fmts: dict, style: str = "Table Style Medium 4"):
            data.to_excel(xw, sheet_name=name, index=False, startrow=0)
            ws = xw.sheets[name]
            ws.add_table(0, 0, len(data), len(data.columns) - 1, {
                "columns": [{"header": c, "format": fmts.get(c)} for c in data.columns],
                "style": style, "autofilter": True})
            for i, c in enumerate(data.columns):
                ws.set_column(i, i, widths.get(c, 14), fmts.get(c))
            ws.freeze_panes(1, 0)
            ws.hide_gridlines(2)
            return ws

        m = f["money"]
        table_sheet("Monthly", monthly, {"Month": 12}, {"Month": f["month"], "Money in": m, "Money out": m, "Net": m,
                                                       "End balance": m})
        table_sheet("Forecast", fc, {"Month": 12, "Balance (low)": 15, "Balance (high)": 15},
                    {"Month": f["month"], **{c: m for c in fc.columns[1:]}})
        table_sheet("Categories", cats, {"Category": 26, "Last 3 months": 16, "Last 12 months": 16},
                    {"Last 3 months": m, "Last 12 months": m})
        table_sheet("Transactions", tx, {"Date": 14, "Merchant": 30, "Category": 22, "Bank description": 48,
                                         "Labelled by": 12},
                    {"Amount": f["money2"], "Balance": f["money2"]}, style="Table Style Light 1")

        # ---------------- dashboard sheet
        ws = dash
        ws.activate()
        ws.hide_gridlines(2)
        ws.set_zoom(90)
        ws.set_column("A:A", 2)
        ws.set_column("B:Q", 11)
        for r in range(0, 3):
            ws.set_row(r, 24 if r != 1 else 34, f["band"])
        ws.write_rich_string("B2", f["title"], "Cash", f["accent"], "Sight", f["title"], "  ·  cash-flow report",
                             f["title"])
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
        ws.set_row(4, 18)
        ws.set_row(5, 30)
        ws.set_row(6, 18)
        for i, (lbl, val, note, higher_good) in enumerate(tiles):
            c0 = 1 + i * 3
            ws.merge_range(4, c0, 4, c0 + 2, lbl, f["kpi_lbl"])
            ws.merge_range(5, c0, 5, c0 + 2, val, f["kpi_val"])
            if isinstance(note, float):
                good = (note >= 0) == higher_good
                ws.merge_range(6, c0, 6, c0 + 2, f"{'▲' if note >= 0 else '▼'} {abs(note):.1f}% vs prior year",
                               f["kpi_note_up"] if good else f["kpi_note_dn"])
            else:
                fmt = f["kpi_note"]
                if note in ("in the green",):
                    fmt = f["kpi_note_up"]
                elif note in ("in the red",):
                    fmt = f["kpi_note_dn"]
                ws.merge_range(6, c0, 6, c0 + 2, note or "", fmt)

        n_m, n_f, n_c = len(monthly), len(fc), min(len(cats), 10)

        def base(chart, name):
            chart.set_title({"name": name, "name_font": {"size": 12, "bold": True, "color": INK}})
            chart.set_chartarea({"border": {"color": LINE}, "fill": {"color": "#FFFFFF"}})
            chart.set_plotarea({"fill": {"color": "#FFFFFF"}})
            chart.set_legend({"position": "bottom", "font": {"color": MUTED, "size": 9}})
            return chart

        bal = base(wb.add_chart({"type": "area"}), "Bank balance (end of month)")
        bal.add_series({"name": "End balance", "categories": ["Monthly", 1, 0, n_m, 0], "values": ["Monthly", 1, 4, n_m, 4],
                        "fill": {"color": GREEN, "transparency": 75}, "line": {"color": GREEN, "width": 2.25}})
        bal.set_x_axis({"date_axis": True, "num_format": "mmm yy", "line": {"color": LINE},
                        "num_font": {"color": MUTED, "size": 9}})
        bal.set_y_axis({"num_format": "$#,##0", "major_gridlines": {"visible": True, "line": {"color": "#EEF0F2"}},
                        "line": {"none": True}, "num_font": {"color": MUTED, "size": 9}})
        bal.set_legend({"none": True})
        bal.set_size({"width": 760, "height": 300})
        ws.insert_chart("B9", bal, {"x_offset": 0, "y_offset": 6})

        flow = base(wb.add_chart({"type": "column"}), "Monthly money in vs money out")
        flow.add_series({"name": "Money in", "categories": ["Monthly", 1, 0, n_m, 0], "values": ["Monthly", 1, 1, n_m, 1],
                         "fill": {"color": GREEN}, "border": {"none": True}, "gap": 60})
        flow.add_series({"name": "Money out", "categories": ["Monthly", 1, 0, n_m, 0], "values": ["Monthly", 1, 2, n_m, 2],
                         "fill": {"color": RED}, "border": {"none": True}})
        flow.set_x_axis({"date_axis": True, "num_format": "mmm yy", "line": {"color": LINE},
                         "num_font": {"color": MUTED, "size": 9}})
        flow.set_y_axis({"num_format": "$#,##0", "major_gridlines": {"visible": True, "line": {"color": "#EEF0F2"}},
                         "line": {"none": True}, "num_font": {"color": MUTED, "size": 9}})
        flow.set_size({"width": 760, "height": 300})
        ws.insert_chart("B25", flow, {"y_offset": 6})

        catc = base(wb.add_chart({"type": "bar"}), "Spending by category · last 3 months")
        catc.add_series({"name": "Last 3 months", "categories": ["Categories", 1, 0, n_c, 0],
                         "values": ["Categories", 1, 1, n_c, 1], "fill": {"color": RED}, "border": {"none": True},
                         "gap": 50, "data_labels": {"value": True, "num_format": "$#,##0",
                                                    "font": {"size": 8, "color": INK}}})
        catc.set_y_axis({"reverse": True, "num_font": {"color": INK, "size": 9}, "line": {"color": LINE}})
        catc.set_x_axis({"visible": False, "major_gridlines": {"visible": False}})
        catc.set_legend({"none": True})
        catc.set_size({"width": 430, "height": 300})
        ws.insert_chart("L9", catc, {"x_offset": 40, "y_offset": 6})

        fcc = base(wb.add_chart({"type": "line"}), "Forecast balance · next 6 months")
        for col, name, color, dash, width in [(4, "Forecast", GREEN, "solid", 2.5), (5, "Low case", RED, "dash", 1.25),
                                             (6, "High case", "#7C8A96", "dash", 1.25)]:
            fcc.add_series({"name": name, "categories": ["Forecast", 1, 0, n_f, 0], "values": ["Forecast", 1, col, n_f, col],
                            "line": {"color": color, "width": width, "dash_type": dash},
                            "marker": {"type": "circle", "size": 4, "fill": {"color": color}, "border": {"color": color}}
                            if col == 4 else {"type": "none"}})
        fcc.set_x_axis({"date_axis": True, "num_format": "mmm yy", "line": {"color": LINE},
                        "num_font": {"color": MUTED, "size": 9}})
        fcc.set_y_axis({"num_format": "$#,##0", "major_gridlines": {"visible": True, "line": {"color": "#EEF0F2"}},
                        "line": {"none": True}, "num_font": {"color": MUTED, "size": 9}})
        fcc.set_size({"width": 430, "height": 300})
        ws.insert_chart("L25", fcc, {"x_offset": 40, "y_offset": 6})

        ws.write("B42", "Sheets in this workbook", f["h2"])
        notes = ["Monthly: money in, money out, net and end-of-month balance for every month.",
                 f"Forecast: next 6 months with low/high (80%) range. Model: {method}." if method else
                 "Forecast: next 6 months with low/high (80%) range.",
                 "Categories: spending by category for the last 3 and 12 months.",
                 "Transactions: every transaction, newest first, with filters on each column."]
        for i, n in enumerate(notes):
            ws.write(42 + i, 1, "•  " + n, f["note"])
    return buf.getvalue()
