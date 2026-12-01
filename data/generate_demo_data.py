"""Generate a realistic synthetic bank export for a small cafe.

36 months of transactions (Nov 2023 - Oct 2026) with:
- daily card-sales deposits with seasonality (slow Jan-Feb, busy Oct-Dec)
- delivery-app payouts, biweekly payroll, supplier invoices, rent, utilities,
  subscriptions, insurance, quarterly estimated taxes, monthly sales tax
- messy bank-style descriptions, plus a few one-offs (an equipment repair spike)

Run:  python data/generate_demo_data.py
Writes data/demo_cafe_transactions.csv
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 6216
START = date(2023, 11, 1)
END = date(2026, 10, 31)
OPENING_BALANCE = 30_000.00

# Relative sales level by calendar month (1.0 = average month)
SEASONALITY = {1: 0.72, 2: 0.78, 3: 0.92, 4: 0.98, 5: 1.04, 6: 1.06,
               7: 1.02, 8: 0.98, 9: 1.03, 10: 1.12, 11: 1.15, 12: 1.22}
# Relative sales by weekday (Mon=0)
WEEKDAY = {0: 0.85, 1: 0.88, 2: 0.92, 3: 0.97, 4: 1.12, 5: 1.25, 6: 1.08}


def _ref(rng: random.Random, n: int = 4) -> str:
    return "".join(rng.choice("0123456789") for _ in range(n))


def generate() -> pd.DataFrame:
    rng = random.Random(SEED)
    np_rng = np.random.default_rng(SEED)
    rows: list[dict] = []

    def add(d: date, desc: str, amount: float) -> None:
        rows.append({"date": d.isoformat(), "description": desc, "amount": round(amount, 2)})

    d = START
    payroll_anchor = date(2023, 11, 3)  # every other Friday
    while d <= END:
        months_in = (d.year - START.year) * 12 + d.month - START.month
        growth = 1 + 0.006 * months_in  # slow steady growth, ~7%/yr
        season = SEASONALITY[d.month]

        # --- Daily card sales deposit (settles next day) ---
        base = 1_150 * growth * season * WEEKDAY[d.weekday()]
        sales = max(250, np_rng.normal(base, base * 0.12))
        add(d, f"SQUARE INC DEPOSIT {_ref(rng, 6)} CCD", sales)

        # --- Delivery app payouts (weekly, Tuesdays) ---
        if d.weekday() == 1:
            add(d, f"DOORDASH INC PAYOUT {_ref(rng)}", max(150, np_rng.normal(520 * growth * season, 80)))
            add(d, f"UBER *EATS PAYOUT {_ref(rng)}", max(80, np_rng.normal(310 * growth * season, 60)))

        # --- Biweekly payroll (Fridays) ---
        if d.weekday() == 4 and (d - payroll_anchor).days % 14 == 0:
            staff_cost = 5_900 * growth * (0.92 + 0.12 * season)  # more shifts when busy
            add(d, f"GUSTO PAYROLL {_ref(rng, 6)} NET PAY", -np_rng.normal(staff_cost, 250))
            add(d, f"GUSTO TAX {_ref(rng, 6)} FED/STATE", -np_rng.normal(staff_cost * 0.24, 80))

        # --- Supplier invoices (weekly) ---
        if d.weekday() == 0:
            add(d, f"SYSCO CORP #{_ref(rng)} ACH DEBIT", -np_rng.normal(1_200 * growth * season, 130))
        if d.weekday() == 3:
            add(d, f"POS PURCHASE BLUEBTL ROAST {_ref(rng)}", -np_rng.normal(640 * growth * season, 70))
        if d.weekday() == 2 and rng.random() < 0.55:
            add(d, f"CHK {1000 + len(rows) % 900} MILKCO DAIRY", -np_rng.normal(410 * season, 45))

        # --- Monthly fixed costs ---
        if d.day == 1:
            add(d, "ACH DEBIT MAINST PROPERTIES LLC RENT", -(6_200 if d < date(2025, 7, 1) else 6_450))
        if d.day == 3:
            add(d, f"ADOBE *CREATIVE CLD {_ref(rng)}", -59.99)
            add(d, "SQ *SQUARE FOR RESTAURANTS PLUS", -69.00)
            add(d, "GOOGLE *WORKSPACE BLUEBEAN", -36.00)
        if d.day == 5:
            add(d, "STATE FARM INS BUSINESS POLICY", -412.00)
        if d.day == 8:
            winter = 1.25 if d.month in (12, 1, 2) else (1.18 if d.month in (7, 8) else 1.0)
            add(d, f"CITY POWER & LIGHT WEB PMT {_ref(rng)}", -np_rng.normal(980 * winter, 60))
            add(d, f"COMCAST BUSINESS {_ref(rng, 6)}", -189.95)
        if d.day == 12:
            add(d, f"WATER UTIL AUTOPAY {_ref(rng)}", -np_rng.normal(210, 18))
        if d.day == 18:
            add(d, f"META ADS {_ref(rng, 6)} FACEBK", -np_rng.normal(260, 40))
        if d.day == 20:
            # Monthly sales tax remittance on prior month (approx 8.25% of taxable sales)
            add(d, f"TX COMPTROLLER SALES TAX {_ref(rng, 6)}", -np_rng.normal(2_150 * growth * season, 120))
        if d.day == 25:
            add(d, f"ONLINE TRANSFER TO CHK ...{_ref(rng)} OWNER DRAW", -3_000.00)
        if d.day == 28:
            add(d, "MONTHLY SERVICE FEE", -15.00)

        # --- Quarterly federal estimated tax payments ---
        if (d.month, d.day) in {(1, 15), (4, 15), (6, 15), (9, 15)}:
            add(d, f"IRS USATAXPYMT {_ref(rng, 9)}", -4_200.00 * growth)

        # --- Occasional small things ---
        if rng.random() < 0.06:
            add(d, f"AMZN MKTP US*{_ref(rng, 3)}X{_ref(rng, 2)}", -np_rng.uniform(25, 180))
        if rng.random() < 0.025:
            add(d, f"VENMO *{rng.choice(['J MARTINEZ', 'K NGUYEN', 'R PATEL'])} CATERING", np_rng.uniform(250, 900))
        if rng.random() < 0.02:
            add(d, f"HOME DEPOT {_ref(rng)}", -np_rng.uniform(40, 260))

        d += timedelta(days=1)

    # --- One-off events that make the analysis interesting ---
    add(date(2025, 8, 14), "RESTAURANT EQUIP SVCS INV 88213 ESPRESSO REPAIR", -4_850.00)
    add(date(2025, 8, 15), "WEBSTAURANTSTORE.COM 7721", -1_240.00)
    add(date(2024, 12, 6), "VENMO *HOLIDAY MARKET BOOTH PAYOUT", 3_100.00)
    add(date(2026, 3, 2), "SBA EIDL PMT 4471", -731.00)
    add(date(2026, 9, 9), "CITY OF AUSTIN HEALTH PERMIT RENEWAL", -620.00)

    df = pd.DataFrame(rows).sort_values("date", kind="stable").reset_index(drop=True)
    df["balance"] = (OPENING_BALANCE + df["amount"].cumsum()).round(2)
    return df


if __name__ == "__main__":
    out = Path(__file__).with_name("demo_cafe_transactions.csv")
    frame = generate()
    frame.to_csv(out, index=False)
    print(f"Wrote {len(frame):,} rows to {out}")
    print(f"Ending balance: ${frame['balance'].iloc[-1]:,.2f}")
