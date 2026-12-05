"""Planning features built only from the books (no AI needed):

* schedule of known bills (payroll runs, rent, sales tax, estimated tax, owner draw) projected from their own history
* "safe to spend": cash + expected takings - set-aside pockets - safety buffer, over the next 14 days
* a daily / weekly cash projection for the next weeks
* alerts: supplier price creep, possible duplicate charges, new recurring payments, slow sales days, tight weeks
* scenarios: hiring, one-off purchases, price changes, pausing the owner draw, deferring a payment

Every amount comes from the transactions. Anything that is a projection is labelled as an estimate.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

SCHEDULED = ["Payroll", "Payroll Taxes", "Rent", "Sales Tax", "Income Tax", "Owner Draw", "Loan Payments"]
EST_TAX_DUE = [(1, 15), (4, 15), (6, 15), (9, 15)]  # IRS estimated-tax due dates (month, day)


def _as_of(df: pd.DataFrame) -> pd.Timestamp:
    return df["date"].max().normalize()


def _median_gap(dates: pd.Series) -> float | None:
    d = dates.drop_duplicates().sort_values()
    if len(d) < 2:
        return None
    return float(d.diff().dt.days.dropna().median())


# --------------------------------------------------------------------------- bill schedule
@dataclass
class Bill:
    name: str
    category: str
    date: pd.Timestamp
    amount: float          # positive = money out
    basis: str             # how the amount was derived (shown to the user)


def next_est_tax_date(after: pd.Timestamp) -> pd.Timestamp:
    for year in (after.year, after.year + 1):
        for m, d in EST_TAX_DUE:
            dt = pd.Timestamp(year=year, month=m, day=d)
            if dt > after:
                return dt
    raise AssertionError


def bill_schedule(df: pd.DataFrame, days: int = 92) -> list[Bill]:
    """Project known recurring bills forward from their own history."""
    end = _as_of(df)
    horizon = end + pd.Timedelta(days=days)
    out: list[Bill] = []
    spend = df[df["amount"] < 0]
    for cat in SCHEDULED:
        rows = spend[spend["category"] == cat]
        if rows.empty or cat == "Income Tax":
            continue
        for merchant, g in rows.groupby("merchant"):
            recent = g[g["date"] > end - pd.DateOffset(months=6)]
            if len(recent) < 2:
                continue
            gap = _median_gap(recent["date"])
            if gap is None or not (6 <= gap <= 40):
                continue
            amount = float(-recent["amount"].tail(3).median())
            last = recent["date"].max().normalize()
            if gap >= 25:  # monthly: keep the same day of month
                dom = int(recent["date"].dt.day.median())
                nxt = (last + pd.DateOffset(months=1)).replace(day=min(dom, 28))
                step = "monthly"
            else:
                nxt = last + pd.Timedelta(days=round(gap))
                step = f"every {round(gap)} days"
            while nxt <= horizon:
                if nxt > end:
                    out.append(Bill(merchant, cat, nxt, amount, f"median of last 3 payments, {step}"))
                nxt = nxt + pd.DateOffset(months=1) if step == "monthly" else nxt + pd.Timedelta(days=round(gap))
    # estimated income tax: quarterly due dates, amount from the last payments
    irs = spend[spend["category"] == "Income Tax"]
    if len(irs):
        amt = float(-irs["amount"].tail(4).mean())
        nxt = next_est_tax_date(end)
        while nxt <= horizon:
            out.append(Bill(str(irs["merchant"].iloc[-1]), "Income Tax", nxt, amt, "average of last 4 payments"))
            nxt = next_est_tax_date(nxt)
    return sorted(out, key=lambda b: b.date)


# --------------------------------------------------------------------------- rates from the books
def daily_rates(df: pd.DataFrame, days: int = 56) -> dict:
    """Average takings by weekday and average day-to-day running costs (excluding scheduled bills)."""
    end = _as_of(df)
    recent = df[df["date"] > end - pd.Timedelta(days=days)]
    inflow = recent[recent["amount"] > 0]
    by_day = inflow.groupby(inflow["date"].dt.normalize())["amount"].sum()
    full = pd.Series(0.0, index=pd.date_range(end - pd.Timedelta(days=days - 1), end, freq="D"))
    full.loc[by_day.index.intersection(full.index)] = by_day
    weekday_in = full.groupby(full.index.weekday).mean()
    running = recent[(recent["amount"] < 0) & ~recent["category"].isin(SCHEDULED)]
    run_daily = float(-running["amount"].sum() / days)
    total_out_daily = float(-recent.loc[recent["amount"] < 0, "amount"].sum() / days)
    return {"weekday_inflow": weekday_in, "running_daily": run_daily, "total_out_daily": total_out_daily,
            "window_days": days}


# --------------------------------------------------------------------------- safe to spend
@dataclass
class Pocket:
    name: str
    amount: float
    due: str
    note: str
    estimate: bool = False


@dataclass
class SafeToSpend:
    as_of: pd.Timestamp
    days: int
    balance: float
    expected_in: float
    pockets: list[Pocket] = field(default_factory=list)
    buffer: float = 0.0

    @property
    def set_aside(self) -> float:
        return sum(p.amount for p in self.pockets) + self.buffer

    @property
    def safe(self) -> float:
        return self.balance + self.expected_in - self.set_aside

    @property
    def cash_only(self) -> float:
        """Without counting any expected sales: today's bank balance minus everything set aside."""
        return self.balance - self.set_aside


