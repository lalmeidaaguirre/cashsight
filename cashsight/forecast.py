"""Cash-flow forecasting from monthly history.

Inflows and outflows are forecast separately with Holt-Winters exponential
smoothing (additive trend + 12-month seasonality when there are at least
24 months of history; trend-only otherwise). A backtest holds out the last
few months to report accuracy (MAPE), and an 80% range is built from the
model's in-sample errors.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing

Z80 = 1.2816  # two-sided 80% interval


def monthly_totals(df: pd.DataFrame) -> pd.DataFrame:
    """Monthly inflow, outflow, net and end-of-month balance (full months only)."""
    s = df.set_index("date")
    m = pd.DataFrame({
        "inflow": s["amount"].clip(lower=0).resample("MS").sum(),
        "outflow": (-s["amount"].clip(upper=0)).resample("MS").sum(),
        "end_balance": s["balance"].resample("MS").last(),
    })
    m["net"] = m["inflow"] - m["outflow"]
    m["end_balance"] = m["end_balance"].ffill()
    # Drop partial first/last months so they don't look like a crash
    if df["date"].min().day > 3:
        m = m.iloc[1:]
    last_day = df["date"].max()
    if last_day < (last_day + pd.offsets.MonthEnd(0)) - pd.Timedelta(days=2):
        m = m.iloc[:-1]
    return m


def _fit(series: pd.Series):
    n = len(series)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if n >= 24:
            model = ExponentialSmoothing(series, trend="add", damped_trend=True,
                                         seasonal="add", seasonal_periods=12,
                                         initialization_method="estimated")
        elif n >= 4:
            model = ExponentialSmoothing(series, trend="add", damped_trend=True,
                                         initialization_method="estimated")
        else:
            model = ExponentialSmoothing(series, initialization_method="estimated")
        return model.fit()


def _mape(actual: pd.Series, predicted: np.ndarray) -> float:
    actual = actual.to_numpy()
    mask = actual != 0
    return float(np.mean(np.abs((actual[mask] - predicted[mask]) / actual[mask])) * 100)


@dataclass
class Forecast:
    history: pd.DataFrame      # monthly totals used for fitting
    table: pd.DataFrame        # future months: inflow/outflow/net/balance + low/high
    backtest: dict             # holdout months and MAPE per series
    method: str


def forecast_cashflow(df: pd.DataFrame, months: int = 6, holdout: int = 6) -> Forecast:
    hist = monthly_totals(df)
    if len(hist) < 3:
        raise ValueError("That file covers fewer than 3 full months. Upload an export with at least three full "
                         "months of transactions so the forecast has enough history.")

    method = ("Holt-Winters (damped trend + 12-month seasonality)" if len(hist) >= 24
              else "Holt-Winters (damped trend, not enough history for seasonality)")

    # --- Backtest on a holdout window ---
    backtest: dict = {"months": 0}
    h = min(holdout, len(hist) - 24) if len(hist) >= 30 else min(3, max(0, len(hist) - 6))
    if h > 0:
        train, test = hist.iloc[:-h], hist.iloc[-h:]
        backtest = {"months": h, "start": test.index[0].strftime("%b %Y"), "end": test.index[-1].strftime("%b %Y")}
        for col in ("inflow", "outflow"):
            pred = np.asarray(_fit(train[col]).forecast(h))
            backtest[f"{col}_mape"] = round(_mape(test[col], pred), 1)

    # --- Forecast ---
    future_index = pd.date_range(hist.index[-1] + pd.offsets.MonthBegin(1), periods=months, freq="MS")
    out = pd.DataFrame(index=future_index)
    sigmas = {}
    for col in ("inflow", "outflow"):
        fit = _fit(hist[col])
        out[col] = np.maximum(np.asarray(fit.forecast(months)), 0)
        sigmas[col] = float(np.std(np.asarray(hist[col]) - np.asarray(fit.fittedvalues), ddof=1))

    out["net"] = out["inflow"] - out["outflow"]
    steps = np.arange(1, months + 1)
    net_sigma = np.sqrt(sigmas["inflow"] ** 2 + sigmas["outflow"] ** 2)
    out["net_low"] = out["net"] - Z80 * net_sigma
    out["net_high"] = out["net"] + Z80 * net_sigma
    start_balance = float(hist["end_balance"].iloc[-1])
    out["balance"] = start_balance + out["net"].cumsum()
    # Errors accumulate month over month (treated as independent)
    out["balance_low"] = out["balance"] - Z80 * net_sigma * np.sqrt(steps)
    out["balance_high"] = out["balance"] + Z80 * net_sigma * np.sqrt(steps)

    return Forecast(history=hist, table=out.round(2), backtest=backtest, method=method)
