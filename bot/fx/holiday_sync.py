# -*- coding: utf-8 -*-
"""holiday_sync.py: RoboForex holiday announcements -> holidays_auto.json (R StocksTrader: currency pairs and US500, UTC).
Cron every 6 h. holidays.json (manual) stays; fx_sched takes both. Anything not understood goes to "warnings"."""
import datetime as dt, html, json, os, re, sys, time, urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "holidays_auto.json")
BASE = "https://roboforex.com/about/company/news/"
SRV = ZoneInfo("Europe/Athens")          # broker server time (UTC+2 winter, +3 summer)
UTC = dt.timezone.utc
HEADS = {"closures": "currency pairs", "us500": "US500"}
NAMES = {"thanksgiving": "День благодарения в США", "good friday": "Страстная пятница", "easter": "Пасха",
         "independence": "День независимости США", "labor day": "День труда в США", "memorial": "День памяти в США",
         "juneteenth": "Джунтинс (США)", "luther king": "День Мартина Лютера Кинга (США)",
         "president": "День президентов США"}


def reason(lines, day):
    """Why the broker is closed on this day, in Russian; an unknown holiday keeps the broker's wording."""
    h = next((l.split(":", 1)[1].strip() for l in lines if l.startswith("Holiday:")), "")
    low = h.lower()
    if "christmas" in low or "new year" in low:
        if (day.month, day.day) >= (12, 30) or (day.month, day.day) <= (1, 3): return "Новый год"
        return "Рождество"
    return next((v for k, v in NAMES.items() if k in low), h)


def get(url):
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60)
    return r.read().decode("utf-8", "replace")


def text(page):
    t = re.sub(r"(?s)<(script|style).*?</\1>", "", page)
    t = re.sub(r"</(li|p|h[1-6]|div|tr)>|<br\s*/?>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ").replace("\u2013", "-").replace("\u2014", "-")
    return [l.strip() for l in t.split("\n") if l.strip()]


def clock(h, m, ap): return int(h) % 12 + (12 if ap.upper() == "PM" else 0), int(m)


def parse(lines, warn, src):
    """-> {"closures": [(from, to)], "us500": [...]} in epoch seconds, from the R StocksTrader part of one article."""
    out = {k: [] for k in HEADS}
    start = next((i for i, l in enumerate(lines) if l.startswith("R StocksTrader platform")), None)
    if start is None: return out
    key = None
    for l in lines[start + 1:]:
        if l.startswith(("Sincerely", "Please take note", "MetaTrader")): break
        if l.lower().startswith("schedule for trading"):
            key = next((k for k, w in HEADS.items() if w in l), None); continue
        if not key: continue
        m = re.match(r"(\d\d)/(\d\d)/(\d{4})\s*-\s*(.+)$", l)
        if not m:
            if re.search(r"\d\d[./]\d\d", l): warn.append("%s: не разобрана строка «%s»" % (src, l[:80]))
            continue
        day = dt.datetime(int(m[3]), int(m[2]), int(m[1]), tzinfo=SRV); what = m[4].lower()
        t = re.search(r"at (\d{1,2}):(\d\d)\s*(am|pm)", what)
        a, b = day, day + dt.timedelta(days=1)
        if what.startswith("no trading"): pass
        elif t and ("stop" in what or "close" in what): h, mi = clock(*t.groups()); a = day.replace(hour=h, minute=mi)
        elif t and ("start" in what or "open" in what): h, mi = clock(*t.groups()); b = day.replace(hour=h, minute=mi)
        elif "as usual" in what or "normal" in what: continue
        else:
            warn.append("%s: не разобрана строка «%s»" % (src, l[:80])); continue
        out[key].append((int(a.timestamp()), int(b.timestamp()), reason(lines, day)))
    return out


def merge(iv):
    res = []
    for a, b, why in sorted(set(iv)):
        if res and a <= res[-1][1]: res[-1][1] = max(res[-1][1], b); res[-1][2] = res[-1][2] or why
        else: res.append([a, b, why])
    return res


def fmt(t): return dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d %H:%M")


def main():
    now = time.time(); warn = []; found = {k: [] for k in HEADS}; used = []
    try: old = json.load(open(OUT))
    except Exception: old = {}
    try:
        links = sorted(set(re.findall(r"news/show/((\d+)-schedule[a-z0-9-]*)", get(BASE))), key=lambda x: int(x[1]))[-6:]
        if not links: raise RuntimeError("в списке новостей нет объявлений о расписании")
        for slug, num in links:
            got = parse(text(get(BASE + "show/" + slug + "/")), warn, num)
            for k in HEADS: found[k] += got[k]
            used.append(slug); time.sleep(2)
        ok = True
    except Exception as e:
        warn.append("не прочитал сайт брокера: %s" % str(e)[:150]); ok = False
    res = {"ok": ok, "checked": fmt(now), "updated": fmt(now) if ok else old.get("updated"), "sources": used if ok else old.get("sources", []), "warnings": warn}
    for k in HEADS:          # a failed read keeps what was known
        res[k] = [{"from": fmt(a), "to": fmt(b), "reason": why} for a, b, why in merge(found[k]) if b > now - 7 * 86400] if ok else old.get(k, [])
    json.dump(res, open(OUT + ".tmp", "w"), ensure_ascii=False, indent=1); os.replace(OUT + ".tmp", OUT)
    print(json.dumps(res, ensure_ascii=True))


if __name__ == "__main__":
    main()
