"""Analysis tools the LLM calls. Every number the assistant reports comes from here.

Each tool takes plain JSON arguments and returns a JSON-serialisable dict.
`ToolBox` holds the categorized transactions and the forecast for one session.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from . import knowledge
from . import recommend
from .data import CATEGORIES, INCOME_CATEGORIES
from .forecast import Forecast
from .planning import monthly_payroll as monthly_payroll_cost
from .planning import scenario_adjustments


def _money(x: float) -> float:
    return round(float(x), 2)


def _month_label(period: str) -> str:
    return pd.Period(period, "M").strftime("%b %Y")


@dataclass
class ToolBox:
    df: pd.DataFrame
    fc: Forecast

    # ---------------------------------------------------------------- helpers
    def _months(self) -> list[str]:
        return [p.strftime("%Y-%m") for p in self.fc.history.index]

    def _resolve_month(self, value: str | None, default: str) -> str:
        if not value:
            return default
        try:
            return pd.Period(value, "M").strftime("%Y-%m")
        except (ValueError, TypeError):
            raise ValueError(f"Couldn't read the month '{value}'. Use YYYY-MM, e.g. 2026-03.")

    # ------------------------------------------------------------------ tools
    def get_overview(self) -> dict:
        hist = self.fc.history
        last12 = hist.tail(12)
        return {
            "data_from": self.df["date"].min().strftime("%Y-%m-%d"),
            "data_to": self.df["date"].max().strftime("%Y-%m-%d"),
            "transactions": int(len(self.df)),
            "current_balance": _money(self.df["balance"].iloc[-1]),
            "last_12_months": {
                "total_inflow": _money(last12["inflow"].sum()),
                "total_outflow": _money(last12["outflow"].sum()),
                "net": _money(last12["net"].sum()),
                "avg_monthly_inflow": _money(last12["inflow"].mean()),
                "avg_monthly_outflow": _money(last12["outflow"].mean()),
                "best_month": hist.tail(12)["net"].idxmax().strftime("%b %Y"),
                "worst_month": hist.tail(12)["net"].idxmin().strftime("%b %Y"),
            },
            "categories": sorted(self.df["category"].unique().tolist()),
        }

    def get_monthly_summary(self, start_month: str | None = None, end_month: str | None = None) -> dict:
        months = self._months()
        start = self._resolve_month(start_month, months[max(0, len(months) - 12)])
        end = self._resolve_month(end_month, months[-1])
        hist = self.fc.history
        sel = hist[(hist.index >= pd.Timestamp(start)) & (hist.index <= pd.Timestamp(end))]
        return {
            "months": [
                {"month": idx.strftime("%Y-%m"), "inflow": _money(r.inflow), "outflow": _money(r.outflow),
                 "net": _money(r.net), "end_balance": _money(r.end_balance)}
                for idx, r in sel.iterrows()
            ]
        }

    def get_spending_by_category(self, start_month: str | None = None, end_month: str | None = None,
                                 category: str | None = None) -> dict:
        months = self._months()
        start = self._resolve_month(start_month, months[max(0, len(months) - 3)])
        end = self._resolve_month(end_month, months[-1])
        sel = self.df[(self.df["month"] >= start) & (self.df["month"] <= end)]
        if category:
            match = [c for c in CATEGORIES if c.lower() == category.lower()]
            if not match:
                raise ValueError(f"Unknown category '{category}'. Choose from: {', '.join(CATEGORIES)}")
            sel = sel[sel["category"] == match[0]]
            by_merchant = sel.groupby("merchant")["amount"].agg(["sum", "count"]).sort_values("sum")
            by_month = sel.groupby("month")["amount"].sum()
            return {
                "category": match[0], "from": start, "to": end,
                "total": _money(by_month.sum()),
                "by_month": {m: _money(v) for m, v in by_month.items()},
                "top_merchants": [{"merchant": m, "total": _money(r["sum"]), "transactions": int(r["count"])}
                                  for m, r in by_merchant.head(8).iterrows()],
            }
        n_months = max(1, sel["month"].nunique())
        totals = sel.groupby("category")["amount"].sum().sort_values()
        return {
            "from": start, "to": end, "months": n_months,
            "note": "Negative = money out, positive = money in.",
            "by_category": [{"category": c, "total": _money(v), "monthly_avg": _money(v / n_months)}
                            for c, v in totals.items()],
        }

    def compare_periods(self, period_a_start: str, period_a_end: str, period_b_start: str, period_b_end: str) -> dict:
        def totals(s: str, e: str) -> pd.Series:
            s, e = self._resolve_month(s, s), self._resolve_month(e, e)
            sel = self.df[(self.df["month"] >= s) & (self.df["month"] <= e)]
            return sel.groupby("category")["amount"].sum() / max(1, sel["month"].nunique())

        a, b = totals(period_a_start, period_a_end), totals(period_b_start, period_b_end)
        cats = sorted(set(a.index) | set(b.index))
        rows = []
        for c in cats:
            va, vb = float(a.get(c, 0.0)), float(b.get(c, 0.0))
            rows.append({"category": c, "period_a_monthly_avg": _money(va), "period_b_monthly_avg": _money(vb),
                         "change": _money(vb - va)})
        rows.sort(key=lambda r: abs(r["change"]), reverse=True)
        return {
            "period_a": f"{period_a_start} to {period_a_end}", "period_b": f"{period_b_start} to {period_b_end}",
            "note": "Monthly averages per category. Negative = money out. 'change' = B minus A.",
            "biggest_changes": rows[:10],
        }

    def get_forecast(self, months: int = 6) -> dict:
        t = self.fc.table.head(max(1, min(int(months), len(self.fc.table))))
        return {
            "method": self.fc.method,
            "backtest_accuracy": self.fc.backtest,
            "starting_balance": _money(self.fc.history["end_balance"].iloc[-1]),
            "range_note": "low/high = 80% range. Balance ranges widen further out.",
            "months": [
                {"month": idx.strftime("%Y-%m"), "inflow": _money(r.inflow), "outflow": _money(r.outflow),
                 "net": _money(r.net), "end_balance": _money(r.balance),
                 "end_balance_low": _money(r.balance_low), "end_balance_high": _money(r.balance_high)}
                for idx, r in t.iterrows()
            ],
        }

    def what_if(self, amount: float, month: str, description: str = "planned expense", recurring: bool = False) -> dict:
        """Add a one-time (or monthly recurring) expense (+) or income (-amount) to the forecast."""
        target = pd.Timestamp(self._resolve_month(month, month))
        t = self.fc.table.copy()
        if target < t.index[0] or target > t.index[-1]:
            raise ValueError(f"Month must be within the forecast window "
                             f"{t.index[0].strftime('%Y-%m')} to {t.index[-1].strftime('%Y-%m')}.")
        # same engine as the Scenarios tab, so chat answers and the sliders always agree
        adj = scenario_adjustments(t, self.df, [{"type": "expense", "amount": float(amount),
                                                 "month": target.strftime("%Y-%m"), "recurring": bool(recurring)}])
        cum = adj.cumsum()
        monthly_payroll = monthly_payroll_cost(self.df)
        result = []
        for idx, r in t.iterrows():
            result.append({
                "month": idx.strftime("%Y-%m"),
                "end_balance_before": _money(r.balance),
                "end_balance_after": _money(r.balance + cum[idx]),
                "end_balance_after_low": _money(r.balance_low + cum[idx]),
            })
        lowest = min(result, key=lambda x: x["end_balance_after"])
        lowest_low = min(result, key=lambda x: x["end_balance_after_low"])
        return {
            "scenario": f"{description}: ${amount:,.2f} {'every month from' if recurring else 'in'} {target.strftime('%b %Y')}",
            "months": result,
            "lowest_expected_balance": lowest,
            "lowest_balance_in_bad_case": lowest_low,
            "avg_monthly_payroll_incl_taxes": _money(monthly_payroll),
            "note": "end_balance_after_low uses the low end of the 80% forecast range.",
        }

    def find_unusual_transactions(self, months_back: int = 12) -> dict:
        start = self._months()[max(0, len(self._months()) - int(months_back))]
        sel = self.df[(self.df["month"] >= start) & (self.df["amount"] < 0)].copy()
        sel["abs"] = sel["amount"].abs()
        stats = sel.groupby("category")["abs"].agg(["median", "std", "count"])
        sel = sel.join(stats, on="category")
        one_off = sel["count"] <= 3
        z_hit = (sel["abs"] > sel["median"] + 3 * sel["std"].fillna(0)) & (sel["count"] > 3)
        flagged = sel[(z_hit | (one_off & (sel["abs"] > 500)))].sort_values("abs", ascending=False).head(10)
        return {
            "from": start,
            "unusual": [
                {"date": r.date.strftime("%Y-%m-%d"), "merchant": r.merchant, "category": r.category,
                 "amount": _money(r.amount), "typical_in_category": _money(r["median"])}
                for _, r in flagged.iterrows()
            ],
        }

    def get_recurring_charges(self) -> dict:
        out = self.df[self.df["amount"] < 0]
        recent = out[out["month"] >= self._months()[max(0, len(self._months()) - 6)]]
        g = recent.groupby("merchant").agg(months=("month", "nunique"), total=("amount", "sum"),
                                          category=("category", "first"))
        rec = g[g["months"] >= 5].sort_values("total")
        return {
            "window": "last 6 months",
            "recurring": [{"merchant": m, "category": r.category, "monthly_avg": _money(r.total / 6)}
                          for m, r in rec.iterrows()],
        }

    def get_cost_recommendations(self, area: str | None = None) -> dict:
        recs = recommend.recommendations(self.df)
        if area:
            recs = [r for r in recs if r.area.lower() == area.lower()]
            if not recs:
                raise ValueError(f"No data for '{area}'. Choose from: {', '.join(recommend.AREA_CATEGORIES)}")
        return {
            "window": "last 12 months of the books; prior_pct = the 12 months before",
            "priority_key": "act = above the typical café range; watch = not above the range but rising (spend per delivery or share of sales); ok = no action needed. Say below / within / above the range exactly as range_status says.",
            "areas": [r.as_dict() for r in recs],
            "note": "Actions come from the playbook named in each area; cite its source.",
        }

    def search_knowledge_base(self, query: str) -> dict:
        hits = knowledge.search(query, k=3)
        return {"results": hits or [], "note": "Cite the source of any note you use."}

    # ------------------------------------------------------------- dispatcher
    def run(self, name: str, args: dict) -> dict:
        allowed = {t["name"] for t in TOOL_SCHEMAS}
        fn = getattr(self, name, None) if name in allowed else None
        if fn is None:
            raise ValueError(f"Unknown tool {name}")
        return fn(**args)


TOOL_SCHEMAS: list[dict] = [
    {
        "name": "get_overview",
        "description": "Basic facts about the loaded books: date range, current balance, last-12-month totals, best and worst month, and the list of categories. Call this first if you are unsure what data exists.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_monthly_summary",
        "description": "Month-by-month inflow, outflow, net cash flow and end-of-month bank balance for a range of past months. Defaults to the last 12 months.",
        "input_schema": {"type": "object", "properties": {
            "start_month": {"type": "string", "description": "YYYY-MM"},
            "end_month": {"type": "string", "description": "YYYY-MM"}}, "additionalProperties": False},
    },
    {
        "name": "get_spending_by_category",
        "description": "Totals by category for a range of past months (defaults to the last 3). With `category`, returns that category's monthly totals and top merchants instead. Amounts are negative for money out.",
        "input_schema": {"type": "object", "properties": {
            "start_month": {"type": "string", "description": "YYYY-MM"},
            "end_month": {"type": "string", "description": "YYYY-MM"},
            "category": {"type": "string", "enum": CATEGORIES}}, "additionalProperties": False},
    },
    {
        "name": "compare_periods",
        "description": "Compare average monthly totals by category between two periods (for example a month vs the same month last year, or one quarter vs another). Use it to explain why a month was unusually high or low.",
        "input_schema": {"type": "object", "properties": {
            "period_a_start": {"type": "string", "description": "YYYY-MM"},
            "period_a_end": {"type": "string", "description": "YYYY-MM"},
            "period_b_start": {"type": "string", "description": "YYYY-MM"},
            "period_b_end": {"type": "string", "description": "YYYY-MM"}},
            "required": ["period_a_start", "period_a_end", "period_b_start", "period_b_end"], "additionalProperties": False},
    },
    {
        "name": "get_forecast",
        "description": "Statistical forecast of the next months: expected inflow, outflow, net cash flow and end-of-month balance, with an 80% low/high range for the balance and the model's backtest accuracy.",
        "input_schema": {"type": "object", "properties": {
            "months": {"type": "integer", "minimum": 1, "maximum": 6}}, "additionalProperties": False},
    },
    {
        "name": "what_if",
        "description": "Test a decision against the forecast: add a one-time or monthly recurring expense (positive amount) or extra income (negative amount) in a forecast month, and see the resulting balances, including a bad-case balance, plus average monthly payroll for comparison.",
        "input_schema": {"type": "object", "properties": {
            "amount": {"type": "number", "description": "Dollars. Positive = extra spending, negative = extra income."},
            "month": {"type": "string", "description": "YYYY-MM, must be inside the forecast window"},
            "description": {"type": "string"},
            "recurring": {"type": "boolean", "description": "true = repeats every month from `month` on (e.g. a new hire's wages)"}},
            "required": ["amount", "month"], "additionalProperties": False},
    },
    {
        "name": "find_unusual_transactions",
        "description": "Expenses that are far larger than normal for their category, or large one-off charges, in recent months.",
        "input_schema": {"type": "object", "properties": {
            "months_back": {"type": "integer", "minimum": 1, "maximum": 36}}, "additionalProperties": False},
    },
    {
        "name": "get_recurring_charges",
        "description": "Bills and subscriptions that show up nearly every month, with their average monthly cost.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_cost_recommendations",
        "description": "Cost areas (labour, cost of goods, rent, utilities) as a share of sales compared with typical café ranges, with the business's own evidence (trend vs the prior year, yearly gap above the range, suppliers whose average payment is rising) and the recommended actions from the matching cost playbook. Use it for questions about which costs are high, how to cut costs or improve margins, or what to do about a specific cost.",
        "input_schema": {"type": "object", "properties": {
            "area": {"type": "string", "enum": ["Labour", "Cost of goods", "Rent", "Utilities"]}},
            "additionalProperties": False},
    },
    {
        "name": "search_knowledge_base",
        "description": "Search the curated knowledge base of small-business finance rules (IRS estimated tax and payroll tax deposit dates, Texas sales tax, SBA guidance on equipment purchases and bookkeeping, cash reserve practice) and the cost playbooks (suppliers, spoilage and shelf life, staff scheduling, leases, energy). Use it whenever an answer depends on a rule, deadline, or guideline.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}}, "required": ["query"], "additionalProperties": False},
    },
]
