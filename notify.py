"""Daily DSE brief by email (HTML newsletter) and/or WhatsApp (text): top 5 Buys, top 3 sectors, emerging sector of the day.

    python notify.py                      # reads site/data/summary.json (right after analyze.py)
    python notify.py --url <site url>     # reads the published site's data (evening message)
    python notify.py --preview out.html   # write the email to a file, send nothing
    python notify.py --dry-run            # print the text version, send nothing

Channels are switched on by environment variables (GitHub repository secrets); any that are missing are skipped:
  Email (e.g. Gmail with an app password):  MAIL_USERNAME, MAIL_PASSWORD, MAIL_TO (comma-separated),
                                            optional MAIL_SERVER (default smtp.gmail.com), MAIL_PORT (465)
  WhatsApp (CallMeBot, free, personal use): WHATSAPP_PHONE (with country code, e.g. +8801...), WHATSAPP_APIKEY
Nothing is sent on a day without new trading data (holiday), unless --force.
"""

import argparse
import html
import json
import os
import smtplib
import ssl
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

NON_SHARE = {"Corporate Bond", "Debenture"}            # as on the site's Top picks
N_BUY, N_SEC = 5, 3

GREEN, RED, AMBER, INK, MUTED, LINE, BG = "#0f9d58", "#d93b3b", "#b26a00", "#1f1f1d", "#77756f", "#ecebe6", "#f4f3ef"
MOOD_COL = {"Hostile": RED, "Weak": RED, "Soft": AMBER, "Neutral": "#6b6a64", "Firm": GREEN, "Strong": GREEN, "Hot": AMBER}


# ------------------------------------------------------------------ data
def load(url):
    if url:
        with urllib.request.urlopen(url.rstrip("/") + "/data/summary.json", timeout=60) as r:
            return json.load(r)
    with open("site/data/summary.json") as f:
        return json.load(f)


def top_buys(d, n=N_BUY):
    """The site's Top to buy order (all sectors): Buys by Buy-list score, best first."""
    b = [r for r in d["stocks"] if r["s"]["verdict"] == "Buy" and r["sector"] not in NON_SHARE]
    return sorted(b, key=lambda r: -r["s"]["score"])[:n]


def top_sectors(d, n=N_SEC):
    """This week's leaders by net money (turnover on up days minus down days), as on the site."""
    f = d["flow"]
    secs = f["week"]["sectors"]
    names = f["alerts"].get("top3") or sorted(secs, key=lambda s: -secs[s]["net"])[:n]
    return [(s, secs[s], f["alerts"]["sectors"].get(s, {})) for s in names[:n]]


def emerging(d):
    """The sector breaking out that isn't already a leader: today's biggest turnover surge with money coming in,
    else the biggest jump in the weekly ranking, else a sector new in the top 3. None if nothing stands out."""
    al = d["flow"]["alerts"]
    top = set(al.get("top3", []))
    items = al.get("items", [])
    pick = sorted([x for x in items if x["kind"] == "surge" and x.get("date") == al["asof"] and x["sector"] not in top and x.get("net", 0) > 0],
                  key=lambda x: -x["x"])
    pick = pick or sorted([x for x in items if x["kind"] == "jump" and x["sector"] not in top], key=lambda x: x["rank"] - x["prev"])
    pick = pick or [x for x in items if x["kind"] == "new_top3"]
    if not pick:
        return None
    x = pick[0]
    v = d["flow"]["week"]["sectors"].get(x["sector"], {})
    rk = al["sectors"].get(x["sector"], {})
    if x["kind"] == "surge":
        why = f"{x['x']:.1f}× its usual turnover today, {x['net_pct']:.0%} of it net buying ({smn(x['net'])})"
    elif x["kind"] == "jump":
        why = f"jumped from #{x['prev']} to #{x['rank']} by net money this week ({x['net_pct']:.0%} net buying)"
    else:
        why = f"new in the top 3 by net money (#{x['prev']} → #{x['rank']})"
    return {"sector": x["sector"], "kind": x["kind"], "why": why, "rank": rk.get("rank"), "prev": rk.get("prev"),
            "ret": v.get("ret"), "up": v.get("up"), "down": v.get("down"), "top_in": v.get("top_in", [])[:3]}


# ------------------------------------------------------------------ formatting
def tk(x):
    return "–" if x is None else (f"Tk {x:,.2f}" if x < 100 else f"Tk {x:,.1f}")


