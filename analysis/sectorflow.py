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
    out["headline"] = headline(out)
    return out


# ---- sector money warnings (rank Buys lower: analyze.SECTOR_PENALTY; not a model input)
OUT_NET = -0.08                 # weak sector: net flow at or below -8% of turnover this week (5 sessions) ...
SHORT, LONG = 5, 15             # ... and no better than zero over 15 sessions, lagging the average share over both
RUN_NET, RUN_REL = 0.08, 0.03   # run-up the day before the exit: 15-session net flow +8%+ of turnover, 3%+ ahead of the average share
CROWD_X, CROWD_BASE = 1.3, 60   # ... and crowded: its 5-session share of market turnover 1.3x+ its 60-session norm
EXIT_NET = -0.30                # exit day: net flow -30% of the day's turnover or worse, and the sector falls
EXIT_KEEP = 3                   # an exit counts for this many sessions
EXIT_MIN = 10                   # exits are read only for sectors with this many shares
WARN_TEXT = {1: "weak", 2: "exit"}


def warnings(m):
    """
    Money leaving a share's sector, known on the day, as a dates x symbols table: 0 nothing, 1 weak sector,
    2 money leaving after a crowded run-up (wins over 1).
    - Weak: the rest of the sector (without the share itself, so one big name can't flag itself) is losing
      money this week and not gaining over 3 weeks, and lags the average share over both.
    - Exit: money had poured in for 3 weeks, the sector beat the market and took an unusual share of all
      turnover, then a day came when it rushed out and the sector fell.
    """
    syms = m.info.index[m.info["is_equity"]]
    sector = m.info.loc[syms, "sector"]
    c = m.close[syms]
    ret = c.pct_change(fill_method=None)
    val = m.value[syms].where(m.traded[syms], 0.0).fillna(0.0)
    signed = val * np.sign(ret).fillna(0.0)

    def rest(x):                                                # sector total without the share itself
        return x.T.groupby(sector).transform("sum").T - x

    def reading(n):
        net = rest(signed.rolling(n).sum()) / rest(val.rolling(n).sum()).replace(0, np.nan)
        r = c / c.shift(n) - 1
        avg = rest(r.fillna(0.0)) / rest(r.notna().astype(float)).replace(0, np.nan)
        return net, avg.sub(r.mean(axis=1), axis=0)

    net_s, rel_s = reading(SHORT)
    net_l, rel_l = reading(LONG)
    weak = (net_s <= OUT_NET) & (rel_s < 0) & (net_l <= 0) & (rel_l < 0)

    to, net = val.T.groupby(sector).sum().T, signed.T.groupby(sector).sum().T
    sret, mret = ret.T.groupby(sector).mean().T, ret.mean(axis=1)
    grow = lambda x: (1 + x.fillna(0.0)).rolling(LONG).apply(np.prod, raw=True)
    share = to.div(val.sum(axis=1), axis=0)
    runup = ((net.rolling(LONG).sum() / to.rolling(LONG).sum() >= RUN_NET)
             & (grow(sret).sub(grow(mret), axis=0) >= RUN_REL)
             & (share.rolling(SHORT).mean() / share.rolling(CROWD_BASE).mean() >= CROWD_X))
    out_day = runup.shift(1, fill_value=False) & (net / to <= EXIT_NET) & (sret < 0)
    small = sector.value_counts()
    out_day[[s for s in out_day if small[s] < EXIT_MIN or s in ("Unknown", "Mutual Funds")]] = False
    recent = out_day.astype(float).rolling(EXIT_KEEP, min_periods=1).max() > 0

    out = pd.DataFrame(0, index=c.index, columns=m.symbols)
    out[syms] = weak.astype(int).values
    for s in syms:
        if sector[s] == "Unknown":
            out[s] = 0
        else:
            out[s] = out[s].mask(recent[sector[s]], 2)
    return out


SURGE_X, SURGE_NET = 2.0, 0.30     # one session: turnover vs the sector's own last-40-session average, and net % of turnover
SURGE_MAX = 20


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
        if a["rank"] <= 5 and a["prev"] - a["rank"] >= 5:
            out.append({"kind": "jump", "sector": s, "rank": a["rank"], "prev": a["prev"], "net_pct": _r(netp.at[w, s], 3)})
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
    out = daily_surges(val, up_v, dn_v, sector, wk_of, keep, rank) + out
    return {"asof": str(wk_of.index[-1]), "week": str(w.date()), "prev_week": str(p.date()), "sessions": int(ns[w]), "top3": top3, "prev_top3": ptop3,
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



def daily_surges(val, up_v, dn_v, sector, wk_of, keep, rank):
    """Sudden surge, checked after every session of the current week: a sector's turnover that day is SURGE_X+ its
    own average of the previous 40 sessions with SURGE_NET+ of it on up-closing shares. Newest first, one per sector.
    Backtest (Dec 2024 - Nov 2026): the sector beat the market by ~1.5% on the surge day itself, ~0 afterwards."""
    cols = [c for c in sorted(set(sector)) if c in keep]
    V = val.T.groupby(sector).sum().T[cols]
    net = (up_v.T.groupby(sector).sum().T - dn_v.T.groupby(sector).sum().T)[cols]
    avg = V.rolling(40, min_periods=30).mean().shift(1)
    x, npct = V / avg, net / V.where(V > 0)
    days = wk_of.index[wk_of == wk_of.iloc[-1]]
    out, seen = [], set()
    for d in reversed(days):
        for s in x.columns:
            if s in seen or not (x.at[d, s] >= SURGE_X and npct.at[d, s] >= SURGE_NET):
                continue
            seen.add(s)
            out.append({"kind": "surge", "sector": s, "date": str(d), "x": _r(x.at[d, s], 2), "net_pct": _r(npct.at[d, s], 3),
                        "net": _r(net.at[d, s], 1), "rank": int(rank.iloc[-1][s]) if s in rank.columns else None})
    out.sort(key=lambda e: (e["date"], e["x"] or 0), reverse=True)
    return out[:SURGE_MAX]
