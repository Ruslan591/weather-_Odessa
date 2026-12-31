# -*- coding: utf-8 -*-
"""Солнечное сияние по датчикам радиации частных станций и абзацы вечерних итогов о солнце и Луне.

Интервал 10 минут «солнечный», если медиана станций даёт не меньше TH от радиации ясного неба (как на pws.html), солнце выше MIN_EL.
Порог подобран по 59 суткам 01.11-29.12.2026 против группы 55SSS SYNOP 33837 (средняя ошибка около 0,7 ч).
Поправка: отношение «метеостанция / станции» за последние WINDOW суток с обоими значениями, хранится в sun_cal.json."""
import json
import math
import os
import re
import statistics
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CAL = os.path.join(HERE, "sun_cal.json")
SIDS = ("IODESA138", "IODESS44", "IODESS16", "IODESS31", "IODESS37")   # IKRASN91 читает вдвое ниже, IODESS41 с провалами
TH, MIN_EL, K0, WINDOW = 0.70, 8.0, 0.82, 30
SYNOP = "https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/data/synop_%d.txt"


def elevation(t):
    n = t.timestamp() / 86400 + 2440587.5 - 2451545.0
    L = (280.46 + .9856474 * n) % 360
    g = math.radians((357.528 + .9856003 * n) % 360)
    lam = math.radians(L + 1.915 * math.sin(g) + .02 * math.sin(2 * g))
    e = math.radians(23.439 - 4e-7 * n)
    ra = math.atan2(math.cos(e) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(e) * math.sin(lam))
    gm = (6.697375 + .0657098242 * n + t.hour + t.minute / 60) % 24
    ha = math.radians((gm * 15 + 30.733 - math.degrees(ra)) % 360)
    la = math.radians(46.477)
    return math.degrees(math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)))


def clearsky(el):
    s = math.sin(math.radians(el))
    am = 1 / (s + .50572 * (el + 6.07995) ** -1.6364)
    return 1361 * 0.7 ** (am ** .678) * s


