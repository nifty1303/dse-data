"""
Volume portfolio: the site's Volume spike list (top 20 by today's turnover vs its usual) tracked
over the next 10 trading sessions, and simulated portfolios that buy from it every day.

The list for a day: every share (no bonds / debentures) that has a tag that day, ordered by its
volume spike, exactly as the Top picks > Volume spike list shows it: the day's turnover divided by
the average turnover of the previous 7 sessions (sessions with no trades left out). Top 20 kept.

Tags come from data/signals.csv (what the site saved that day). Days before the first saved day
use the walk-forward tag (the model as it stood that day, never trained on what came after), so
nothing is known in advance. Each day is marked:
  - reconstructed: before the first saved day, walk-forward tag
  - backfilled:    saved tag, tracked after the fact (the tracker didn't exist yet)
  - live:          from LIVE_FROM on

Tracking: bought at the day's close. For sessions 1..10 after it: the close vs the buy price, and the
max profit = the highest day's high from session 3 to 10 (a share bought can't be sold for the next
2 trading sessions, so the 1st chance to sell is session 3). 10-day result = the close of session 10.

Portfolios (same principle as analysis/portfolio.py): each day Tk 1,00,000 goes into the top 1 / 3 /
5 / 10 shares of that day's list whose tag is Buy or Neutral (Sell tags skipped, the next one taken; shares
already up 15%+ over the last 7 sessions, expected.already_risen, are marked and skipped only if SKIP_RISEN),
whole shares at the close. Each lot is sold at its max price (session 3 to 10), a hindsight best
case; the 10-day close result is shown beside it as a plain "hold 10 sessions" check. A day with
3-9 sessions so far is "open" (best so far); younger days aren't in the portfolio yet.
Prices are the bonus / dividend corrected series. Commission is not counted.
"""

import numpy as np
import pandas as pd

from analysis import portfolio

SPIKE_DAYS = 7
TOP = 20
HOLD = 10            # sessions tracked
FIRST_SELL = 3       # first session a lot can be sold (2 sessions' wait)
LIVE_FROM = "2026-12-11"
OK_TAGS = ("Buy", "Neutral")
SKIP_RISEN = False   # skip shares already up 15%+ in 7 sessions? Off: on 248 days to Dec 2026 skipping them cut the top 3's
                     # 10-session hold from +2.1% to +0.8% a lot (max profit +10.0% -> +8.1%); spikes are risers by nature
SETS = portfolio.SETS


def spike_ratio(m):
    """Day's turnover / average turnover of the previous 7 sessions with trades (as report.py's spike)."""
    v = m.value.where(m.traded)
    prior = m.value.where(m.traded & (m.value > 0)).shift(1).rolling(SPIKE_DAYS, min_periods=1).mean()
    return (v / prior).where(prior > 0)


def day_tags(sig, recon):
    """{date: Series(symbol -> tag)}: saved tags, and walk-forward tags before the first saved day."""
    sig = sig[sig["horizon"] == "short"]
    saved = {str(d): g.set_index("symbol")["verdict"] for d, g in sig.groupby("date")}
    first = min(saved) if saved else "9999"
    out = {str(d): t for d, t in (recon or {}).items() if str(d) < first}
    out.update(saved)
    return out, first


def build(sig, m, recon=None, sector=None, non_equity=(), risen=None):
    """One row per (day, list position 1..20) with the next 10 sessions."""
    tags, first_saved = day_tags(sig, recon)
    ratio = spike_ratio(m)
    dates = [str(d) for d in m.dates]
    pos = {d: i for i, d in enumerate(dates)}
    chg = m.close / m.close.shift(1) - 1
    sector = sector if sector is not None else pd.Series(dtype=object)
    rows = []
    for d in sorted(tags):
        if d not in pos:
            continue
        i = pos[d]
        t = tags[d]
        syms = [s for s in t.index if s in ratio.columns and sector.get(s) not in non_equity]
        r = ratio.loc[m.dates[i], syms].dropna().sort_values(ascending=False, kind="stable").head(TOP)
        src = "reconstructed" if d < first_saved else "live" if d >= LIVE_FROM else "backfilled"
        fut = m.dates[i + 1:i + 1 + HOLD]
        n = len(fut)
        for k, sym in enumerate(r.index, 1):
            base = m.close.at[m.dates[i], sym]
            if not (np.isfinite(base) and base > 0):
                continue
            path = (m.close.loc[fut, sym] / base - 1).tolist()
            rz = risen is not None and m.dates[i] in risen.index and sym in risen.columns and bool(risen.at[m.dates[i], sym])
            row = {"date": d, "source": src, "vrank": k, "symbol": sym, "tag": t.get(sym, "–"), "risen": rz,
                   "spike": round(float(r[sym]), 2), "day_chg": _r(chg.at[m.dates[i], sym]),
                   "turnover": _r(m.value.at[m.dates[i], sym], 2), "buy_price": _r(m.raw_close.at[m.dates[i], sym], 2),
                   "sessions": n, "status": "closed" if n >= HOLD else "open"}
            for j in range(HOLD):
                row[f"d{j + 1}"] = _r(path[j]) if j < n else None
            sell = fut[FIRST_SELL - 1:]
            if len(sell):
                hi = (m.high.loc[sell, sym] / base - 1)
                row["best"] = _r(hi.max())
                row["best_day"] = int(FIRST_SELL + int(np.nanargmax(hi.values))) if hi.notna().any() else None
                row["best_date"] = str(hi.idxmax()) if hi.notna().any() else None
                lo = (m.low.loc[fut, sym] / base - 1)
                row["worst"] = _r(lo.min())
            else:
                row.update({"best": None, "best_day": None, "best_date": None, "worst": None})
            row["r10"] = row[f"d{HOLD}"]
            row["last"] = _r(path[-1]) if n else None
            rows.append(row)
    return pd.DataFrame(rows)


