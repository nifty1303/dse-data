"""
Daily top-3 portfolio: what if you bought the site's top 3 picks every day and sold each
at the best price of the following month?

Every saved day in data/signals.csv: Tk 1,00,000 goes into ranks 1, 2 and 3
(Tk 40,000 / 30,000 / 30,000), whole shares only, at that day's close. Each lot is sold at
the highest day's high from MIN_HOLD_DAYS calendar days after buying (a share can't be sold
sooner) up to its sell-by date (one month), the best price you could have got. This is a hindsight best case, not a plan you can follow:
nobody knows the top in advance. Commission is not counted.

Prices are the bonus / dividend corrected series, so a record-date drop is not counted
as a loss. If its month is over the lot is "closed" and sold at the best price of that month. If not,
but at least BUFFER_DAYS calendar days have passed, it is "open" and sold at the best price of
its first BUFFER_DAYS days. Younger days are left out.
"""

import numpy as np
import pandas as pd


# Tk 1,00,000 a day, split across the top N picks by rank.
SETS = {
    "top1": {1: 100000},
    "top3": {1: 40000, 2: 30000, 3: 30000},
    "top5": {i: 20000 for i in range(1, 6)},
    "top10": {i: 10000 for i in range(1, 11)},
}
AMOUNTS = SETS["top3"]
BUFFER_DAYS = 15
MIN_HOLD_DAYS = 3     # the earliest sale is 3 calendar days after buying


def build_all(sig, m):
    """Every set (top 1 / 3 / 5 / 10) in one table, with a 'set' column."""
    return pd.concat([build(sig, m, a).assign(set=k) for k, a in SETS.items()], ignore_index=True)


def summary_all(lots, m):
    return {"asof": str(m.dates[-1]), "sets": {k: summary(lots[lots["set"] == k].drop(columns="set"), m, SETS[k]) for k in SETS}}


def build(sig, m, amounts=AMOUNTS):
    """One row per lot bought: date, rank, share, shares, buy, best sell price/date, profit."""
    sig = sig[sig["rank"].isin(amounts) & (sig["horizon"] == "short")]
    last = m.dates[-1]
    cutoff = (pd.Timestamp(last) - pd.Timedelta(days=BUFFER_DAYS)).strftime("%Y-%m-%d")
    rows = []
    for r in sig.sort_values(["date", "rank"]).itertuples():
        d, sym, sb = str(r.date), r.symbol, str(r.sell_by)
        if d not in m.dates or sym not in m.close.columns or not np.isfinite(r.price) or r.price <= 0:
            continue
        amt = amounts[int(r.rank)]
        qty = int(amt // r.price)
        if qty == 0:
            continue
        cost_in = qty * r.price
        base = m.close.at[d, sym]
        if d > cutoff:                                   # bought too recently
            continue
        done = str(last) >= sb
        end = sb if done else (pd.Timestamp(d) + pd.Timedelta(days=BUFFER_DAYS)).strftime("%Y-%m-%d")
        start = (pd.Timestamp(d) + pd.Timedelta(days=MIN_HOLD_DAYS)).strftime("%Y-%m-%d")
        fut = m.dates[(m.dates >= start) & (m.dates <= end)]   # day 3 to 1 month, or day 3 to 15 if the month isn't over
        hi = (m.high.loc[fut, sym] / base).dropna()
        row = {"date": d, "rank": int(r.rank), "symbol": sym, "verdict": r.verdict, "amount": amt, "qty": qty,
               "buy_price": round(float(r.price), 2), "invested": round(cost_in, 2), "sell_by": sb,
               "status": "closed" if done else "open", "sessions": int(len(fut))}
        if not len(hi):
            continue
        best = float(hi.max())
        bdate = str(hi.idxmax())
        sell = r.price * best
        gross = qty * sell
        row.update({"best_date": bdate, "sell_price": round(sell, 2), "days_held": int((pd.Timestamp(bdate) - pd.Timestamp(d)).days),   # calendar days
                    "proceeds": round(gross, 2), "profit": round(gross - cost_in, 2), "ret": round(gross / cost_in - 1, 4)})
        rows.append(row)
    return pd.DataFrame(rows)


def _clean(v):
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    return v


def summary(lots, m, amounts=AMOUNTS):
    """Site data: totals, one entry per buying day (newest first), and a profit curve."""
    last = str(m.dates[-1])
    if lots.empty:
        return {"asof": last, "amounts": amounts, "days": [], "curve": {}, "totals": {}}
    totals = {
        "days": int(lots["date"].nunique()), "lots": int(len(lots)), "buffer": BUFFER_DAYS,
        "closed_days": int(lots.loc[lots["status"] == "closed", "date"].nunique()),
        "open_days": int(lots.loc[lots["status"] == "open", "date"].nunique()),
        "closed_profit": float(lots.loc[lots["status"] == "closed", "profit"].sum()),
        "open_profit": float(lots.loc[lots["status"] == "open", "profit"].sum()),
        "first": str(lots["date"].min()), "last": str(lots["date"].max()),
        "invested": float(lots["invested"].sum()), "proceeds": float(lots["proceeds"].sum()),
        "profit": float(lots["profit"].sum()), "wins": int((lots["profit"] > 0).sum()),
        "avg_days": float(lots["days_held"].mean()),
    }
    totals["ret"] = totals["profit"] / totals["invested"]

    # Cash needed: each day 1 lakh goes in, each lot's proceeds come back on its best day.
    # Curve: profit locked in by each date (lots counted on the day they are sold).
    dates = [str(x) for x in m.dates[(m.dates >= lots["date"].min()) & (m.dates <= lots["best_date"].max())]]
    out_by = lots.groupby("date")["invested"].sum()
    back = lots.groupby("best_date")["proceeds"].sum()
    prof = lots.groupby("best_date")["profit"].sum()
    cash, peak, realized = 0.0, 0.0, 0.0
    curve = {"dates": dates, "realized": []}
    for d in dates:
        cash += out_by.get(d, 0.0) - back.get(d, 0.0)
        peak = max(peak, cash)
        realized += prof.get(d, 0.0)
        curve["realized"].append(round(realized, 0))
    totals["peak_cash"] = float(peak)
    totals["peak_ret"] = totals["profit"] / peak if peak else None

    days = []
    for d, g in lots.groupby("date", sort=False):
        g = g.sort_values("rank")
        lot_rows = [{k: _clean(v) for k, v in r.items()} for r in g.drop(columns=["date"]).to_dict("records")]
        days.append({"date": d, "status": "closed" if (g["status"] == "closed").all() else "open", "invested": float(g["invested"].sum()), "profit": float(g["profit"].sum()),
                     "ret": float(g["profit"].sum() / g["invested"].sum()), "lots": lot_rows})
    days.sort(key=lambda x: x["date"], reverse=True)
    return {"asof": last, "amounts": amounts, "totals": totals, "curve": curve, "days": days}
