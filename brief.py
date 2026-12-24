"""
Morning brief: 3 buys, 3 bottom picks and 3 aggressive picks with buy / sell / stop, as text and an infographic.

    python analyze.py && python brief.py [out_dir] [morning | evening | weekly]
                                       # writes brief.json, brief.md, brief.html, email.html (and brief.png with Node + Playwright)

weekly adds the week's 5 biggest gainers and losers (close vs last week's close, adjusted for bonus shares and dividends;
company shares trading Tk 0.5 mn+ a day this week) and where the money went.

Fixed rules on the site's own data (site/data), so every morning is picked the same way. No sector-warned share
(sectorflow.warnings) is ever listed, and a list stays short when too few shares pass.
- Top buy: Buys in rank order; not Z, not high in the range without a breakout, not down 5%+ in a week, Tk 2 mn+ a day; one per sector.
- Bottom: Buys of the Quality bottom list, then the strict Bottom list (Buys first), then the rest of the quality list.
  Sell +15%; the stop is the 1-month plan's.
- Aggressive: Buys up 10%+ over 20 sessions, within 4% of the 20-day high, no limit-up day in 10 sessions, Tk 10 mn+ a day,
  biggest turnover first. Sell +10% within 10 sessions; the stop is the 1-month plan's.
"""
import json
import os
import subprocess
import sys

from analysis import prep

DATA = "site/data"
CHECKS = ["Check live prices. Skip a share 4–5% above its buy price, or already below its stop.",
          "You can’t sell for the first two sessions after buying."]


def pick(r, sell, note, tag=""):
    return {"sym": r["sym"], "sector": r["sector"], "buy": r["close"], "sell": round(r["close"] * (1 + sell), 2),
            "stop": round(r["close"] * (1 - r["s"]["stop_dist"]), 2), "note": note, "tag": tag}


