"""Category recommendations: café benchmarks + the business's own trends + the cost playbooks.

Deterministic on purpose. The Dashboard and the Ask CashSight tab render these without the AI,
and the assistant gets the same result from the get_cost_recommendations tool, so the numbers
on screen and in the chat always agree.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from . import knowledge
from .planning import REVENUE_CATEGORIES, cafe_benchmarks

# cost area -> categories in the books
AREA_CATEGORIES = {
    "Labour": ["Payroll", "Payroll Taxes"],
    "Cost of goods": ["Inventory & Supplies"],
    "Rent": ["Rent"],
    "Utilities": ["Utilities"],
}
AREA_LABEL = {"Labour": "Labour", "Cost of goods": "Cost of goods", "Rent": "Rent & occupancy",
              "Utilities": "Utilities"}
SHARE_RISE_PTS = 1.0     # share of sales up this much on the prior 12 months -> watch
PAYEE_RISE = 0.04        # average payment to a main supplier up 4%+ -> watch
PRIORITY_ORDER = {"act": 0, "watch": 1, "ok": 2}


@dataclass
class Recommendation:
    area: str
    label: str
    priority: str              # act (above the typical range) / watch (rising) / ok
    pct: float                 # share of sales, last 12 months
    low: float
    high: float
    amount: float              # dollars over the last 12 months
    prior_pct: float | None    # share of sales in the 12 months before, when the books go back that far
    gap: float                 # yearly dollars above the top of the typical range
    headline: str
    evidence: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    playbook: str = ""
    source: str = ""
    impact: float = 0.0        # yearly dollars at stake: gap above the range, or extra paid to rising suppliers

    def as_dict(self) -> dict:
        d = asdict(self)
        for k in ("pct", "low", "high", "prior_pct"):
            if d[k] is not None:
                d[k] = round(d[k], 1)
        d["amount"], d["gap"], d["impact"] = round(self.amount), round(self.gap), round(self.impact)
        # spelled out so the AI never calls a share below the range "within range"
        where = "below" if self.pct < self.low else "above" if self.pct > self.high else "within"
        d["range_status"] = f"{where} the typical café range ({self.pct:.1f}% vs {self.low:.0f}–{self.high:.0f}%)"
        return d


def _money(x: float) -> str:
    return f"-${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"


def _windows(df: pd.DataFrame, months: int = 12) -> tuple[list[str], list[str]]:
    ms = sorted(df["month"].unique())
    cur = ms[-months:]
    prior = ms[-2 * months:-months] if len(ms) >= 2 * months else []
    return cur, prior


def _share(df: pd.DataFrame, window: list[str], cats: list[str]) -> float | None:
    if not window:
        return None
    sel = df[df["month"].isin(window)]
    revenue = float(sel.loc[sel["category"].isin(REVENUE_CATEGORIES), "amount"].sum())
    cost = float(-sel.loc[sel["category"].isin(cats), "amount"].sum())
    return cost / revenue * 100 if revenue > 0 else None


def _payee_changes(df: pd.DataFrame, cur: list[str], prior: list[str], cats: list[str], top: int = 3) -> list[dict]:
    """Average payment to the biggest payees in these categories, this 12 months vs the 12 before."""
    if not prior:
        return []
    out = df[(df["amount"] < 0) & df["category"].isin(cats)]
    now = out[out["month"].isin(cur)].groupby("merchant")["amount"].agg(["sum", "mean", "count"])
    before = out[out["month"].isin(prior)].groupby("merchant")["amount"].agg(["mean", "count"])
    rows = []
    for merchant, r in now.sort_values("sum").head(top).iterrows():
        if merchant not in before.index or r["count"] < 4 or before.loc[merchant, "count"] < 4:
            continue
        a, b = float(-before.loc[merchant, "mean"]), float(-r["mean"])
        if a > 0:
            rows.append({"merchant": merchant, "avg_before": round(a, 2), "avg_now": round(b, 2),
                         "change_pct": round((b / a - 1) * 100, 1), "payments": int(r["count"]),
                         "extra_per_year": round((b - a) * float(r["count"]), 2)})
    return rows


def recommendations(df: pd.DataFrame) -> list[Recommendation]:
    """One recommendation per benchmarked cost area that appears in the books, most urgent first."""
    revenue, bms, _ = cafe_benchmarks(df)
    if revenue <= 0:
        return []
    by_name = {b.name: b for b in bms}
    prime = by_name.get("Prime cost")
    cur, prior = _windows(df)
    recs = []
    for area, cats in AREA_CATEGORIES.items():
        b = by_name.get(area)
        if b is None or b.amount <= 0:
            continue
        prior_pct = _share(df, prior, cats)
        change = None if prior_pct is None else b.pct - prior_pct
        payees = _payee_changes(df, cur, prior, cats) if area in ("Cost of goods", "Utilities") else []
        rising = [p for p in payees if p["change_pct"] >= PAYEE_RISE * 100]
        rng = f"{b.low:.0f}–{b.high:.0f}%"

        evidence = [f"{_money(b.amount)} over the last 12 months, {b.pct:.1f}% of {_money(revenue)} in sales "
                    f"(typical café: {rng})."]
        if change is not None and abs(change) >= 0.3:
            evidence.append(f"{'Up' if change > 0 else 'Down'} from {prior_pct:.1f}% of sales in the 12 months before.")
        if b.status == "above":
            evidence.append(f"Bringing it to {b.high:.0f}% at current sales would free about {_money(b.gap)} a year "
                            f"({_money(b.gap / 12)} a month).")
        if area in ("Labour", "Cost of goods") and prime and prime.status == "above":
            evidence.append(f"Prime cost (labour + cost of goods) is {prime.pct:.1f}% of sales, above the typical "
                            f"{prime.low:.0f}–{prime.high:.0f}%.")
        for p in rising:
            evidence.append(f"Average payment to {p['merchant']} up {p['change_pct']:.1f}% "
                            f"({_money(p['avg_before'])} → {_money(p['avg_now'])}), about "
                            f"{_money(p['extra_per_year'])} more over the year.")

        if b.status == "above":
            priority, headline = "act", f"{b.pct:.1f}% of sales, above the typical {rng}"
        elif rising:
            names = " and ".join(p["merchant"].split(" (")[0] for p in rising[:2])
            priority = "watch"
            headline = f"{b.pct:.1f}% of sales, but spend per delivery with {names} is rising"
        elif change is not None and change >= SHARE_RISE_PTS:
            priority, headline = "watch", f"{b.pct:.1f}% of sales, up {change:.1f} pts on last year"
        elif b.status == "below":
            priority, headline = "ok", f"{b.pct:.1f}% of sales, below the typical {rng}"
        else:
            priority, headline = "ok", f"{b.pct:.1f}% of sales, within the typical {rng}"

        note = knowledge.playbook(area)
        recs.append(Recommendation(
            area=area, label=AREA_LABEL[area], priority=priority, pct=b.pct, low=b.low, high=b.high,
            amount=b.amount, prior_pct=prior_pct, gap=b.gap, headline=headline, evidence=evidence,
            actions=list(note.actions) if note else [], playbook=note.title if note else "",
            source=note.source if note else "",
            impact=b.gap if priority == "act" else sum(p["extra_per_year"] for p in rising)))
    recs.sort(key=lambda r: (PRIORITY_ORDER[r.priority], -r.gap, -r.pct))
    return recs


def source_name(source: str) -> str:
    """'Toast, How to ... (https://...); ENERGY STAR, ...' -> 'Toast; ENERGY STAR' for compact citations."""
    names = [part.split(",")[0].strip() for part in source.split(";") if part.strip()]
    return "; ".join(dict.fromkeys(names))
