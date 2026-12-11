"""
Sector money flow: which sectors money is moving into, this week and over the last 3 weeks.

DSE publishes no order-flow data, so flow is read from day-end prices and turnover, the usual way:
a share's turnover on a day it closed up counts as money flowing in, on a day it closed down as
money flowing out (unchanged days count to turnover only). Per sector and window:
- turnover, inflow (up-day turnover), outflow (down-day turnover), net = in - out, net % of turnover
- share of the whole market's turnover, and its change against the window before (same length)
- breadth: shares up / down over the window, and the sector's average share return
- the shares that brought the most money in and took the most out
Weeks are DSE trading weeks (Sunday to Thursday). Display only: not a model input.
"""

import numpy as np
import pandas as pd

WEEKS_LONG = 3          # "last 3 weeks" window
WEEKS_MAP = 8           # weeks in the rotation map
TOP_N = 4               # shares listed per side in a sector's drill-down
MIN_SHARES = 2          # sectors with fewer traded shares are left out (too thin to read)


def _r(x, n=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if (np.isnan(x) or np.isinf(x)) else round(x, n)


def label(net_pct, share_chg):
    """Plain-words reading of a sector's flow."""
    if net_pct >= 0.25 and share_chg > 0:
        return "Strong inflow"
    if net_pct >= 0.08:
        return "Inflow"
    if net_pct <= -0.25 and share_chg < 0:
        return "Strong outflow"
    if net_pct <= -0.08:
        return "Outflow"
    return "Balanced"


def build(m):
    syms = m.info.index[m.info["is_equity"]]                    # shares and mutual funds, no bonds
    sector = m.info.loc[syms, "sector"]
    ret = m.close[syms].pct_change(fill_method=None)            # adjusted, so record dates don't read as sell-offs
    traded = m.traded[syms]
    val = m.value[syms].where(traded, 0.0).fillna(0.0)
    up_v = val.where(ret > 0, 0.0)
    dn_v = val.where(ret < 0, 0.0)

    dates = pd.DatetimeIndex(m.dates)
    week = dates - pd.to_timedelta((dates.weekday + 1) % 7, unit="D")   # Sunday that starts each DSE week
    weeks = pd.Index(week.unique())
    wk_of = pd.Series(week, index=m.dates)

    def by_sector(df, rows):
        return df.loc[rows].sum().groupby(sector).sum()

    def window(w_list, prev_list):
        rows = wk_of.index[wk_of.isin(w_list)]
        prev = wk_of.index[wk_of.isin(prev_list)]
        if not len(rows):
            return None
        to, inn, out = by_sector(val, rows), by_sector(up_v, rows), by_sector(dn_v, rows)
        to_p = by_sector(val, prev) if len(prev) else to * np.nan
        mkt, mkt_p = float(to.sum()), float(to_p.sum()) if len(prev) else np.nan
        i0 = m.dates.get_loc(rows[0])
        base = m.close[syms].iloc[i0 - 1] if i0 > 0 else m.close[syms].iloc[0]
        wret = m.close[syms].loc[rows[-1]] / base - 1
        act = traded.loc[rows].any()
        daily_net = (up_v.loc[rows] - dn_v.loc[rows]).T.groupby(sector).sum().T
        net_sym = up_v.loc[rows].sum() - dn_v.loc[rows].sum()
        net_all = float(up_v.loc[rows].sum().sum() - dn_v.loc[rows].sum().sum())
        secs = {}
        for sec in to.index:
            members = sector.index[(sector == sec) & act]
            if sec == "Unknown" or len(members) < MIN_SHARES or to[sec] <= 0:
                continue
            r = wret[members].dropna()
            share, share_p = to[sec] / mkt, (to_p[sec] / mkt_p if mkt_p and mkt_p > 0 else np.nan)
            net = inn[sec] - out[sec]
            ns = net_sym[members].sort_values()
            pick = lambda s: [{"sym": k, "net": _r(v, 2), "ret": _r(wret[k], 4), "to": _r(val.loc[rows, k].sum(), 2)} for k, v in s.items()]
            secs[sec] = {
                "to": _r(to[sec], 1), "in": _r(inn[sec], 1), "out": _r(out[sec], 1), "net": _r(net, 1),
                "net_pct": _r(net / to[sec], 3), "rel": _r(net / to[sec] - net_all / mkt if mkt > 0 else np.nan, 3), "share": _r(share, 4), "share_prev": _r(share_p, 4),
                "share_chg": _r(share - share_p, 4), "to_chg": _r(to[sec] / to_p[sec] - 1 if to_p[sec] > 0 else np.nan, 3),
                "ret": _r(r.mean(), 4), "up": int((r > 0).sum()), "down": int((r < 0).sum()), "n": int(len(members)),
                "label": label(net / to[sec], share - share_p if not np.isnan(share_p) else 0),
                "daily": [_r(v, 1) for v in daily_net[sec].values] if sec in daily_net else [],
                "top_in": pick(ns[ns > 0].iloc[::-1].head(TOP_N)), "top_out": pick(ns[ns < 0].head(TOP_N)),
            }
        mret = wret.dropna()
        return {"start": str(rows[0]), "end": str(rows[-1]), "days": [str(d) for d in rows], "sessions": len(rows),
                "prev_start": str(prev[0]) if len(prev) else None, "prev_end": str(prev[-1]) if len(prev) else None,
                "market": {"to": _r(mkt, 1), "to_prev": _r(mkt_p, 1), "to_chg": _r(mkt / mkt_p - 1 if mkt_p and mkt_p > 0 else np.nan, 3),
                           "net": _r(net_all, 1), "net_pct": _r(net_all / mkt if mkt > 0 else np.nan, 3),
                           "daily_to": [_r(v, 1) for v in val.loc[rows].sum(axis=1).values],
                           "up": int((mret > 0).sum()), "down": int((mret < 0).sum())},
                "sectors": secs}

    w = list(weeks)
    out = {"week": window(w[-1:], w[-2:-1]),
           "w3": window(w[-WEEKS_LONG:], w[-2 * WEEKS_LONG:-WEEKS_LONG])}

    # Rotation map: net flow % and turnover share per sector for each of the last WEEKS_MAP weeks.
    mw = w[-WEEKS_MAP:]
    grid = {}
    for wk in mw:
        rows = wk_of.index[wk_of == wk]
        to, inn, out_ = by_sector(val, rows), by_sector(up_v, rows), by_sector(dn_v, rows)
        tot = to.sum()
        for sec in to.index:
            g = grid.setdefault(sec, {"net_pct": [], "share": []})
            g["net_pct"].append(_r((inn[sec] - out_[sec]) / to[sec], 3) if to[sec] > 0 else None)
            g["share"].append(_r(to[sec] / tot, 4) if tot > 0 else None)
    keep = set(out["w3"]["sectors"]) if out["w3"] else set(grid)
    out["map"] = {"weeks": [str(x.date()) for x in mw], "sectors": {k: v for k, v in grid.items() if k in keep}}
    out["alerts"] = alerts(val, up_v, dn_v, sector, wk_of, keep)
    out["breakouts"] = breakouts(m, syms, sector, val, keep)
    out["headline"] = headline(out)
    return out


SURGE_X, SURGE_NET = 1.8, 0.15     # turnover per session vs its own last-8-week average, and net % of turnover


def alerts(val, up_v, dn_v, sector, wk_of, keep):
    """Week-by-week sector ranking (net money per session, so a part week compares fairly) and the changes
    worth shouting about: a sudden surge, a new name in the top 3, one that dropped out, a leader that is fading.
    Backtest (Feb 2025 - Dec 2026, weekly): all of these lift prices in the same week, none reliably after;
    the bottom 3 lagged the market by 0.3% the next week and 0.9% over 4 weeks."""
    g = lambda df: df.groupby(wk_of.values).sum().T.groupby(sector).sum().T
    U, D, V = g(up_v), g(dn_v), g(val)
    ns = pd.Series(1, index=wk_of.index).groupby(wk_of.values).sum()
    V, U, D = V[[c for c in V.columns if c in keep]], U[[c for c in U.columns if c in keep]], D[[c for c in D.columns if c in keep]]
    netps = (U - D).div(ns, axis=0)
    vps = V.div(ns, axis=0)
    netp = (U - D) / V.where(V > 0)
    rank = netps.rank(axis=1, ascending=False, method="first")
    avg = vps.rolling(8, min_periods=4).mean().shift(1)
    w, p = rank.index[-1], rank.index[-2]
    now, prev = rank.loc[w], rank.loc[p]
    top3, ptop3 = list(now.sort_values().index[:3]), list(prev.sort_values().index[:3])
    sectors = {}
    for s in rank.columns:
        r = rank[s]
        streak1 = 0
        for v in r.iloc[::-1]:
            if v == 1: streak1 += 1
            else: break
        streak3 = 0
        for v in r.iloc[::-1]:
            if v <= 3: streak3 += 1
            else: break
        x = vps.at[w, s] / avg.at[w, s] if avg.at[w, s] > 0 else np.nan
        chg = netps.at[w, s] / netps.at[p, s] - 1 if netps.at[p, s] > 0 else np.nan
        sectors[s] = {"rank": int(now[s]), "prev": int(prev[s]), "trail": [int(v) for v in r.iloc[-6:]],
                      "streak1": streak1, "streak3": streak3, "surge_x": _r(x, 2),
                      "net_ps": _r(netps.at[w, s], 1), "net_ps_prev": _r(netps.at[p, s], 1), "net_ps_chg": _r(chg, 3),
                      "trail_net": [_r(v, 1) for v in netps[s].iloc[-6:]]}
    out = []
    for s, a in sectors.items():
        np_ = netp.at[w, s]
        if a["surge_x"] and a["surge_x"] >= SURGE_X and np_ >= SURGE_NET:
            out.append({"kind": "surge", "sector": s, "x": a["surge_x"], "net_pct": _r(np_, 3), "rank": a["rank"], "prev": a["prev"]})
        elif a["rank"] <= 5 and a["prev"] - a["rank"] >= 5:
            out.append({"kind": "jump", "sector": s, "rank": a["rank"], "prev": a["prev"], "net_pct": _r(np_, 3)})
    for s in top3:
        if s not in ptop3:
            out.append({"kind": "new_top3", "sector": s, "rank": sectors[s]["rank"], "prev": sectors[s]["prev"]})
    for s in ptop3:
        if s not in top3:
            out.append({"kind": "left_top3", "sector": s, "rank": sectors[s]["rank"], "prev": sectors[s]["prev"]})
    for s in top3:
        a = sectors[s]
        if a["streak3"] >= 2 and a["net_ps_chg"] is not None and a["net_ps_chg"] <= -0.25:
            out.append({"kind": "fading", "sector": s, "rank": a["rank"], "streak1": a["streak1"], "streak3": a["streak3"], "chg": a["net_ps_chg"]})
    order = {"surge": 0, "new_top3": 1, "jump": 2, "fading": 3, "left_top3": 4}
    out.sort(key=lambda e: (order[e["kind"]], e.get("rank", 99)))
    surges = [e for e in out if e["kind"] == "surge"]
    out = [e for e in out if e["kind"] != "surge" or e in sorted(surges, key=lambda e: -e["x"])[:4]]
    return {"week": str(w.date()), "prev_week": str(p.date()), "sessions": int(ns[w]), "top3": top3, "prev_top3": ptop3,
            "weeks": [str(x.date()) for x in rank.index[-6:]], "sectors": sectors, "items": out}


def headline(f):
    """One sentence for the top of the panel: where money went this week and over 3 weeks."""
    def names(win, sign):
        if not win:
            return []
        s = sorted(win["sectors"].items(), key=lambda kv: kv[1]["net"] * sign, reverse=True)
        return [k for k, v in s if v["net"] * sign > 0 and abs(v["net_pct"]) >= 0.08][:3]
    wk, w3 = f["week"], f["w3"]
    parts = []
    if wk:
        i, o = names(wk, 1), names(wk, -1)
        parts.append("This week money is moving " + (f"into {', '.join(i)}" if i else "into no sector clearly")
                     + (f" and out of {', '.join(o)}" if o else "") + ".")
    if w3:
        i, o = names(w3, 1), names(w3, -1)
        parts.append(f"Over {WEEKS_LONG} weeks: " + (f"in {', '.join(i)}" if i else "no clear inflow")
                     + (f"; out {', '.join(o)}" if o else "") + ".")
    return " ".join(parts)


BO_DAY, BO_DAY_X = 0.025, 2.0      # one session: sector beats the market by 2.5%+ on 2x+ its usual turnover
BO_2DAY, BO_2DAY_X = 0.04, 1.5     # or two sessions: 4%+ ahead on 1.5x+ turnover
BO_RECENT = 5                      # sessions an alert stays listed
LEADERS = 5


def breakouts(m, syms, sector, val, keep):
    """Daily sector breakout: a sector's shares jump together on heavy turnover. Checked after every close, so a
    surge on Sunday shows on Sunday evening. Backtest (Dec 2024 - Nov 2026, buying at the next close, vs the average
    share): the sector gained +0.9% to +2.1% more over 2-4 weeks on average, but ~60% of breakouts faded and the
    typical share lagged; the shares already up most (leaders) gained +2.8% to +5.3% over 4 weeks."""
    c = m.close[syms]
    ret = c.pct_change(fill_method=None).clip(-0.5, 0.5)
    live = val.rolling(20).mean() > 0.3
    lr = ret.where(live.shift(1, fill_value=False))
    rel = lr.T.groupby(sector).mean().T.sub(lr.mean(axis=1), axis=0)
    V = val.T.groupby(sector).sum().T
    avg = V.rolling(40, min_periods=30).mean().shift(1)
    x1, x2 = V / avg, V.rolling(2).sum() / (2 * avg.shift(1))
    r2 = rel.rolling(2).sum()
    nlive = live.T.groupby(sector).sum().T
    fire = ((rel >= BO_DAY) & (x1 >= BO_DAY_X)) | ((r2 >= BO_2DAY) & (x2 >= BO_2DAY_X))
    fire = fire & (nlive >= 3)
    fire = fire[[k for k in fire.columns if k in keep]]
    dates, n = m.dates, len(m.dates)
    items = []
    for i in range(n - BO_RECENT, n):
        for s in fire.columns[fire.iloc[i].values]:
            if any(e["sector"] == s for e in items):
                continue                                   # keep the first day of a run
            members = [k for k in sector.index[sector == s] if live.iloc[i][k]]
            r5 = (c.iloc[i][members] / c.iloc[max(i - 5, 0)][members] - 1).dropna().sort_values(ascending=False)
            since = (c.iloc[-1][members] / c.iloc[i][members] - 1)
            mk = (c.iloc[-1] / c.iloc[i] - 1).where(live.iloc[i]).mean()
            items.append({
                "sector": s, "date": str(dates[i]), "ago": n - 1 - i,
                "rel_day": _r(rel.iloc[i][s], 4), "rel_2day": _r(r2.iloc[i][s], 4),
                "x": _r(x1.iloc[i][s], 2), "x2": _r(x2.iloc[i][s], 2),
                "up": int((ret.iloc[i][members] > 0).sum()), "n": len(members),
                "since": _r(since.mean() - mk, 4) if i < n - 1 else None,
                "leaders": [{"sym": k, "r5": _r(v, 4), "day": _r(ret.iloc[i][k], 4), "since": _r(since[k], 4) if i < n - 1 else None,
                             "to": _r(val.iloc[i][k], 2)} for k, v in (r5[r5 > 0].head(LEADERS) if (r5 > 0).any() else r5.head(2)).items()],
            })
    items.sort(key=lambda e: (e["ago"], -(e["rel_day"] or 0)))
    return {"asof": str(dates[-1]), "items": items,
            "rule": {"day": BO_DAY, "day_x": BO_DAY_X, "two_day": BO_2DAY, "two_day_x": BO_2DAY_X, "recent": BO_RECENT}}