def build(S, bottom, m):
    st = {r["sym"]: r for r in S["stocks"]}
    c = m.close
    last = c.iloc[-1]
    r5, r20 = last / c.iloc[-6] - 1, last / c.iloc[-21] - 1
    off_high = last / c.iloc[-20:].max() - 1
    limit_up = (c.pct_change(fill_method=None).iloc[-10:] >= 0.095).any()
    turnover = m.value.iloc[-20:].mean()
    ok = [r for r in sorted(st.values(), key=lambda r: r["s"]["rank"])
          if not r["s"]["sector_warn"] and r["sector"] not in ("Mutual Funds", "Unknown")]
    buys = [r for r in ok if r["s"]["verdict"] == "Buy"]

    top, secs = [], set()
    for r in buys:
        s, y = r["sym"], r["s"]
        if len(top) == 3:
            break
        if r["cat"] == "Z" or (y["high"] and not y["break"]) or r5[s] <= -0.05 or turnover[s] < 2 or r["sector"] in secs:
            continue
        res = r["res"]
        note = (f"Ceiling at {res['lo']:g}–{res['hi']:g}" if res and res["dist"] < y["target_dist"] else
                "High price, fresh breakout" if y["high"] else "No ceiling before the sell price")
        top.append(pick(r, y["target_dist"], f"{r['sector']}. {note}"))
        secs.add(r["sector"])
    used = {p["sym"] for p in top}

    q, b = [x["sym"] for x in bottom["quality"]], [x["sym"] for x in bottom["list"] if not x["backup"]]
    is_buy = lambda s: st[s]["s"]["verdict"] == "Buy"
    order = [s for s in q if is_buy(s)] + sorted(b, key=lambda s: not is_buy(s)) + q
    low = []
    for s in dict.fromkeys(order):
        if len(low) == 3 or s in used or st[s]["s"]["sector_warn"]:
            continue
        flags = (["Z category"] if st[s]["cat"] == "Z" else []) + (["thinly traded"] if turnover[s] < 5 else []) \
            + ([] if is_buy(s) else [f"tagged {st[s]['s']['verdict']}"])
        low.append(pick(st[s], 0.15, ", ".join(flags) + ". Keep it very small" if flags else
                        "Buy once it steadies" if r5[s] < 0 else "Pays dividends, cheap on book",
                        ", ".join(flags) or ("wait until it steadies" if r5[s] < 0 else "")))
    used |= {p["sym"] for p in low}

    hot = [r for r in buys if r["sym"] not in used and r20[r["sym"]] >= 0.10 and off_high[r["sym"]] >= -0.04
           and not limit_up[r["sym"]] and turnover[r["sym"]] >= 10]
    hot = sorted(hot, key=lambda r: -turnover[r["sym"]])[:3]
    fast = [pick(r, 0.10, f"Up {r20[r['sym']]:.0%} in a month" + (", high in its 2-year range" if r["s"]["high"] else "")) for r in hot]

    w3, week = S["flow"]["w3"], S["flow"]["week"]["sectors"]
    warned = {r["sector"]: r["s"]["sector_warn"] for r in st.values() if r["s"]["sector_warn"]}
    leaving = [s for s, w in warned.items() if w == "exit" and s in w3["sectors"]]
    rest = {s: v for s, v in week.items() if s in w3["sectors"] and s != "Mutual Funds"}
    if leaving:
        sec = max(leaving, key=lambda s: w3["sectors"][s]["to"])
        verb = "leaves"
    else:
        sec = max(rest, key=lambda s: abs(rest[s]["net"]))
        verb = "moves into" if rest[sec]["net"] > 0 else "leaves"
    days = [[d[8:].lstrip("0"), round(v / 10)] for d, v in list(zip(w3["days"], w3["sectors"][sec]["daily"]))[-8:]]
    chg = [r["chg"] for r in st.values() if r["chg"] is not None]
    n = len(top) + len(low) + len(fast)
    checks = list(CHECKS)
    if warned:
        checks.append("Sector warnings, left out of these picks: " + ", ".join(sorted(warned, key=lambda s: -w3["sectors"].get(s, {"to": 0})["to"])[:4]) + ".")
    checks.append("Keep positions small, and don’t load up on one sector.")
    return {"asof": S["asof"], "title": f"{n} DSE picks as money {verb} {sec}",
            "sub": [f"Prices in Tk, {S['asof']} close.", f"Market mood {S['mood']['score']}/100, {S['mood']['label'].lower()}: "
                    f"{sum(x > 0 for x in chg)} shares up, {sum(x < 0 for x in chg)} down."],
            "flow": {"title": f"{sec}: net money flow, est. (Tk cr)", "days": days},
            "groups": [{"name": "Top buy", "hold": "Up to 1 month", "picks": top}, {"name": "Bottom picks", "hold": "Up to 3 months", "picks": low},
                       {"name": "Aggressive", "hold": "2 weeks, high risk", "picks": fast}],
            "checks": checks, "mood": f"Market {S['mood']['label'].lower()}, {S['mood']['score']}/100"}


def week(S, m):
    """The week so far: gainers, losers, market and sector flows."""
    w = S["flow"]["week"]
    n = w["sessions"]
    names = [s for s in m.info.index[m.info["is_equity"] & ~m.info["is_fund"]]
             if m.value[s].iloc[-n:].mean() >= 0.5 and m.traded[s].iloc[-n:].any()]
    chg = (m.close[names].iloc[-1] / m.close[names].iloc[-1 - n] - 1).dropna().sort_values()
    px, before = m.raw_close.iloc[-1], m.close.iloc[-1 - n]
    row = lambda s: {"sym": s, "sector": m.info.at[s, "sector"], "from": round(float(before[s]), 2), "to": round(float(px[s]), 2), "chg": round(float(chg[s]), 4)}
    secs = sorted(((k, round(v["net"] / 10)) for k, v in w["sectors"].items()), key=lambda x: -x[1])
    k = w["market"]
    return {"start": w["start"], "end": w["end"], "sessions": n, "avg": round(float(chg.mean()), 4), "up": int((chg > 0).sum()), "down": int((chg < 0).sum()),
            "turnover_cr": round(k["to"] / 10), "turnover_chg": k["to_chg"], "gainers": [row(s) for s in chg.index[::-1][:5]],
            "losers": [row(s) for s in chg.index[:5]], "in": [x for x in secs if x[1] > 0][:3], "out": [x for x in secs[::-1] if x[1] < 0][:3]}


