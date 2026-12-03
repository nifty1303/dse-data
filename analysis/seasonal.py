"""
Seasonality: each share's yearly habits.

Uses data/prices.csv (plus data/prices_old.csv if older history is ever added), corrected for
bonus / dividend drops the same way as prep.py.

- months(): each share's return in each calendar month of each year (month-end to month-end).
  The site's Seasonality page turns these into a habit per calendar month: how many earlier
  years the share rose in that month, by how much, and against the whole market (so a
  market-wide good month doesn't make every share look seasonal).

In testing on 2025-26, adding a seasonal tilt to the share ranking made picks worse with this
little history, so seasonality is shown on its own and not used by the model.
"""

import os

import numpy as np
import pandas as pd

from . import prep

OLD_PRICES_CSV = "data/prices_old.csv"
MIN_YEARS = 2          # DSE's archive only reaches back to Sep 2024, so 2 earlier years is the most there is for now


def load_close():
    """Adjusted daily close (dates x symbols) over all history we have."""
    cols = ["date", "symbol", "open", "close", "volume"]
    p = pd.read_csv(prep.PRICES_CSV, usecols=cols)
    if os.path.exists(OLD_PRICES_CSV):
        p = pd.concat([pd.read_csv(OLD_PRICES_CSV, usecols=cols), p])
    p = p.drop_duplicates(["date", "symbol"], keep="last")
    close = p.pivot(index="date", columns="symbol", values="close").sort_index()
    close = close.where(close > 0).ffill()
    traded = p.pivot(index="date", columns="symbol", values="volume").reindex_like(close).fillna(0) > 0
    open_ = p.pivot(index="date", columns="symbol", values="open").reindex_like(close).where(traded).fillna(close)
    bonds = []
    if os.path.exists(prep.FUNDAMENTALS_CSV):
        f = pd.read_csv(prep.FUNDAMENTALS_CSV, usecols=["symbol", "sector"])
        bonds = f.loc[f["sector"].isin(prep.NON_EQUITY), "symbol"].unique()
    actions = prep.detect_actions(close, open_, skip=bonds)
    adj = pd.DataFrame(1.0, index=close.index, columns=close.columns)
    for a in actions.itertuples():
        adj.loc[adj.index < a.date, a.symbol] *= a.factor
    out = close * adj
    out.index = pd.to_datetime(out.index)
    return out


def months(close):
    """Each share's month-end to month-end return for every calendar month and year."""
    me = close.resample("ME").last()
    r = me.pct_change(fill_method=None)
    first = close.apply(lambda s: s.first_valid_index())
    for s in r.columns:                                   # drop the share's first (partial) month
        if first[s] is not None:
            r.loc[r.index <= first[s] + pd.offsets.MonthEnd(0), s] = np.nan
    return r
