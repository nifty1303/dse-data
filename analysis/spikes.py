"""
Volume-spike study: what happens after a day of heavy volume with a big price move?

A *spike day* for a share: turnover 2x+ its average of the previous 7 traded sessions (days with
no trades left out) and the close moved 5%+ from the previous close. The study is split in two:

  - Up spikes:   heavy volume and the price rose 5% or more.
  - Down spikes: heavy volume and the price fell 5% or more.

Each part has two studies:

  - 1st day:      the first such day (the share's previous session was not one in the same direction).
  - 2 in a row:   the second such day in a row (the share's previous session was one too, the one
                  before that was not).

Every event is "bought" at the next session's opening price, and we look at what followed: the close
after 1, 5, 10 and 20 sessions (20 sessions is about a month), the highest high and lowest low within
those 20 sessions, and how often it reached +5% / +10% or fell to -5% / -10%. For comparison, the
same numbers are worked out for every share on every day ("any day"), so the edge over a random day
is visible. The whole price history is used, not only the days with saved signals; events too recent
for a horizon are left out of that horizon. Prices are corrected for bonus shares and dividends.
Commission is not counted.
"""

import numpy as np
import pandas as pd

SPIKE_DAYS = 7
SPIKE_X = 2.0
MOVE = 0.05
HORIZONS = [1, 5, 10, 20]        # sessions after buying at the next open (1 = that session's close)
WINDOW = 20                      # best / worst within this many sessions
RECENT_DAYS = 182                # "last 6 months" period
LIST_SESSIONS = 40               # events listed one by one on the page: the last 40 sessions


def spike_table(m):
    """Spike ratio (day's turnover / average of the previous 7 traded sessions) for every day and share."""
    v = m.value.where(m.traded & (m.value > 0))
    avg = v.shift(1).rolling(SPIKE_DAYS, min_periods=1).mean()
    return v / avg


def _forward(m, eq):
    """Per day and share: entry at the next open, returns after each horizon, best / worst in the window."""
    o = m.open[eq].shift(-1)                                   # next session's open = entry
    out = {f"r{h}": m.close[eq].shift(-h) / o - 1 for h in HORIZONS}
    hi = pd.concat([m.high[eq].shift(-k) for k in range(1, WINDOW + 1)]).groupby(level=0).max()
    lo = pd.concat([m.low[eq].shift(-k) for k in range(1, WINDOW + 1)]).groupby(level=0).min()
    full = pd.Series(np.arange(len(m.dates)) + WINDOW < len(m.dates), index=m.dates)
    out["best"] = (hi.reindex(m.dates) / o - 1).where(full, axis=0)
    out["worst"] = (lo.reindex(m.dates) / o - 1).where(full, axis=0)
    out["gap"] = o / m.close[eq] - 1                           # spike close -> next open
    return out, o


def build(sig, m):
    """One row per event (both directions, 1st day and 2 in a row) with what followed."""
    eq = m.info.index[m.info["is_equity"]]
    ratio = spike_table(m)[eq]
    tr = m.traded[eq]
    chg = m.close[eq] / m.close[eq].shift(1) - 1
    fw, entry = _forward(m, eq)
    raw_open = (m.open * m.raw_close / m.close)[eq].shift(-1)
    tags = sig[sig["horizon"] == "short"].set_index(["date", "symbol"])["verdict"] if len(sig) else pd.Series(dtype=object)
    rows = []
    for side, q in (("up", (ratio >= SPIKE_X) & (chg >= MOVE) & tr), ("down", (ratio >= SPIKE_X) & (chg <= -MOVE) & tr)):
        q = q.fillna(False)
        p1, p2 = q.shift(1, fill_value=False), q.shift(2, fill_value=False)
        for kind, mask in (("first", q & ~p1), ("double", q & p1 & ~p2)):
            st = mask.stack()
            for (d, sym) in st[st].index:
                if not (np.isfinite(entry.at[d, sym]) and entry.at[d, sym] > 0):
                    continue                                   # no next session yet
                r = {"side": side, "kind": kind, "date": str(d), "symbol": sym, "tag": tags.get((str(d), sym), "–"),
                     "spike": round(float(ratio.at[d, sym]), 2), "turnover": round(float(m.value.at[d, sym]), 2),
                     "day_chg": round(float(chg.at[d, sym]), 4), "spike_close": round(float(m.raw_close.at[d, sym]), 2),
                     "buy_price": round(float(raw_open.at[d, sym]), 2)}
                for k, v in fw.items():
                    x = v.at[d, sym]
                    r[k] = round(float(x), 4) if np.isfinite(x) else None
                rows.append(r)
    ev = pd.DataFrame(rows)
    if len(ev):
        ev = ev.sort_values(["date", "side", "kind", "spike"], ascending=[True, True, True, False]).reset_index(drop=True)
    ev.attrs["baseline"] = _baseline(fw, tr)
    return ev


