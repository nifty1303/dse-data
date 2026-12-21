"""
Bottom picks: beaten-down shares sitting at the bottom of their own 2-year range that haven't moved
yet, ranked by a bottom score, for a hold of up to 3 months. And a Top 1 / 3 / 5 / 10 portfolio that
buys them every day.

A share is on a day's bottom list when, using only what was known that day:
  - its close is in the bottom 35% of its 2-year range (lowest to highest close of the last
    500 sessions, at least 250 sessions of history), and it is up less than 10% over 20 sessions,
  - it trades: average turnover of Tk 0.5 mn+ a day over 20 sessions, price Tk 3 to 25, not a fund or bond,
  - it is really beaten down: 10%+ under its 200-session average, down 5%+ over 60 sessions, cheap on
    book (price at most 0.8x book value), not overheated (14-day RSI at most 60),
  - bottom score 3+, free float not very small, and the site's model doesn't call it a Sell,
  - it is sitting at the bottom, not still falling: no new 60-session closing low in the last 10
    sessions, its 10-day average not falling, and its recent low holding (the last 10 sessions' low no
    more than 2% under the low of the 30 sessions before).

Bottom score (+1 each): bounced 20%+ within 60 sessions at least twice before (a swing low: lowest
close within 20 sessions either side, counted only once both are known); a big habit (4+ such
bounces, or 28%+ on average); volume dried up (20-session turnover at most half its 120-session
norm); volume waking (5-session turnover 1.3x+ its 20-session average); price still quiet (up less
than 3% over 5 sessions); cheap (price at most 0.8x book value per share).
(-1 each): very small free float (bottom 30% of shares by paid-up held by the public); dear (price
2x+ book value). Book value per share = (paid-up + reserves) / shares from the latest weekly snapshot.

Rank: score, minus 1 for Z category, non-Z first on a tie, then the lower price, then the site's lead.
Top 20 kept. The list always has at least 3: on days with fewer strict picks it is filled with backup
picks: shares in the bottom 35% of their range, up less than 10% over 20 sessions, sitting at the
bottom, score 2+, free float not very small, not a model Sell, ranked by how well they match the strict
traits (average percentile of lower price, further under the 200-session average, cheaper on book,
higher score, lower RSI, bigger 1-year fall). Strict + backup top 3 (same study): +8.2 / +8.1 / +3.3 /
+0.6% per pick, 24 / 20 / 41 / 53% still under +1% after 2 months; weaker than strict picks alone but
better than the site's top Buys in 3 of the 4 periods.

Why (study of every share and day, Nov 2025 to Oct 2026, 40 sessions after buying, same plan for
both): the site's top 10 Buys made +4.9 / +9.3 / -0.5 / -2.0% per pick in the four periods and 38 /
19 / 58 / 72% of them were still under +1% after 2 months. The old bottom list did better on
average but still got stuck a lot. What separated the bottom shares that came back from those that
stayed down: low share price (Tk 25 or less: 27-31% stuck vs 45-53% above Tk 40), far under the
200-session average, cheap on book, a higher score, not overheated, and the model not calling it a
Sell (86% of those stayed down). With these rules the top 10 made +10.5 / +10.1 / +14.3 / +4.5% and
16 / 18 / 4 / 30% were still under +1% after 2 months. Picked on the same data, so expect less; on
some days nothing qualifies.

3-month plan: target +15% (a second level at +25% is shown), no stop-loss, sell by 3 months after buying.
The portfolio buys strict picks only (no backups); on days with fewer strict picks than the set's size the
rest stays in cash. Study (buy days Nov 2025 - Sep 2026, 60 sessions, Top 3 at 40/30/30): strict picks
reached +15% within 3 months 80% of the time and 9% were still under +1% after 3 months (avg -3%); with
backups 62% / 26%; the general Top 3 56% / 28%. Strict picks existed on about half the days. In-sample.

Portfolio: each day Tk 1,00,000 goes into the top 1 / 3 / 5 / 10 of the list at the day's close
(as the Portfolio page: Tk 40k/30k/30k for Top 3, equal otherwise), whole shares. Each lot follows
the plan: sold at +15% the first day the high reaches it (from the 3rd session; a share bought can't
be sold sooner), otherwise at the close on its sell-by date if that is at least 1% up; if not, it is
held (never sold at a loss) until a close at least 1% up or the +15% target. A buying day joins once it is a month
old; lots still running are valued at the latest close and marked open. Prices are the bonus / dividend corrected series; commission not counted.
"""

