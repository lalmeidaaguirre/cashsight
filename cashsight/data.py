"""Loading, cleaning and rule-based categorization of bank transactions."""

from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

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


DATE_NAMES = ("date", "posted date", "transaction date", "posting date", "post date", "trans date", "value date")
DESC_NAMES = ("description", "memo", "details", "name", "payee", "transaction description", "narrative")
CREDIT_NAMES = ("credit", "credits", "deposit", "deposits", "money in", "credit amount")
DEBIT_NAMES = ("debit", "debits", "withdrawal", "withdrawals", "money out", "debit amount")
BALANCE_NAMES = ("balance", "running balance", "ledger balance", "account balance", "closing balance")
MAX_ABS_AMOUNT = 1e9  # anything this large in a small-business export is a parsing error, not a transaction


def _norm_header(c) -> str:
    return re.sub(r"\s+", " ", str(c).replace("\n", " ")).strip().strip(":*").strip().lower()


def _read_any(source) -> tuple[pd.DataFrame, int]:
    """Read a CSV or Excel file whose real header row may sit below title/junk rows.

    Returns the table (header applied) and the 0-based row index where the header was found.
    """
    data = source.getvalue() if isinstance(source, io.BytesIO) else Path(source).read_bytes()
    is_excel = data[:2] == b"PK" or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    if is_excel:
        grid = pd.read_excel(io.BytesIO(data), header=None, dtype=object)
    else:
        text = data.decode("utf-8-sig", errors="replace")
        lines = text.splitlines()
        # find the header line first, so ragged title lines above it don't break the parser
        hdr = 0
        for i, line in enumerate(lines[:30]):
            cells = [_norm_header(c) for c in line.split(",")]
            if any(c in DATE_NAMES for c in cells) and any(c in DESC_NAMES for c in cells):
                hdr = i
                break
        body = pd.read_csv(io.StringIO("\n".join(lines[hdr:])), dtype=str, skip_blank_lines=True)
        body.columns = [_norm_header(c) for c in body.columns]
        return body, hdr

    hdr = None
    for i in range(min(30, len(grid))):
        cells = [_norm_header(c) for c in grid.iloc[i].tolist()]
        if any(c in DATE_NAMES for c in cells) and any(c in DESC_NAMES for c in cells):
            hdr = i
            break
    if hdr is None:
        hdr = 0
    body = grid.iloc[hdr + 1:].copy()
    body.columns = [_norm_header(c) for c in grid.iloc[hdr].tolist()]
    body = body.loc[:, [c and c != "nan" for c in body.columns]]
    return body.reset_index(drop=True), hdr


def _to_dates(series: pd.Series) -> pd.Series:
    """Parse a column that may mix real dates, ISO text, US text, 'Nov 5, 2026', 2-digit years, Excel serials."""
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    for idx, v in series.items():
        if v is None or (isinstance(v, float) and pd.isna(v)):
            continue
        if isinstance(v, (pd.Timestamp,)) or hasattr(v, "year"):
            out[idx] = pd.Timestamp(v)
            continue
        if isinstance(v, (int, float)) and 20000 < float(v) < 80000:  # Excel serial number
            out[idx] = pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))
            continue
        s = str(v).strip()
        if not s:
            continue
        try:
            out[idx] = pd.to_datetime(s, format="mixed", dayfirst=False)
        except (ValueError, TypeError):
            pass
    return out


def load_csv(source: str | Path | io.BytesIO) -> pd.DataFrame:
    """Load a bank export (CSV or Excel) and normalise it to date / description / amount columns.

    Accepts common export shapes: a signed ``amount`` column, or separate
    ``debit``/``credit`` (or ``withdrawal``/``deposit``) columns. Copes with title rows above
    the header, odd header spacing/case, mixed date formats, currency text like "$1,234.50",
    "(45.00)", "45.00 CR" / "DR", blank and summary rows, and duplicate rows.
    A summary of what was cleaned is stored in ``df.attrs["import_report"]``.
    """
    raw, header_row = _read_any(source)
    raw = raw.dropna(how="all")
    raw = raw.loc[:, ~pd.Index(raw.columns).duplicated()]

    date_col = next((c for c in raw.columns if c in DATE_NAMES), None)
    desc_col = next((c for c in raw.columns if c in DESC_NAMES), None)
    if date_col is None or desc_col is None:
        raise ValueError("The file needs a date column and a description column.")

    n_rows = len(raw)
    df = pd.DataFrame(index=raw.index)
    df["date"] = _to_dates(raw[date_col])
    df["description"] = (raw[desc_col].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
                         .replace({"nan": "", "None": ""}))

    if "amount" in raw.columns:
        df["amount"] = _to_number(raw["amount"])
    else:
        credit = next((c for c in raw.columns if c in CREDIT_NAMES), None)
        debit = next((c for c in raw.columns if c in DEBIT_NAMES), None)
        if credit is None and debit is None:
            raise ValueError("The file needs an amount column, or debit and credit columns.")
        cr = _to_number(raw[credit]) if credit else pd.Series(float("nan"), index=raw.index)
        dr = _to_number(raw[debit]) if debit else pd.Series(float("nan"), index=raw.index)
        df["amount"] = cr.fillna(0) - dr.abs().fillna(0)
        df.loc[cr.isna() & dr.isna(), "amount"] = float("nan")

    bal_col = next((c for c in raw.columns if c in BALANCE_NAMES), None)
    if bal_col is not None:
        df["balance"] = _to_number(raw[bal_col])
    df.loc[df["amount"].abs() >= MAX_ABS_AMOUNT, "amount"] = float("nan")

    # pending (not yet posted) items: banks leave them out of the balance, so we do too
    pending = df["description"].str.contains(r"^\W*PENDING\b", case=False, regex=True)
    for c in raw.columns:
        if c in ("status", "notes", "note", "type", "state", "transaction status"):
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
        "net": round(float(df["amount"].sum()), 2),
    }
    return df


def _to_number(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip().str.upper()
    neg = s.str.endswith("DR") | s.str.startswith("-") | s.str.match(r"^\(.*\)$")
    cleaned = s.str.replace(r"(USD|CR|DR|[$,\s()+-])", "", regex=True)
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
