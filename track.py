"""
Tracker: how each aggressive pick of the last 3 trading days' briefs has moved since it was suggested.

    python track.py <brief dir> <past picks .json> ...    # run after analyze.py and brief.py
        # writes track.json, track.html (and track.png, track.pdf) to the brief dir, puts it behind the infographic as
        # page 2 of report.pdf (needs pymupdf), and adds one line with the result to email.html

    python track.py today <out dir> <past picks .json> ...  # after the close; needs prices only, not analyze.py or brief.py
        # report.pdf and email.html without new picks: how today's suggestions (all groups) moved today, then the tracker

Past picks are the brief.json files of the earlier briefs, as sent, never picked again with hindsight. Give them oldest first: a day's first brief counts. Files for other days are ignored,
and a day with no file is named on the page as missing. Exits with an error, leaving email.html alone, if there is nothing to show.
Every pick is measured against today's sell target (brief.QUICK), also those mailed before 30 Dec 2026 with +10%.

Same rules as the site: bought at the suggested price (that day's close); sessions 1 and 2 can't be sold (DSE settlement), so the sell
price counts from session 3, when the day's high reaches it; the stop counts on a close at or below it.
"""
import json
import os
import subprocess
import sys

from analysis import prep
from analysis.expected import SETTLE
from brief import QUICK, SHOT, one, shrink

DAYS, BEFORE = 3, 10                        # days of picks; sessions drawn before each suggestion
day = lambda d: f"{int(d[8:])} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(d[5:7]) - 1]}"


def status(px, high, dates, sell, stop):
    """px, high: sessions after the suggestion. Returns (kind, words)."""
    for i, d in enumerate(dates):
        if i >= SETTLE and high[i] >= sell:
            return "up", f"Sell price reached, {day(d)}"
        if i >= SETTLE and px[i] <= stop:
            return "down", f"Closed below stop, {day(d)}"
    if px[-1] <= stop:
        return "down", "Below stop, can’t be sold yet"
    if px[-1] >= sell and len(px) < SETTLE + 1:
        left = SETTLE + 1 - len(px)
        return "up", "Above sell price. Can be sold " + ("next session" if left == 1 else f"in {left} sessions")
    hit = [d for d, h in zip(dates, high) if h >= sell]
    if hit:
        return "up", f"Touched sell price {day(hit[-1])}, before it could be sold"
    return "open", "Open"


def track(p, d, m):
    s, dates = p["sym"], list(m.dates)
    p = {**p, "sell": round(p["buy"] * (1 + QUICK), 2)}
    i = dates.index(d)
    k = p["buy"] / m.close[s].iloc[i]       # keeps the suggested price as the base if a bonus or dividend came later
    lo = max(0, i - BEFORE)
    px, high = [[round(float(v * k), 2) for v in x[s].iloc[lo:]] for x in (m.close, m.high)]
    a = i - lo                              # where the suggestion sits on the line
    kind, words = status(px[a + 1:], high[a + 1:], dates[i + 1:], p["sell"], p["stop"])
    return {**p, "px": px, "at": a, "now": round(float(m.raw_close[s].iloc[-1]), 2), "move": round(px[-1] / p["buy"] - 1, 4),
            "steps": [[day(x), round(px[a + j + 1] / px[a + j] - 1, 4)] for j, x in enumerate(dates[i + 1:])], "kind": kind, "status": words}


def aggressive(b):
    return [p for g in b["groups"] if g["name"] == "Aggressive" for p in g["picks"]]


def page(name, T, out):
    html = open(f"analysis/{name}_template.html").read().replace("__FONTS__", "file://" + os.path.abspath("analysis/fonts"))
    open(f"{out}/{name}.html", "w").write(html.replace("__DATA__", json.dumps(T).replace("<", "\\u003c")))
    json.dump(T, open(f"{out}/{name}.json", "w"), indent=1)
    subprocess.run(["node", "-e", SHOT, *(f"{out}/{name}.{x}" for x in ("html", "png", "pdf"))], check=True, timeout=90)
    shrink(f"{out}/{name}.pdf")


def join(first, out):
    import pymupdf
    both = pymupdf.open(f"{out}/{first}.pdf")
    both.insert_pdf(pymupdf.open(f"{out}/track.pdf"))
    both.save(f"{out}/report.pdf", garbage=4, deflate=True, use_objstms=1)


def tracker(m, past, out):
    """Page: the aggressive picks of the last 3 trading days. Returns its one-line result, or None if there is nothing to show."""
    dates, asof = list(m.dates), str(m.dates[-1])
    want = dates[-1 - DAYS:-1][::-1]
    days = [{"day": day(d), "picks": [track(p, d, m) for p in aggressive(past[d])]} for d in want if d in past]
    allp = [p for g in days for p in g["picks"]]
    if not allp:
        return None
    up, avg = sum(p["move"] > 0 for p in allp), sum(p["move"] for p in allp) / len(allp)
    T = {"asof": asof, "title": f"{up} of {len(allp)} aggressive picks are up", "days": days, "missing": [day(d) for d in want if d not in past],
         "sell": f"+{QUICK:.0%}", "sub": f"Average {avg:+.1%} since suggested, to the {day(asof)} close.".replace("-", "−")}
    page("track", T, out)
    print(T["title"], "|", T["sub"], "| missing:", T["missing"] or "none")
    for g in days:
        for p in g["picks"]:
            print(g["day"], p["sym"], p["buy"], "->", p["now"], f"{p['move']:+.1%}", p["steps"], p["status"])
    return f'<div style="margin-top:18px"><b>Last {DAYS} days’ aggressive picks:</b> {up} of {len(allp)} up, average {avg:+.1%}</div>'