import re

import numpy as np
import pandas as pd

from analysis import portfolio

RANGE_DAYS, RANGE_MIN = 500, 250   # 2-year range
BOTTOM = 0.35                      # bottom 35% of the range
MAX_R20 = 0.10                     # not moved yet: up less than 10% over 20 sessions
SWING = 20                         # swing low: lowest close within 20 sessions either side
REBOUND, REBOUND_DAYS = 0.20, 60   # a bounce: +20% within 60 sessions
MIN_TURNOVER = 0.5                 # Tk mn a day, 20-session average
MIN_PRICE, MAX_PRICE = 3.0, 25.0     # low-priced shares came back far more often
DRY, WAKE, QUIET = 0.5, 1.3, 0.03
BIG_REBOUNDS, BIG_AVG = 4, 0.28
CHEAP, DEAR = 0.8, 2.0
TINY_FLOAT_Q = 0.30
# Sitting at the bottom, not a falling knife: no new 60-session closing low in the last 10 sessions,
# the 10-day average not falling (at most -1% over 5 sessions), and the last 10 sessions' low at most
# 2% under the low of the 30 sessions before.
NO_NEW_LOW, LOW_WINDOW, MA_SLOPE, LOW_SLACK = 10, 60, -0.01, 0.02
# Avoid picks that get stuck at a loss (see the docstring): beaten down (down 5%+ over 60 sessions,
# 10%+ under the 200-session average), cheap on book, not overheated, score 3+, not a very small free
# float, not a model Sell.
MAX_R60, MAX_MA200, MAX_RSI, MIN_SCORE = -0.05, -0.10, 60, 3
TARGET, TARGET2 = 0.15, 0.25
MIN_EXIT = 0.01                    # after 3 months, sell only at a close at least 1% up; never at a loss
HOLD_MONTHS = 3
FIRST_SELL = 3                     # first session a lot can be sold
MIN_AGE_MONTHS = 1                 # a buying day joins the portfolio once it is a month old
TOP = 20
MIN_LIST, BACKUP_SCORE = 3, 2           # at least 3 picks a day; backups need score 2+
BACKFILL_MONTHS = 6
LIVE_FROM = "2026-12-20"
SETS = portfolio.SETS
# Quality bottom list: real dividend payers near the bottom of their range, shown beside the strict picks.
# Same base as the bottom list (bottom 35% of the 2-year range, up less than 10% over 20 sessions, Tk 0.5 mn+
# turnover, price Tk 3+, sitting at the bottom, free float not very small, not a model Sell, RSI at most 60)
# plus: a cash dividend of 5%+ in at least 2 of the 3 years before this year, positive reserves, price at most
# 1.5x book value and under its 200-session average. No price cap and no minimum score. Ranked by score, then
# cheaper on book. Study (buy days Nov 2025 - Sep 2026, top 3 a day, 60 sessions, rules set before the test):
# ~6 shares a day, +15% reached within 3 months 65% of the time, 29% under +1% after 3 months, 10% down 10%+
# (all liquid bottom-ish shares: 63% / 38% / 17%; strict picks 90% / 7% / 0%, but those rules were picked on the
# same data and exist only some days). Jun-Sep 2026 (falling market): 31% / 72%.
Q_DIV, Q_DIV_YEARS, Q_MAX_PB, Q_MAX_MA200, Q_TOP = 5.0, 2, 1.5, 0.0, 10
SIGNS = [("habit", "2+ past bounces"), ("big_habit", "big bounce habit"), ("dry", "volume dried up"),
         ("wake", "volume waking"), ("quiet", "price still quiet"), ("cheap", "cheap on book"),
         ("tiny_float", "very small free float"), ("dear", "dear on book")]