def pct(x, d=1, sign=True):
    return "–" if x is None else (f"{x * 100:+.{d}f}%" if sign else f"{x * 100:.{d}f}%")


def mn(x):
    """Tk million, compact."""
    if x is None:
        return "–"
    return f"Tk {x / 1000:,.2f} bn" if abs(x) >= 1000 else f"Tk {x:,.0f} mn" if abs(x) >= 10 else f"Tk {x:,.1f} mn"


def smn(x):
    return ("+" if x >= 0 else "−") + mn(abs(x))


def date_txt(s, fmt="%a %d %b %Y"):
    return datetime.strptime(s, "%Y-%m-%d").strftime(fmt)


def run_txt(d):
    return "Preliminary · 3 PM" if d.get("run") == "prelim" else "Final"


def flag(r):
    """The one thing to know before buying, if any."""
    o = r["s"]
    if r.get("entry") and r["entry"].get("lab") == "chasing":
        return "⚠ Jumped today: ranked lower", AMBER
    if o.get("room") in ("tight", "capped") and r.get("res"):
        return f"Must break {tk(r['res'].get('lo'))} first", AMBER
    return None


# ------------------------------------------------------------------ text (WhatsApp / plain email part)
def text(d, site):
    mood = d.get("mood") or {}
    L = [f"📊 DSE Brief · {date_txt(d['asof'], '%a %d %b')} · {run_txt(d)}",
         f"Market: {mood.get('label', '–')} ({mood.get('score', '–')}/100, {mood.get('trend', '')})", "", f"✅ TOP {N_BUY} BUYS"]
    for i, r in enumerate(top_buys(d), 1):
        o, p = r["s"], r["s"].get("plan") or {}
        fl = flag(r)
        L.append(f"{i}. {r['sym']} {tk(r['close'])} → TP {tk(p.get('take_profit'))} ({pct(o.get('target_dist'))}), "
                 f"stop {tk(p.get('stop'))} · {o['hit'] * 100:.0f}% chance" + (f" · {fl[0]}" if fl else ""))
    L += ["", f"🏆 TOP {N_SEC} SECTORS THIS WEEK"]
    for i, (s, v, a) in enumerate(top_sectors(d), 1):
        L.append(f"{i}. {s} {smn(v['net'])} net · avg {pct(v.get('ret'))}")
    em = emerging(d)
    L += ["", "🚀 EMERGING SECTOR", f"{em['sector']}: {em['why']}" if em else "Nothing broke out today."]
    if em and em["top_in"]:
        L.append("Money went into " + ", ".join(x["sym"] for x in em["top_in"]))
    L += ["", f"Details: {site}" if site else "", "Model estimates, not advice."]
    return "\n".join(L)


# ------------------------------------------------------------------ HTML newsletter (tables + inline styles: Gmail / Outlook / phones)
def e(x):
    return html.escape(str(x))


def pill(t, col, solid=False):
    st = f"background:{col};color:#fff;" if solid else f"color:{col};border:1px solid {col};"
    return f'<span style="{st}display:inline-block;padding:1px 8px;border-radius:10px;font-size:11px;font-weight:700;white-space:nowrap">{e(t)}</span>'


def bar(frac, col, w=80):
    frac = max(0.0, min(1.0, frac or 0))
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" style="width:{w}px;border-collapse:collapse;margin-top:4px"><tr>'
            f'<td style="width:{max(1, round(frac * w))}px;height:5px;background:{col};border-radius:3px"></td>'
            f'<td style="height:5px;background:{LINE}"></td></tr></table>')


def nw(t):
    """Keep a value such as 'Tk 43.90' on one line."""
    return f'<span style="white-space:nowrap">{e(t)}</span>'


def updown(x, d=1):
    if x is None:
        return "–"
    return f'<span style="color:{GREEN if x >= 0 else RED};font-weight:600;white-space:nowrap">{pct(x, d)}</span>'


def heading(icon, title):
    return (f'<tr><td style="padding:22px 22px 8px"><div style="font-size:11.5px;font-weight:800;letter-spacing:1px;'
            f'text-transform:uppercase;color:{MUTED}">{icon}&nbsp; {e(title)}</div></td></tr>')


