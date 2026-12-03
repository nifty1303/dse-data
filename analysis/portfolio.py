"""
Daily top-3 portfolio: what if you bought the site's top 3 picks every day and sold each
at the best price of the following month?

Every saved day in data/signals.csv: Tk 1,00,000 goes into ranks 1, 2 and 3
(Tk 40,000 / 30,000 / 30,000), whole shares only, at that day's close. Each lot is sold at
the highest day's high from the next session up to its sell-by date (one month), the
best price you could have got. This is a hindsight best case, not a plan you can follow:
nobody knows the top in advance. Costs (~1% round trip) are taken off.

Prices are the bonus / dividend corrected series, so a record-date drop is not counted
as a loss. A lot is "open" until its sell-by date has passed; until then it shows the best
price so far and today's value.
"""

import numpy as np
import pandas as pd

from .expected import COST

AMOUNTS = {1: 40000, 2: 30000, 3: 30000}


def build(sig, m):
    """One row per lot bought: date, rank, share, shares, buy, best sell price/date, profit."""
    sig = sig[sig["rank"].isin(AMOUNTS) & (sig["horizon"] == "short")]
    last = m.dates[-1]
    rows = []
    for r in sig.sort_values(["date", "rank"]).itertuples():
        d, sym, sb = str(r.date), r.symbol, str(r.sell_by)
        if d not in m.dates or sym not in m.close.columns or not np.isfinite(r.price) or r.price <= 0:
            continue
        amt = AMOUNTS[int(r.rank)]
        qty = int(amt // r.price)
        if qty == 0:
            continue
        cost_in = qty * r.price
        base = m.close.at[d, sym]
        fut = m.dates[(m.dates > d) & (m.dates <= sb)]
        hi = (m.high.loc[fut, sym] / base).dropna()
        done = str(last) >= sb and len(fut) > 0
        now = m.close.at[last, sym] / base * r.price
        row = {"date": d, "rank": int(r.rank), "symbol": sym, "verdict": r.verdict, "amount": amt, "qty": qty,
               "buy_price": round(float(r.price), 2), "invested": round(cost_in, 2), "sell_by": sb,
               "status": "closed" if done else "open", "sessions": int(len(fut)),
               "now_price": round(float(now), 2), "now_value": round(qty * now, 2)}
        if len(hi):
            best = float(hi.max())
            bdate = str(hi.idxmax())
            sell = r.price * best
            gross = qty * sell
            fee = COST * cost_in
            row.update({"best_date": bdate, "sell_price": round(sell, 2), "days_held": int(list(fut).index(bdate) + 1),
                        "proceeds": round(gross, 2), "costs": round(fee, 2), "profit": round(gross - cost_in - fee, 2),
                        "ret": round((gross - fee) / cost_in - 1, 4)})
        else:
            row.update({"best_date": "", "sell_price": np.nan, "days_held": 0, "proceeds": np.nan,
                        "costs": np.nan, "profit": np.nan, "ret": np.nan})
        rows.append(row)
    return pd.DataFrame(rows)


def _clean(v):
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    return v


def summary(lots, m):
    """Site data: totals, one entry per buying day (newest first), and a daily profit curve."""
    last = str(m.dates[-1])
    if lots.empty:
        return {"asof": last, "amounts": AMOUNTS, "cost": COST, "days": [], "curve": {}, "totals": {}}
    closed, opn = lots[lots["status"] == "closed"], lots[lots["status"] == "open"]
    cost_open = COST * opn["invested"]
    totals = {
        "days": int(lots["date"].nunique()), "lots": int(len(lots)),
        "invested": float(lots["invested"].sum()),
        "closed_lots": int(len(closed)), "closed_invested": float(closed["invested"].sum()),
        "closed_profit": float(closed["profit"].sum()),
        "closed_wins": int((closed["profit"] > 0).sum()),
        "open_lots": int(len(opn)), "open_invested": float(opn["invested"].sum()),
        "open_value": float(opn["now_value"].sum()),
        "open_profit_now": float((opn["now_value"] - opn["invested"] - cost_open).sum()),
        "open_profit_best": float(opn["profit"].fillna(-cost_open).sum()),
        "next_close": str(opn["sell_by"].min()) if len(opn) else None,
    }

    # Cash needed: each day 1 lakh goes in, each closed lot's proceeds come back on its best day.
    dates = [str(x) for x in m.dates[m.dates >= lots["date"].min()]]
    out_by = lots.groupby("date")["invested"].sum()
    back = closed.assign(net=closed["proceeds"] - closed["costs"]).groupby("best_date")["net"].sum()
    cash, peak, realized = 0.0, 0.0, 0.0
    curve = {"dates": dates, "realized": [], "total": [], "invested": []}
    for d in dates:
        cash += out_by.get(d, 0.0) - back.get(d, 0.0)
        peak = max(peak, cash)
        realized = float(closed.loc[closed["best_date"] <= d, "profit"].sum())
        # open on day d: bought on or before d, and not yet sold (closed lots leave on their best day)
        live = lots[(lots["date"] <= d) & ~((lots["status"] == "closed") & (lots["best_date"] <= d))]
        unreal = 0.0
        for r in live.itertuples():
            ratio = m.close.at[d, r.symbol] / m.close.at[r.date, r.symbol]
            unreal += r.qty * r.buy_price * ratio - r.invested - COST * r.invested
        curve["realized"].append(round(realized, 0))
        curve["total"].append(round(realized + unreal, 0))
        curve["invested"].append(round(float(lots.loc[lots["date"] <= d, "invested"].sum()), 0))
    totals["peak_cash"] = float(peak)

    days = []
    for d, g in lots.groupby("date", sort=False):
        g = g.sort_values("rank")
        lot_rows = [{k: _clean(v) for k, v in r.items()} for r in g.drop(columns=["date"]).to_dict("records")]
        st = "closed" if (g["status"] == "closed").all() else "open"
        days.append({"date": d, "status": st, "invested": float(g["invested"].sum()),
                     "profit": _clean(g["profit"].sum(min_count=1)),
                     "now_profit": float((g["now_value"] - g["invested"] - COST * g["invested"]).sum()),
                     "lots": lot_rows})
    days.sort(key=lambda x: x["date"], reverse=True)
    return {"asof": last, "amounts": AMOUNTS, "cost": COST, "totals": totals, "curve": curve, "days": days}