def week_lines(w):
    fl = lambda x: ", ".join(f"{k} {v:+d}" for k, v in x) or "none"
    more = "" if w["turnover_chg"] is None else f" ({w['turnover_chg']:+.0%} vs last week)"
    return [f"{w['start']} to {w['end']}, {w['sessions']} sessions. Average share {w['avg']:+.1%}: {w['up']} up, {w['down']} down. Turnover Tk {w['turnover_cr']:,} crore{more}.",
            f"Money in (est., Tk crore): {fl(w['in'])}.", f"Money out (est., Tk crore): {fl(w['out'])}."]


def email(b):
    """The infographic as a mail-safe HTML body (no images to download, almost no prose).

    Gmail strips CSS backgrounds, so every colour block is a table cell with bgcolor."""
    e = lambda x: str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    red, grn, ink, coral = "#c93a24", "#0a7a4a", "#0b1020", "#ff9a86"
    T = '<table width="100%" cellspacing="0" cellpadding="0"'
    cell = lambda w, bg, x: f'<td width="{w:.0f}%" bgcolor="{bg}" align="center" style="color:#fff;font-size:14px;padding:5px 0"><b>{x}</b></td>'

    day = b["flow"]["days"]
    k = 60 / max(1, *(abs(v) for _, v in day))
    box = lambda bg, pad, x: f'{T}><tr><td bgcolor="{bg}" style="padding:{pad}">{x}</td></tr></table>'
    bar = lambda v, c: f'{T}><tr><td bgcolor="{c}" height="{max(2, abs(v) * k):.0f}" style="font-size:1px;line-height:1px">&nbsp;</td></tr></table>'
    n = f'width="{100 / len(day):.0f}%" align="center" style="padding:0 3px;font-size:12px;color:#fff"'
    flow = (f'{T}><tr valign="bottom">' + "".join(f"<td {n}>{'+' + str(v) + bar(v, '#ffffff') if v >= 0 else ''}</td>" for _, v in day)
            + '</tr><tr valign="top">' + "".join(f"<td {n}>{bar(v, coral) + str(v) if v < 0 else ''}</td>" for _, v in day)
            + "</tr><tr>" + "".join(f"<td {n}>{e(d)}</td>" for d, _ in day) + "</tr></table>")
    o = [f'<div style="max-width:600px;margin:auto;font-family:Arial,sans-serif;color:{ink}">',
         box("#1240e0", "20px 16px", f'<div style="color:#fff;font-size:26px;line-height:1.15"><b>{e(b["title"])}</b></div>'
             f'<div style="color:#fff;font-size:14px;margin:8px 0 14px">{e(b["asof"])} close, Tk. {e(b["mood"])}</div><div style="color:#fff;font-size:13px;margin-bottom:6px"><b>{e(b["flow"]["title"])}</b></div>{flow}')]
    band = lambda t, r, bg: f'{T}><tr><td bgcolor="{bg}" style="padding:16px 16px 6px">{T}><tr><td style="font-size:20px"><b>{e(t)}</b></td><td align="right" style="font-size:13px;color:#3c4668">{e(r)}</td></tr></table>'
    if b.get("week"):
        w = b["week"]
        big = max(abs(r["chg"]) for r in w["gainers"] + w["losers"])
        for t, key, c, bg in (("Top 5 gainers this week", "gainers", grn, "#ffffff"), ("Top 5 losers this week", "losers", red, "#eef2ff")):
            o.append(band(t, f"Average share {w['avg']:+.1%}", bg))
            for r in w[key]:
                x = max(4, abs(r["chg"]) / big * 48)
                o.append(f'{T} style="margin:7px 0"><tr><td width="36%" style="font-size:14px"><b>{e(r["sym"])}</b></td><td width="{x:.0f}%" bgcolor="{c}" height="20"></td>'
                         f'<td style="padding-left:6px;font-size:14px;color:{c}"><b>{r["chg"]:+.1%}</b></td></tr></table>')
            o.append("</td></tr></table>")
    picks = [p for g in b["groups"] for p in g["picks"]]
    down = max([1 - p["stop"] / p["buy"] for p in picks] + [0.1])
    up = max([p["sell"] / p["buy"] - 1 for p in picks] + [0.1])
    unit = 83 / (down + up)                                  # one % scale for every bar; the Buy cell takes the other 17%
    for i, g in enumerate(b["groups"]):
        o.append(band(g["name"], g["hold"], "#eef2ff" if i % 2 else "#ffffff"))
        for p in g["picks"]:
            d, u = (1 - p["stop"] / p["buy"]) * unit, (p["sell"] / p["buy"] - 1) * unit
            l, r = down * unit - d, up * unit - u
            pad = lambda w: f'<td width="{w:.0f}%"></td>' if w >= 0.5 else ""
            o.append(f'<div style="font-size:16px;margin:12px 0 4px"><b>{e(p["sym"])}</b> <span style="font-size:12px;color:#3c4668">{e(p["tag"])}</span></div>'
                     f'{T}><tr>{pad(l)}{cell(d, red, format(p["stop"], ".1f"))}{cell(17, ink, format(p["buy"], ".1f"))}{cell(u, grn, format(p["sell"], ".1f"))}{pad(r)}</tr></table>')
        o.append('<div style="font-size:13px">None today</div></td></tr></table>' if not g["picks"] else '<div style="height:8px"></div></td></tr></table>')
    key = lambda c, x: f'<td bgcolor="{c}" align="center" style="color:#fff;font-size:13px;padding:5px 0"><b>{x}</b></td>'
    o.append(f'{T}><tr>{key(red, "Stop loss")}{key(ink, "Buy")}{key(grn, "Sell")}</tr></table><div style="font-size:12px;color:#3c4668;padding:8px 16px">Model odds, not guarantees.</div></div>')
    return "".join(o)