def lots_for(track, amounts):
    """Portfolio lots: top N Buy/Neutral of each day's list (already-risen ones skipped if SKIP_RISEN), sold at the max (session 3-10)."""
    risen = track["risen"] if SKIP_RISEN and "risen" in track else False
    ok = track[track["tag"].isin(OK_TAGS) & ~risen & (track["sessions"] >= FIRST_SELL) & track["best"].notna()].copy()
    ok = ok.sort_values(["date", "vrank"])
    ok["rank"] = ok.groupby("date").cumcount() + 1
    ok = ok[ok["rank"].isin(amounts)]
    rows = []
    for r in ok.itertuples():
        amt = amounts[int(r.rank)]
        if not (r.buy_price and r.buy_price > 0):
            continue
        qty = int(amt // r.buy_price)
        if qty == 0:
            continue
        cost = qty * r.buy_price
        sell = r.buy_price * (1 + r.best)
        hold = r.buy_price * (1 + (r.r10 if r.r10 is not None and np.isfinite(r.r10) else r.last))
        rows.append({"date": r.date, "rank": int(r.rank), "vrank": int(r.vrank), "symbol": r.symbol, "verdict": r.tag,
                     "spike": r.spike, "source": r.source, "amount": amt, "qty": qty, "buy_price": r.buy_price,
                     "invested": round(cost, 2), "status": r.status, "sessions": int(r.sessions),
                     "best_date": r.best_date, "sell_price": round(sell, 2), "days_held": int(r.best_day),
                     "proceeds": round(qty * sell, 2), "profit": round(qty * sell - cost, 2), "ret": round(qty * sell / cost - 1, 4),
                     "hold_price": round(hold, 2), "profit10": round(qty * hold - cost, 2), "ret10": round(qty * hold / cost - 1, 4)})
    return pd.DataFrame(rows)


def build_lots(track):
    return pd.concat([lots_for(track, a).assign(set=k) for k, a in SETS.items()], ignore_index=True)


def _summary_set(lots, m, amounts):
    s = portfolio.summary(lots, m, amounts)
    t = s.get("totals")
    if t:
        t["buffer"] = HOLD
        t["profit10"] = float(lots["profit10"].sum())
        t["ret10"] = t["profit10"] / t["invested"] if t["invested"] else None
        t["wins10"] = int((lots["profit10"] > 0).sum())
        t["avg_best"] = float(lots["ret"].mean())
        t["avg_r10"] = float(lots["ret10"].mean())
        months = []
        for mo, x in lots.groupby(lots["date"].str[:7]):
            months.append({"month": mo, "days": int(x["date"].nunique()), "lots": int(len(x)), "invested": float(x["invested"].sum()),
                           "profit": float(x["profit"].sum()), "profit10": float(x["profit10"].sum())})
        s["months"] = months[::-1]
        for d in s["days"]:
            g = lots[lots["date"] == d["date"]]
            d["profit10"] = float(g["profit10"].sum())
            d["ret10"] = float(g["profit10"].sum() / g["invested"].sum())
            d["source"] = str(g["source"].iloc[0])
    return s


def _group_stats(x):
    b, f = x["best"].dropna(), x["r10"].dropna()
    return {"n": int(len(x)), "closed": int(len(f)), "best": _f(b.mean()), "best_med": _f(b.median()),
            "hit5": _f((b >= 0.05).mean()) if len(b) else None, "hit10": _f((b >= 0.10).mean()) if len(b) else None,
            "r10": _f(f.mean()), "r10_med": _f(f.median()), "up10": _f((f > 0).mean()) if len(f) else None}


def summary(track, lots, m):
    out = {"asof": str(m.dates[-1]), "rules": {"top": TOP, "hold": HOLD, "first_sell": FIRST_SELL, "spike_days": SPIKE_DAYS,
                                               "tags": list(OK_TAGS), "live_from": LIVE_FROM, "skip_risen": SKIP_RISEN},
           "sets": {k: _summary_set(lots[lots["set"] == k].drop(columns="set"), m, SETS[k]) for k in SETS}}
    if track.empty:
        out.update({"stats": {}, "days": []})
        return out
    out["first"], out["last"] = str(track["date"].min()), str(track["date"].max())
    groups = {"all": track, **{f"tag_{g}": track[track["tag"] == g] for g in ("Buy", "Neutral", "Sell")},
              **{f"rank_{a}_{b}": track[track["vrank"].between(a, b)] for a, b in ((1, 1), (2, 3), (4, 5), (6, 10), (11, 20))}}
    out["stats"] = {k: _group_stats(v) for k, v in groups.items()}
    out["source_days"] = {s: int(track.loc[track["source"] == s, "date"].nunique()) for s in ("reconstructed", "backfilled", "live")}
    keep = ["vrank", "symbol", "tag", "risen", "spike", "day_chg", "buy_price", "sessions", "status"] + [f"d{j}" for j in range(1, HOLD + 1)] + ["best", "best_day", "worst", "r10", "last"]
    days = []
    for d, g in track.groupby("date"):
        g = g.sort_values("vrank")
        days.append({"date": d, "source": g["source"].iloc[0], "rows": [{k: _clean(r[k]) for k in keep} for _, r in g.iterrows()]})
    out["days"] = days[::-1]
    return out


def _r(v, n=4):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v, n) if np.isfinite(v) else None


def _f(v):
    return None if v is None or not np.isfinite(v) else float(v)


def _clean(v):
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    return v
