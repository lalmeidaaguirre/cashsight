"""Usage: python tests/make_messy_files.py [out_dir]

Build messy test spreadsheets from the demo cafe data (Jul-Oct 2026 moved to Nov 2026-Feb 2027) plus expected results."""
import json, sys, os
import pandas as pd
from openpyxl import Workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cashsight import data as D  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "tests/test_files/messy"; os.makedirs(OUT, exist_ok=True)
src = pd.read_csv(os.path.join(ROOT, "data", "demo_cafe_transactions.csv"), parse_dates=["date"])
d = src[(src.date >= "2026-07-01") & (src.date <= "2026-10-31")].reset_index(drop=True)
d["date"] = d.date + pd.DateOffset(months=4)  # Nov 2026 - Feb 2027: right after the sample history, so append mode works too
OPEN = round(float(D.finalize(D.apply_rules(D.load_csv(os.path.join(ROOT, "data", "demo_cafe_transactions.csv"))), 0.0)["balance"].iloc[-1]), 2)  # continues the sample history
print("opening", OPEN)
d["bal"] = (OPEN + d.amount.cumsum()).round(2)
exp = {}
def record(name, df=d, note=""):
    by_m = df.groupby(df.date.dt.to_period("M")).amount.sum().round(2)
    exp[name] = {"rows": int(len(df)), "net": round(float(df.amount.sum()), 2),
                 "closing_balance": float(df.bal.iloc[-1]) if "bal" in df else None,
                 "monthly_net": {str(k): float(v) for k, v in by_m.items()}, "tests": note}

def money(x): return f"{x:,.2f}"

# 1 Chase-style CSV: a "Details" column of DEBIT/CREDIT comes before Description; newest first
f = "messy_01_chase_style_newest_first.csv"
rows = d.iloc[::-1]
pd.DataFrame({"Details": ["CREDIT" if a > 0 else "DEBIT" for a in rows.amount], "Posting Date": rows.date.dt.strftime("%m/%d/%Y"),
              "Description": rows.description, "Amount": rows.amount, "Type": ["ACH_CREDIT" if a > 0 else "ACH_DEBIT" for a in rows.amount],
              "Balance": rows.bal, "Check or Slip #": ""}).to_csv(f"{OUT}/{f}", index=False)
record(f, note="Chase layout: Details column holds DEBIT/CREDIT, real text is in Description; newest first")

# 2 Title block, debit/credit columns with (-)/(+) in names, totals row, footer
f = "messy_02_title_block_debit_credit.xlsx"
wb = Workbook(); ws = wb.active; ws.title = "Statement"
ws.append(["Riverbend Community Credit Union"]); ws.append(["Business Checking  ·  Acct ****8812"])
ws.append(["Statement period: 11/01/2026 to 02/28/2027"]); ws.append([])
ws.append(["Trans. Date", "Ref #", "Narrative", "Withdrawals (-)", "Deposits (+)", "Running Bal."])
for i, r in d.iterrows():
    ws.append([r.date.to_pydatetime(), 10000 + i, r.description, -r.amount if r.amount < 0 else None, r.amount if r.amount > 0 else None, r.bal])
ws.append([None, None, "TOTALS", float(-d.amount[d.amount < 0].sum()), float(d.amount[d.amount > 0].sum()), None])
ws.append([]); ws.append(["Questions? Call 1-800-555-0100"])
wb.save(f"{OUT}/{f}")
record(f, note="4 title rows, Withdrawals (-) / Deposits (+) columns, Ref # numbers, a TOTALS row and a footer")

# 3 One tab per month plus a summary tab first
f = "messy_03_one_tab_per_month.xlsx"
wb = Workbook(); ws = wb.active; ws.title = "Summary"
ws.append(["Month", "Money in", "Money out", "Net"])
for m, g in d.groupby(d.date.dt.to_period("M")):
    ws.append([str(m), float(g.amount[g.amount > 0].sum()), float(-g.amount[g.amount < 0].sum()), float(g.amount.sum())])