def rebounds(C):
    """Bounces known by each day: count and average size (the rise seen by the day it is known)."""
    arr, n = C.values, len(C)
    swing = (C == C.rolling(2 * SWING + 1, center=True, min_periods=2 * SWING + 1).min()).values
    known, size = np.zeros(arr.shape), np.zeros(arr.shape)
    for j in range(arr.shape[1]):
        c = arr[:, j]
        for i in np.where(swing[:, j])[0]:
            seg = c[i + 1:min(i + 1 + REBOUND_DAYS, n)]
            hit = np.where(seg >= c[i] * (1 + REBOUND))[0]
            if len(hit):
                k = max(i + SWING, i + 1 + hit[0])
                if k < n:
                    known[k, j] += 1
                    size[k, j] += np.nanmax(seg[:k - i]) / c[i] - 1
    nreb = pd.DataFrame(known, index=C.index, columns=C.columns).cumsum()
    avg = pd.DataFrame(size, index=C.index, columns=C.columns).cumsum() / nreb.where(nreb > 0)
    return nreb, avg


def features(m, shares):
    """Date x symbol tables for the bottom test and every sign of the score."""
    info = m.info.reindex(shares)
    C, V = m.close[shares], m.value[shares]
    lo = C.rolling(RANGE_DAYS, min_periods=RANGE_MIN).min()
    hi = C.rolling(RANGE_DAYS, min_periods=RANGE_MIN).max()
    nreb, avg_up = rebounds(C)
    v5, v20 = V.rolling(5).mean(), V.rolling(20, min_periods=10).mean()
    v120 = V.rolling(120, min_periods=60).mean()
    nav = (info["paid_up_capital_mn"] + info["reserve_mn"]) / (info["outstanding_shares"] / 1e6)
    pb = m.raw_close[shares] / nav.where(nav > 0)
    float_mn = info["paid_up_capital_mn"] * info["public_pct"] / 100
    tiny = float_mn <= float_mn.quantile(TINY_FLOAT_Q)
    S = {
        "habit": nreb >= 2,
        "big_habit": (nreb >= BIG_REBOUNDS) | (avg_up >= BIG_AVG),
        "dry": (v20 / v120) <= DRY,
        "wake": (v5 / v20) >= WAKE,
        "quiet": (C / C.shift(5) - 1) < QUIET,
        "cheap": pb <= CHEAP,
        "tiny_float": pd.DataFrame(np.repeat(tiny.values[None, :], len(C), 0), index=C.index, columns=shares),
        "dear": pb >= DEAR,
    }
    score = sum(S[k].fillna(False).astype(int) for k in ("habit", "big_habit", "dry", "wake", "quiet", "cheap")) \
        - S["tiny_float"].fillna(False).astype(int) - S["dear"].fillna(False).astype(int)
    L = m.low[shares]
    low_age = C.rolling(LOW_WINDOW).apply(lambda a: LOW_WINDOW - 1 - np.argmin(a), raw=True)
    ma10 = C.rolling(10).mean()
    held_low = L.rolling(10).min() >= L.shift(10).rolling(30).min() * (1 - LOW_SLACK)
    stable = (low_age >= NO_NEW_LOW) & (ma10 / ma10.shift(5) - 1 >= MA_SLOPE) & held_low
    ma200 = C.rolling(200, min_periods=120).mean()
    d = C.diff()
    rsi = 100 - 100 / (1 + d.clip(lower=0).rolling(14).mean() / (-d.clip(upper=0)).rolling(14).mean())
    return {"ma200_gap": C / ma200 - 1, "rsi": rsi, "r250": C / C.shift(250) - 1, "stable": stable, "low_age": low_age, "r60": C / C.shift(60) - 1, "pos": (C - lo) / (hi - lo), "r20": C / C.shift(20) - 1, "turnover": v20, "lo": lo, "hi": hi,
            "nreb": nreb, "avg_up": avg_up, "pb": pb, "dry_ratio": v20 / v120, "wake_ratio": v5 / v20,
            "r5": C / C.shift(5) - 1, "signs": S, "score": score}


