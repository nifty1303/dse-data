"""Daily DSE brief by email (HTML) and/or WhatsApp (text): sector update, top 3 sectors, top 10 Buys, top 10 volume.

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
NOT_IN_VOLUME = NON_SHARE | {"Mutual Funds"}
N_BUY, N_VOL, N_SEC = 10, 10, 3
VOL_MIN_TK = 1.0                                       # Tk mn traded today, so a spike on a tiny trade doesn't count

GREEN, RED, AMBER, INK, MUTED, LINE, BG = "#0f9d58", "#d93b3b", "#b26a00", "#1f1f1d", "#77756f", "#e7e5df", "#f6f5f1"
MOOD_COL = {"Hostile": RED, "Weak": RED, "Soft": AMBER, "Neutral": "#6b6a64", "Firm": GREEN, "Strong": GREEN, "Hot": AMBER}
ALERT = {"surge": ("⚡", "Sudden surge"), "new_top3": ("🆕", "New in top 3"), "jump": ("🚀", "Big jump"),
         "fading": ("📉", "Leader fading"), "left_top3": ("↘", "Dropped out of top 3")}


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


def top_volume(d, n=N_VOL):
    """Biggest volume spikes today: turnover against the previous 7 sessions (the site's Volume spike list)."""
    v = [r for r in d["stocks"] if r["sector"] not in NOT_IN_VOLUME and r.get("vspike") and (r.get("val") or 0) >= VOL_MIN_TK]
    return sorted(v, key=lambda r: -r["vspike"])[:n]


def top_sectors(d, n=N_SEC):
    f = d["flow"]
    secs = f["week"]["sectors"]
    al = f["alerts"]["sectors"]
    names = f["alerts"].get("top3") or sorted(secs, key=lambda s: -secs[s]["net"])[:n]
    return [(s, secs[s], al.get(s, {})) for s in names[:n]]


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
    return "preliminary · about 3 PM" if d.get("run") == "prelim" else "final"


def flags(r):
    o, out = r["s"], []
    if r.get("entry") and r["entry"].get("lab") == "chasing":
        out.append(("⚠ Chasing", AMBER))
    if o.get("room") in ("tight", "capped") and r.get("res"):
        out.append((f"Must break {tk(r['res'].get('lo'))}", AMBER))
    pats = r.get("pat") or []
    if pats:
        bull = sum(x["sig"] == "bull" for x in pats); bear = sum(x["sig"] == "bear" for x in pats)
        out.append(("Patterns ▲" if bull > bear else "Patterns ▼" if bear > bull else "Patterns mixed",
                    GREEN if bull > bear else RED if bear > bull else MUTED))
    return out


def alert_txt(e):
    k = e["kind"]
    if k == "surge":
        return f"{e['x']:.1f}× its usual turnover, {e['net_pct']:.0%} net in ({smn(e['net'])})" + ("" if e.get("date") is None else f" · {date_txt(e['date'], '%d %b')}")
    if k == "new_top3":
        return f"#{e['prev']} → #{e['rank']} vs last week"
    if k == "jump":
        return f"#{e['prev']} → #{e['rank']}, {e['net_pct']:.0%} net in"
    if k == "fading":
        return (f"#1 for {e['streak1']} weeks" if e.get("streak1", 0) >= 2 else f"top 3 for {e.get('streak3', 0)} weeks") + \
               f", net money per session down {abs(e['chg']):.0%} · now #{e['rank']}"
    return f"#{e['prev']} → #{e['rank']}"


# ------------------------------------------------------------------ text (WhatsApp / plain email part)
def text(d, site):
    f, mood, mk = d["flow"], d.get("mood") or {}, d["flow"]["week"]["market"]
    L = [f"📊 DSE daily brief · {date_txt(d['asof'])} · {run_txt(d)}",
         f"Market mood: {mood.get('label', '–')} {mood.get('score', '–')}/100 ({mood.get('trend', '')}) · {mk['up']} up / {mk['down']} down this week"]
    if mood.get("warning"):
        L.append("⚠ " + mood["warning"])
    L += ["", "🔄 SECTOR UPDATE", f["headline"]]
    for e in f["alerts"].get("items", []):
        ic, title = ALERT.get(e["kind"], ("•", e["kind"]))
        L.append(f"{ic} {title}: {e['sector']} · {alert_txt(e)}")
    L += ["", f"🏆 TOP {N_SEC} SECTORS (money in this week)"]
    for i, (s, v, a) in enumerate(top_sectors(d), 1):
        ins = ", ".join(x["sym"] for x in v.get("top_in", [])[:3])
        L.append(f"{i}. {s} · {smn(v['net'])} net ({v['net_pct']:.0%} of turnover) · avg share {pct(v.get('ret'))} · via {ins}")
    L += ["", f"✅ TOP {N_BUY} BUYS"]
    for i, r in enumerate(top_buys(d), 1):
        o, p = r["s"], r["s"].get("plan") or {}
        fl = " · ".join(t for t, _ in flags(r))
        L.append(f"{i}. {r['sym']} {tk(r['close'])} ({pct(r.get('chg'))}) · TP {tk(p.get('take_profit'))} ({pct(o.get('target_dist'))}) "
                 f"{o['hit'] * 100:.0f}% · stop {tk(p.get('stop'))}" + (f" · {fl}" if fl else ""))
    L += ["", f"🔥 TOP {N_VOL} VOLUME SPIKES (turnover vs last 7 sessions)"]
    for i, r in enumerate(top_volume(d), 1):
        L.append(f"{i}. {r['sym']} {r['vspike']:.1f}× · {mn(r['val'])} · {pct(r.get('chg'))} · {r['s']['verdict']}" + (" · 1st day" if r.get("vfirst") else ""))
    L += ["", f"More: {site}" if site else "", "Model estimates, not advice."]
    return "\n".join(L)


# ------------------------------------------------------------------ HTML email (tables + inline styles: Gmail / Outlook / phones)
def e(x):
    return html.escape(str(x))


def pill(t, col, solid=False):
    st = f"background:{col};color:#fff;" if solid else f"color:{col};border:1px solid {col};"
    return f'<span style="{st}display:inline-block;padding:1px 8px;border-radius:10px;font-size:11px;font-weight:700;white-space:nowrap;margin:1px 2px 1px 0">{e(t)}</span>'


def bar(frac, col, w=90):
    frac = max(0.0, min(1.0, frac or 0))
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" style="width:{w}px;border-collapse:collapse"><tr>'
            f'<td style="width:{round(frac * w)}px;height:6px;background:{col};border-radius:3px"></td>'
            f'<td style="height:6px;background:{LINE}"></td></tr></table>')