def estimate(obs, day, tz):
    """obs: {станция: [(время UTC, Вт/м2)]}. -> (часы, {час по Киеву: часы сияния}) или None, если покрытие светлого времени меньше 80%."""
    t = datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(timezone.utc)
    end = t + timedelta(hours=23, minutes=50)
    bins = {}
    for sid in SIDS:
        for ts, v in obs.get(sid, []):
            if v is None or not t <= ts < end:
                continue
            el = elevation(ts)
            if el > 1:
                bins.setdefault(int(ts.timestamp() // 600), {}).setdefault(sid, []).append(v / clearsky(el))
    k, all_, cov, sunny, hours = int(t.timestamp() // 600), 0, 0, 0, {}
    for k in range(k, k + 144):
        mid = datetime.fromtimestamp(k * 600 + 300, timezone.utc)
        if elevation(mid) <= MIN_EL:
            continue
        all_ += 1
        s = bins.get(k, {})
        if len(s) < 3:
            continue
        cov += 1
        if statistics.median(max(v) for v in s.values()) >= TH:
            sunny += 1
            h = mid.astimezone(tz).hour
            hours[h] = hours.get(h, 0) + 1 / 6.0
    if not all_ or cov / all_ < 0.8:
        return None
    return sunny / 6.0 * all_ / cov, hours


def gmc_hours(day, log=print):
    """Часы сияния по метеостанции за сутки day: группа 55SSS в сводке 03 UTC следующих суток. -> float или None."""
    nxt = day + timedelta(days=1)
    try:
        with urllib.request.urlopen(urllib.request.Request(SYNOP % nxt.year, headers={"User-Agent": "weather-tg/1.0"}), timeout=40) as r:
            text = r.read().decode("utf-8", "replace")
    except Exception as e:
        log("солнце: SYNOP недоступен (%s)" % type(e).__name__)
        return None
    head = "33837,%d,%02d,%02d,03," % (nxt.year, nxt.month, nxt.day)
    for line in text.split("\n"):
        if line.startswith(head) and " 333 " in line:
            m = re.search(r"(?:^| )55([0-2]\d\d)\b", line.split(" 333 ", 1)[1])
            if m:
                return int(m.group(1)) / 10.0
    return None


def load_cal():
    try:
        with open(CAL, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def factor(cal):
    pairs = [v for _, v in sorted(cal.items()) if v.get("est") is not None and v.get("gmc") is not None][-WINDOW:]
    est = sum(p["est"] for p in pairs)
    return min(1.2, max(0.5, sum(p["gmc"] for p in pairs) / est)) if len(pairs) >= 10 and est >= 10 else K0


def _num(h):
    return ("%d" % h) if h == int(h) else ("%.1f" % h).replace(".", ",")


def _hours_word(h, genitive):
    if h != int(h):
        return "часа"
    n = int(h)
    if genitive:   # «около 1 часа», «около 5 часов»
        return "часа" if n % 10 == 1 and n % 100 != 11 else "часов"
    return "час" if n % 10 == 1 and n % 100 != 11 else "часа" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "часов"


def sun_text(hours, length, yesterday):
    """hours: оценка за сегодня (кратно 0,5); length: световой день (timedelta); yesterday: часы по метеостанции за вчера или None."""
    n = int(length.total_seconds() // 60)
    if hours < 0.5:
        text = "☀️ Солнца сегодня практически не было."
    else:
        text = "☀️ Солнце светило сегодня около %s %s при световом дне в %d часов %d минут." % (_num(hours), _hours_word(hours, True), n // 60, n % 60)
    if yesterday is not None:
        text += (" Вчера метеостанция Гидрометцентра солнца не зафиксировала." if yesterday == 0
                 else " Вчера метеостанция Гидрометцентра насчитала %s %s сияния." % (_num(yesterday), _hours_word(yesterday, False)))
    return text


def evening(st, ln, save=True, log=print):
    """-> (абзац о солнце или None, данные для сцены видео или None). st: наблюдения станций за сегодня."""
    import weather_tg_ai as ai
    day, tz = ln.date(), ln.tzinfo
    cal = load_cal()
    prev = day - timedelta(days=1)
    yesterday = gmc_hours(prev, log)
    if yesterday is not None and prev.isoformat() in cal:
        cal[prev.isoformat()]["gmc"] = yesterday
    obs = {sid: [(o["ts"], o.get("sr")) for o in s["obs"]] for sid, s in st.items()}
    est = estimate(obs, day, tz)
    if est:
        cal.setdefault(day.isoformat(), {})["est"] = round(est[0], 2)
    if save:
        with open(CAL, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(cal.items())[-120:]), f, indent=1)
    if not est:
        log("солнце: данных датчиков мало, абзаца не будет")
        return None, None
    k = factor(cal)
    _, rise, sset, _ = ai.light_times(ln)
    hours = round(min(est[0] * k, (sset - rise).total_seconds() / 3600) * 2) / 2
    log("солнце: датчики %.1f ч, поправка %.2f, в тексте %s ч; метеостанция вчера %s" % (est[0], k, _num(hours), yesterday))
    n = int((sset - rise).total_seconds() // 60)
    info = {"hours": hours, "bars": {str(h): round(min(1.0, v), 2) for h, v in est[1].items()}, "day": "%d:%02d" % (n // 60, n % 60), "yesterday": yesterday}
    return sun_text(hours, sset - rise, yesterday), info


def add_evening(text, parts, st, ln, save=True, log=print):
    """Добавляет в вечерние итоги абзацы о солнце и Луне перед блоком «Подробно»."""
    add = []
    try:
        t, info = evening(st, ln, save, log)
        if t:
            add.append(t)
            parts["shine"] = info
    except Exception as e:
        log("солнце: абзац не построен (%s: %s)" % (type(e).__name__, str(e)[:100]))
    try:
        import weather_tg_astro as astro
        add.append("🌙 " + astro.paragraph(ln.date(), ln.tzinfo, 21))
    except Exception as e:
        log("луна: абзац не построен (%s: %s)" % (type(e).__name__, str(e)[:100]))
    if not add:
        return text
    i = text.find("<blockquote")
    block = "\n\n".join(add) + "\n\n"
    return text[:i] + block + text[i:] if i >= 0 else text + "\n\n" + block.strip()