def safe_to_spend(df: pd.DataFrame, days: int = 14, buffer_days: int = 3) -> SafeToSpend:
    end = _as_of(df)
    window_end = end + pd.Timedelta(days=days)
    rates = daily_rates(df)
    dates = pd.date_range(end + pd.Timedelta(days=1), window_end, freq="D")
    expected_in = float(sum(rates["weekday_inflow"].get(d.weekday(), 0.0) for d in dates))
    bills = bill_schedule(df, days=120)
    res = SafeToSpend(as_of=end, days=days, balance=float(df["balance"].iloc[-1]), expected_in=expected_in)

    def due_in(cat):
        return [b for b in bills if b.category == cat and b.date <= window_end]

    pay = due_in("Payroll") + due_in("Payroll Taxes")
    if pay:
        runs = sorted({b.date for b in pay})
        res.pockets.append(Pocket("Payroll", sum(b.amount for b in pay),
                                  ", ".join(f"{d:%b %d}" for d in runs),
                                  f"{len(runs)} run{'s' if len(runs) > 1 else ''} incl. payroll taxes"))
    rent = due_in("Rent")
    if rent:
        res.pockets.append(Pocket("Rent", sum(b.amount for b in rent), f"{rent[0].date:%b %d}", "same as last payment"))
    stax = [b for b in bills if b.category == "Sales Tax"]
    if stax:
        b = stax[0]
        res.pockets.append(Pocket("Sales tax", b.amount, f"{b.date:%b %d}",
                                  "estimate from the last 3 filings", estimate=True))
    irs = [b for b in bills if b.category == "Income Tax"]
    if irs:
        b = irs[0]
        spend = df[(df["category"] == "Income Tax") & (df["amount"] < 0)]
        last_paid = spend["date"].max().normalize() if len(spend) else end - pd.Timedelta(days=90)
        span = max((b.date - last_paid).days, 1)
        accrued = b.amount * min(max((end - last_paid).days / span, 0.0), 1.0)
        if b.date <= window_end:
            accrued = b.amount
        res.pockets.append(Pocket("Estimated tax", accrued, f"{b.date:%b %d}",
                                  f"{accrued / b.amount:.0%} of the next ≈${b.amount:,.0f} payment, accrued so far",
                                  estimate=True))
    res.pockets.append(Pocket("Suppliers & running costs", rates["running_daily"] * days, f"next {days} days",
                              f"average daily spend over the last {rates['window_days']} days", estimate=True))
    res.buffer = rates["total_out_daily"] * buffer_days
    return res


# --------------------------------------------------------------------------- daily projection
def daily_projection(df: pd.DataFrame, days: int = 91) -> pd.DataFrame:
    """Day-by-day projected balance: weekday takings - running costs - scheduled bills (an estimate)."""
    end = _as_of(df)
    rates = daily_rates(df)
    idx = pd.date_range(end + pd.Timedelta(days=1), end + pd.Timedelta(days=days), freq="D")
    inflow = np.array([rates["weekday_inflow"].get(d.weekday(), 0.0) for d in idx])
    bills = pd.Series(0.0, index=idx)
    labels = {d: [] for d in idx}
    for b in bill_schedule(df, days=days):
        if b.date in bills.index:
            bills[b.date] += b.amount
            labels[b.date].append(b.category)
    out = pd.DataFrame(index=idx)
    out["inflow"] = inflow
    out["running"] = rates["running_daily"]
    out["bills"] = bills.values
    out["net"] = out["inflow"] - out["running"] - out["bills"]
    out["balance"] = float(df["balance"].iloc[-1]) + out["net"].cumsum()
    out["bill_labels"] = [", ".join(sorted(set(labels[d]))) for d in idx]
    return out