def day_tags(sig, recon):
    """{date: DataFrame(symbol -> verdict, lead)}: saved tags, walk-forward tags before them."""
    sig = sig[sig["horizon"] == "short"]
    saved = {str(d): g.set_index("symbol").assign(lead=lambda x: x["buy"] - x["sell"])[["verdict", "lead"]]
             for d, g in sig.groupby("date")}
    first = min(saved) if saved else "9999"
    out = {str(d): pd.DataFrame({"verdict": t["verdict"], "lead": t["buy"] - t["sell"]})
           for d, t in (recon or {}).items() if str(d) < first}
    out.update(saved)
    return out, first


def day_list(F, dt, tag, m, shares, zcat):
    """The day's whole bottom list, ranked: strict picks, then backups up to MIN_LIST."""
    q = pd.DataFrame({"pos": F["pos"].loc[dt], "r20": F["r20"].loc[dt], "turnover": F["turnover"].loc[dt],
                      "score": F["score"].loc[dt], "price": m.raw_close.loc[dt, shares],
                      "pb": F["pb"].loc[dt], "ma200_gap": F["ma200_gap"].loc[dt], "rsi": F["rsi"].loc[dt], "r250": F["r250"].loc[dt],
                      "stable": F["stable"].loc[dt].fillna(False).astype(bool),
                      "tiny": F["signs"]["tiny_float"].loc[dt].fillna(False).astype(bool),
                      "safe": (F["signs"]["cheap"].loc[dt].fillna(False)
                               & (F["r60"].loc[dt] <= MAX_R60) & (F["ma200_gap"].loc[dt] <= MAX_MA200)
                               & (F["rsi"].loc[dt] <= MAX_RSI)).astype(bool)})
    t = tag if tag is not None else pd.DataFrame(columns=["verdict", "lead"])
    q = q.assign(verdict=t["verdict"].reindex(q.index).fillna("–"), lead=t["lead"].reindex(q.index))
    q = q[(q["pos"] <= BOTTOM) & (q["r20"] < MAX_R20) & (q["turnover"] >= MIN_TURNOVER) & (q["price"] >= MIN_PRICE)
          & m.traded.loc[dt, shares] & q["stable"] & ~q["tiny"] & (q["verdict"] != "Sell") & (q["score"] >= BACKUP_SCORE)]
    if q.empty:
        return q
    q["z"] = zcat.reindex(q.index).astype(int)
    q["rank_score"] = q["score"] - q["z"]
    q["backup"] = ~(q["safe"] & (q["score"] >= MIN_SCORE) & (q["price"] <= MAX_PRICE))
    main = q[~q["backup"]].sort_values(["rank_score", "z", "price", "lead"], ascending=[False, True, True, False], na_position="last", kind="stable")
    b = q[q["backup"]]
    parts = [-b["price"], -b["ma200_gap"].fillna(0), -b["pb"].fillna(9), b["score"], -b["rsi"].fillna(100), -b["r250"].fillna(0)]
    b = b.assign(qual=sum(x.rank(pct=True) for x in parts) / len(parts)).sort_values("qual", ascending=False, kind="stable")
    q = pd.concat([main, b.head(max(0, MIN_LIST - len(main))).drop(columns="qual")])
    q["brank"] = np.arange(1, len(q) + 1)
    return q


def dividends(text):
    """{year: cash dividend %} from the fundamentals text, e.g. "10% 2025, 7.5% 2024"."""
    out = {}
    for pct, yr in re.findall(r"([\d.]+)%\s*,?\s*(20\d\d)", str(text)):
        out[int(yr)] = out.get(int(yr), 0.0) + float(pct)
    return out


