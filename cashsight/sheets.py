"""Read any bank spreadsheet: find the right sheet, the header row and the transaction columns.

Works in three steps, cheapest first:

1. Header names. Headers are matched loosely ("Trans. Date", "Amount ($)", "Withdrawals (-)", "Debit Amt",
   "Fecha", "Saldo", ...), so most exports never need more.
2. Column contents. A column that is mostly dates is the date column; the longest varied text column is the
   description; a numeric column whose step-to-step change equals another numeric column is the balance.
3. Optional AI fallback. Only when 1 and 2 can't decide, and only if the app passes a ``column_mapper``.
   The mapper receives the header text and a summary of each column's kind (dates / numbers / text, how full it
   is, whether it has negatives). It never receives transaction values. Its answer is checked against the
   column contents before it is used.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd

MAX_SHEETS = 30
HEADER_SCAN_ROWS = 40
ROLES = ("date", "description", "amount", "debit", "credit", "balance", "sign")


class SpreadsheetError(ValueError):
    """A plain-language problem with the uploaded file (safe to show to the user)."""


# --------------------------------------------------------------------------- reading
def read_grids(data: bytes) -> list[tuple[str, pd.DataFrame]]:
    """Turn the file into one raw grid (no header applied) per sheet. CSV/TXT files give one grid."""
    if not data:
        raise SpreadsheetError("That file is empty. Export the statement again from your bank and upload it.")
    if data[:2] == b"PK":
        try:
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object)
        except Exception as exc:
            raise SpreadsheetError("That Excel file couldn't be opened. It may be damaged; open it in Excel, "
                                   "save it again as .xlsx and upload that copy.") from exc
        return [(str(name), grid) for name, grid in list(sheets.items())[:MAX_SHEETS]]
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        try:
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object)
        except Exception as exc:  # the old .xls reader (xlrd) isn't installed
            raise SpreadsheetError("That is an old-style .xls file. Open it in Excel, choose Save As > Excel "
                                   "Workbook (.xlsx) or CSV, and upload that copy.") from exc
        return [(str(name), grid) for name, grid in list(sheets.items())[:MAX_SHEETS]]
    return [("", _read_text_grid(data))]


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _read_text_grid(data: bytes) -> pd.DataFrame:
    text = _decode(data)
    sample = text[:20000]
    if "\x00" in sample or sum(not (c.isprintable() or c in "\r\n\t") for c in sample) > len(sample) * 0.05:
        raise SpreadsheetError("That file doesn't look like a spreadsheet. Upload the CSV or Excel export "
                               "from your bank's website.")
    if re.match(r"\s*<", sample) and re.search(r"<table|<html", sample, re.IGNORECASE):
        raise SpreadsheetError("That file is a web page saved with a spreadsheet name. Open it in Excel, choose "
                               "Save As > Excel Workbook (.xlsx) or CSV, and upload that copy.")
    lines = text.splitlines()
    head = lines[:60]
    best, best_score = ",", -1
    for delim in (",", ";", "\t", "|"):
        counts = [len(r) for r in csv.reader(head, delimiter=delim) if len(r) > 1]
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        score = counts.count(mode) * (mode >= 2)
        if score > best_score or (score == best_score and delim == ","):
            best, best_score = delim, score
    try:
        rows = list(csv.reader(lines, delimiter=best))
    except csv.Error as exc:
        raise SpreadsheetError("That file couldn't be read as a spreadsheet. Upload the CSV or Excel export "
                               "from your bank's website.") from exc
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise SpreadsheetError("That file has no rows. Export the statement again from your bank and upload it.")
    width = max(len(r) for r in rows)
    grid = pd.DataFrame([r + [None] * (width - len(r)) for r in rows], dtype=object)
    return grid.map(lambda v: None if v is None or (isinstance(v, str) and not v.strip()) else v)


# --------------------------------------------------------------------------- header names
def norm_header(c) -> str:
    """'Withdrawals (-)' -> 'withdrawals'; 'Trans.\\nDate' -> 'trans date'; 'Amount ($)' -> 'amount'."""
    s = str(c).lower().replace("\n", " ")
    s = s.translate(str.maketrans("áàâãäéèêëíìîïóòôõöúùûüç", "aaaaaeeeeiiiiooooouuuuc"))
    s = re.sub(r"[^a-z0-9#/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _words(h: str) -> set[str]:
    return set(re.split(r"[\s/]+", h)) - {""}


_DATE_W = {"date", "dated", "fecha", "data", "datum", "posted", "posting", "when", "day", "dia"}
_DESC_RANK = [  # earlier = better
    ({"description", "descripcion", "descricao", "desc", "transaction description"}, 0),
    ({"narrative", "narration", "particulars", "concepto", "concept", "historico", "libelle"}, 1),
    ({"payee", "merchant", "vendor", "counterparty", "beneficiary", "name", "nombre", "transaction"}, 2),
    ({"memo", "details", "detail", "detalle", "reference", "referencia"}, 3),
]
_AMOUNT_W = {"amount", "amt", "value", "valor", "importe", "monto", "montant", "betrag", "net", "sum"}
_DEBIT_W = {"debit", "debits", "withdrawal", "withdrawals", "outflow", "outflows", "spent", "charges", "charge",
            "cargo", "cargos", "debito", "retiro", "retiros", "egreso", "egresos", "saida", "saidas", "dr"}
_CREDIT_W = {"credit", "credits", "deposit", "deposits", "inflow", "inflows", "received", "abono", "abonos",
             "credito", "ingreso", "ingresos", "entrada", "entradas", "cr"}
_BAL_W = {"balance", "bal", "saldo", "solde", "running"}
_SIGN_W = {"type", "tipo", "indicator", "d/c", "dr/cr", "cr/dr"}
_NOT_DATA = {"#", "no", "number", "check", "ref", "id", "category", "account", "status", "notes", "note"}


def header_role(h: str) -> tuple[str | None, int]:
    """Guess one column's role from its normalised header. Returns (role, rank); lower rank = surer."""
    if not h or h == "nan":
        return None, 99
    w = _words(h)
    if w & _BAL_W and not w & {"date"}:
        return "balance", 0
    has_d, has_c = bool(w & _DEBIT_W) or "money out" in h or "paid out" in h, \
        bool(w & _CREDIT_W) or "money in" in h or "paid in" in h
    if has_d and has_c:  # "Debit/Credit", "Dr/Cr": a signed amount or a sign column, decided by its contents
        return "sign", 1
    if has_d and not w & _DATE_W:
        return "debit", 0
    if has_c and not w & _DATE_W and "card" not in w:
        return "credit", 0
    if w & _DATE_W:
        return "date", 0 if not w & {"value", "effective"} else 1
    if w & _AMOUNT_W:
        return "amount", 0 if "amount" in w or "amt" in w else 1
    if h in ("type", "transaction type", "tipo") or w & _SIGN_W:
        return "sign", 2
    for names, rank in _DESC_RANK:
        if h in names or w & names:
            return "description", rank
    return None, 99


