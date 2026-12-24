"""
Morning brief: 3 buys, 3 bottom picks and 3 aggressive picks with buy / sell / stop, as text and an infographic.

    python analyze.py && python brief.py [out_dir]     # writes brief.json, brief.md, brief.html (and brief.png with Node + Playwright)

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


def text(b):
    out = [f"**{b['title']}**", " ".join(b["sub"])]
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
    b = build(load("summary"), load("bottom"), prep.load())
    html = open("analysis/brief_template.html").read().replace("__DATA__", json.dumps(b).replace("<", "\\u003c"))
    for name, body in (("brief.json", json.dumps(b, indent=1)), ("brief.md", text(b)), ("brief.html", html)):
        open(f"{out}/{name}", "w").write(body)
    print(text(b))
    try:
        subprocess.run(["node", "-e", SHOT, f"{out}/brief.html", f"{out}/brief.png"], check=True, timeout=90)
        print(f"Infographic: {out}/brief.png")
    except (OSError, subprocess.SubprocessError) as e:
        print(f"No infographic (text only): {e}")


if __name__ == "__main__":
    main()
