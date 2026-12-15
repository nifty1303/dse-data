"""Send today's top 5 Buys by email and/or WhatsApp.

    python notify.py                      # reads site/data/summary.json (right after analyze.py)
    python notify.py --url <site url>     # reads the published site's data (evening message)
    python notify.py --dry-run            # print the message only

Channels are switched on by environment variables (GitHub repository secrets); any that are missing are skipped:
  Email (e.g. Gmail with an app password):  MAIL_USERNAME, MAIL_PASSWORD, MAIL_TO (comma-separated),
                                            optional MAIL_SERVER (default smtp.gmail.com), MAIL_PORT (465)
  WhatsApp (CallMeBot, free, personal use): WHATSAPP_PHONE (with country code, e.g. +8801...), WHATSAPP_APIKEY
Nothing is sent on a day without new trading data (holiday), unless --force.
"""

import argparse
import json
import os
import smtplib
import ssl
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

NON_SHARE = {"Corporate Bond", "Debenture"}     # as on the site's Top picks
TOP_N = 5


def load(url):
    if url:
        with urllib.request.urlopen(url.rstrip("/") + "/data/summary.json", timeout=60) as r:
            return json.load(r)
    with open("site/data/summary.json") as f:
        return json.load(f)


def tk(x):
    return "–" if x is None else (f"Tk {x:,.2f}" if x < 100 else f"Tk {x:,.1f}")


def pct(x, d=1):
    return "–" if x is None else f"{x * 100:+.{d}f}%"


def date_txt(s):
    return datetime.strptime(s, "%Y-%m-%d").strftime("%a %d %b %Y")


def top_buys(d, n=TOP_N):
    """The site's Top 20 to buy order (all sectors): Buys by Buy-list score, best first."""
    b = [r for r in d["stocks"] if r["s"]["verdict"] == "Buy" and r["sector"] not in NON_SHARE]
    return sorted(b, key=lambda r: -r["s"]["score"])[:n]


def message(d, site):
    when = "preliminary (about 3 PM)" if d.get("run") == "prelim" else "final"
    mood = d.get("mood") or {}
    lines = [f"DSE top {TOP_N} Buys · {date_txt(d['asof'])} · {when}",
             f"Market mood: {mood.get('label', '–')} ({mood.get('score', '–')}/100, {mood.get('trend', '')})"]
    if mood.get("warning"):
        lines.append("⚠ " + mood["warning"])
    picks = top_buys(d)
    if not picks:
        lines.append("\nNo share is tagged Buy today.")
    for i, r in enumerate(picks, 1):
        o, p = r["s"], r["s"].get("plan") or {}
        flags = []
        if r.get("entry") and r["entry"].get("lab") == "chasing":
            flags.append("⚠ chasing (jumped today)")
        if o.get("room") in ("tight", "capped") and r.get("res"):
            flags.append(f"must break {tk(r['res'].get('lo'))}")
        pats = r.get("pat") or []
        if pats:
            bull = sum(x["sig"] == "bull" for x in pats); bear = sum(x["sig"] == "bear" for x in pats)
            flags.append("patterns " + ("bullish" if bull > bear else "bearish" if bear > bull else "mixed"))
        lines += ["",
                  f"{i}. {r['sym']}  {tk(r['close'])} ({pct(r.get('chg'))} today) · {r['sector']}",
                  f"   Buy up to {tk(p.get('entry_hi'))} · take-profit {tk(p.get('take_profit'))} ({pct(o.get('target_dist'))}) · "
                  f"stop {tk(p.get('stop'))} ({pct(-o['stop_dist'] if o.get('stop_dist') is not None else None)})",
                  f"   Chance: take-profit first {o['hit'] * 100:.0f}% vs stop first {o['stop_p'] * 100:.0f}% · sell by {p.get('sell_by', '–')}"]
        if flags:
            lines.append("   " + " · ".join(flags))
    lines += ["", f"Full picture: {site}" if site else "",
              "Model estimates, not advice. Commission not counted; shares bought can't be sold for 2 sessions."]
    return "\n".join(l for l in lines if l is not None)


def send_email(subject, body):
    user, pw, to = os.environ.get("MAIL_USERNAME"), os.environ.get("MAIL_PASSWORD"), os.environ.get("MAIL_TO")
    if not (user and pw and to):
        print("email: not set up (MAIL_USERNAME / MAIL_PASSWORD / MAIL_TO), skipped")
        return True
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(body)
    host, port = os.environ.get("MAIL_SERVER") or "smtp.gmail.com", int(os.environ.get("MAIL_PORT") or 465)
    try:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60) as s:
            s.login(user, pw)
            s.send_message(msg)
        print("email: sent")
        return True
    except Exception as e:
        print(f"email: FAILED ({type(e).__name__}: {e})")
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
    except Exception as e:
        print(f"whatsapp: FAILED ({type(e).__name__})")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="published site URL to read the data from")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="send even if the data is not from today")
    a = ap.parse_args()
    d = load(a.url)
    today = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%Y-%m-%d")   # Dhaka
    if d["asof"] != today and not (a.force or a.dry_run):
        print(f"data is from {d['asof']}, not today ({today}): no trading today, nothing sent")
        return
    site = a.url or os.environ.get("SITE_URL", "")
    body = message(d, site)
    subject = body.split("\n", 1)[0]
    if a.dry_run:
        print(body)
        return
    ok = send_email(subject, body) & send_whatsapp(body)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