# --------------------------------------------------------------------------- column contents
_DATE_RX = re.compile(r"^\s*(\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4}|\d{1,2}[\s\-]?[A-Za-z]{3,9}[\s\-,]*\d{2,4}|"
                      r"[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{2,4})(\s+\d{1,2}:\d{2}(:\d{2})?\s*([AaPp][Mm])?)?\s*$")
_NUM_RX = re.compile(r"^\s*[-+(−]?\s*(usd|eur|gbp|cad|mxn|brl|r\$|\$|€|£)?\s*[-+(−]?\s*\d[\d,.\s]*\)?\s*"
                     r"(-|cr|dr|usd|eur)?\s*$", re.IGNORECASE)


def _is_date(v) -> bool:
    if v is None or isinstance(v, bool):
        return False
    if hasattr(v, "year") and not isinstance(v, (int, float, str)):
        return True
    if isinstance(v, (int, float)):  # 20261105-style dates
        return (not pd.isna(v) and float(v).is_integer() and 19000101 <= v <= 21001231
                and 1 <= int(v) // 100 % 100 <= 12)
    if isinstance(v, str):
        t = v.strip()
        return _is_date(int(t)) if t.isdigit() and len(t) == 8 else bool(_DATE_RX.match(t))
    return False


def _is_num(v) -> bool:
    if v is None or isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return not pd.isna(v)
    return isinstance(v, str) and bool(_NUM_RX.match(v)) and any(ch.isdigit() for ch in v)


@dataclass
class ColumnProfile:
    filled: float
    dates: float
    numbers: float
    text: float
    avg_len: float
    unique: float
    negatives: bool


def profile(col: pd.Series) -> ColumnProfile:
    vals = [v for v in col.tolist() if v is not None and not (isinstance(v, float) and pd.isna(v))
            and str(v).strip() != ""]
    n = max(len(vals), 1)
    dates = sum(_is_date(v) for v in vals)
    nums = sum(_is_num(v) for v in vals)
    texts = [str(v) for v in vals if not _is_date(v) and not _is_num(v)]
    negatives = any((isinstance(v, (int, float)) and v < 0) or
                    (isinstance(v, str) and re.search(r"^\s*[-(−]|-\s*$|\bdr\s*$", v, re.I) and _is_num(v))
                    for v in vals)
    return ColumnProfile(
        filled=len(vals) / max(len(col), 1), dates=dates / n, numbers=nums / n, text=len(texts) / n,
        avg_len=sum(map(len, texts)) / max(len(texts), 1), unique=len(set(texts)) / max(len(texts), 1),
        negatives=negatives,
    )


# --------------------------------------------------------------------------- detection
@dataclass
class Detection:
    header_row: int                      # 0-based grid row of the header; -1 when the file has no header row
    columns: dict[str, int]              # role -> grid column index
    headers: list[str]                   # normalised header text per grid column
    original: list[str]                  # header text as written in the file
    how: str = "headers"                 # headers | content | ai
    sheet: str = ""
    profiles: list[ColumnProfile] = field(default_factory=list)


def _row_score(cells: list[str]) -> int:
    roles = {header_role(c)[0] for c in cells} - {None}
    return len(roles) + 2 * ("date" in roles) + (bool(roles & {"amount", "debit", "credit"}))


def find_header_row(grid: pd.DataFrame) -> int:
    """The row whose cells read most like column names. -1 if the file has no header row at all."""
    best, best_score = -1, 0
    for i in range(min(HEADER_SCAN_ROWS, len(grid))):
        cells = [norm_header(c) for c in grid.iloc[i].tolist() if c is not None and not _is_date(c)
                 and not _is_num(c)]
        score = _row_score(cells)
        if score > best_score and score >= 4:  # e.g. date + one other role
            best, best_score = i, score
    if best >= 0:
        return best
    for i in range(min(HEADER_SCAN_ROWS, len(grid))):  # headerless: the first row that already holds data
        row = grid.iloc[i].tolist()
        if any(_is_date(v) for v in row) and any(_is_num(v) for v in row):
            return i - 1
    return -1


def _balance_pair(body: pd.DataFrame, a: int, b: int, to_number) -> bool:
    """True when column b is a running balance of column a (in either row order)."""
    if isinstance(a, tuple):  # (debit, credit) columns: money in minus money out
        dr, cr = to_number(body[a[0]]), to_number(body[a[1]])
        amt = cr.fillna(0) - dr.abs().fillna(0)
        amt[dr.isna() & cr.isna()] = float("nan")
    else:
        amt = to_number(body[a])
    bal = to_number(body[b])
    ok = amt.notna() & bal.notna()
    if ok.sum() < 3:
        return False
    amt, bal = amt[ok].reset_index(drop=True), bal[ok].reset_index(drop=True)
    step = bal.diff().iloc[1:]
    fwd = ((step - amt.iloc[1:]).abs() < 0.015).mean()
    back = ((step + amt.iloc[:-1].values).abs() < 0.015).mean()  # newest-first files
    return max(fwd, back) >= 0.8


def detect_columns(grid: pd.DataFrame, to_number, column_mapper: Callable | None = None,
                   sheet: str = "") -> Detection | None:
    """Work out which grid columns hold the date, description, amount (or debit/credit) and balance."""
    hdr = find_header_row(grid)
    original = [("" if c is None or (isinstance(c, float) and pd.isna(c)) else str(c).strip())
                for c in (grid.iloc[hdr].tolist() if hdr >= 0 else [None] * grid.shape[1])]
    headers = [norm_header(c) for c in original]
    body = grid.iloc[hdr + 1:].reset_index(drop=True)
    body = body.loc[body.notna().any(axis=1)]
    if body.empty:
        return Detection(hdr, {}, headers, original, how="no rows", sheet=sheet)
    sample = body.head(3000)  # enough rows to judge each column, and fast on big files
    profs = [profile(sample[c]) for c in sample.columns]

    # 1. header names
    cols: dict[str, int] = {}
    ranks: dict[str, int] = {}
    for i, h in enumerate(headers):
        role, rank = header_role(h)
        if role is None or profs[i].filled == 0:
            continue
        # a header whose contents don't fit its name is only used when nothing better exists
        if (role == "date" and profs[i].dates < 0.5 and not profs[i].numbers > 0.5) or \
                (role in ("amount", "debit", "credit", "balance") and profs[i].numbers < 0.5) or \
                (role == "description" and profs[i].text < 0.3):
            rank += 10
        better = role not in cols or rank < ranks[role] or (
            role == "description" and rank == ranks[role]
            and profs[i].avg_len * profs[i].unique > profs[cols[role]].avg_len * profs[cols[role]].unique)
        if better:
            cols[role], ranks[role] = i, rank
    if "sign" in cols and profs[cols["sign"]].numbers >= 0.8 and not {"amount", "debit", "credit"} & cols.keys():
        cols["amount"] = cols.pop("sign")  # "Debit/Credit" holding signed numbers is the amount
    elif "sign" in cols and profs[cols["sign"]].numbers >= 0.5:
        cols.pop("sign")
    how = "headers"

    # 2. column contents, for whatever the headers didn't settle
    used = set(cols.values())
    if "date" not in cols:
        cand = [i for i, p in enumerate(profs) if i not in used and p.dates >= 0.7 and p.filled >= 0.5]
        if cand:
            cols["date"] = max(cand, key=lambda i: profs[i].dates)
            used.add(cols["date"])
            how = "content"
    if "description" not in cols:
        cand = [i for i, p in enumerate(profs) if i not in used and p.text >= 0.6 and p.filled >= 0.5
                and headers[i] not in _NOT_DATA]
        if cand:
            cols["description"] = max(cand, key=lambda i: profs[i].avg_len * profs[i].unique)
            used.add(cols["description"])
            how = "content"
    if not {"amount", "debit", "credit"} & cols.keys():
        nums = [i for i, p in enumerate(profs) if i not in used and p.numbers >= 0.8 and p.filled >= 0.3
                and headers[i] not in _NOT_DATA]
        if "balance" in cols:
            pair = [a for a in nums if a != cols["balance"] and _balance_pair(body, a, cols["balance"], to_number)]
            split = [(d, c) for d in nums for c in nums if d != c and cols["balance"] not in (d, c)
                     and _balance_pair(body, (d, c), cols["balance"], to_number)]
            if len(pair) == 1:
                cols["amount"], how = pair[0], "content"
            elif len(split) == 1:  # money-out and money-in columns, told apart by the running balance
                cols["debit"], cols["credit"] = split[0]
                how = "content"
        else:
            pairs = [(a, b) for a in nums for b in nums if a != b and _balance_pair(body, a, b, to_number)]
            if len(pairs) == 1:
                cols["amount"], cols["balance"] = pairs[0]
                how = "content"
            elif len(nums) == 1 and profs[nums[0]].negatives:
                cols["amount"], how = nums[0], "content"

    det = Detection(hdr, cols, headers, original, how, sheet, profs)
    if _complete(det) or column_mapper is None or "date" not in cols and not any(p.dates >= 0.7 for p in profs):
        return det

    # 3. optional AI fallback: header text and column kinds only, never values
    summary = [{"index": i, "header": original[i][:60], "kind": _kind(p), "filled": round(p.filled, 2),
                "has_negatives": p.negatives} for i, p in enumerate(profs) if p.filled > 0]
    try:
        answer = column_mapper(summary) or {}
    except Exception:
        return det
    ai_cols = {r: int(i) for r, i in answer.items() if r in ROLES and isinstance(i, int) and 0 <= i < len(profs)}
    checks = {"date": lambda p: p.dates >= 0.5 or p.numbers >= 0.8, "description": lambda p: p.text >= 0.3,
              "amount": lambda p: p.numbers >= 0.5, "debit": lambda p: p.numbers >= 0.5,
              "credit": lambda p: p.numbers >= 0.5, "balance": lambda p: p.numbers >= 0.5, "sign": lambda p: True}
    ai_cols = {r: i for r, i in ai_cols.items() if checks[r](profs[i])}
    if len(set(ai_cols.values())) == len(ai_cols):
        trial = Detection(hdr, ai_cols, headers, original, "ai", sheet, profs)
        if _complete(trial):
            return trial
    return det


def _kind(p: ColumnProfile) -> str:
    if p.dates >= 0.6:
        return "dates"
    if p.numbers >= 0.6:
        return "numbers"
    if p.text >= 0.6:
        return "text"
    return "mixed"


def _complete(d: Detection) -> bool:
    return "date" in d.columns and "description" in d.columns and bool({"amount", "debit", "credit"} & d.columns.keys())


def describe_missing(d: Detection | None) -> str:
    if d is not None and d.how == "no rows" and any(header_role(h)[0] for h in d.headers):
        return ("No transactions were found in that file. Check that it has rows below the header with a date, "
                "a description and an amount.")
    seen = ", ".join(f"\u201c{h[:40]}\u201d" for h in (d.original if d else []) if h)[:240]
    seen = f" Columns found: {seen}." if seen else ""
    missing = [] if d is None else [
        n for n, ok in (("a date", "date" in d.columns), ("a description", "description" in d.columns),
                        ("an amount (or debit and credit)", bool({"amount", "debit", "credit"} & d.columns.keys())))
        if not ok]
    if d is None or len(missing) != 1:
        return ("CashSight couldn't find a table of transactions in that file. It needs a date, a description "
                "and an amount (or debit and credit) column." + seen)
    return f"CashSight couldn't find {missing[0]} column in that file.{seen}"