def _baseline(fw, tr):
    """The same numbers over every traded share-day, for comparison; keyed by period start date."""
    return {k: v.where(tr) for k, v in fw.items()}


def _stats(x):
    """Aftermath numbers for one group of events (a DataFrame with r1.., best, worst, gap)."""
    if not len(x):
        return {"n": 0}
    s = {"n": int(len(x)), "gap": _f(x["gap"].mean())}
    for h in HORIZONS:
        c = x[f"r{h}"].dropna()
        s[f"r{h}"] = {"n": int(len(c)), "avg": _f(c.mean()), "med": _f(c.median()), "up": _f((c > 0).mean())}
    b, w = x["best"].dropna(), x["worst"].dropna()
    s["win"] = {"n": int(len(b)), "best": _f(b.mean()), "worst": _f(w.mean()),
                "hit5": _f((b >= 0.05).mean()), "hit10": _f((b >= 0.10).mean()),
                "fall5": _f((w <= -0.05).mean()), "fall10": _f((w <= -0.10).mean())}
    return s


def _base_stats(base, since):
    """_stats for the baseline (every share-day) from `since` on."""
    s = {}
    idx = base["r1"].index
    keep = [d for d in idx if str(d) >= since]
    for h in HORIZONS:
        c = base[f"r{h}"].loc[keep].stack().dropna().clip(-0.9, 3)
        s[f"r{h}"] = {"n": int(len(c)), "avg": _f(c.mean()), "med": _f(c.median()), "up": _f((c > 0).mean())}
    b = base["best"].loc[keep].stack().dropna().clip(-0.9, 3)
    w = base["worst"].loc[keep].stack().dropna().clip(-0.9, 3)
    s["win"] = {"n": int(len(b)), "best": _f(b.mean()), "worst": _f(w.mean()),
                "hit5": _f((b >= 0.05).mean()), "hit10": _f((b >= 0.10).mean()),
                "fall5": _f((w <= -0.05).mean()), "fall10": _f((w <= -0.10).mean())}
    return s


def _f(v):
    return None if v is None or not np.isfinite(v) else float(v)


def _clean(v):
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    return v


def summary(ev, m):
    dates = [str(d) for d in m.dates]
    recent = str((pd.Timestamp(dates[-1]) - pd.Timedelta(days=RECENT_DAYS)).date())
    out = {"asof": dates[-1], "first": dates[0], "recent_from": recent,
           "rules": {"spike_days": SPIKE_DAYS, "spike_x": SPIKE_X, "move": MOVE, "horizons": HORIZONS, "window": WINDOW},
           "periods": {}, "events": []}
    if ev.empty:
        return out
    base = ev.attrs.get("baseline")
    for pname, since in (("all", dates[0]), ("recent", recent)):
        e = ev[ev["date"] >= since]
        P = {"base": _base_stats(base, since) if base else {}}
        for side in ("up", "down"):
            g = e[e["side"] == side]
            first, double = g[g["kind"] == "first"], g[g["kind"] == "double"]
            # How often a 1st day is followed by a 2nd one: a double on the next session for that share.
            nxt = {(dates[dates.index(d) - 1], s) for d, s in zip(double["date"], double["symbol"]) if dates.index(d) > 0}
            cont = sum((d, s) in nxt for d, s in zip(first["date"], first["symbol"]))
            closed_first = first[first["date"] < dates[-1]]
            P[side] = {"first": _stats(first), "double": _stats(double),
                       "continued": _f(cont / len(closed_first)) if len(closed_first) else None}
        out["periods"][pname] = P
    cut = dates[max(0, len(dates) - LIST_SESSIONS)]
    keep = ["side", "kind", "date", "symbol", "tag", "spike", "turnover", "day_chg", "spike_close", "buy_price", "gap",
            "r1", "r5", "r10", "r20", "best", "worst"]
    lst = ev[ev["date"] >= cut][keep].sort_values(["date", "spike"], ascending=[False, False])
    out["events"] = [{k: _clean(v) for k, v in r.items()} for r in lst.to_dict("records")]
    return out