def today(m, past, out):
    """Page and mail body: how every pick suggested for today's session (made at the previous close) moved today."""
    dates, asof = list(m.dates), str(m.dates[-1])
    if dates[-2] not in past:
        sys.exit(f"The picks suggested for {asof} (from the {dates[-2]} close) are not on file")
    groups = []
    for g in past[dates[-2]]["groups"]:
        rows = []
        for p in g["picks"]:
            s = p["sym"]
            k = p["buy"] / m.close[s].iloc[-2]                  # the suggested price as the base, also on a bonus or dividend day
            sell = round(p["buy"] * (1 + QUICK), 2) if g["name"] == "Aggressive" else p["sell"]
            lo, hi, px = (float(x[s].iloc[-1] * k) for x in (m.low, m.high, m.close))
            note = ("No trades today" if not m.traded[s].iloc[-1] else "Closed below stop" if px <= p["stop"] else
                    "Closed above sell price" if px >= sell else "Touched sell price" if hi >= sell else "Fell to stop during the day" if lo <= p["stop"] else "")
            rows.append({"sym": s, "buy": p["buy"], "now": round(float(m.raw_close[s].iloc[-1]), 2), "sell": sell, "stop": p["stop"], "note": note,
                         "move": round(px / p["buy"] - 1, 4), "lo": round(lo / p["buy"] - 1, 4), "hi": round(hi / p["buy"] - 1, 4)})
        groups.append({"name": g["name"], "picks": rows})
    allp = [p for g in groups for p in g["picks"]]
    if not allp:
        sys.exit(f"Nothing was suggested for {asof}")
    names = m.info.index[m.info["is_equity"] & ~m.info["is_fund"]]
    names = [s for s in names if m.traded[s].iloc[-1]]
    up, avg, mkt = sum(p["move"] > 0 for p in allp), sum(p["move"] for p in allp) / len(allp), float((m.close[names].iloc[-1] / m.close[names].iloc[-2] - 1).mean())
    T = {"asof": asof, "title": f"{up} of {len(allp)} picks rose today", "groups": groups,
         "sub": f"{day(asof)}: picks {avg:+.1%} on average, the average DSE share {mkt:+.1%}.".replace("-", "−")}
    page("today", T, out)
    print(T["title"], "|", T["sub"])
    td = lambda x, a="right", c="": f'<td align="{a}" style="padding:5px 14px 5px 0{c}">{x}</td>'
    h = ";padding-top:18px"
    body = "".join("<tr>" + td(f"<b>{g['name']}</b>", "left", h + ";font-size:18px") + "".join(td(x, c=h + ";color:#555555") for x in ("Buy", "Now", "Today")) + "</tr>"
                   + ("".join("<tr>" + td(f"<b>{p['sym']}</b>", "left") + td(one(p["buy"])) + td(one(p["now"])) + td(("-" if p["move"] < 0 else "+") + one(abs(p["move"]) * 100) + "%") + "</tr>" for p in g["picks"])
                      or "<tr>" + td("None suggested", "left") + "</tr>") for g in groups)
    for p in allp:
        print(p)
    return (f'<div style="font-family:Arial,sans-serif;font-size:16px;color:#111111"><div>DSE, today’s picks at the {asof} close (Tk)</div>'
            f'<table cellspacing="0" cellpadding="0" style="font-size:16px">{body}</table>')


def main():
    close = sys.argv[1] == "today"
    out, files = os.path.abspath(sys.argv[1 + close]), sys.argv[2 + close:]
    os.makedirs(out, exist_ok=True)
    m = prep.load()
    past = {}
    for f in files:
        b = json.load(open(f))
        past.setdefault(b["asof"], b)
    if close:
        body = today(m, past, out)
        line = tracker(m, past, out)
        join("today", out)
        open(f"{out}/email.html", "w").write(body + line + '<div style="margin-top:16px;color:#555555;font-size:14px">'
                                             "2-page report attached: today’s picks, then aggressive picks.</div></div>")
        return
    asof = json.load(open(f"{out}/brief.json"))["asof"]
    assert str(m.dates[-1]) == asof, f"prices end {m.dates[-1]}, brief is {asof}"
    line = tracker(m, past, out)
    if not line:
        sys.exit("No earlier aggressive picks to track")
    join("brief", out)
    mail, end = open(f"{out}/email.html").read(), '<div style="margin-top:16px;color:#555555;font-size:14px">'
    assert mail.count(end) == 1
    open(f"{out}/email.html", "w").write(mail.replace(end, line + end).replace("Infographic attached.", "2-page report attached: picks, then aggressive picks so far."))


if __name__ == "__main__":
    main()