def html_mail(d, site):
    mood = d.get("mood") or {}
    mcol = MOOD_COL.get(mood.get("label"), MUTED)
    head = (f'<tr><td style="padding:22px 22px 18px;border-bottom:1px solid {LINE}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            f'<td><div style="font-size:21px;font-weight:900;letter-spacing:-.3px">DSE <span style="color:{GREEN}">Brief</span></div>'
            f'<div style="font-size:12.5px;color:{MUTED};margin-top:2px">{e(date_txt(d["asof"]))} · {e(run_txt(d))}</div></td>'
            f'<td style="text-align:right;vertical-align:top">{pill(str(mood.get("label", "–")) + " market", mcol, True)}'
            f'<div style="font-size:11px;color:{MUTED};margin-top:4px">{mood.get("score", "–")}/100 · {e(mood.get("trend", ""))}</div></td></tr></table>'
            + (f'<div style="margin-top:12px;font-size:12px;color:{RED}">⚠ {e(mood["warning"])}</div>' if mood.get("warning") else "")
            + '</td></tr>')

    # 1. top 5 buys
    rows = ""
    for i, r in enumerate(top_buys(d), 1):
        o, p = r["s"], r["s"].get("plan") or {}
        fl = flag(r)
        rows += (f'<tr><td style="padding:12px 0;border-bottom:1px solid {LINE}">'
                 f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                 f'<td style="width:30px;vertical-align:top"><div style="width:24px;height:24px;line-height:24px;border-radius:12px;background:{INK};color:#fff;'
                 f'text-align:center;font-size:12px;font-weight:800">{i}</div></td>'
                 f'<td style="vertical-align:top"><div style="font-size:15px;font-weight:800">{e(r["sym"])} '
                 f'<span style="font-size:12px;font-weight:400;color:{MUTED}">{e(r["sector"])}</span></div>'
                 f'<div style="font-size:12.5px;color:#45443f;margin-top:3px">{nw(tk(r["close"]))} {updown(r.get("chg"))} → '
                 f'<span style="white-space:nowrap">take-profit <b>{e(tk(p.get("take_profit")))}</b> <span style="color:{GREEN}">{pct(o.get("target_dist"))}</span></span> · '
                 f'<span style="white-space:nowrap">stop {e(tk(p.get("stop")))} <span style="color:{RED}">{pct(-o["stop_dist"]) if o.get("stop_dist") is not None else ""}</span></span></div>'
                 + (f'<div style="margin-top:5px">{pill(fl[0], fl[1])}</div>' if fl else "")
                 + f'</td><td style="width:74px;text-align:right;vertical-align:top"><div style="font-size:18px;font-weight:900;color:{GREEN}">{o["hit"] * 100:.0f}%</div>'
                 f'<div style="font-size:10.5px;color:{MUTED}">reach TP first</div></td></tr></table></td></tr>')
    sell_by = ((top_buys(d)[:1] or [{}])[0].get("s", {}).get("plan") or {}).get("sell_by")
    sec1 = (heading("✅", f"Top {N_BUY} buys") + f'<tr><td style="padding:0 22px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table>'
            + (f'<div style="font-size:11px;color:{MUTED};margin-top:6px">1-month plan: sell at the take-profit, the stop, or by {e(sell_by)}.</div>' if sell_by else "")
            + '</td></tr>')

    # 2. top 3 sectors
    secs = top_sectors(d)
    mx = max([v["net"] for _, v, _ in secs] or [1])
    medal = ["🥇", "🥈", "🥉"]
    rows = ""
    for i, (s, v, a) in enumerate(secs):
        via = ", ".join(x["sym"] for x in v.get("top_in", [])[:3])
        rows += (f'<tr><td style="padding:9px 0;border-bottom:1px solid {LINE}">'
                 f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                 f'<td style="font-size:14px;font-weight:700">{medal[i] if i < 3 else ""} {e(s)}'
                 f'<div style="font-size:11.5px;color:{MUTED};font-weight:400;margin-top:2px">avg share {updown(v.get("ret"))} · via {e(via)}</div></td>'
                 f'<td style="width:96px;text-align:right;vertical-align:top"><div style="font-size:14px;font-weight:800;color:{GREEN if v["net"] >= 0 else RED}">{e(smn(v["net"]))}</div>'
                 f'<div style="display:inline-block">{bar(max(v["net"], 0) / mx if mx > 0 else 0, GREEN)}</div></td></tr></table></td></tr>')
    sec2 = (heading("🏆", f"Top {N_SEC} sectors this week") +
            f'<tr><td style="padding:0 22px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table>'
            f'<div style="font-size:11px;color:{MUTED};margin-top:6px">Net money = turnover on up days minus down days.</div></td></tr>')

    # 3. emerging sector of the day
    em = emerging(d)
    if em:
        via = " · ".join(f'<b>{e(x["sym"])}</b> {updown(x.get("ret"))}' for x in em["top_in"])
        rk = f' · weekly rank #{em["prev"]} → #{em["rank"]}' if em.get("rank") and em.get("prev") else ""
        card = (f'<div style="background:#fff8e6;border:1px solid #f0d38a;border-radius:10px;padding:14px 16px">'
                f'<div style="font-size:16px;font-weight:800">{e(em["sector"])}</div>'
                f'<div style="font-size:13px;color:#45443f;margin-top:4px">{e(em["why"][0].upper() + em["why"][1:])}{e(rk)}.</div>'
                + (f'<div style="font-size:12.5px;margin-top:8px">Money went into {via}</div>' if via else "")
                + '</div>')
    else:
        card = f'<div style="font-size:13px;color:{MUTED}">No sector broke out today.</div>'
    sec3 = heading("🚀", "Emerging sector today") + f'<tr><td style="padding:0 22px">{card}</td></tr>'

    link = site or ""
    foot = (f'<tr><td style="padding:24px 22px 22px">'
            + (f'<div style="font-size:13px">Full details, charts and every share: <a href="{e(link)}" style="color:{GREEN};font-weight:700">{e(link)}</a></div>' if link else "")
            + f'<div style="font-size:10.5px;color:{MUTED};margin-top:10px;line-height:1.5">Model estimates from past prices, not investment advice. '
            'Commission not counted; shares bought can\'t be sold for 2 sessions (DSE settlement).</div></td></tr>')

    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>DSE Brief</title></head><body style="margin:0;padding:0;background:{BG};font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:{INK}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}"><tr><td align="center" style="padding:18px 8px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#fff;border-radius:12px;border:1px solid {LINE}">'
            f'{head}{sec1}{sec2}{sec3}{foot}</table></td></tr></table></body></html>')


