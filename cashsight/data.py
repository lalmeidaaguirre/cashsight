"""Loading, cleaning and rule-based categorization of bank transactions."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from . import sheets as S

DEMO_PATH = Path(__file__).resolve().parent.parent / "data" / "demo_cafe_transactions.csv"

CATEGORIES = [
    "Sales",
    "Delivery Payouts",
    "Catering & Events",
    "Other Income",
    "Payroll",
    "Payroll Taxes",
    "Inventory & Supplies",
    "Rent",
    "Utilities",
    "Software & Subscriptions",
    "Insurance",
    "Marketing",
    "Equipment & Repairs",
    "Sales Tax",
    "Income Tax",
    "Loan Payments",
    "Licenses & Permits",
    "Bank Fees",
    "Owner Draw",
    "Other Expense",
]
INCOME_CATEGORIES = {"Sales", "Delivery Payouts", "Catering & Events", "Other Income"}

# (regex on the raw description, clean merchant name, category)
RULES: list[tuple[str, str, str]] = [
    (r"SQUARE INC DEPOSIT", "Square card sales", "Sales"),
    (r"DOORDASH", "DoorDash", "Delivery Payouts"),
    (r"UBER \*EATS", "Uber Eats", "Delivery Payouts"),
    (r"GUSTO PAYROLL", "Gusto payroll", "Payroll"),
    (r"GUSTO TAX", "Gusto payroll taxes", "Payroll Taxes"),
    (r"SYSCO", "Sysco", "Inventory & Supplies"),
    (r"RENT", "Main St Properties (rent)", "Rent"),
    (r"POWER & LIGHT", "City Power & Light", "Utilities"),
    (r"WATER UTIL", "City water", "Utilities"),
    (r"COMCAST", "Comcast Business", "Utilities"),
    (r"ADOBE", "Adobe Creative Cloud", "Software & Subscriptions"),
    (r"SQUARE FOR RESTAURANTS", "Square for Restaurants", "Software & Subscriptions"),
    (r"GOOGLE \*WORKSPACE", "Google Workspace", "Software & Subscriptions"),
    (r"STATE FARM", "State Farm", "Insurance"),
    (r"META ADS|FACEBK", "Meta ads", "Marketing"),
    (r"COMPTROLLER SALES TAX", "Texas Comptroller (sales tax)", "Sales Tax"),
    (r"IRS USATAXPYMT", "IRS estimated tax", "Income Tax"),
    (r"OWNER DRAW", "Owner draw", "Owner Draw"),
    (r"MONTHLY SERVICE FEE", "Bank service fee", "Bank Fees"),
    # suppliers
    (r"BLUEBTL ROAST", "Bluebtl Roast (coffee beans)", "Inventory & Supplies"),
    (r"MILKCO DAIRY", "Milkco Dairy", "Inventory & Supplies"),
    (r"AMZN MKTP|AMAZON", "Amazon (supplies)", "Inventory & Supplies"),
    (r"COSTCO", "Costco", "Inventory & Supplies"),
    (r"RESTAURANT DEPOT", "Restaurant Depot", "Inventory & Supplies"),
    (r"WEBSTAURANT", "WebstaurantStore", "Inventory & Supplies"),
    (r"HEIGHTS BAKERY", "Heights Bakery (wholesale)", "Inventory & Supplies"),
    # equipment, premises and services
    (r"HOME DEPOT", "Home Depot", "Equipment & Repairs"),
    (r"ESPRESSO (?:SVC )?REPAIR|RESTAURANT EQUIP SVCS", "Espresso machine service", "Equipment & Repairs"),
    (r"ECOLAB", "Ecolab (pest control)", "Equipment & Repairs"),
    (r"SPOTIFY", "Spotify Business (in-store music)", "Software & Subscriptions"),
    (r"SHELL OIL", "Shell (fuel)", "Other Expense"),
    # financing, licences
    (r"SBA EIDL", "SBA EIDL loan", "Loan Payments"),
    (r"CITY OF AUSTIN .*PERMIT", "City of Austin permit", "Licenses & Permits"),
    # income
    (r"HOLIDAY MARKET BOOTH PAYOUT", "Holiday market sales", "Catering & Events"),
    (r"HOLIDAY MARKET BOOTH", "Holiday market booth fee", "Marketing"),
    (r"CATERING", "Catering order", "Catering & Events"),
    (r"MOBILE CHECK", "Mobile check deposit", "Other Income"),
    (r"TOAST TAB.*REFUND", "Toast payments refund", "Sales"),
]


MAX_ABS_AMOUNT = 1e9  # anything this large in a small-business export is a parsing error, not a transaction


def _read_any(source, column_mapper=None) -> tuple[pd.DataFrame, int, dict]:
    """Read a CSV or Excel file and pull out its transaction columns, wherever they are.

    Finds the right sheet (or several sheets with the same layout, e.g. one per month), the header row even
    when title rows sit above it, and the date / description / amount (or debit and credit) / balance columns
    from loosely matching header names, then from the column contents, then (only if the app passes one) from
    ``column_mapper``, which sees header text and column kinds but no values. See ``sheets.py``.

    Returns a table with standard column names (date, description, amount or debit/credit, balance, sign and
    any status/notes columns), the 0-based header row, and what was detected.
    """
    data = source.getvalue() if isinstance(source, io.BytesIO) else Path(source).read_bytes()
    found = []
    for name, grid in S.read_grids(data):
        grid = grid.reset_index(drop=True)
        grid.columns = range(grid.shape[1])
        if grid.empty:
            continue
        det = S.detect_columns(grid, _to_number, column_mapper, sheet=name)
        if det is None:
            continue
        rows = 0
        if S._complete(det):
            col = grid.iloc[det.header_row + 1:, det.columns["date"]]
            rows = int(sum(S._is_date(v) or (isinstance(v, (int, float)) and 20000 < v < 80000) for v in col))
        found.append((det, grid, rows))
    usable = [f for f in found if f[2] > 0]
    if not usable:
        best = max(found, key=lambda f: len(f[0].columns), default=(None,))[0]
        raise S.SpreadsheetError(S.describe_missing(best))
    # sheets that share one layout (one tab per month) are read together; otherwise the biggest table wins
    layouts: dict[tuple, list] = {}
    for f in usable:
        layouts.setdefault((tuple(f[0].headers), tuple(sorted(f[0].columns.items()))), []).append(f)
    group = max(layouts.values(), key=lambda g: sum(f[2] for f in g))
    if len(group) == 1:
        group = [max(usable, key=lambda f: f[2])]
    parts = []
    for det, grid, _ in group:
        body = grid.iloc[det.header_row + 1:]
        part = pd.DataFrame({role: body[i] for role, i in det.columns.items()})
        for i, h in enumerate(det.headers):
            if h in ("status", "notes", "note", "type", "state", "transaction status") and i not in det.columns.values():
                part["x_" + h] = body[i]
        parts.append(part)
    raw = pd.concat(parts, ignore_index=True)
    first = group[0][0]
    info = {
        "sheets": [d.sheet for d, _, _ in group if d.sheet],
        "sheets_in_file": len(found) if any(d.sheet for d, _, _ in found) else 0,
        "columns_used": {r: (first.original[i] or f"column {i + 1}") for r, i in first.columns.items()},
        "detected_by": first.how,
    }
    return raw, max(first.header_row, 0), info


def _to_dates(series: pd.Series) -> pd.Series:
    """Parse a column that may mix real dates, ISO text, US text, 'Nov 5, 2026', 2-digit years, Excel serials."""
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    # day/month/year files (13/11/2026) are read day-first when the column shows it is
    parts = [re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}\b", v) for v in series if isinstance(v, str)]
    parts = [(int(m.group(1)), int(m.group(2))) for m in parts if m]
    dayfirst = any(a > 12 for a, _ in parts) and not any(b > 12 for _, b in parts)
    for idx, v in series.items():
        if v is None or (isinstance(v, float) and pd.isna(v)):
            continue
        if isinstance(v, (pd.Timestamp,)) or hasattr(v, "year"):
            out[idx] = pd.Timestamp(v)
            continue
        if S._is_date(v) and str(v).strip().split(".")[0].isdigit():  # 20261105
            out[idx] = pd.to_datetime(str(int(float(v))), format="%Y%m%d")
            continue
        if isinstance(v, (int, float)) and 20000 < float(v) < 80000:  # Excel serial number
            out[idx] = pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))
            continue
        s = str(v).strip()
        if not s:
            continue
        try:
            out[idx] = pd.to_datetime(s, format="mixed", dayfirst=dayfirst)
        except (ValueError, TypeError):
            pass
    return out


def load_csv(source: str | Path | io.BytesIO, column_mapper=None) -> pd.DataFrame:
    """Load a bank export (CSV or Excel) and normalise it to date / description / amount columns.

    Accepts common export shapes: a signed ``amount`` column, or separate
    ``debit``/``credit`` (or ``withdrawal``/``deposit``) columns. Copes with title rows above
    the header, odd header spacing/case, mixed date formats, currency text like "$1,234.50",
    "(45.00)", "45.00 CR" / "DR", blank and summary rows, and duplicate rows.
    A summary of what was cleaned is stored in ``df.attrs["import_report"]``.
    """
    raw, header_row, detected = _read_any(source, column_mapper)
    raw = raw.dropna(how="all")

    n_rows = len(raw)
    df = pd.DataFrame(index=raw.index)
    df["date"] = _to_dates(raw["date"])
    df["description"] = (raw["description"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
                         .replace({"nan": "", "None": ""}))

    if "amount" in raw.columns:
        df["amount"] = _to_number(raw["amount"])
        if "sign" in raw.columns and (df["amount"] < 0).any():
            detected["columns_used"].pop("sign", None)  # amounts are already signed; the type column isn't needed
        elif "sign" in raw.columns:
            # unsigned amounts with a Debit/Credit (DR/CR) type column: money out becomes negative
            kind = raw["sign"].astype(str).str.strip().str.lower()
            out = kind.str.match(r"^(d|dr|debit|withdrawal|payment|out|-)") & ~kind.str.contains("credit")
            df.loc[out, "amount"] = -df.loc[out, "amount"].abs()
    else:
        credit = "credit" if "credit" in raw.columns else None
        debit = "debit" if "debit" in raw.columns else None
        cr = _to_number(raw[credit]) if credit else pd.Series(float("nan"), index=raw.index)
        dr = _to_number(raw[debit]) if debit else pd.Series(float("nan"), index=raw.index)
        df["amount"] = cr.fillna(0) - dr.abs().fillna(0)
        df.loc[cr.isna() & dr.isna(), "amount"] = float("nan")

    if "balance" in raw.columns:
        df["balance"] = _to_number(raw["balance"])
    df.loc[df["amount"].abs() >= MAX_ABS_AMOUNT, "amount"] = float("nan")

    # pending (not yet posted) items: banks leave them out of the balance, so we do too
    pending = df["description"].str.contains(r"^\W*PENDING\b", case=False, regex=True)
    for c in raw.columns:
        if c == "sign" or c.startswith("x_"):
            pending |= raw[c].astype(str).str.strip().str.lower().str.startswith("pending")
    pending &= df["date"].notna()
    n_pending = int(pending.sum())
    pending_total = float(df.loc[pending, "amount"].sum()) if n_pending else 0.0
    df = df[~pending]

    no_date = int(df["date"].isna().sum())
    no_amount = int((df["date"].notna() & df["amount"].isna()).sum())
    df = df.dropna(subset=["date", "amount"])
    df = df[df["description"] != ""]
    if df.empty:
        raise ValueError("No transactions were found in that file. Check that it has rows below the header "
                         "with a date, a description and an amount.")
    # many banks export newest first: put the rows in posting order before sorting, so same-day rows keep
    # the order the bank posted them in and the running balance still lines up
    if df["date"].iloc[0] > df["date"].iloc[-1]:
        df = df.iloc[::-1]
    before = len(df)
    # an exact repeat of date, description and amount is a duplicate export row; when the bank gives a running
    # balance, two genuine same-day purchases of the same amount have different balances, so both are kept
    dup_cols = ["date", "description", "amount"] + (["balance"] if "balance" in df.columns else [])
    df = df.drop_duplicates(subset=dup_cols)
    dupes = before - len(df)
    df = df.sort_values("date", kind="stable").reset_index(drop=True)
    # remember what the bank itself says, so the result can be reconciled against it
    bank_open = bank_close = None
    if "balance" in df.columns and df["balance"].notna().any():
        first = df["balance"].first_valid_index()
        bank_open = round(float(df.loc[first, "balance"] - df.loc[:first, "amount"].sum()), 2)
        bank_close = round(float(df.loc[df["balance"].last_valid_index(), "balance"]
                                 + df.loc[df["balance"].last_valid_index() + 1:, "amount"].sum()), 2)
    if "balance" in df.columns and df["balance"].isna().any():
        df = df.drop(columns="balance")  # incomplete running balance: recompute instead of trusting gaps
    df.attrs["import_report"] = {
        "rows_in_file": n_rows, "kept": len(df), "skipped_no_date": no_date, "skipped_bad_amount": no_amount,
        "duplicates_removed": dupes, "header_row": header_row + 1,
        "skipped_pending": n_pending, "pending_total": round(pending_total, 2),
        "date_range": (df["date"].min(), df["date"].max()) if len(df) else None,
        "has_balance": "balance" in df.columns, "bank_opening": bank_open, "bank_closing": bank_close,
        "net": round(float(df["amount"].sum()), 2), **detected,
    }
    return df


def _to_number(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip().str.upper().str.replace("\u2212", "-", regex=False)
    neg = s.str.endswith("DR") | s.str.startswith("-") | s.str.match(r"^\(.*\)$") | s.str.match(r"^[^-]*\d\s*-$") \
        | s.str.match(r"^\D{0,4}-")
    # 1.234,56 and 12,50 are European-style decimals; 1,234 stays a US thousands separator
    euro = s.str.match(r"^\D*\d{1,3}(\.\d{3})*,\d{1,2}\D*$") | s.str.match(r"^\D*\d+,\d{1,2}\D*$")
    s = s.where(~euro, s.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    cleaned = s.str.replace(r"(USD|EUR|GBP|CAD|MXN|BRL|AUD|R\$|CR|DR|[$€£¥,\s()+-])", "", regex=True)
    num = pd.to_numeric(cleaned, errors="coerce")
    return num.where(~neg, -num)


def apply_rules(df: pd.DataFrame) -> pd.DataFrame:
    """Categorize transactions whose description matches a known pattern.

    Rows that no rule matches keep ``category`` = None; the LLM categorizer
    fills those in (see ``llm.categorize_descriptions``).
    """
    out = df.copy()
    out["merchant"] = None
    out["category"] = None
    out["categorized_by"] = None
    for pattern, merchant, category in RULES:
        mask = out["category"].isna() & out["description"].str.contains(pattern, flags=re.IGNORECASE, regex=True)
        out.loc[mask, ["merchant", "category", "categorized_by"]] = [merchant, category, "rule"]
    return out


def description_key(desc: str) -> str:
    """Strip reference numbers so repeat charges share one key.

    "POS PURCHASE BLUEBTL ROAST 4821" and "... 1093" both become
    "POS PURCHASE BLUEBTL ROAST", so the LLM labels each merchant once.
    """
    key = re.sub(r"[#*.]*\b[\dX]*\d[\dX]*\b", " ", desc.upper())
    return re.sub(r"\s+", " ", key).strip(" *#-")


def apply_llm_labels(df: pd.DataFrame, labels: dict[str, dict]) -> pd.DataFrame:
    """Fill uncategorized rows from {description_key: {"merchant", "category"}}."""
    out = df.copy()
    keys = out["description"].map(description_key)
    for key, lab in labels.items():
        mask = out["category"].isna() & (keys == key)
        out.loc[mask, ["merchant", "category", "categorized_by"]] = [lab["merchant"], lab["category"], "llm"]
    return out


def finalize(df: pd.DataFrame, opening_balance: float | None = None) -> pd.DataFrame:
    """Fill anything still uncategorized and add helper columns."""
    out = df.copy()
    still = out["category"].isna()
    out.loc[still & (out["amount"] > 0), "category"] = "Other Income"
    out.loc[still & (out["amount"] <= 0), "category"] = "Other Expense"
    out.loc[still, "merchant"] = out.loc[still, "description"].str.title().str.slice(0, 40)
    out.loc[still, "categorized_by"] = "fallback"
    out["month"] = out["date"].dt.to_period("M").astype(str)
    if "balance" not in out.columns or out["balance"].isna().all():
        start = opening_balance if opening_balance is not None else 0.0
        out["balance"] = (start + out["amount"].cumsum()).round(2)
    return out


def uncategorized_keys(df: pd.DataFrame) -> list[str]:
    """Distinct description keys that no rule matched (what the LLM must label)."""
    return sorted(df.loc[df["category"].isna(), "description"].map(description_key).unique().tolist())
