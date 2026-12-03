"""
Odds rank: a second daily ranking, next to the tag-based Top picks.

Shares are ranked by the model's chance that the take-profit comes before the stop
(the same odds the site shows), among shares that trade at least Tk 1 mn a day on average
over the last 20 sessions, with a tilt toward shares whose seasonal habit favours the coming
month (see seasonal.py). On unseen days in 2025-26 this beat the tag-based ranking for the
top 3 / 5 / 10. The seasonal tilt is off (SEAS_WEIGHT = 0): with only one or two earlier years
per share, adding it made the top 3 / 5 / 10 worse at every weight tried. Revisit once there
are 3+ years of history.
"""

import numpy as np
import pandas as pd

MIN_TURNOVER = 1.0     # Tk mn a day, 20-session average
SEAS_WEIGHT = 0.0      # weight of the seasonal rank next to the take-profit chance rank (off: see above)


def turnover20(m):
    return m.value.rolling(20, min_periods=5).mean()


def score_day(hit, seas, liquid):
    """Score for one day's shares: rank of take-profit chance + SEAS_WEIGHT x rank of seasonal score."""
    hit = hit.where(liquid)
    s = hit.rank(pct=True)
    if SEAS_WEIGHT:
        s = s + SEAS_WEIGHT * seas.reindex(hit.index).fillna(0).where(liquid).rank(pct=True)
    return s


def rank_signals(sig, m, seas_long=None):
    """Saved signals with rank replaced by the odds rank (liquid equities only); others dropped."""
    t20 = turnover20(m)
    eq = set(m.info.index[m.info["is_equity"]])
    out = []
    for d, g in sig[sig["horizon"] == "short"].groupby("date"):
        d = str(d)
        if d not in t20.index:
            continue
        g = g.set_index("symbol")
        liquid = (t20.loc[d].reindex(g.index) >= MIN_TURNOVER) & g.index.isin(eq)
        seas = seas_long.xs(d, level="date") if seas_long is not None and d in seas_long.index.get_level_values("date") else pd.Series(0.0, index=g.index)
        sc = score_day(g["hit"], seas, liquid)
        g = g.assign(odds_score=sc).dropna(subset=["odds_score"])
        g["rank"] = g["odds_score"].rank(ascending=False, method="first").astype(int)
        out.append(g.reset_index())
    return pd.concat(out, ignore_index=True) if out else sig.iloc[:0]
