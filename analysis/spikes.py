"""
First-spike study: what happened after a share's first day of sudden volume?

Each day since the first saved signal, take the 10 biggest *first-day* volume spikes
(turnover 2x+ its average of the previous 7 sessions, leaving out no-trade days, while
the day before was not a spike; at least Tk 1 mn traded). Buy at the next session's open,
then sell at the best day's high from 3 calendar days after buying (a share can't be sold
sooner) up to one month. If the month isn't over yet but 15 days have passed, the best of
day 3 to day 15 is used; younger events are left out. Commission is not counted.

Results are split by the share's tag (Buy / Neutral / Sell) on the spike day. Like the
portfolio, the best price is hindsight: nobody knows the top in advance. The "end" result
(sold at the window's last close) is shown alongside as a plainer comparison.
"""

import numpy as np
import pandas as pd

SPIKE_DAYS = 7
SPIKE_X = 2.0
MIN_VAL = 1.0          # Tk mn traded on the spike day
TOP_N = 10
MIN_HOLD_DAYS = 3
BUFFER_DAYS = 15


def spike_table(m):
    """Spike ratio (day's turnover / average of the previous 7 traded sessions) for every day and share."""
    v = m.value.where(m.traded & (m.value > 0))
    avg = v.shift(1).rolling(SPIKE_DAYS, min_periods=1).mean()
    return v / avg


def build(sig, m):
    ratio = spike_table(m)
    first = (ratio >= SPIKE_X) & ~(ratio.shift(1).fillna(0) >= SPIKE_X) & (m.value >= MIN_VAL)
    equities = m.info.index[m.info["is_equity"]]
    raw_open = m.open * m.raw_close / m.close
    tags = sig[sig["horizon"] == "short"].set_index(["date", "symbol"])["verdict"]
    dates = list(m.dates)
    last = pd.Timestamp(dates[-1])
    rows = []
    for d in sorted(sig["date"].astype(str).unique()):
        if d not in m.dates:
            continue
        i = dates.index(d)
        if i + 1 >= len(dates):
            continue
        b = dates[i + 1]                                  # bought at this session's open
        bt = pd.Timestamp(b)
        month_end = bt + pd.DateOffset(months=1)
        done = last >= month_end
        if not done and last < bt + pd.Timedelta(days=BUFFER_DAYS):
            continue                                      # too recent
        end = month_end if done else bt + pd.Timedelta(days=BUFFER_DAYS)
        start = bt + pd.Timedelta(days=MIN_HOLD_DAYS)
        win = [x for x in dates if start <= pd.Timestamp(x) <= end]
        if not win:
            continue
        day = ratio.loc[d, first.loc[d]].reindex(equities).dropna().sort_values(ascending=False).head(TOP_N)
        for rank, (sym, rx) in enumerate(day.items(), 1):
            o = m.open.at[b, sym]
            if not (np.isfinite(o) and o > 0):
                continue
            hi = m.high.loc[win, sym] / o
            best = float(hi.max())
            bdate = str(hi.idxmax())
            cl = m.close.loc[win, sym] / o
            low = float((m.low.loc[[x for x in dates if bt <= pd.Timestamp(x) <= end], sym] / o).min())
            rows.append({
                "date": d, "rank": rank, "symbol": sym, "tag": tags.get((d, sym), "–"),
                "spike": round(float(rx), 2), "turnover": round(float(m.value.at[d, sym]), 2),
                "spike_close": round(float(m.raw_close.at[d, sym]), 2),
                "day_chg": round(float(m.close.at[d, sym] / m.close.iloc[i - 1][sym] - 1), 4) if i else None,
                "buy_date": b, "buy_price": round(float(raw_open.at[b, sym]), 2),
                "status": "closed" if done else "open", "window_end": str(end.date()),
                "best_date": bdate, "best_price": round(float(raw_open.at[b, sym] * best), 2),
                "best_ret": round(best - 1, 4), "days_to_best": int((pd.Timestamp(bdate) - bt).days),
                "end_ret": round(float(cl.iloc[-1]) - 1, 4), "worst_ret": round(low - 1, 4),
            })
    return pd.DataFrame(rows)


def _stats(x):
    if not len(x):
        return {"n": 0}
    return {"n": int(len(x)), "avg_best": float(x["best_ret"].mean()), "med_best": float(x["best_ret"].median()),
            "hit5": float((x["best_ret"] >= 0.05).mean()), "hit10": float((x["best_ret"] >= 0.10).mean()),
            "hit20": float((x["best_ret"] >= 0.20).mean()), "avg_days": float(x["days_to_best"].mean()),
            "avg_end": float(x["end_ret"].mean()), "end_up": float((x["end_ret"] > 0).mean()),
            "avg_worst": float(x["worst_ret"].mean())}


def _clean(v):
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    return v


def summary(ev, m):
    out = {"asof": str(m.dates[-1]), "rules": {"spike_days": SPIKE_DAYS, "spike_x": SPIKE_X, "min_val": MIN_VAL, "top_n": TOP_N,
           "min_hold": MIN_HOLD_DAYS, "buffer": BUFFER_DAYS}, "by_tag": [], "days": []}
    if ev.empty:
        return out
    out["first"], out["last"] = str(ev["date"].min()), str(ev["date"].max())
    out["by_tag"] = [{"tag": t, "all": _stats(ev if t == "All" else ev[ev["tag"] == t]),
                      "closed": _stats((ev if t == "All" else ev[ev["tag"] == t]).query("status == 'closed'"))}
                     for t in ["All", "Buy", "Neutral", "Sell"]]
    for d, g in ev.groupby("date"):
        out["days"].append({"date": d, "status": "closed" if (g["status"] == "closed").all() else "open",
                            "avg_best": float(g["best_ret"].mean()), "avg_end": float(g["end_ret"].mean()),
                            "events": [{k: _clean(v) for k, v in r.items()} for r in g.drop(columns="date").to_dict("records")]})
    out["days"].sort(key=lambda x: x["date"], reverse=True)
    return out