def quality_list(F, dt, tag, m):
    """The day's Quality bottom list (see Q_* above), ranked by score, then cheaper on book."""
    shares = F["pos"].columns
    info = m.info.reindex(shares)
    q = pd.DataFrame({k: F[k].loc[dt] for k in ("pos", "r20", "turnover", "score", "pb", "ma200_gap", "rsi")})
    q["price"] = m.raw_close.loc[dt, shares]
    t = tag if tag is not None else pd.DataFrame(columns=["verdict", "lead"])
    q["verdict"] = t["verdict"].reindex(q.index).fillna("–")
    ok = (m.traded.loc[dt, shares] & F["stable"].loc[dt].fillna(False).astype(bool)
          & ~F["signs"]["tiny_float"].loc[dt].fillna(False).astype(bool) & (q["verdict"] != "Sell")
          & (q["pos"] <= BOTTOM) & (q["r20"] < MAX_R20) & (q["turnover"] >= MIN_TURNOVER) & (q["price"] >= MIN_PRICE)
          & (q["pb"] <= Q_MAX_PB) & (q["ma200_gap"] <= Q_MAX_MA200) & (q["rsi"] <= MAX_RSI) & (info["reserve_mn"] > 0))
    q = q[ok.fillna(False)]
    yr = pd.Timestamp(dt).year
    dv = {s: dividends(info.at[s, "cash_dividend"]) if "cash_dividend" in info else {} for s in q.index}
    q["divs"] = [[dv[s].get(y, 0.0) for y in (yr - 1, yr - 2, yr - 3)] for s in q.index]
    q = q[[sum(x >= Q_DIV for x in d) >= Q_DIV_YEARS for d in q["divs"]]] if len(q) else q
    q["z"] = info["market_category"].reindex(q.index).eq("Z")
    q = q.sort_values(["score", "pb"], ascending=[False, True], kind="stable")
    q["qrank"] = np.arange(1, len(q) + 1)
    return q


def sell_by(d):
    return (pd.Timestamp(d) + pd.Timedelta(days=1) + pd.DateOffset(months=HOLD_MONTHS)).strftime("%Y-%m-%d")


def build(sig, m, recon=None, sector=None, non_equity=()):
    """Every day's top 20 (last BACKFILL_MONTHS months) as rows, today's list, and the features."""
    shares = m.info.index[m.info["is_equity"] & ~m.info["is_fund"]]
    if sector is not None:
        shares = shares[~sector.reindex(shares).isin(list(non_equity))]
    F = features(m, shares)
    zcat = m.info["market_category"].reindex(shares).eq("Z")
    tags, first_saved = day_tags(sig, recon)
    start = (pd.Timestamp(m.dates[-1]) - pd.DateOffset(months=BACKFILL_MONTHS)).strftime("%Y-%m-%d")
    rows, today = [], pd.DataFrame()
    for i, dt in enumerate(m.dates):
        d = str(dt)
        if d < start:
            continue
        q = day_list(F, dt, tags.get(d), m, shares, zcat)
        if i == len(m.dates) - 1:
            today = q
        src = "reconstructed" if d < first_saved else "live" if d >= LIVE_FROM else "backfilled"
        for s, r in q.head(TOP).iterrows():
            rows.append({"date": d, "source": src, "rank": int(r["brank"]), "symbol": s, "verdict": r["verdict"],
                         "price": float(r["price"]), "score": int(r["score"]), "rank_score": int(r["rank_score"]),
                         "z": bool(r["z"]), "backup": bool(r["backup"]), "sell_by": sell_by(d)})
    return pd.DataFrame(rows), today, F


def build_quality(sig, m, recon, F):
    """Every day's Quality bottom list (last BACKFILL_MONTHS months) as rows, for its own portfolio."""
    tags, first_saved = day_tags(sig, recon)
    start = (pd.Timestamp(m.dates[-1]) - pd.DateOffset(months=BACKFILL_MONTHS)).strftime("%Y-%m-%d")
    rows = []
    for dt in m.dates:
        d = str(dt)
        if d < start:
            continue
        src = "reconstructed" if d < first_saved else "live" if d >= LIVE_FROM else "backfilled"
        for s, r in quality_list(F, dt, tags.get(d), m).head(Q_TOP).iterrows():
            rows.append({"date": d, "source": src, "rank": int(r["qrank"]), "symbol": s, "verdict": r["verdict"],
                         "price": float(r["price"]), "score": int(r["score"]), "z": bool(r["z"]), "sell_by": sell_by(d)})
    return pd.DataFrame(rows)


