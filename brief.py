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


def pick(r, sell, note):
    return {"sym": r["sym"], "sector": r["sector"], "buy": r["close"], "sell": round(r["close"] * (1 + sell), 2),
            "stop": round(r["close"] * (1 - r["s"]["stop_dist"]), 2), "note": note}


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
                        "Buy once it steadies" if r5[s] < 0 else "Pays dividends, cheap on book"))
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
            "checks": checks}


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
    """The brief as a small, mail-safe HTML body (tables and inline styles only)."""
    e = lambda x: str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    td = lambda x, c="", w="": f'<td style="padding:8px 6px;border-top:1px solid #d5dcf5{";color:" + c if c else ""}{w}">{x}</td>'
    head = lambda cols: '<tr style="text-align:left;color:#3c4668;font-size:13px">' + "".join(f'<th style="padding:4px 6px">{c}</th>' for c in cols) + "</tr>"
    red, grn = "#b72d19", "#08683f"
    h2 = lambda t, s="": f'<h2 style="font-size:20px;margin:24px 0 6px">{e(t)}' + (f' <span style="font-size:14px;font-weight:400;color:#3c4668">{e(s)}</span>' if s else "") + "</h2>"
    tbl = '<table width="100%" cellspacing="0" style="border-collapse:collapse;font-size:15px">'
    o = ['<div style="max-width:600px;margin:auto;font-family:Arial,sans-serif;color:#0b1020;line-height:1.4">',
         f'<div style="background:#1240e0;color:#ffffff;padding:22px 20px"><h1 style="font-size:26px;line-height:1.15;margin:0 0 8px">{e(b["title"])}</h1>{"<br>".join(map(e, b["sub"]))}</div><div style="padding:0 12px">']
    if b.get("week"):
        o.append(h2("This week") + "".join(f'<p style="margin:4px 0">{e(x)}</p>' for x in week_lines(b["week"])))
        for t, k, c in (("Top 5 gainers", "gainers", grn), ("Top 5 losers", "losers", red)):
            o.append(h2(t) + tbl + head(["Share", "Last week", "Now", "Change"]) + "".join(
                f'<tr>{td("<b>" + e(r["sym"]) + "</b><br><small>" + e(r["sector"]) + "</small>")}{td(format(r["from"], ".1f"))}{td(format(r["to"], ".1f"))}{td("<b>" + format(r["chg"], "+.1%") + "</b>", c)}</tr>' for r in b["week"][k]) + "</table>")
    for g in b["groups"]:
        o.append(h2(g["name"], g["hold"]))
        o.append(tbl + head(["Share", "Buy", "Sell", "Stop loss"]) + "".join(
            f'<tr>{td("<b>" + e(p["sym"]) + "</b><br><small>" + e(p["note"]) + "</small>", w=";width:46%")}{td("<b>" + format(p["buy"], ".1f") + "</b>")}'
            f'{td("<b>" + format(p["sell"], ".1f") + "</b><br><small>" + format(p["sell"] / p["buy"] - 1, "+.0%") + "</small>", grn)}'
            f'{td("<b>" + format(p["stop"], ".1f") + "</b><br><small>" + format(p["stop"] / p["buy"] - 1, "+.0%") + "</small>", red)}</tr>' for p in g["picks"]) + "</table>"
            if g["picks"] else "<p>No share passed the rules.</p>")
    o.append(h2("Before you buy") + "<ul>" + "".join(f"<li>{e(c)}</li>" for c in b["checks"]) + "</ul>")
    o.append('<p style="font-size:13px;color:#3c4668">Model-based odds, not guarantees or financial advice. Commission not included.</p></div></div>')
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
        b["title"] = "DSE week in review, and " + b["title"].replace("DSE picks", "picks for next week")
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