def text(b):
    out = [f"**{b['title']}**", " ".join(b["sub"])]
    if b.get("week"):
        out += ["", "**This week**"] + [f"- {x}" for x in week_lines(b["week"])]
        for t, k in (("Top 5 gainers", "gainers"), ("Top 5 losers", "losers")):
            out += ["", f"**{t}**", "", "| Share | Last week | Now | Change |", "|---|---|---|---|"]
            out += [f"| {r['sym']} | {r['from']:.1f} | {r['to']:.1f} | {r['chg']:+.1%} |" for r in b["week"][k]]
    for g in b["groups"]:
        out += ["", f"**{g['name']}** ({g['hold'].lower()})", "", "| Share | Buy | Sell | Stop loss | Note |", "|---|---|---|---|---|"]
        out += [f"| {p['sym']} | {p['buy']:.1f} | {p['sell']:.1f} | {p['stop']:.1f} | {p['note']} |" for p in g["picks"]] or ["| none today | | | | |"]
    return "\n".join(out + [""] + [f"- {c}" for c in b["checks"]]) + "\n"


SHOT = """const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();
const p=await b.newPage({viewport:{width:1080,height:1000},deviceScaleFactor:2});let err;p.on('pageerror',e=>err=e);
await p.goto('file://'+process.argv[1]);await p.evaluate(()=>document.fonts.ready);await p.screenshot({path:process.argv[2],fullPage:true});
await b.close();if(err)throw err})().catch(e=>{console.error(e.message);process.exit(1)})"""


def main():
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "brief")
    os.makedirs(out, exist_ok=True)
    load = lambda f: json.load(open(f"{DATA}/{f}.json"))
    kind = sys.argv[2] if len(sys.argv) > 2 else "morning"
    S, m = load("summary"), prep.load()
    b = build(S, load("bottom"), m)
    b["kind"] = kind
    if kind == "weekly":
        b["week"] = week(S, m)
        b["title"] = "DSE week, and " + b["title"].replace("DSE picks", "picks for next week")
    html = open("analysis/brief_template.html").read().replace("__DATA__", json.dumps(b).replace("<", "\\u003c"))
    for name, body in (("brief.json", json.dumps(b, indent=1)), ("brief.md", text(b)), ("brief.html", html), ("email.html", email(b))):
        open(f"{out}/{name}", "w").write(body)
    print(text(b))
    try:
        subprocess.run(["node", "-e", SHOT, f"{out}/brief.html", f"{out}/brief.png"], check=True, timeout=90)
        print(f"Infographic: {out}/brief.png")
    except (OSError, subprocess.SubprocessError) as e:
        print(f"No infographic (text only): {e}")


if __name__ == "__main__":
    main()