def quality_summary(qpicks, qlots, m):
    """Site data for the Quality bottom portfolio: the same sets and plan as the strict one."""
    sets = {}
    for k, a in SETS.items():
        L = qlots[qlots["set"] == k].drop(columns="set") if len(qlots) else pd.DataFrame()
        sm = portfolio.summary(L, m, a)
        if len(L):
            sm["totals"]["targets"] = int((L["exit"] == "target").sum())
            sm["totals"]["closed_days"] = int(L.loc[L["status"] == "closed", "date"].nunique())
        sets[k] = sm
    src = qpicks.groupby("source")["date"].nunique().to_dict() if len(qpicks) else {}
    return {"asof": str(m.dates[-1]), "plan": "3month", "list_kind": "quality",
            "source_days": {k: int(src.get(k, 0)) for k in ("reconstructed", "backfilled", "live")},
            "first": str(qpicks["date"].min()) if len(qpicks) else None, "sets": sets}


def lots(picks, m):
    """Every set's lots under the 3-month plan, strict picks only (backups are not bought), in the Portfolio page's columns."""
    if len(picks) and "backup" in picks:
        picks = picks[~picks["backup"].astype(bool)]
    if picks.empty:
        return pd.DataFrame()
    last = str(m.dates[-1])
    min_age = (pd.Timestamp(last) - pd.DateOffset(months=MIN_AGE_MONTHS)).strftime("%Y-%m-%d")
    pos = {str(d): i for i, d in enumerate(m.dates)}
    out = []
    for k, amounts in SETS.items():
        for r in picks[picks["rank"].isin(amounts)].itertuples():
            i = pos[r.date]
            amt = amounts[int(r.rank)]
            qty = int(amt // r.price)
            base = m.close.at[m.dates[i], r.symbol]
            if qty == 0 or not (np.isfinite(base) and base > 0) or r.date > min_age:   # bought less than a month ago
                continue
            after = list(m.dates[i + FIRST_SELL:])
            fut = [x for x in after if str(x) <= r.sell_by]
            first_due = next((str(d) for d in after if str(d) >= r.sell_by), None)   # first session after 3 months
            ret, sdate, exit_ = None, None, None
            for x in after:
                if m.high.at[x, r.symbol] >= base * (1 + TARGET):          # target, any time
                    ret, sdate, exit_ = TARGET, str(x), "target"
                    break
                if str(x) >= r.sell_by and m.close.at[x, r.symbol] >= base * (1 + MIN_EXIT):   # 3 months over and 1%+ up
                    ret, sdate = m.close.at[x, r.symbol] / base - 1, str(x)
                    exit_ = "3 months" if str(x) == first_due else "held-to-profit"
                    break
            if sdate is not None:
                status = "closed"
            else:                                                            # still held, valued at today's close
                ret, sdate, status = m.close.at[m.dates[-1], r.symbol] / base - 1, last, "open"
                exit_ = "held" if first_due is not None else "open"
            invested = qty * r.price
            sell = r.price * (1 + ret)
            out.append({"date": r.date, "rank": int(r.rank), "symbol": r.symbol, "verdict": r.verdict, "amount": amt, "qty": qty,
                        "buy_price": round(r.price, 2), "invested": round(invested, 2), "sell_by": r.sell_by, "status": status,
                        "exit": exit_,
                        "sessions": len(fut), "best_date": sdate, "sell_price": round(sell, 2),
                        "days_held": int((pd.Timestamp(sdate) - pd.Timestamp(r.date)).days),
                        "proceeds": round(qty * sell, 2), "profit": round(qty * sell - invested, 2), "ret": round(ret, 4), "set": k})
    return pd.DataFrame(out)


def _f(x, n=4):
    return None if x is None or pd.isna(x) or not np.isfinite(x) else round(float(x), n)


def summary(picks, today, lots_, m, sig, F):
    """Site data: today's top 20 with their score and 3-month plan, and the portfolio sets."""
    last = str(m.dates[-1])
    dt = m.dates[-1]
    rows = []
    for s, r in today.head(TOP).iterrows():
        k = m.raw_close.at[dt, s] / m.close.at[dt, s]
        rows.append({"rank": int(r["brank"]), "sym": s, "verdict": r["verdict"], "price": _f(r["price"], 2),
                     "score": int(r["score"]), "rank_score": int(r["rank_score"]), "z": bool(r["z"]), "backup": bool(r["backup"]),
                     "signs": [key for key, _ in SIGNS if bool(F["signs"][key].at[dt, s])],
                     "pos": _f(r["pos"]), "r20": _f(r["r20"]), "low_age": int(F["low_age"].at[dt, s]), "ma200_gap": _f(F["ma200_gap"].at[dt, s]), "rsi": _f(F["rsi"].at[dt, s], 1), "rebounds": int(F["nreb"].at[dt, s]),
                     "avg_up": _f(F["avg_up"].at[dt, s]), "pb": _f(F["pb"].at[dt, s], 2),
                     "dry_ratio": _f(F["dry_ratio"].at[dt, s], 2), "wake_ratio": _f(F["wake_ratio"].at[dt, s], 2),
                     "range_lo": _f(F["lo"].at[dt, s] * k, 2), "range_hi": _f(F["hi"].at[dt, s] * k, 2),
                     "target": _f(r["price"] * (1 + TARGET), 2), "target2": _f(r["price"] * (1 + TARGET2), 2),
                     "sell_by": sell_by(last)})
    sets = {}
    for k, a in SETS.items():
        L = lots_[lots_["set"] == k].drop(columns="set") if len(lots_) else pd.DataFrame()
        sm = portfolio.summary(L, m, a)
        if len(L):
            sm["totals"]["targets"] = int((L["exit"] == "target").sum())
            sm["totals"]["closed_days"] = int(L.loc[L["status"] == "closed", "date"].nunique())
        sets[k] = sm
    tg = sig[(sig["horizon"] == "short") & (sig["date"] == last)].set_index("symbol") if len(sig) else pd.DataFrame()
    tg = tg.assign(lead=tg["buy"] - tg["sell"])[["verdict", "lead"]] if len(tg) else None
    yr = pd.Timestamp(last).year
    qual = []
    for s, r in quality_list(F, dt, tg, m).head(Q_TOP).iterrows():
        k = m.raw_close.at[dt, s] / m.close.at[dt, s]
        qual.append({"rank": int(r["qrank"]), "sym": s, "verdict": r["verdict"], "price": _f(r["price"], 2), "score": int(r["score"]),
                     "z": bool(r["z"]), "pb": _f(r["pb"], 2), "pos": _f(r["pos"]), "ma200_gap": _f(r["ma200_gap"]), "rsi": _f(r["rsi"], 1),
                     "divs": [[yr - 1 - i, _f(x, 2)] for i, x in enumerate(r["divs"])],
                     "signs": [key for key, _ in SIGNS if bool(F["signs"][key].at[dt, s])],
                     "range_lo": _f(F["lo"].at[dt, s] * k, 2), "range_hi": _f(F["hi"].at[dt, s] * k, 2),
                     "target": _f(r["price"] * (1 + TARGET), 2), "target2": _f(r["price"] * (1 + TARGET2), 2), "sell_by": sell_by(last)})
    src = picks.groupby("source")["date"].nunique().to_dict() if len(picks) else {}
    return {"asof": last, "top": TOP, "list": rows, "signs": dict(SIGNS), "quality": qual,
            "quality_rules": {"div": Q_DIV, "div_years": Q_DIV_YEARS, "max_pb": Q_MAX_PB, "max_ma200": Q_MAX_MA200, "top": Q_TOP},
            "rules": {"cheap": CHEAP, "max_r60": MAX_R60, "max_ma200": MAX_MA200, "max_rsi": MAX_RSI, "min_score": MIN_SCORE, "min_list": MIN_LIST, "backup_score": BACKUP_SCORE, "max_price": MAX_PRICE, "no_new_low": NO_NEW_LOW, "low_window": LOW_WINDOW, "bottom": BOTTOM, "max_r20": MAX_R20, "range_days": RANGE_DAYS, "rebound": REBOUND,
                      "rebound_days": REBOUND_DAYS, "min_turnover": MIN_TURNOVER, "min_price": MIN_PRICE,
                      "target": TARGET, "target2": TARGET2, "hold_months": HOLD_MONTHS,
                      "backfill_months": BACKFILL_MONTHS, "live_from": LIVE_FROM, "min_age_months": MIN_AGE_MONTHS},
            "plan": "3month", "strict_only": True,
            "source_days": {k: int(src.get(k, 0)) for k in ("reconstructed", "backfilled", "live")},
            "first": str(picks["date"].min()) if len(picks) else None, "sets": sets}