def weekly_projection(df: pd.DataFrame, weeks: int = 13) -> pd.DataFrame:
    d = daily_projection(df, days=weeks * 7)
    d["week"] = (np.arange(len(d)) // 7)
    w = d.groupby("week").agg(start=("balance", lambda s: s.index[0]), low=("balance", "min"),
                              end=("balance", "last"), bills=("bills", "sum"),
                              labels=("bill_labels", lambda s: ", ".join(sorted({x for v in s for x in v.split(", ") if x}))))
    return w


# --------------------------------------------------------------------------- alerts
@dataclass
class Alert:
    kind: str
    severity: str          # high / medium / low
    title: str
    detail: str
    impact: float          # dollars (positive)
    action: str


def _payroll_run(df: pd.DataFrame) -> float:
    b = [x for x in bill_schedule(df, 30) if x.category in ("Payroll", "Payroll Taxes")]
    if not b:
        return 0.0
    first = b[0].date
    return sum(x.amount for x in b if x.date == first)


def alerts(df: pd.DataFrame, limit: int = 5) -> list[Alert]:
    end = _as_of(df)
    out: list[Alert] = []
    spend = df[df["amount"] < 0].copy()
    spend["abs"] = -spend["amount"]

    # 1. supplier price creep: average charge in the last 3 months vs the 6 months before
    q_start, p_start = end - pd.DateOffset(months=3), end - pd.DateOffset(months=9)
    suppliers = spend[spend["category"].isin(["Inventory & Supplies", "Utilities", "Software & Subscriptions",
                                              "Insurance", "Equipment & Repairs"])]
    for merchant, g in suppliers.groupby("merchant"):
        now, prior = g[g["date"] > q_start], g[(g["date"] > p_start) & (g["date"] <= q_start)]
        if len(now) < 3 or len(prior) < 4:
            continue
        a_now, a_prior = now["abs"].mean(), prior["abs"].mean()
        if a_prior < 200:  # small ad-hoc purchases vary too much to call it price creep
            continue
        rise = a_now / a_prior - 1
        if rise > 0.08:
            per_year = len(now) * 4
            impact = (a_now - a_prior) * per_year
            out.append(Alert("price", "high" if rise > 0.15 else "medium",
                             f"{merchant} charges up {rise:.0%}",
                             f"Average ${a_now:,.0f} per charge over the last 3 months vs ${a_prior:,.0f} before.",
                             impact, f"Ask {merchant} for a price review or get a competing quote "
                                     f"(about ${impact:,.0f} a year at this rate)."))

    # 2. possible duplicate charges: same merchant and amount within 3 days (last 90 days)
    recent = spend[spend["date"] > end - pd.Timedelta(days=90)].sort_values("date")
    for (merchant, amt), g in recent.groupby(["merchant", recent["abs"].round(2)]):
        if amt < 20 or len(g) < 2:
            continue
        gaps = g["date"].diff().dt.days
        hit = g[gaps <= 3]
        for _, r in hit.iterrows():
            out.append(Alert("duplicate", "medium", f"Possible duplicate: {merchant}",
                             f"${amt:,.2f} charged twice within 3 days (latest {r['date']:%b %d}).",
                             float(amt), "Check the statement and ask for a refund if it was charged twice."))

    # 3. new recurring payments: first seen in the last 120 days, 2+ charges, absent before
    first_seen = spend.groupby("merchant")["date"].min()
    counts = spend[spend["date"] > end - pd.Timedelta(days=120)].groupby("merchant").size()
    for merchant, first in first_seen.items():
        if first > end - pd.Timedelta(days=120) and counts.get(merchant, 0) >= 2:
            g = spend[spend["merchant"] == merchant]
            gap = _median_gap(g["date"])
            similar = g["abs"].max() <= 1.15 * g["abs"].min()
            if gap is None or not (6 <= gap <= 40) or not similar:
                continue  # one-offs and irregular purchases are not a recurring payment
            yearly = float(g["abs"].median()) * 365 / max(gap, 7)
            out.append(Alert("recurring", "low", f"New recurring payment: {merchant}",
                             f"{len(g)} charges since {first:%b %d}, about ${g['abs'].median():,.0f} each.",
                             yearly, "Confirm it is expected and worth keeping (about "
                                     f"${yearly:,.0f} a year)."))

    # 4. slow sales days: last 14 days vs the same weekday over the 8 weeks before
    sales = df[(df["category"] == "Sales")]
    daily = sales.groupby(sales["date"].dt.normalize())["amount"].sum()
    span = pd.date_range(end - pd.Timedelta(days=69), end, freq="D")
    daily = daily.reindex(span, fill_value=0.0)
    base = daily[daily.index <= end - pd.Timedelta(days=14)]
    base_wd = base[base > 0].groupby(base[base > 0].index.weekday).mean()
    slow = []
    for d, v in daily[daily.index > end - pd.Timedelta(days=14)].items():
        typical = base_wd.get(d.weekday())
        if typical and v < 0.7 * typical:
            slow.append((d, v, typical))
    if slow:
        short = sum(t - v for _, v, t in slow)
        days_txt = ", ".join(f"{d:%a %b %d}" + (" (closed)" if v == 0 else "") for d, v, _ in slow[:3])
        out.append(Alert("sales", "medium" if short > 1000 else "low",
                         f"{len(slow)} slow sales day{'s' if len(slow) > 1 else ''} in the last 2 weeks",
                         f"{days_txt}: ${short:,.0f} below a typical day for that weekday.",
                         short, "Check opening hours, staffing and weather on those days; plan a promotion "
                                "if the slowdown repeats."))

    # 5. next tight week (projection): lowest projected day in the next 8 weeks vs the safety buffer
    proj = daily_projection(df, days=56)
    low_day = proj["balance"].idxmin()
    low = float(proj.loc[low_day, "balance"])
    buffer = daily_rates(df)["total_out_daily"] * 3
    if low < buffer:
        due = proj.loc[low_day - pd.Timedelta(days=3):low_day, "bill_labels"]
        names = sorted({x.lower() for v in due for x in v.split(", ") if x})
        due_txt = (" and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else names[0]) if names else ""
        due_txt = f" as {due_txt} {'is' if len(names) == 1 else 'are'} paid" if names else ""
        out.append(Alert("tight", "high" if low < 0 else "medium",
                         f"Cash runs tight around {low_day:%b %d}",
                         f"Balance projected to dip to {'-' if low < 0 else ''}${abs(low):,.0f} on {low_day:%b %d} "
                         f"(estimate){due_txt}, below a 3-day safety buffer of ${buffer:,.0f}.",
                         float(buffer - low), "Hold back discretionary purchases that week or move a supplier "
                                              "payment a few days later."))

    out.sort(key=lambda a: a.impact, reverse=True)
    return out[:limit]


# --------------------------------------------------------------------------- café benchmarks
# Typical ranges for an independent café, as a share of sales. Industry rules of thumb, not a survey:
#   labour 30-36% (7shifts; Hospitality Growth Advisors), cost of goods 25-35% (Bzz café benchmarks),
#   prime cost 55-62% (Hospitality Growth Advisors), rent 10-15% (FreshCup; Bizfluent),
#   utilities 3-5% (ENERGY STAR, energy use in commercial kitchens).
CAFE_RANGES = {
    "Labour": (30.0, 36.0, "Payroll and payroll taxes"),
    "Cost of goods": (25.0, 35.0, "Inventory & supplies"),
    "Prime cost": (55.0, 62.0, "Labour + cost of goods"),
    "Rent": (10.0, 15.0, "Lease payments"),
    "Utilities": (3.0, 5.0, "Power, water and internet"),
}
REVENUE_CATEGORIES = ["Sales", "Delivery Payouts", "Catering & Events"]


@dataclass
class Benchmark:
    name: str
    pct: float
    low: float
    high: float
    basis: str
    amount: float          # yearly dollars for this cost
    status: str            # within / above / below
    gap: float             # yearly dollars above the top of the range (0 when within or below)


def cafe_benchmarks(df: pd.DataFrame, months: int = 12) -> tuple[float, list[Benchmark], str]:
    """Each cost as a % of sales over the last `months` months, vs typical café ranges."""
    window = sorted(df["month"].unique())[-months:]
    sel = df[df["month"].isin(window)]
    by_cat = sel.groupby("category")["amount"].sum()
    revenue = float(sum(by_cat.get(c, 0.0) for c in REVENUE_CATEGORIES))
    labour = float(-(by_cat.get("Payroll", 0.0) + by_cat.get("Payroll Taxes", 0.0)))
    cogs = float(-by_cat.get("Inventory & Supplies", 0.0))
    rent = float(-by_cat.get("Rent", 0.0))
    utilities = float(-by_cat.get("Utilities", 0.0))
    costs = {"Labour": labour, "Cost of goods": cogs, "Prime cost": labour + cogs, "Rent": rent,
             "Utilities": utilities}
    rows = []
    for name, (lo, hi, basis) in CAFE_RANGES.items():
        amt = costs[name]
        pct = amt / revenue * 100 if revenue else 0.0
        shown = round(pct, 1)  # judge the figure the owner sees, so 3.0% never reads as "below 3%"
        status = "above" if shown > hi else "below" if shown < lo else "within"
        gap = (pct - hi) / 100 * revenue if status == "above" else 0.0
        rows.append(Benchmark(name, pct, lo, hi, basis, amt, status, gap))
    period = f"{pd.Period(window[0], 'M').strftime('%b %Y')} – {pd.Period(window[-1], 'M').strftime('%b %Y')}" if window else ""
    return revenue, rows, period


# --------------------------------------------------------------------------- scenarios
def monthly_payroll(df: pd.DataFrame) -> float:
    p = df[df["category"].isin(["Payroll", "Payroll Taxes"])]
    return float(-p.groupby("month")["amount"].sum().tail(6).mean()) if len(p) else 0.0


def sales_share(df: pd.DataFrame) -> float:
    last = df[df["month"].isin(sorted(df["month"].unique())[-12:])]
    inflow = last.loc[last["amount"] > 0, "amount"].sum()
    return float(last.loc[last["category"] == "Sales", "amount"].sum() / inflow) if inflow else 0.0


def owner_draw_monthly(df: pd.DataFrame) -> float:
    d = df[df["category"] == "Owner Draw"]
    return float(-d.groupby("month")["amount"].sum().tail(6).mean()) if len(d) else 0.0


def scenario_adjustments(table: pd.DataFrame, df: pd.DataFrame, items: list[dict]) -> pd.Series:
    """Monthly cash change (+ = more cash) for a list of scenario items, over the forecast months.

    Item types:
      {"type": "expense", "amount": 3000, "month": "2027-03", "recurring": False}   (negative amount = income)
      {"type": "price", "pct": 5}                       extra sales from a price change, from the first month
      {"type": "pause_draw", "months": 2}               owner draw skipped for N months
      {"type": "defer", "amount": 6450, "month": "2027-02"}   a payment moved from that month to the next
    """
    adj = pd.Series(0.0, index=table.index)
    share = None
    for it in items:
        kind = it.get("type")
        if kind == "expense":
            target = pd.Timestamp(pd.Period(it["month"], "M").start_time)
            hit = (table.index >= target) if it.get("recurring") else (table.index == target)
            adj[hit] -= float(it["amount"])
        elif kind == "price":
            share = sales_share(df) if share is None else share
            adj += table["inflow"] * share * float(it["pct"]) / 100.0
        elif kind == "pause_draw":
            n = int(it.get("months", 0))
            adj.iloc[:n] += owner_draw_monthly(df)
        elif kind == "defer":
            target = pd.Timestamp(pd.Period(it["month"], "M").start_time)
            if target in table.index:
                pos = table.index.get_loc(target)
                adj.iloc[pos] += float(it["amount"])
                if pos + 1 < len(adj):
                    adj.iloc[pos + 1] -= float(it["amount"])
    return adj


def apply_scenario(table: pd.DataFrame, df: pd.DataFrame, items: list[dict]) -> pd.DataFrame:
    adj = scenario_adjustments(table, df, items)
    cum = adj.cumsum()
    out = table.copy()
    out["net"] = table["net"] + adj
    for c in ("balance", "balance_low", "balance_high"):
        out[c] = table[c] + cum
    return out