# ------------------------------------------------------------------ sending
def send_email(subject, body_txt, body_html):
    user, pw, to = os.environ.get("MAIL_USERNAME"), os.environ.get("MAIL_PASSWORD"), os.environ.get("MAIL_TO")
    if not (user and pw and to):
        print("email: not set up (MAIL_USERNAME / MAIL_PASSWORD / MAIL_TO), skipped")
        return True
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(body_txt)
    msg.add_alternative(body_html, subtype="html")
    host, port = os.environ.get("MAIL_SERVER") or "smtp.gmail.com", int(os.environ.get("MAIL_PORT") or 465)
    try:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60) as s:
            s.login(user, pw)
            s.send_message(msg)
        print("email: sent")
        return True
    except Exception as ex:
        print(f"email: FAILED ({type(ex).__name__}: {ex})")
        return False


def send_whatsapp(body):
    phone, key = os.environ.get("WHATSAPP_PHONE"), os.environ.get("WHATSAPP_APIKEY")
    if not (phone and key):
        print("whatsapp: not set up (WHATSAPP_PHONE / WHATSAPP_APIKEY), skipped")
        return True
    q = urllib.parse.urlencode({"phone": phone, "text": body, "apikey": key})
    try:
        with urllib.request.urlopen("https://api.callmebot.com/whatsapp.php?" + q, timeout=60) as r:
            ok = r.status == 200
        print("whatsapp: sent" if ok else f"whatsapp: FAILED (HTTP {r.status})")
        return ok
    except Exception as ex:
        print(f"whatsapp: FAILED ({type(ex).__name__})")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="published site URL to read the data from")
    ap.add_argument("--dry-run", action="store_true", help="print the text version only")
    ap.add_argument("--preview", help="write the HTML email to this file only")
    ap.add_argument("--force", action="store_true", help="send even if the data is not from today")
    a = ap.parse_args()
    d = load(a.url)
    site = a.url or os.environ.get("SITE_URL", "")
    if a.preview or a.dry_run:
        if a.preview:
            open(a.preview, "w").write(html_mail(d, site))
            print("wrote", a.preview)
        if a.dry_run:
            print(text(d, site))
        return
    today = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%d")   # Dhaka
    if d["asof"] != today and not a.force:
        print(f"data is from {d['asof']}, not today ({today}): no trading today, nothing sent")
        return
    subject = f"DSE brief {date_txt(d['asof'], '%d %b')} · {'prelim' if d.get('run') == 'prelim' else 'final'} · top pick {(top_buys(d)[:1] or [{'sym': '–'}])[0]['sym']}"
    ok = send_email(subject, text(d, site), html_mail(d, site)) & send_whatsapp(text(d, site))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