for m, g in d.groupby(d.date.dt.to_period("M")):
    w = wb.create_sheet(m.strftime("%b %Y"))
    w.append(["Date", "Payee", "Amount ($)"])
    for _, r in g.iterrows():
        w.append([r.date.strftime("%b %d, %Y"), r.description, f"-${-r.amount:,.2f}" if r.amount < 0 else f"${r.amount:,.2f}"])
wb.save(f"{OUT}/{f}")
record(f, note="Summary tab first, then one tab per month with the same columns; text dates like 'Jul 01, 2026'; '$' amounts")

# 4 European: semicolons, day-first dates, 1.234,56 amounts, Spanish headers
f = "messy_04_european_semicolon_spanish.csv"
with open(f"{OUT}/{f}", "w", encoding="utf-8") as fh:
    fh.write("Fecha;Concepto;Importe;Saldo\n")
    for _, r in d.iterrows():
        eu = lambda x: f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        fh.write(f"{r.date:%d/%m/%Y};{r.description.replace(';', ' ')};{eu(r.amount)};{eu(r.bal)}\n")
record(f, note="';' separated, dd/mm/yyyy dates, 1.234,56 amounts, Spanish headers Fecha/Concepto/Importe/Saldo")

# 5 No header row at all (Wells Fargo style)
f = "messy_05_no_header_row.csv"
pd.DataFrame({0: d.date.dt.strftime("%m/%d/%Y"), 1: d.amount, 2: "*", 3: "", 4: d.description}).to_csv(f"{OUT}/{f}", index=False, header=False)
record(f, note="No header row: date, amount, '*', blank, description")

# 6 Unsigned amounts + DR/CR column, yyyymmdd dates, header on row 3, notes sheet first
f = "messy_06_unsigned_amounts_dr_cr.xlsx"
wb = Workbook(); ws = wb.active; ws.title = "Read me"
ws.append(["Exported from Online Banking"]); ws.append(["Amounts are unsigned; see the DR/CR column."])
w = wb.create_sheet("Transactions")
w.append(["Account 00123-45"]); w.append([])
w.append(["Value Dt", "Booking Date", "Transaction Details", "Amount", "Dr/Cr", "Status"])
for _, r in d.iterrows():
    w.append([int(r.date.strftime("%Y%m%d")), int(r.date.strftime("%Y%m%d")), r.description, abs(float(r.amount)), "CR" if r.amount > 0 else "DR", "Posted"])
w.append([20270226, 20270226, "PENDING CARD AUTH SYSCO", 250.00, "DR", "Pending"])
wb.save(f"{OUT}/{f}")
record(f, note="Read-me sheet first, header on row 3, yyyymmdd number dates, unsigned amounts with a DR/CR column, one pending row (excluded)")

# 7 Plain-English headers and currency codes
f = "messy_07_plain_english_headers.xlsx"
wb = Workbook(); ws = wb.active; ws.title = "My books"
ws.append(["When", "What", "Money Out", "Money In", "Balance after", "Category (mine)"])
for _, r in d.iterrows():
    ws.append([r.date.strftime("%Y-%m-%d"), r.description, f"USD {-r.amount:,.2f}" if r.amount < 0 else None,
               f"USD {r.amount:,.2f}" if r.amount > 0 else None, f"USD {r.bal:,.2f}", ""])
wb.save(f"{OUT}/{f}")
record(f, note="Headers When / What / Money Out / Money In / Balance after; 'USD 1,234.00' text amounts")

# 8 Headers no rule knows (Dutch, no balance): needs the AI column matcher; without it, a clear error
f = "messy_08_unknown_headers_needs_ai.xlsx"
wb = Workbook(); ws = wb.active; ws.title = "Afschrift"
ws.append(["Boekdatum", "Omschrijving", "Af", "Bij"])
for _, r in d.iterrows():
    ws.append([r.date.to_pydatetime(), r.description, -r.amount if r.amount < 0 else None, r.amount if r.amount > 0 else None])
wb.save(f"{OUT}/{f}")
record(f, note="Dutch headers Boekdatum / Omschrijving / Af (out) / Bij (in), no balance: matched by Claude from headers only; without AI the app names the missing column")

json.dump(exp, open(f"{OUT}/expected_messy.json", "w"), indent=1, default=str)
print(json.dumps({k: (v["rows"], v["net"]) for k, v in exp.items()}, indent=0))