def section(icon, title, sub, body):
    return (f'<tr><td style="padding:22px 24px 6px"><div style="font-size:17px;font-weight:800;color:{INK}">{icon} {e(title)}</div>'
            + (f'<div style="font-size:12px;color:{MUTED};margin-top:2px">{e(sub)}</div>' if sub else "")
            + f'</td></tr><tr><td style="padding:6px 24px 4px">{body}</td></tr>')


def th(t, right=False):
    return f'<th style="text-align:{"right" if right else "left"};font-size:10.5px;text-transform:uppercase;letter-spacing:.4px;color:{MUTED};font-weight:700;padding:6px 6px;border-bottom:1px solid {LINE}">{e(t)}</th>'


def td(t, right=False, extra=""):
    return f'<td style="text-align:{"right" if right else "left"};padding:8px 6px;border-bottom:1px solid {LINE};font-size:13px;vertical-align:top;{extra}">{t}</td>'


def nw(t):
    """Keep a value such as 'Tk 43.90' on one line."""
    return f'<span style="white-space:nowrap">{e(t)}</span>'


def updown(x, d=1):
    if x is None:
        return "–"
    return f'<span style="color:{GREEN if x >= 0 else RED};font-weight:600">{pct(x, d)}</span>'


def html_mail(d, site):
    f, mood, mk = d["flow"], d.get("mood") or {}, d["flow"]["week"]["market"]
    mcol = MOOD_COL.get(mood.get("label"), MUTED)
    head = (f'<tr><td style="background:{INK};padding:20px 24px;color:#fff">'
            f'<div style="font-size:12px;letter-spacing:.6px;text-transform:uppercase;opacity:.75">DSE daily brief · {e(run_txt(d))}</div>'
            f'<div style="font-size:22px;font-weight:800;margin-top:4px">{e(date_txt(d["asof"]))}</div>'
            f'<div style="margin-top:10px">{pill("Market mood: " + str(mood.get("label", "–")) + " " + str(mood.get("score", "–")) + "/100", mcol, True)}'
            f'<span style="font-size:12px;opacity:.85"> {e(mood.get("trend", ""))} · this week {mk["up"]} up / {mk["down"]} down · turnover {e(mn(mk["daily_to"][-1]))} today</span></div>'
            + (f'<div style="margin-top:10px;font-size:12.5px;background:#3a2a08;color:#ffd27a;padding:8px 10px;border-radius:6px">⚠ {e(mood["warning"])}</div>' if mood.get("warning") else "")
            + '</td></tr>')

    # 1. sector update
    items = f["alerts"].get("items", [])
    rows = "".join(
        f'<tr><td style="padding:7px 8px 7px 0;font-size:18px;vertical-align:top;width:26px">{ALERT.get(a["kind"], ("•", ""))[0]}</td>'
        f'<td style="padding:7px 0;border-bottom:1px solid {LINE};font-size:13px"><b>{e(a["sector"])}</b> '
        f'<span style="color:{MUTED};font-size:11px;text-transform:uppercase;letter-spacing:.3px">{e(ALERT.get(a["kind"], ("", a["kind"]))[1])}</span><br>'
        f'<span style="color:#45443f">{e(alert_txt(a))}</span></td></tr>' for a in items)
    sec1 = (f'<div style="font-size:13.5px;line-height:1.5;color:#33322e;background:{BG};padding:10px 12px;border-radius:8px">{e(f["headline"])}</div>'
            + (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:8px;border-collapse:collapse">{rows}</table>' if rows
               else f'<div style="font-size:12px;color:{MUTED};margin-top:6px">No surge or rank change in the top 3 this week.</div>'))

    # 2. top 3 sectors
    cards = ""
    medal = ["🥇", "🥈", "🥉"]
    for i, (s, v, a) in enumerate(top_sectors(d)):
        ins = " · ".join(f'<b>{e(x["sym"])}</b> {updown(x.get("ret"))}' for x in v.get("top_in", [])[:3])
        trail = " → ".join(f"#{x}" for x in (a.get("trail") or [])[-4:])
        cards += (f'<tr><td style="padding:10px 12px;border:1px solid {LINE};border-left:4px solid {GREEN};border-radius:8px;background:#fff">'
                  f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                  f'<td style="font-size:15px;font-weight:800;color:{INK}">{medal[i] if i < 3 else ""} {e(s)} {pill(v.get("label", ""), GREEN)}</td>'
                  f'<td style="text-align:right;font-size:15px;font-weight:800;color:{GREEN}">{e(smn(v["net"]))}</td></tr>'
                  f'<tr><td style="font-size:12px;color:{MUTED};padding-top:3px">{v["net_pct"]:.0%} of its turnover was net buying · {v["up"]} shares up / {v["down"]} down · avg share {updown(v.get("ret"))}'
                  + (f' · weekly rank {e(trail)}' if trail else "")
                  + f'</td><td style="text-align:right;padding-top:3px">{bar(v["net_pct"], GREEN)}</td></tr>'
                  f'<tr><td colspan="2" style="font-size:12.5px;padding-top:6px">Money came in through: {ins}</td></tr></table></td></tr>'
                  f'<tr><td style="height:8px"></td></tr>')
    sec2 = f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:separate">{cards}</table>'

    # 3. top 10 buys
    rows = ""
    for i, r in enumerate(top_buys(d), 1):
        o, p = r["s"], r["s"].get("plan") or {}
        fl = "".join(pill(t, c) for t, c in flags(r))
        rows += ("<tr>" + td(f'<b style="color:{MUTED}">{i}</b>')
                 + td(f'<b style="font-size:14px">{e(r["sym"])}</b><br><span style="color:{MUTED};font-size:11.5px">{e(r["sector"])}</span>'
                      + (f"<br>{fl}" if fl else ""))
                 + td(f'<b>{nw(tk(r["close"]))}</b><br>{updown(r.get("chg"))}', True)
                 + td(f'{nw(tk(p.get("take_profit")))}<br><span style="color:{GREEN};font-size:11.5px">{pct(o.get("target_dist"))}</span>', True)
                 + td(f'{nw(tk(p.get("stop")))}<br><span style="color:{RED};font-size:11.5px">{pct(-o["stop_dist"]) if o.get("stop_dist") is not None else "–"}</span>', True)
                 + td(f'<b style="color:{GREEN}">{o["hit"] * 100:.0f}%</b> <span style="color:{MUTED};font-size:11px">vs {o["stop_p"] * 100:.0f}%</span>{bar(o["hit"], GREEN, 70)}', True)
                 + "</tr>")
    sell_by = ((top_buys(d)[:1] or [{}])[0].get("s", {}).get("plan") or {}).get("sell_by")
    sec3 = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">'
            f'<tr>{th("#")}{th("Share")}{th("Price", True)}{th("Take-profit", True)}{th("Stop", True)}{th("TP first vs stop", True)}</tr>{rows}</table>'
            + (f'<div style="font-size:11.5px;color:{MUTED};margin-top:6px">Sell by {e(sell_by)} if neither level is hit. ⚠ Chasing = jumped today, ranked lower; '
               f'Must break = a resistance zone sits before the take-profit.</div>' if sell_by else ""))

    # 4. top 10 volume
    vs = top_volume(d)
    mx = max([r["vspike"] for r in vs] or [1])
    VCOL = {"Buy": GREEN, "Sell": RED, "Neutral": MUTED}
    rows = ""
    for i, r in enumerate(vs, 1):
        rows += ("<tr>" + td(f'<b style="color:{MUTED}">{i}</b>')
                 + td(f'<b style="font-size:14px">{e(r["sym"])}</b>' + (" " + pill("1st day", AMBER) if r.get("vfirst") else "")
                      + f'<br><span style="color:{MUTED};font-size:11.5px">{e(r["sector"])}</span>')
                 + td(f'<b>{r["vspike"]:.1f}×</b>{bar(r["vspike"] / mx, AMBER, 70)}', True)
                 + td(e(mn(r.get("val"))), True)
                 + td(f'{nw(tk(r["close"]))}<br>{updown(r.get("chg"))}', True)
                 + td(pill(r["s"]["verdict"], VCOL.get(r["s"]["verdict"], MUTED), True), True) + "</tr>")
    sec4 = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">'
            f'<tr>{th("#")}{th("Share")}{th("Spike", True)}{th("Traded", True)}{th("Price", True)}{th("Tag", True)}</tr>{rows}</table>'
            f'<div style="font-size:11.5px;color:{MUTED};margin-top:6px">Spike = today\'s turnover vs its average over the previous 7 sessions (Tk {VOL_MIN_TK:g} mn+ traded). '
            f'A volume spike is not a buy signal by itself: in the backtest, loud up days did worse than average over the next month.</div>')

    foot = (f'<tr><td style="padding:18px 24px 24px;font-size:11.5px;color:{MUTED};line-height:1.5">'
            + (f'<a href="{e(site)}" style="display:inline-block;background:{INK};color:#fff;text-decoration:none;padding:9px 16px;border-radius:6px;font-weight:700;font-size:13px;margin-bottom:10px">Open the full site →</a><br>' if site else "")
            + 'Model estimates from past prices, not investment advice. Commission is not counted; shares bought can\'t be sold for the next 2 sessions (DSE settlement).</td></tr>')

    body = (head
            + section("🔄", "Sector update", f"Week of {date_txt(f['week']['start'], '%d %b')} · {f['week']['sessions']} session(s) so far", sec1)
            + section("🏆", f"Top {N_SEC} sectors this week", "Ranked by net money (turnover on up days minus down days)", sec2)
            + section("✅", f"Top {N_BUY} Buys", "The site's Top to buy order: 1-month plan, +5% goal", sec3)
            + section("🔥", f"Top {N_VOL} volume spikes", "All shares, biggest jump in turnover first", sec4)
            + foot)
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>DSE daily brief</title></head><body style="margin:0;padding:0;background:{BG};font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:{INK}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}"><tr><td align="center" style="padding:16px 8px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:680px;background:#fff;border-radius:10px;overflow:hidden;border:1px solid {LINE}">'
            f'{body}</table></td></tr></table></body></html>')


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
