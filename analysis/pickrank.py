"""
Order of the Buy list: a small model trained on how much past Buys really made.

The race odds say how likely the take-profit is to come first, but inside the Buy list they
barely tell the better trades from the worse ones: a share with a near +5% take-profit can have
high odds and still make little. This model learns, from Buys on unseen days whose month is over,
which of a day's Buys made the most (their rank by trade result that day), using the same day's
facts ranked against the other Buys of that day (so it is not thrown by a market-wide shift).

It is a ridge regression on day-ranked inputs, so every input pulls one way with one weight
(see `weights` in the site data). It is retrained every RETRAIN sessions on past data only
(walk-forward): a Buy on day d is scored by a model that only saw Buys whose month was over
before d. The tag rules are unchanged: this only orders the Buys. A Buy whose breakout retest
failed is still moved down (analyze.RETEST_PENALTY, in the same 0-1 units).
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

# Inputs: from the day table (odds, plan) and from the share's features (see features.ANGLES).
FEATURES = ["lead", "buy", "sell", "value", "target_dist", "stop_dist", "dev2y", "band_all", "ret5", "ret20", "rsi",
            "rel_mkt20", "liq_value", "vol20", "vol_ratio5", "vol_ratio20", "close_loc", "res_dist", "sup_dist",
            "log_mcap", "brk_dist20", "uc_hits20", "conf"]
PANEL_COLS = ["rel_mkt20", "liq_value", "vol20", "vol_ratio5", "vol_ratio20", "close_loc", "res_dist", "sup_dist",
              "log_mcap", "brk_dist20", "uc_hits20"]   # copied into the day table by analyze.build_table
ALPHA = 10.0          # ridge shrinkage
RETRAIN = 20          # sessions between retrains (about a month)
MIN_DAYS = 60         # finished Buy days needed before the first model
TOP_N = 5


def day_inputs(t):
    """A day's Buys, each input ranked 0..1 against the other Buys of that day (missing = middle)."""
    x = t[FEATURES].astype(float)
    return x.rank(pct=True).fillna(0.5)


def _rows(tables, res_w, days, universe):
    """Training rows: every Buy of each unseen day with its day-ranked inputs and day-ranked result."""
    X, y, d_ = [], [], []
    for d, t in tables.items():
        b = t[(t["verdict"] == "Buy") & t.index.isin(universe)]
        if len(b) < 3 or d not in res_w.index:
            continue
        r = res_w.loc[d].reindex(b.index)
        ok = r.notna()
        if ok.sum() < 3:
            continue
        X.append(day_inputs(b[ok]))
        y.append(r[ok].rank(pct=True))
        d_ += [d] * int(ok.sum())
    if not X:
        return None, None, None
    return pd.concat(X), pd.concat(y), np.array(d_)


def fit(X, y):
    return Ridge(alpha=ALPHA).fit(X[FEATURES].values, y.values)


def score(mdl, t):
    """pick_score for the Buys of a day table (NaN for other tags)."""
    out = pd.Series(np.nan, index=t.index)
    b = t["verdict"] == "Buy"
    if mdl is not None and b.sum():
        out[b] = mdl.predict(day_inputs(t[b])[FEATURES].values)
    return out


def walk_forward(tables, res_w, dates, days, universe):
    """({day: pick_score}, {day: model}) for unseen days, each from a model that saw only Buys finished before that day."""
    X, y, d_ = _rows(tables, res_w, days, universe)
    out, models, mdl, last_fit = {}, {}, None, None
    if X is None:
        return out, models
    pos = {d: i for i, d in enumerate(dates)}
    finished = np.array([pos[d] + days for d in d_])        # session on which each Buy's month is over
    for d in sorted(tables):
        i = pos[d]
        if last_fit is None or i - last_fit >= RETRAIN:
            known = finished < i
            if len(set(d_[known])) >= MIN_DAYS:
                mdl, last_fit = fit(X[known], y[known]), i
        if mdl is not None:
            out[d] = score(mdl, tables[d])
            models[d] = mdl
    return out, models


def fit_live(tables, res_w, dates, days, universe):
    """Model for today: every finished Buy of the unseen days."""
    X, y, d_ = _rows(tables, res_w, days, universe)
    if X is None or len(set(d_)) < MIN_DAYS:
        return None
    return fit(X, y)


def weights(mdl):
    return {} if mdl is None else {f: round(float(w), 4) for f, w in zip(FEATURES, mdl.coef_)}


def check(tables, wf, res_w, lab_w, universe, sector, non_equity, penalty=0.0, n=TOP_N):
    """Top n Buys each unseen day by the old order (lead) and the new one (pick_score), on the same days."""
    rows = {"old": [], "new": []}
    for d, s in wf.items():
        t = tables[d]
        b = t[(t["verdict"] == "Buy") & t.index.isin(universe) & ~sector.reindex(t.index).isin(non_equity)]
        if d not in res_w.index or not len(b):
            continue
        old = b.sort_values("rank_score", ascending=False).index[:n]
        new = (s.reindex(b.index) - penalty * b["retest_failed"]).sort_values(ascending=False).index[:n]
        for k, idx in (("old", old), ("new", new)):
            r, l = res_w.loc[d].reindex(idx), lab_w.loc[d].reindex(idx)
            ok = r.notna()
            rows[k].append(pd.DataFrame({"res": r[ok], "lab": l[ok]}))
    out = {"days": len(wf), "first": str(min(wf)) if wf else None, "last": str(max(wf)) if wf else None}
    for k, parts in rows.items():
        x = pd.concat(parts) if parts else pd.DataFrame({"res": [], "lab": []})
        out[k] = {"n": int(len(x)), "target": float((x["lab"] == 1).mean()) if len(x) else None,
                  "stop": float((x["lab"] == -1).mean()) if len(x) else None,
                  "gross": float(x["res"].mean()) if len(x) else None}
    return out
