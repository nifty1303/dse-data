"""
Seasonality: each share's yearly habits.

Uses data/prices.csv (plus data/prices_old.csv if older history is ever added), corrected for
bonus / dividend drops the same way as prep.py.

- window(d): for a day d, the share's return over the same one-month window (d -> d + 1 month)
  in each earlier year, only years whose window had already ended. Returns the average, the
  share of years it rose, how many years there were, and the same against the whole market
  (so a market-wide good month doesn't make every share look seasonal).
- months(): each share's average return in each calendar month (month-end to month-end),
  for the site's month-by-month grid.
"""

import os

import numpy as np
import pandas as pd

from . import prep

OLD_PRICES_CSV = "data/prices_old.csv"
MAX_YEARS = 8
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


def _calendar(close):
    """Close on every calendar day (last close on or before it), NaN before a share's first trade."""
    cal = pd.date_range(close.index[0], close.index[-1], freq="D")
    return close.reindex(cal).ffill()


def window(close, days, horizon_months=1):
    """Seasonal record for buying on each of `days` and holding one month, from earlier years only.

    Returns a long table (date, symbol) with seas_avg, seas_up, seas_n, seas_ex (avg vs market), seas_worst.
    """
    cal = _calendar(close)
    days = pd.DatetimeIndex(pd.to_datetime(days))
    mkt_rows = []
    rets = []
    for k in range(1, MAX_YEARS + 1):
        a = days - pd.DateOffset(years=k)
        b = a + pd.DateOffset(months=horizon_months)
        ok = (a >= cal.index[0]) & (b <= days)              # window over before the day we score
        ra = cal.reindex(a).values
        rb = cal.reindex(b).values
        r = rb / ra - 1
        r[~ok] = np.nan
        r = pd.DataFrame(r, index=days, columns=close.columns)
        rets.append(r)
        mkt_rows.append(r.median(axis=1))
    R = np.stack([x.values for x in rets])                 # years x days x symbols
    M = np.stack([x.values for x in mkt_rows])[:, :, None]
    n = np.sum(~np.isnan(R), 0)
    import warnings
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        avg = np.nanmean(R, 0)
        up = np.nansum(R > 0, 0) / np.where(n, n, np.nan)
        ex = np.nanmean(R - M, 0)
        worst = np.nanmin(R, 0)
    mk = lambda a, name: pd.DataFrame(a, index=days, columns=close.columns).stack(future_stack=True).rename(name)
    out = pd.concat([mk(avg, "seas_avg"), mk(up, "seas_up"), mk(n.astype(float), "seas_n"), mk(ex, "seas_ex"), mk(worst, "seas_worst")], axis=1)
    out.index.names = ["date", "symbol"]
    return out


def score(t):
    """One number from a seasonal record: the average against the market, trusted more with more
    years and when the years agree. Zero when there are fewer than MIN_YEARS years."""
    n = t["seas_n"].fillna(0)
    agree = (2 * t["seas_up"].fillna(0.5) - 1).abs()           # 0 = half up half down, 1 = every year the same way
    s = t["seas_ex"].fillna(0) * (n / (n + 2)) * (0.5 + agree)
    return s.where(n >= MIN_YEARS, 0.0)


def months(close):
    """Each share's month-end to month-end return for every calendar month and year."""
    me = close.resample("ME").last()
    r = me.pct_change(fill_method=None)
    first = close.apply(lambda s: s.first_valid_index())
    for s in r.columns:                                   # drop the share's first (partial) month
        if first[s] is not None:
            r.loc[r.index <= first[s] + pd.offsets.MonthEnd(0), s] = np.nan
    return r
