#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Утренний выпуск и вечерние итоги для Telegram-канала погоды Одессы.

Концепция и правила: docs/topics/weather_tg_channel.md (раздел «Дизайн ленты»).
Запуск на VPS по cron (/etc/cron.d/weather-tg), часы указаны в UTC для зимы и лета,
скрипт сам проверяет местный час (Киев) и не отправляет лишнего:
    python3 weather_tg_issue.py morning [--dry] [--force]
    python3 weather_tg_issue.py evening [--dry] [--force]
Прогноз только по Ансамблю (в тексте слово «Ансамбль» не пишем).
Состояние выпусков (для сравнения «обещали / вышло»): /opt/weather-tg/issue_state.json
"""
import math
import json
import os
import random
import re
import statistics
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weather_tg_channel as ch  # noqa: E402

KYIV = ch.KYIV
MORNING_H = 6        # местный час утреннего выпуска (ежедневно; позже опросить подписчиков)
EVENING_H = 21       # местный час вечерних итогов
ISSUE_SILENT = True  # выпуски без звука (предупреждения остаются со звуком)
ISSUE_STATE = os.path.join(ch.BASE, "issue_state.json")
HIST_DAYS = 30
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]
WDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
SKY = {0: "ясно", 1: "малооблачно", 2: "облачно с прояснениями", 3: "пасмурно"}
SNOW = {71, 73, 75, 77, 85, 86}


# ---------- форматирование ----------
def tv(x, nd=0):
    """Температура со знаком: +7 / −3 / 0 (без единиц)."""
    if x is None:
        return "—"
    r = round(x, nd)
    s = ("%.1f" % abs(r)).replace(".", ",") if nd else "%d" % abs(r)
    return "+" + s if r > 0 else ("−" + s if r < 0 else "0")


def mm_txt(x):
    return ch.f1(x) if x < 10 else ch.f0(x)


def date_ru(d):
    return "%d %s, %s" % (d.day, MONTHS[d.month - 1], WDAYS[d.weekday()])


def hhmm(dt):
    return dt.astimezone(KYIV).strftime("%H:%M")


def esc(s):
    return ch.esc(s)


def pick(rng, variants):
    return variants[rng.randrange(len(variants))]


def feels(t, w):
    """Ощущаемая: охлаждение ветром при T<=10 и ветре >4,8 км/ч, иначе = T."""
    if t is None:
        return None
    v = (w or 0) * 3.6
    if t <= 10 and v > 4.8:
        return 13.12 + 0.6215 * t - 11.37 * v ** 0.16 + 0.3965 * t * v ** 0.16
    return t


def clothes(f):
    if f <= -10:
        return "тёплая куртка, шапка, шарф и перчатки"
    if f <= -3:
        return "зимняя куртка, шапка и перчатки"
    if f <= 3:
        return "тёплая куртка и шапка"
    if f <= 9:
        return "куртка, лучше шапка или капюшон"
    if f <= 15:
        return "лёгкая куртка или плотная кофта"
    if f <= 21:
        return "кофта или рубашка, к вечеру пригодится что-то сверху"
    if f <= 27:
        return "лёгкая одежда, футболка"
    return "лёгкая одежда, головной убор и вода с собой"


from weather_tg_ai import OUTFITS, outfit, join_items as _join  # noqa: E402
_UNDO = {"шапку": "шапку можно снять", "шарф": "шарф можно убрать", "перчатки": "перчатки можно снять"}


def clothes_line(fm, fd, fe):
    """Ненавязчивая строка про одежду: утро и вечер против дня (ощущаемая температура)."""
    cold = min([x for x in (fm, fe) if x is not None] or [fd])
    A = outfit(cold)
    if A is None or fd is None:
        return "🧥 По погоде подойдёт: %s." % clothes(cold if fd is None else min(cold, fd))
    items_a = [A[1]] + list(A[3])
    B = outfit(fd)
    undo = [_UNDO[e] for e in A[3] if B is None or e not in B[2]]
    lighter = B is None or B[0] < A[0]
    if fd - cold >= 4 and (undo or lighter):
        parts = list(undo)
        if lighter:
            parts.append("а куртку сменить на более лёгкую" if undo else "куртку можно сменить на более лёгкую")
        return "🧥 Утром и вечером лучше надеть %s. Днём, когда потеплеет, %s." % (_join(items_a), ", ".join(parts))
    return "🧥 Лучше надеть %s." % _join(items_a)


# ---------- данные станций ----------
def collect(env, now):
    keys = [k for k in env.get("WU_KEYS", "").split(",") if k]
    start = int(time.time() // 600)
    out = {}
    for sid, name in ch.STATIONS:
        raw = ch.fetch_station(sid, keys, start)
        time.sleep(0.3)
        obs = [p for p in (ch.parse_obs(o) for o in (raw or [])) if p]
        obs.sort(key=lambda o: o["ts"])
        ch.wet_flags(obs)   # очистка сбоев датчика осадков (ptot, dp, int)
        if obs and (now - obs[-1]["ts"]) < timedelta(hours=3):
            out[sid] = {"name": name, "obs": obs}
    return out


def city_series(st, key, t0, t1):
    """Медиана по станциям в 10-минутных корзинах: [(время UTC, значение)]."""
    b = {}
    for sid, s in st.items():
        for o in s["obs"]:
            v = o.get(key)
            if v is None or not (t0 <= o["ts"] < t1):
                continue
            if key == "p":
                v += ch.P_OFFSET.get(sid, 0.0)
            b.setdefault(int(o["ts"].timestamp() // 600), []).append(v)
    need = 2 if len(st) >= 2 else 1
    return sorted((datetime.fromtimestamp(k * 600, timezone.utc), statistics.median(v))
                  for k, v in b.items() if len(v) >= need)


def station_extreme(st, key, t0, t1, fn):
    """Станция с экстремумом (fn = max/min): (значение, имя, время).
    Для порывов одиночный выброс (в 1,6 раза выше следующей станции) отбрасывается."""
    per = []
    for sid, s in st.items():
        best = None
        for o in s["obs"]:
            v = o.get(key)
            if v is None or not (t0 <= o["ts"] < t1):
                continue
            if best is None or fn(v, best[0]) == v and v != best[0]:
                best = (v, s["name"], o["ts"])
        if best:
            per.append(best)
    if not per:
        return None
    per.sort(key=lambda x: -x[0] if fn is max else x[0])
    if key == "gust" and len(per) >= 3 and per[0][0] > 1.6 * per[1][0]:
        return per[1]
    return per[0]


# ---------- прогноз по Ансамблю ----------
def dayfc(hours, a, b):
    """Сводка по прогнозу на окно [a, b] (aware datetime)."""
    H = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
    if not H:
        return None
    tmx = max(H, key=lambda h: h["T"])
    tmn = min(H, key=lambda h: h["T"])
    wl = [h for h in H if h["W"] is not None]
    gl = [h for h in H if h["G"] is not None]
    pl = [h for h in H if h["P"] is not None]
    R = [h for h in hours if a < h["dt"] <= b and h["R"] is not None]
    wet = [h for h in R if h["R"] >= ch.FC_MIN_MM]
    groups = []
    for h in wet:
        if groups and (h["dt"] - groups[-1]["last"]) <= timedelta(hours=2):
            g = groups[-1]
            g["last"] = h["dt"]
            g["mm"] += h["R"]
            g["peak"] = max(g["peak"], h["R"])
        else:
            groups.append({"first": h["dt"] - timedelta(hours=1), "last": h["dt"], "mm": h["R"], "peak": h["R"]})
    codes = [int(h["C"]) for h in H if h["C"] is not None]
    cc = Counter(c for c in codes if c in SKY)
    sky = SKY[cc.most_common(1)[0][0]] if cc else None
    if sky in ("пасмурно", "облачно с прояснениями"):   # код погоды не различает ярусы: уточняем по слоям облачности
        try:
            import weather_tg_outlook as _ol
            sky = _ol.window_sky(a, b, _ol.fetch_extra(ch.log)) or sky
        except Exception:
            pass
    fog = sum(1 for c in codes if c in (45, 48)) >= 2
    snow = any(c in SNOW for c in codes) or (bool(wet) and tmx["T"] <= 0.5)
    return {
        "H": H, "tmax": tmx["T"], "tmax_t": tmx["dt"], "tmin": tmn["T"], "tmin_t": tmn["dt"],
        "wmax": max(wl, key=lambda h: h["W"]) if wl else None,
        "gmax": max(gl, key=lambda h: h["G"]) if gl else None,
        "pmin": min(pl, key=lambda h: h["P"]) if pl else None,
        "pmax": max(pl, key=lambda h: h["P"]) if pl else None,
        "rain": sum(h["R"] for h in R), "groups": groups, "sky": sky, "fog": fog, "snow": snow,
    }


def near(hours, dt):
    c = [h for h in hours if h["T"] is not None]
    return min(c, key=lambda h: abs((h["dt"] - dt).total_seconds())) if c else None


def precip_word(d):
    return "снег" if d["snow"] else "дождь"


def rain_phrase(d):
    """Осадки одной фразой: «дождь около 15:00–18:00, до 1,2 мм» или None."""
    if not d["groups"]:
        return None
    w = precip_word(d)
    gs = d["groups"][:2]
    per = " и ".join("%s–%s" % (hhmm(g["first"]), hhmm(g["last"])) if (g["last"] - g["first"]) >= timedelta(hours=2)
                     else "около %s" % hhmm(g["last"] - timedelta(minutes=30)) for g in gs)
    peak = max(g["peak"] for g in d["groups"])
    if peak <= 0.2:
        return "%s %s" % ("слабый снег" if d["snow"] else "слабая морось", per)
    if d["rain"] < 0.5:
        return None
    kind = "небольшой %s" % w if d["rain"] < 1.0 else ("сильный %s" % w if (peak >= 4.0 or d["rain"] >= 15.0) else w)
    return "%s %s, всего ~%s мм" % (kind, per, mm_txt(d["rain"]))



# ---------- море ----------
PIPE_DATA = "/opt/weather-pipeline/repo/data"
SST_WINDOW_DAYS, SST_MIN_N = 30, 10   # как в marine.js


def wave_word(h):
    """Единая шкала волнения (прибойная зона, видимая акватория): до 10 см штиль;
    10–30 лёгкая рябь; 30–50 небольшие; 50–100 заметные (уже видимая волна); выше 1 м шторм."""
    if h < 0.1:
        return "почти штиль"
    if h < 0.3:
        return "лёгкая рябь"
    if h < 0.5:
        return "небольшие волны"
    if h <= 1.0:
        return "заметные волны"
    if h <= 2.0:
        return "шторм"
    return "сильный шторм"


def sea_facts(now):
    """Море: температура воды с поправкой по ГМЦ ЧАМ (как marine.js), волны, ветер над морем. None, если данных нет."""
    try:
        hist = json.load(open(os.path.join(PIPE_DATA, "marine_history.json"), encoding="utf-8"))
        tel = json.load(open(os.path.join(PIPE_DATA, "hmcbas_telegram_sea_temp.json"), encoding="utf-8"))
    except Exception as e:
        ch.log("issue: нет данных моря: %s" % e)
        return None
    pts = []
    for o in hist:
        try:
            pts.append((datetime.fromisoformat(o["time"]), o))
        except Exception:
            continue
    if not pts:
        return None
    last_t, last = pts[-1]
    if (now - last_t) > timedelta(hours=4):
        return None
    sst_pts = [(t, o["sst"]) for t, o in pts if o.get("sst") is not None]
    diffs = []
    since = now - timedelta(days=SST_WINDOW_DAYS)
    for e in tel:
        try:
            ts = datetime.fromisoformat(e["timestamp"])
        except Exception:
            continue
        if e.get("sea_temp") is None or ts < since:
            continue
        near_ = min(sst_pts, key=lambda x: abs((x[0] - ts).total_seconds()), default=None)
        if near_ and abs((near_[0] - ts).total_seconds()) <= 3 * 3600:
            diffs.append(near_[1] - e["sea_temp"])
    raw = last.get("sst")
    bias = statistics.mean(diffs) if len(diffs) >= SST_MIN_N else None
    sst = round(raw - bias, 1) if (raw is not None and bias is not None) else raw
    day_ago = None
    old = [(abs((t - (last_t - timedelta(hours=24))).total_seconds()), o["sst"]) for t, o in pts if o.get("sst") is not None]
    if old:
        dd, v = min(old)
        if dd <= 3 * 3600 and raw is not None and bias is not None:
            day_ago = round(raw - bias, 1) - round(v - bias, 1)
    return {"sst": sst, "d24": day_ago, "wave": last.get("waveH"), "wave_dir": last.get("waveDir"), "period": last.get("wavePeriod"),
            "swell": last.get("swellH"), "wind": last.get("seaWindSpeed"), "gust": last.get("seaWindGust"), "wind_dir": last.get("seaWindDir"),
            "corrected": bias is not None, "bias": bias}


def sea_line(sea):
    if not sea or (sea["sst"] is None and sea["wave"] is None):
        return None
    bits = []
    if sea["sst"] is not None:
        b = "вода %s°" % tv(sea["sst"], 1)
        if sea["d24"] is not None and abs(sea["d24"]) >= 0.2:
            b += " (за сутки %s°)" % tv(sea["d24"], 1)
        bits.append(b)
    if sea["wave"] is not None:
        bits.append("волны %s м, %s" % (ch.f1(sea["wave"]), wave_word(sea["wave"])))
    if sea["wind"] is not None:
        bits.append(("%s ветер над морем %s м/с" % (ch.compass_word(sea["wind_dir"]), ch.f0(sea["wind"]))) if sea["wind_dir"] is not None
                    else "ветер над морем %s м/с" % ch.f0(sea["wind"]))
    return "🌊 Море: " + ", ".join(bits) + "."


def sea_wind_word(w):
    return "лёгкий" if w < 3.4 else "слабый" if w < 5.5 else "умеренный" if w < 8.0 else "довольно сильный" if w < 10.8 else "сильный" if w < 13.9 else "очень сильный"


def sea_now_line(sea):
    """Текущее море к посту ГМЦ (после вердикта): «🌊 На море умеренное волнение, высота волн 0,6 м, ветер слабый, 4 м/с, температура воды +5,5°C.» None, если данных нет."""
    if not sea:
        return None
    bits = []
    if sea["wave"] is not None:
        bits.append("%s, высота волн %s м" % (wave_word(sea["wave"]), ch.f1(sea["wave"])))
    if sea["wind"] is not None:
        bits.append("ветер %s, %s м/с" % (sea_wind_word(sea["wind"]), ch.f0(sea["wind"])))
    if sea["sst"] is not None:
        bits.append("температура воды %s°C" % tv(sea["sst"], 1))
    if not bits:
        return None
    return "🌊 На море " + ", ".join(bits) + "."


def sea_pro(sea):
    if not sea:
        return None
    bits = []
    if sea["period"] is not None:
        bits.append("период волны %s с" % ch.f1(sea["period"]))
    if sea["swell"] is not None:
        bits.append("зыбь %s м" % ch.f1(sea["swell"]))
    if sea["wave_dir"] is not None:
        bits.append("волна идёт с %s" % ch.compass_from(sea["wave_dir"]))
    if sea["gust"] is not None:
        bits.append("порывы над морем до %s м/с" % ch.f0(sea["gust"]))
    bits.append("температура воды скорректирована по данным ГМЦ ЧАМ" if sea["corrected"] else "температура воды по модели, без поправки")
    return "Море: " + ", ".join(bits) + "."


# ---------- утренний выпуск ----------
def rain_headline(rng, d, now):
    """Заголовок про осадки: начало/конец первой группы, а не «придёт около <конец>»."""
    w = precip_word(d)
    g = d["groups"][0]
    start, end = g["first"], g["last"]
    if (end - start) >= timedelta(hours=2):
        if start <= now + timedelta(hours=1):
            return pick(rng, ["Сегодня без зонта не обойтись", "%s с утра, закончится около %s" % (w.capitalize(), hhmm(end))])
        return pick(rng, ["Сегодня без зонта не обойтись", "%s начнётся около %s" % (w.capitalize(), hhmm(start))])
    return pick(rng, ["Сегодня без зонта не обойтись", "%s около %s" % (w.capitalize(), hhmm(end - timedelta(minutes=30)))])


def morning_headline(rng, d, fo, rain_txt, now=None):
    if fo and fo["kind"] == "cold":
        return pick(rng, ["Холодный фронт идёт на Одессу", "К вечеру Одессу накроет холодный фронт"])
    if rain_txt and d["rain"] >= 0.5 and max(g["peak"] for g in d["groups"]) > 0.2:   # морось в заголовке «дождём» не называем
        return rain_headline(rng, d, now or datetime.now(timezone.utc))
    if d["gmax"] and d["gmax"]["G"] >= 12:
        return "Ветреный день: порывы до %s м/с" % ch.f0(d["gmax"]["G"])
    if d["fog"]:
        return "Утро в тумане: осторожнее на дорогах"
    if d["tmax"] <= 0:
        return "Морозный день: до %s°" % tv(d["tmax"])
    if d["tmax"] >= 28:
        return "Жаркий день: до %s°" % tv(d["tmax"])
    if d["sky"] in ("ясно", "малооблачно"):
        return pick(rng, ["Ясный день впереди", "Одесса сегодня на солнце"])
    return "Одесса сегодня: %s, до %s°" % (d["sky"] or "переменно", tv(d["tmax"]))


def morning_lead(rng, d, fo, rain_txt):
    parts = []
    if d["sky"]:
        parts.append("Небо: %s." % d["sky"])
    if fo and fo["kind"] in ("cold", "warm"):
        parts.append("Давление падает, к %s придёт %s атмосферный фронт: %s." % (
            hhmm(fo["tmin"]), "холодный" if fo["kind"] == "cold" else "тёплый",
            "станет холоднее на ~%s °C и усилится ветер" % ch.f0(abs(fo["dT"])) if fo["kind"] == "cold" and fo["dT"] is not None
            else "потеплеет на ~%s °C" % ch.f0(abs(fo["dT"])) if fo["dT"] is not None else "погода сменится"))
    if rain_txt:
        parts.append("Ожидается %s." % rain_txt)
    else:
        parts.append(pick(rng, ["Осадков не ждём.", "Сухо: зонт можно оставить дома."]))
    return " ".join(parts)


def digit_of_day(d, fo, night):
    """Цифра дня только если есть что сказать (сильный ветер, осадки, фронт, резкий контраст); иначе None и строки нет."""
    if d["gmax"] and d["gmax"]["G"] >= 12:
        return "%s м/с (около %s км/ч)" % (ch.f0(d["gmax"]["G"]), ch.f0(d["gmax"]["G"] * 3.6)), "порывы ветра около %s, против такого ветра трудно идти" % hhmm(d["gmax"]["dt"])
    if d["rain"] >= 1.0:
        return "%s мм" % mm_txt(d["rain"]), "столько осадков выпадет за день"
    if fo:
        return "%s гПа" % ch.f1(fo["pmin"]), "минимум давления около %s" % hhmm(fo["tmin"])
    if night and night["spread"] >= 3.0:
        return "%s °C" % ch.f1(night["spread"]), "разница ночных температур между районами города"
    return None


def night_stats(st, now):
    """Ночные минимумы: районы города (разброс считается только по ним), пригород отдельно, медиана по всем."""
    ln = now.astimezone(KYIV)
    t0 = (ln - timedelta(days=1)).replace(hour=21, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    mins, sub = [], []
    for sid, s in st.items():
        v = [o["temp"] for o in s["obs"] if t0 <= o["ts"] <= now and o["temp"] is not None]
        if len(v) < 6:
            continue
        (sub if sid in ch.SUBURB_SIDS else mins).append((min(v), s["name"].replace(" (пригород)", "")))
    if len(mins) < 3:
        return None
    mins.sort()
    allv = [m for m, _ in mins] + [m for m, _ in sub]
    return {"cold": mins[0], "warm": mins[-1], "spread": mins[-1][0] - mins[0][0],
            "city": statistics.median(allv), "suburb": sub}


def build_morning(st, hours, now, ist=None):
    ln = now.astimezone(KYIV)
    rng = random.Random(ln.strftime("%Y-%m-%d") + "m")
    a = ln.replace(hour=7, minute=0, second=0, microsecond=0)
    b = ln.replace(hour=23, minute=0, second=0, microsecond=0)
    hours = ch.latest_wet_hours(hours, now)
    d = dayfc(hours, a, b)
    if not d:
        return None, None, None
    fo = ch.front_outlook(hours, now)
    rain_txt = rain_phrase(d)
    night = night_stats(st, now) if st else None
    h8 = near(hours, a + timedelta(hours=1))
    h20 = near(hours, a + timedelta(hours=13))
    wmx = d["wmax"]["W"] if d["wmax"] else 0
    f_cold = feels(min(h8["T"], d["tmax"]), h8["W"] if h8["W"] is not None else wmx)
    lines = ["🌅 <b>%s</b>" % esc(morning_headline(rng, d, fo, rain_txt, now)),
             "<i>%s</i>" % date_ru(ln), "",
             esc(morning_lead(rng, d, fo, rain_txt)), "",
             "🌡 Утром %s°, днём до %s°, вечером %s°." % (tv(h8["T"]), tv(d["tmax"]), tv(h20["T"] if h20 else None))]
    yd = (ln - timedelta(days=1)).strftime("%Y-%m-%d")
    prev = [x for x in (ist or {}).get("days", []) if x.get("date") == yd and "obs_tmax" in x]
    if prev:
        df = round(d["tmax"], 1) - round(prev[0]["obs_tmax"], 1)
        lines.append("📈 Вчера максимум был %s°, сегодня ожидается до %s° (%s)." % (
            tv(prev[0]["obs_tmax"], 1), tv(d["tmax"], 1), "почти так же" if abs(df) < 0.5 else "максимум на %s° %s" % (ch.f1(abs(df)), "выше" if df > 0 else "ниже")))
    h12 = near(hours, a + timedelta(hours=6))
    w12 = h12["W"] if h12 and h12["W"] is not None else wmx
    fe = feels(h20["T"], h20["W"] if h20["W"] is not None else wmx) if h20 and h20["T"] is not None else None
    lines.append(clothes_line(feels(h8["T"], h8["W"] if h8["W"] is not None else wmx), feels(d["tmax"], w12), fe))
    if rain_txt:
        lines.append("☔ Зонт пригодится: %s." % esc(rain_txt))
    if d["gmax"] and d["gmax"]["G"] >= 8:
        lines.append("💨 Порывы до %s м/с около %s." % (ch.f0(d["gmax"]["G"]), hhmm(d["gmax"]["dt"])))
    if night:
        if night["spread"] >= 1.5:
            lines.append("🌙 Прошедшей ночью между районами разница %s °C: %s — %s°, %s — %s°." % (
                ch.f1(night["spread"]), esc(night["warm"][1]), tv(night["warm"][0], 1), esc(night["cold"][1]), tv(night["cold"][0], 1)))
        else:
            lines.append("🌙 Прошедшей ночью по городу было около %s°." % tv(night["city"]))
        far = [x for x in night.get("suburb", []) if abs(x[0] - night["city"]) >= 1.0]
        if far:
            lines.append("🏘 В пригороде прошедшей ночью: %s." % ", ".join("%s %s°" % (esc(n), tv(m, 1)) for m, n in far))
    sea = sea_facts(now)
    sl = sea_line(sea)
    if sl:
        lines.append(sl)
    dig = digit_of_day(d, fo, night)
    lines.append("")
    if dig:
        lines += ["🔢 <b>Цифра дня:</b> %s — %s." % dig, ""]
    pro = []
    if d["pmin"] and d["pmax"]:
        pro.append("Давление: %s–%s гПа (минимум около %s)." % (ch.f1(d["pmin"]["P"]), ch.f1(d["pmax"]["P"]), hhmm(d["pmin"]["dt"])))
    seq = []
    for hh in (9, 12, 15, 18, 21):
        x = near(hours, ln.replace(hour=hh, minute=0, second=0, microsecond=0))
        if x:
            seq.append("%02d:00 %s°" % (hh, tv(x["T"])))
    pro.append("Температура: " + ", ".join(seq) + ".")
    if d["wmax"]:
        dr = ch.compass_word(d["wmax"]["D"]) + " " if d["wmax"]["D"] is not None else ""
        pro.append("Ветер %sдо %s м/с около %s%s." % (dr, ch.f0(d["wmax"]["W"]), hhmm(d["wmax"]["dt"]),
                   (", порывы до %s м/с" % ch.f0(d["gmax"]["G"])) if d["gmax"] else ""))
    if rain_txt:
        pro.append("Осадки: пик ~%s мм/ч, всего ~%s мм." % (ch.f1(max(g["peak"] for g in d["groups"])), mm_txt(d["rain"])))
    if fo:
        pro.append("Фронт: %s, минимум давления %s гПа около %s, затем %s °C к %s." % (
            {"cold": "холодный", "warm": "тёплый"}.get(fo["kind"], "барическая ложбина"), ch.f1(fo["pmin"]), hhmm(fo["tmin"]),
            tv(fo["T_after"]), hhmm(fo["t_after"])))
    sp = sea_pro(sea)
    if sp:
        pro.append(sp)
    parts = {"head": lines[0], "date": lines[1], "facts": "\n".join(lines[3:]), "pro": "\n".join(pro), "tag": "#утро",
             "headline": re.sub(r"<[^>]+>", "", lines[0])[2:], "days": [ln]}
    lines.append("<blockquote expandable><b>Подробно</b>\n%s</blockquote>" % esc("\n".join(pro)))
    lines += ["", "#утро"]
    rec = {"date": ln.strftime("%Y-%m-%d"), "pred_tmax": round(d["tmax"], 1), "pred_rain": round(d["rain"], 2),
           "pred_tmin": round(d["tmin"], 1)}
    if d.get("pmin"):
        rec["pred_pmin"] = round(d["pmin"]["P"], 1)
    if d.get("gmax"):
        rec["pred_gust"] = round(d["gmax"]["G"], 1)
    return "\n".join(lines), rec, parts


# ---------- вечерние итоги ----------
def gmc_day(ln):
    """Сутки по метеостанции ГМЦ: ночной минимум (срок 06 UTC), дневной максимум (18 UTC), осадки с 20:00 вчера по 20:00 сегодня
    (две 12-часовые группы 6RRRtR). Чего нет в телеграммах, то None."""
    res = {"tmin": None, "tmax": None, "rain": None, "series": []}
    try:
        import weather_tg_synop as sy
        d0 = datetime(ln.year, ln.month, ln.day, tzinfo=timezone.utc)
        terms = sy.fetch_terms(d0 - timedelta(hours=3), ch.log)
        res["series"] = sorted((k, v["temp"]) for k, v in terms.items() if v.get("temp") is not None)
        night, day = terms.get(d0 + timedelta(hours=6)), terms.get(d0 + timedelta(hours=18))
        if night:
            res["tmin"] = night.get("tmin")
        if day:
            res["tmax"] = day.get("tmax")
        if night and day:
            parts12 = [x.get("precip") for x in (night, day) if x.get("precip_h") == 12]
            wet = any((x.get("ww") or "00") >= "50" or (x.get("w1") or 0) >= 5 or (x.get("w2") or 0) >= 5 for x in terms.values())
            if len(parts12) == 2:
                res["rain"] = sum(v or 0.0 for v in parts12)
            elif not wet:   # группы нет и явлений с осадками ни в одном сроке не было
                res["rain"] = 0.0
            elif parts12 and (day.get("precip_h") == 12) and not ((night.get("w1") or 0) >= 5 or (night.get("w2") or 0) >= 5):
                res["rain"] = day.get("precip") or 0.0
    except Exception as e:
        ch.log("issue: сутки ГМЦ не прочитаны (%s: %s)" % (type(e).__name__, str(e)[:80]))
    return res


def day_block(gmc, city_min, city_max, rd_max, dfy=None):
    """Текст о суточных экстремумах и осадках. rd_max: (мм, станция) максимум по городу или None."""
    lo, hi = gmc["tmin"], gmc["tmax"]
    s = []
    if lo is not None and hi is not None:
        s.append("Ночной минимум на метеостанции Гидрометцентра %s°, дневной максимум %s°." % (tv(lo, 1), tv(hi, 1)))
    else:
        lo, hi = city_min, city_max
        s.append("Ночной минимум по городу %s°, дневной максимум %s°." % (tv(lo, 1), tv(hi, 1)))
    if dfy is not None:   # сравнение со вчера в той же фразе, без отдельного пункта (решение пользователя 31.12)
        cmp_ = "как и вчера" if abs(dfy) < 0.5 else "на %s° %s, чем вчера" % (ch.f1(abs(dfy)), "теплее" if dfy > 0 else "холоднее")
        s[0] = s[0][:-1] + " (%s)." % cmp_
    if hi < lo:
        s.append("Необычный ход суток: днём было холоднее, чем ночью.")
    if gmc["tmin"] is not None and gmc["tmax"] is not None:
        diff = []
        if city_min is not None and abs(city_min - gmc["tmin"]) >= 1.5:
            diff.append("ночью %s°" % tv(city_min, 1))
        if city_max is not None and abs(city_max - gmc["tmax"]) >= 2.0:
            diff.append("днём %s°" % tv(city_max, 1))
        if diff:
            s.append("По частным станциям в городе было иначе: %s." % ", ".join(diff))
    g, c = gmc["rain"], rd_max
    if g is None:
        s.append("Осадки по городу: до %s мм (%s)." % (mm_txt(c[0]), c[1]) if c else "Осадков по городским станциям не было.")
    elif g >= 0.1:
        s.append("На метеостанции за сутки выпало %s мм осадков." % mm_txt(g))
        if c and c[0] >= g + 0.3:
            s.append("В городе местами больше: до %s мм (%s)." % (mm_txt(c[0]), c[1]))
    elif c:
        s.append("На метеостанции заметных осадков не было, а в городе выпало до %s мм (%s)." % (mm_txt(c[0]), c[1]))
    else:
        s.append("Осадков за сутки не было.")
    return " ".join(s)


def build_evening(st, hours, now, hist):
    ln = now.astimezone(KYIV)
    rng = random.Random(ln.strftime("%Y-%m-%d") + "e")
    t0 = ln.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    ts = city_series(st, "temp", t0, now + timedelta(minutes=1))
    if len(ts) < 12:
        return None, None, None
    tmx = max(ts, key=lambda x: x[1])
    tmn = min(ts, key=lambda x: x[1])
    gust = station_extreme(st, "gust", t0, now + timedelta(minutes=1), max)
    ps = city_series(st, "p", t0, now + timedelta(minutes=1))
    pt = []
    for sid, s_ in st.items():
        v = [o["ptot"] for o in s_["obs"] if o["ts"] >= t0 and o["ptot"] is not None]
        if v:
            pt.append((max(v), s_["name"], sid))
    rd = ch.rain_day(pt)   # дождь подтверждён только если его видят минимум две станции, одиночный датчик не считается
    had_rain = rd is not None
    rain_max = (rd[0][1], rd[0][0]) if rd else None
    g = gust[0] if gust else 0.0
    t7 = ln.replace(hour=7, minute=0, second=0, microsecond=0)
    ts7 = [x for x in ts if x[0] >= t7]
    ps7 = [x for x in ps if x[0] >= t7]
    gust7 = station_extreme(st, "gust", t7.astimezone(timezone.utc), now + timedelta(minutes=1), max)
    obs_acc = {"obs_tmin": round(min(ts7, key=lambda x: x[1])[1], 1) if ts7 else None,
               "obs_pmin": round(min(ps7, key=lambda x: x[1])[1], 1) if ps7 else None,
               "obs_gust": round(gust7[0], 1) if gust7 else 0.0,
               "obs_rain": round(rain_max[1], 1) if had_rain else 0.0, "had_rain": bool(had_rain)}

    if had_rain and rain_max[1] >= 1.0:
        head = "День под дождём: до %s мм" % mm_txt(rain_max[1])
    elif g >= 12:
        head = "День прошёл на ветру: порывы до %s м/с" % ch.f0(g)
    elif had_rain:
        head = "Кратковременный дождь: до %s мм" % mm_txt(rain_max[1])
    elif tmx[1] - tmn[1] >= 10:
        head = "Контрастный день: от %s° до %s°" % (tv(tmn[1], 1), tv(tmx[1], 1))
    else:
        head = pick(rng, ["Спокойный день: от %s° до %s°" % (tv(tmn[1], 1), tv(tmx[1], 1)), "Итоги дня: максимум %s°" % tv(tmx[1], 1)])
    lines = ["🌙 <b>%s</b>" % esc(head), "<i>%s · итоги дня</i>" % date_ru(ln), ""]
    gmc = gmc_day(ln)
    nt = [x[1] for x in ts if x[0] < ln.replace(hour=8, minute=0, second=0, microsecond=0)]
    dy = [x[1] for x in ts if x[0] >= ln.replace(hour=8, minute=0, second=0, microsecond=0) and x[0] < ln.replace(hour=20, minute=0, second=0, microsecond=0)]
    cmin, cmax = (min(nt) if nt else tmn[1]), (max(dy) if dy else tmx[1])
    yd = (ln - timedelta(days=1)).strftime("%Y-%m-%d")
    prev = [x for x in hist.get("days", []) if x.get("date") == yd and "obs_tmax" in x]
    dfy = (round(tmx[1], 1) - round(prev[0]["obs_tmax"], 1)) if prev else None
    sutki = "🌡 " + esc(day_block(gmc, cmin, cmax, (rain_max[1], rain_max[0]) if had_rain else None, dfy))
    lines.append(sutki)
    if gust and g >= 8:
        lines.append("💨 Самый сильный порыв: %s м/с (%s, %s)." % (ch.f1(g), esc(gust[1]), hhmm(gust[2])))
    else:
        lines.append("💨 Ветер весь день спокойный: максимальный порыв %s м/с." % ch.f1(g))
    sea = sea_facts(now)
    sl = sea_line(sea)
    if sl:
        lines.append(sl)
    # точность прогноза: один параметр случайно + всегда осадки (если были или ожидались)
    today = hist.get("today")
    if today and today.get("date") == ln.strftime("%Y-%m-%d"):
        diff = round(tmx[1], 1) - round(today["pred_tmax"], 1)
        opts = ["tmax"]
        if today.get("pred_tmin") is not None and obs_acc["obs_tmin"] is not None:
            opts.append("tmin")
        if today.get("pred_pmin") is not None and obs_acc["obs_pmin"] is not None:
            opts.append("pmin")
        if today.get("pred_gust") is not None:
            opts.append("gust")
        which = random.Random(ln.strftime("%Y-%m-%d") + "acc").choice(opts)

        if which == "tmax":
            if abs(diff) <= 1.0:
                body = "Прогноз не подвёл: обещали днём %s°, вышло %s°." % (tv(today["pred_tmax"], 1), tv(tmx[1], 1))
            else:
                body = "Утром обещали днём %s°, а вышло %s°: день оказался %s, чем ждали." % (
                    tv(today["pred_tmax"], 1), tv(tmx[1], 1), "теплее" if diff > 0 else "холоднее")
        elif which == "tmin":
            body = "%s минимум %s°, вышло %s°." % ("Прогноз не подвёл: ждали" if abs(obs_acc["obs_tmin"] - today["pred_tmin"]) <= 1.0 else "Утром ждали",
                                                 tv(today["pred_tmin"], 1), tv(obs_acc["obs_tmin"], 1))
        elif which == "pmin":
            body = "%s давление не ниже %s гПа, самое низкое было %s гПа." % (
                "Прогноз не подвёл: ждали" if abs(obs_acc["obs_pmin"] - today["pred_pmin"]) <= 1.5 else "Утром ждали", ch.f1(today["pred_pmin"]), ch.f1(obs_acc["obs_pmin"]))
        else:
            body = "%s порывы до %s м/с, было до %s м/с." % (
                "Прогноз не подвёл: ждали" if abs(obs_acc["obs_gust"] - today["pred_gust"]) <= 2.0 else "Утром ждали", ch.f1(today["pred_gust"]), ch.f1(obs_acc["obs_gust"]))
        # осадки: всегда, если они были или ожидались
        pr_ = today.get("pred_rain") or 0.0
        pred_wet, obs_wet = pr_ >= 0.5, bool(obs_acc["had_rain"])
        if pred_wet and obs_wet:
            body += " Дождь тоже угадали."
        elif pred_wet:
            body += " А обещанные %s мм осадков так и не выпали." % mm_txt(pr_)
        elif obs_wet:
            body += " А вот осадки прогноз пропустил: выпало до %s мм." % mm_txt(obs_acc["obs_rain"])
        lines += ["", "🎯 " + body]
    # завтра
    tom = (ln + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    dt_ = dayfc(hours, tom.replace(hour=7), tom.replace(hour=23)) if hours else None
    pro = []
    if dt_:
        fo = ch.front_outlook(hours, now)
        r = rain_phrase(dt_)
        bits = ["от %s° до %s°" % (tv(dt_["tmin"], 1), tv(dt_["tmax"], 1))]
        if dt_["sky"]:
            bits.append(dt_["sky"])
        bits.append(r if r else "без осадков")
        if dt_["gmax"] and dt_["gmax"]["G"] >= 10:
            bits.append("порывы до %s м/с" % ch.f0(dt_["gmax"]["G"]))
        lines += ["", "🔭 <b>Завтра:</b> " + esc(", ".join(bits)) + "."]
        if fo and fo["kind"] in ("cold", "warm"):
            lines.append("🌀 Ночью-утром придёт %s атмосферный фронт: минимум давления около %s." % (
                "холодный" if fo["kind"] == "cold" else "тёплый", hhmm(fo["tmin"])))
    if ps:
        pmn = min(ps, key=lambda x: x[1])
        pmx = max(ps, key=lambda x: x[1])
        pro.append("Давление за день: %s–%s гПа (минимум в %s, максимум в %s)." % (ch.f1(pmn[1]), ch.f1(pmx[1]), hhmm(pmn[0]), hhmm(pmx[0])))
    if gmc["tmin"] is not None or gmc["tmax"] is not None:
        pro.append("Метеостанция Гидрометцентра: минимум за ночь (20:00–08:00) %s °C, максимум за день (08:00–20:00) %s °C." % (tv(gmc["tmin"], 1), tv(gmc["tmax"], 1)))
    pro.append("Максимум температуры по городу (медиана станций): %s °C в %s." % (tv(tmx[1], 1), hhmm(tmx[0])))
    if gust:
        pro.append("Порыв %s м/с: %s, %s." % (ch.f1(g), gust[1], hhmm(gust[2])))
    if had_rain:
        pro.append("Осадки по станциям: " + ", ".join("%s %s" % (n, mm_txt(v)) for v, n, sid in sorted(pt, reverse=True) if v >= 0.2 and sid not in ch.RAIN_UNRELIABLE)[:200] + " (мм).")
    sp = sea_pro(sea)
    if sp:
        pro.append(sp)
    parts = {"head": lines[0], "date": lines[1], "facts": "\n".join(lines[3:]), "pro": "\n".join(pro), "tag": "#итоги",
             "headline": re.sub(r"<[^>]+>", "", lines[0])[2:], "days": [ln, ln + timedelta(days=1)],
             "sutki": sutki,
             "gmc": gmc,
             "obs": {"tmax": tmx[1], "tmin": tmn[1],
                     "gust": g, "rain": max(rain_max[1] if had_rain else 0.0, gmc["rain"] or 0.0)}}   # числа для панелей видео
    lines += ["", "<blockquote expandable><b>Подробно</b>\n%s</blockquote>" % esc("\n".join(pro)), "", "#итоги"]
    rec_ = {"date": ln.strftime("%Y-%m-%d"), "obs_tmax": round(tmx[1], 1)}
    rec_.update(obs_acc)
    return "\n".join(lines), rec_, parts



# ---------- Gemini: публицистический текст ----------
USE_GEMINI = True
PIPELINE_ENV = "/opt/weather-pipeline/repo/.env"   # там лежит GEMINI_API_KEY основного пайплайна
GEMINI_CHAIN = [("gemini-3.7-flash", {"thinkingLevel": "low"}), ("gemini-3.5-flash", {"thinkingLevel": "low"}),
                ("gemini-3.8-flash", {"thinkingLevel": "low"}), ("gemini-2.5-flash", None)]
MAX_BODY = 1500
# для выпусков (2 в сутки) берём модель посильнее; при сбое откат на flash. ISSUE_MODEL в окружении переопределяет для экспериментов
ISSUE_CHAIN = [("gemini-3.1-pro-preview", {"thinkingLevel": "low"}), ("gemini-3.5-flash", {"thinkingLevel": "low"}),
               ("gemini-3.7-flash", {"thinkingLevel": "low"}), ("gemini-2.5-flash", None)]
if os.environ.get("ISSUE_MODEL"):
    ISSUE_CHAIN = [(os.environ["ISSUE_MODEL"], {"thinkingLevel": "low"})]
STYLE = (
    "Ты шеф-редактор Telegram-канала «Погода в Одессе». Пишешь выпуск, который читают и профессионалы, и обычные горожане и ради которого возвращаются завтра. "
    "Тон: наблюдательный, точный, как колонка в хорошем городском издании. Один ясный образ или наблюдение на весь текст. "
    "без обращений к читателям («одесситы», «друзья», «дорогие») и пожеланий, без штампов («расслабляться не стоит», «порадует», «не будут лишними», «главный нюанс»), без восклицаний. "
    "Не пересказывай все цифры подряд: выбери главное и объясни, что оно значит для человека (как погода ощущается на улице, на что обратить внимание при выходе, какие нюансы по ветру, осадкам и морю); подробности остаются в блоке «Подробно». "
    "Объём body 800-1200 знаков. Структура: 1) лид одной-двумя фразами; 2) два-три абзаца с главным и практикой; 3) отдельный короткий абзац про море, если в сводке есть строка «Море» (ОБЯЗАТЕЛЬНО, температура воды, волны, ветер над морем); 4) если в сводке есть строка «Цифра дня», она последняя: число из сводки в понятном масштабе (км/ч, разница с прогнозом или со вчера) и один вывод, что оно значит, без повтора фактов из текста выше; если строки «Цифра дня» в сводке нет, не придумывай её. О том, сбылся ли прогноз, ничего не пиши. Сравнение со вчера отдельно не повторяй. Слова «станция», «метеостанция», «прохладный» не пиши. Каждый факт называй один раз: ветер прошедшего дня укладывай в одно предложение, без второго абзаца о том же порыве и без пустых рассуждений.   Все блоки сводки (ночью по районам, осадки, фронт, море, светлое время) должны найти место в тексте. "
    "Северная окраина и Южная окраина это окраины, а не районы города: никогда не называй их районами. "
    "Дни недели в тексте не называй (ни «среда», ни «четверг»): пиши «сегодня», «вчера», «завтра». Небо описывай прилагательными и наречиями (ясно, пасмурно, облачно), без существительных «пасмурность», «ясность». Не используй оборот «главной особенностью дня стал». Заголовок вечерних итогов не содержит слов «итоги дня» (они уже стоят в строке даты). "
    "Заголовок короткий и конкретный, без даты, дня недели и слова «сводка» (дата уже стоит под заголовком), и в body дату тоже не повторяй. Блок «Ночью» в сводке описывает уже прошедшую ночь: пиши о нём в прошедшем времени. "
    "ПРАВИЛА ТОЧНОСТИ, нарушать нельзя: используй только числа, время, районы и явления из сводки; ничего не придумывай; "
    "о море пиши только факты из сводки (температура воды, волны, ветер над морем) и не упоминай купание, плавание, суда, лодки, катера, яхты, пляжи, рыбалку и любые занятия на воде; "
    "числа и время переписывай без изменений и только цифрами (14:00, а не «два часа дня», не «к четырём»); ничего не домысливай: не приписывай районам и ветру поступков и событий, которых нет в сводке, образность допустима лишь в подаче факта; не упоминай модели, ансамбли, номера станций, источники данных; "
    "не называй дат и дней недели, кроме тех, что есть в сводке; если про осадки, ветер или фронт в сводке не сказано, не пиши о них. "
    "Формат ответа: только JSON {\"headline\": \"...\", \"body\": \"...\"}. headline до 70 знаков, без эмодзи и без HTML. "
    "body до 900 знаков, абзацы через пустую строку, 2-4 эмодзи, из HTML только <b> и <i>. Блок «Подробно» не пиши, его добавят отдельно."
)
WD_RE = re.compile(r"\b(понедельник\w*|вторник\w*|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*|сред(?:а|ы|е|у|ой|ою)\b)")
WD_STEMS = ["понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресень"]


import weather_tg_ai as ai  # noqa: E402
from weather_tg_ai import gemini_key, gemini_json, BANNED_WORDS  # noqa: E402

LIGHT_RULES = (
    "СВЕТЛОЕ ВРЕМЯ: про восход, закат, сумерки и светлое или тёмное время суток сам не пиши: если в сводке есть указание поставить {ДЕНЬ}, поставь это слово отдельным абзацем один раз (текст подставит программа). "
    "Не выдумывай, куда и зачем идёт читатель: слов «путь», «дорога», «выход из дома», «для выхода», «при выходе», «фонари», «в момент выхода выпуска» не используй, о действиях читателя не рассуждай. "
    "ВРЕМЯ СУТОК по часам: утро 06:00-12:00, день 12:00-17:00, вечер 17:00-23:00, ночь 23:00-06:00; конец вечерних сумерек это ещё вечер, не начало ночи. "
    "СОВЕТ ПО ОДЕЖДЕ: только если в сводке есть указание поставить {ОДЕЖДА}: поставь это слово отдельным абзацем один раз, сам совет и предметы одежды не пиши (текст подставит программа); иначе про одежду не пиши. "
    "Море называй «море» или «акватория», слово «акварель» недопустимо. Десятичные числа пиши с запятой. ")

STYLE = STYLE + LIGHT_RULES + ai.STYLE_RULES   # единый стиль канала (см. weather_tg_ai.STYLE_RULES)


def nums(t):
    return set(x.replace(".", ",") for x in re.findall(r"\d+(?:[.,]\d+)?", t))


MONTH_RE = re.compile(r"\b(январ|феврал|март|апрел|июн|июл|август|сентябр|октябр|ноябр|декабр)|\bмая\b")


def has_month(t):
    return bool(MONTH_RE.search(t.lower()))


def validate(art, facts, pro, parts):
    """Проверка текста Gemini: новых чисел/дат/дней недели быть не должно. Возвращает список проблем."""
    h, b = str(art.get("headline", "")).strip(), str(art.get("body", "")).strip()
    probs = []
    if not h or not b:
        return ["пустой заголовок или текст"]
    if len(b) > MAX_BODY:
        probs.append("body длиннее %d знаков" % MAX_BODY)
    if len(h) > 90:
        probs.append("headline слишком длинный")
    if "Море:" in facts and not re.search(r"мор|вода|воды|волн", b.lower()):
        probs.append("в сводке есть строка про море, она обязательна в тексте")
    if has_month(b):
        probs.append("в body нельзя называть дату или месяц (дата уже под заголовком)")
    hl = h.lower()
    if WD_RE.search(hl) or has_month(h) or "сводк" in hl:
        probs.append("в заголовке нельзя дату, день недели и слово «сводка»")
    allowed = nums(facts) | nums(pro) | nums(parts["date"]) | {"0", "00"}
    bad = sorted(nums(h + " " + b) - allowed)
    if bad:
        probs.append("числа, которых нет в сводке: " + ", ".join(bad))
    low = (h + " " + b).lower()
    ty = ai.typos(h + " " + b, facts + " " + pro)
    if ty:
        probs.append("возможна опечатка в словах: " + ", ".join(ty))
    if re.search(r"(одного|одному|двух|двум|трёх|трём|трех|трем|четырёх|четырём|четырех|четырем|пяти|шести|семи|восьми|девяти|десяти|одиннадцати|двенадцати|полдень|полночь)\s+час", low) or re.search(r"\b(полдень|полдня|полночь)\b", low):
        probs.append("время словами вместо цифр (пиши 14:00)")
    if WD_RE.search(low):
        probs.append("дни недели в тексте не называем: пиши «сегодня», «вчера», «завтра»")
    if parts["tag"] == "#итоги" and "итог" in hl:
        probs.append("в заголовке вечерних итогов нельзя слово «итоги»")
    for w in BANNED_WORDS:
        if w in low:
            probs.append("упоминание запретного слова: " + w)
    probs += ai.style_probs(h + " " + b)
    tags = set(re.findall(r"</?([a-z]+)", b + h))
    if tags - {"b", "i"}:
        probs.append("недопустимые HTML-теги")
    for t in ("b", "i"):
        if b.count("<%s>" % t) != b.count("</%s>" % t):
            probs.append("не закрыт тег <%s>" % t)
    return probs


_MONTHS_GEN = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
_LAT = 46.48   # Одесса
SUN_NOTICE_DAYS = 7   # за сколько дней предупреждать о солнцестоянии и равноденствии


def _sun_lon(d):
    """Эклиптическая долгота Солнца (градусы) и склонение (радианы) на полдень UTC даты d; точности хватает для дней и минут."""
    n = (d - date(2000, 1, 1)).days
    g = math.radians((357.529 + 0.98560028 * n) % 360)
    lon = (280.459 + 0.98564736 * n + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360
    return lon, math.asin(math.sin(math.radians(23.439)) * math.sin(math.radians(lon)))


def day_length(d):
    """Долгота дня в Одессе, минуты (от восхода до заката с рефракцией)."""
    dec, lat = _sun_lon(d)[1], math.radians(_LAT)
    c = (math.sin(math.radians(-0.833)) - math.sin(lat) * math.sin(dec)) / (math.cos(lat) * math.cos(dec))
    return math.degrees(math.acos(max(-1.0, min(1.0, c)))) * 8.0


def sun_event(d):
    """Ближайшее солнцестояние или равноденствие не дальше SUN_NOTICE_DAYS дней от d: (дата по Киеву, четверть 0..3) или None."""
    n0 = (d - date(2000, 1, 1)).days
    for k in range(SUN_NOTICE_DAYS + 1):
        # долгота на киевские полночь начала и конца суток d+k: переход через 0/90/180/270 внутри суток
        a, b = [(280.459 + 0.98564736 * n + 1.915 * math.sin(math.radians(357.529 + 0.98560028 * n))
                 + 0.020 * math.sin(2 * math.radians(357.529 + 0.98560028 * n))) % 360 for n in (n0 + k - 0.5 - 2 / 24, n0 + k + 0.5 - 2 / 24)]
        if int(a // 90) != int(b // 90):
            return d + timedelta(days=k), int(b // 90) % 4
    return None


def noticeable_from(solstice):
    """С какой даты после солнцестояния долгота дня изменится хотя бы на минуту (до этого цифры почти те же)."""
    base = day_length(solstice)
    return next(solstice + timedelta(days=k) for k in range(1, 30) if abs(day_length(solstice + timedelta(days=k)) - base) >= 1.0)


def _last_solstice(d):
    """Солнцестояние за последние две недели до d: (дата, прибавляется ли после него) или None."""
    for k in range(1, 15):
        ev = sun_event(d - timedelta(days=k))
        if ev and ev[0] == d - timedelta(days=k) and ev[1] in (1, 3):
            return ev[0], ev[1] == 3
    return None


def sun_trend(d, kind=""):
    """Растёт или убывает световой день; перед солнцестоянием и равноденствием заранее называет дату и что изменится."""
    d = d.date() if hasattr(d, "date") else d
    f = lambda x: "%d %s" % (x.day, _MONTHS_GEN[x.month - 1])
    mins = int(round(day_length(d) - day_length(d - timedelta(days=7))))
    m = abs(mins)
    word = "минуту" if m % 10 == 1 and m % 100 != 11 else "минуты" if m % 10 in (2, 3, 4) and m % 100 not in (12, 13, 14) else "минут"
    up = day_length(d + timedelta(days=1)) > day_length(d)
    if m >= 2:
        s = "Световой день %s: за неделю на %d %s." % ("прибавляется" if mins > 0 else "убывает", m, word)
    else:
        s = "Световой день почти не меняется, но понемногу %s." % ("прибавляется" if up else "убывает")
    last = _last_solstice(d)
    if last and d < noticeable_from(last[0]):   # «полка» после солнцестояния
        s = "Долгота дня пока почти не меняется, заметно %s день начнёт с %s." % ("прибавляться" if last[1] else "убывать", f(noticeable_from(last[0])))
    ev = sun_event(d)
    if not ev:
        return s
    when, q = ev
    head = ("Завтра" if kind == "evening" else "Сегодня") if when == d else f(when)
    if q in (1, 3):   # солнцестояния: изменения идут в обратную сторону со следующего дня
        name, peak, back = ("летнее", "самый длинный день", "убывать") if q == 1 else ("зимнее", "самый короткий день", "прибавляться")
        before = "" if when == d else "Световой день %s до этой даты. " % ("растёт" if q == 1 else "убывает")
        return before + "%s %s солнцестояние, %s в году. Несколько дней после этого долгота дня почти не меняется, заметно %s день начнёт с %s." % (head, name, peak, back, f(noticeable_from(when)))
    name, tail = ("весеннее", "день будет всё заметнее длиннее ночи") if q == 0 else ("осеннее", "ночь будет всё заметнее длиннее дня")
    return s + " %s %s равноденствие: дальше %s." % (head, name, tail)


def daylight_line(kind, dawn, rise, sset, dusk, cm, ce):
    """Световой день по-человечески (решение пользователя 08.12): восход и закат, когда начнёт светать (начало гражданских сумерек),
    до какого времени продлились бы вечерние сумерки при ясном небе, и «стемнеет раньше», если небо в облаках. cm, ce: облачность, %, утром и вечером."""
    f = lambda t: t.strftime("%H:%M")
    pre = "Завтра восход" if kind == "evening" else "Восход"
    s1 = "%s в %s, светать начнёт около %s." % (pre, f(rise), f(dawn))
    if cm is not None and cm >= 90:
        s1 += " Небо затянуто облаками, поэтому светать будет заметно позже."
    elif cm is not None and cm >= 60:
        s1 += " Из-за облаков светать будет позже."
    if ce is not None and ce >= 90:
        s2 = "Закат в %s, при ясном небе сумерки продлились бы до %s. Но небо затянуто облаками, поэтому стемнеет значительно раньше." % (f(sset), f(dusk))
    elif ce is not None and ce >= 60:
        s2 = "Закат в %s, при ясном небе сумерки продлились бы до %s. Но небо облачное, поэтому стемнеет раньше." % (f(sset), f(dusk))
    else:
        s2 = "Закат в %s, сумерки продлятся до %s." % (f(sset), f(dusk))
    try:
        s2 += " " + sun_trend(rise, kind)
    except Exception as e:
        ch.log("световой день: ход не посчитан: %s" % str(e)[:80])
    return s1 + " " + s2


def ai_text(kind, parts, ist):
    """Публицистический текст от Gemini с проверкой; None при неудаче (тогда шаблон)."""
    key = gemini_key()
    if not USE_GEMINI or not (key or ai.have_model() or ai.CALLER):
        ch.log("issue: ИИ выключен или нет ключа, шаблон")
        return None
    facts = re.sub(r"<[^>]+>", "", parts["facts"])
    day_line = None
    try:
        import weather_tg_ai as _ai
        day_ = parts["days"][0] + (timedelta(days=1) if kind == "evening" else timedelta(0))
        dawn, rise, sset, dusk = _ai.light_times(day_)
        try:
            import weather_tg_outlook as _ol
            extra = _ol.fetch_extra(ch.log)
        except Exception:
            extra = {}

        def _cloud(a_, b_):
            vals, t_ = [], a_.replace(minute=0, second=0, microsecond=0)
            while t_ <= b_:
                e_ = extra.get(t_.strftime("%Y-%m-%dT%H"))
                if e_ and e_[0] is not None:
                    vals.append(e_[0])
                t_ += timedelta(hours=1)
            return sum(vals) / len(vals) if vals else None
        day_line = daylight_line(kind, dawn, rise, sset, dusk, _cloud(dawn, rise), _cloud(sset, dusk))
        facts += "\nСВЕТЛОЕ ВРЕМЯ: на подходящем месте отдельным абзацем поставь ровно {ДЕНЬ}; про восход, закат, сумерки и светлое или тёмное время суток сам не пиши."
    except Exception:
        pass
    acc_line = next((l for l in facts.split("\n") if l.startswith("🎯")), None) if kind == "evening" else None
    if acc_line:   # строка о прогнозе уже живая: вставляем как есть, нейросеть её не видит и разницу сама не считает
        facts = "\n".join(l for l in facts.split("\n") if l != acc_line)
    cl_line = next((l for l in facts.split("\n") if l.startswith("🧥")), None)
    if cl_line:
        facts = "\n".join(l for l in facts.split("\n") if not l.startswith("🧥"))
        facts += "\nСОВЕТ ПО ОДЕЖДЕ: на подходящем месте отдельным абзацем поставь ровно {ОДЕЖДА}; сам совет и предметы одежды не пиши."
    su_line = parts.get("sutki")
    if su_line:
        su_plain = re.sub(r"<[^>]+>", "", su_line)
        facts = "\n".join(l for l in facts.split("\n") if l != su_plain)
        facts += ("\nЭКСТРЕМУМЫ И ОСАДКИ СУТОК: первым абзацем поставь ровно {СУТКИ}; сам дневной максимум, ночной минимум и осадки прошедших суток не пиши и не повторяй. "
                  "Их содержание для справки (для заголовка): " + su_plain +
                  "\nНе описывай небо прошедшего дня, если о нём нет строки в сводке, и не давай ветру собственных оценок вроде «сбивает с ног».")
    rub = ("Утренний выпуск (выходит в 07:00, пишем про сегодняшний день)" if kind == "morning"
           else "Вечерние итоги (выходят в 21:00: итоги прошедшего дня и коротко про завтра)")
    recent = [x for x in ist.get("headlines", [])[-8:]]
    base = ("Рубрика: %s.\nСегодня: %s.\n\nСВОДКА (единственный источник фактов):\n%s\n" % (rub, re.sub(r"<[^>]+>", "", parts["date"]), facts))
    if recent:
        base += "\nЗаголовки недавних выпусков (не повторяй их слова и конструкции):\n- " + "\n- ".join(recent) + "\n"
    prompt = base + "\nВерни только JSON."
    ai.PURPOSE = "issue-" + kind
    for attempt in (1, 2):
        try:
            art, model = ai.CALLER(STYLE, prompt) if ai.CALLER else ai.smart_call(STYLE, prompt)
        except Exception as e:
            ch.log("issue: Gemini ошибка: %s" % e)
            return None
        art["headline"], art["body"] = ai.fix_text(str(art.get("headline", ""))), ai.fix_text(str(art.get("body", "")))
        probs = validate(art, facts, parts["pro"], parts)
        bl = art["body"].lower()
        if day_line:
            if art["body"].count("{ДЕНЬ}") != 1:
                probs.append("поставь {ДЕНЬ} отдельным абзацем ровно один раз")
            if re.search(r"восход|закат|сумерк|светает|светать|стемнеет|темнеет|темно\b|светло\b", bl.replace("{день}", "")):
                probs.append("про восход, закат, сумерки и светлое время не пиши, на их месте только {ДЕНЬ}")
        if re.search(r"\bпут[ьиюе]\b|по дороге|фонар|выход[а-я]* из дома|в момент выхода|для выхода|при выходе|перед выходом|выход на улицу", bl):
            probs.append("не выдумывай, куда и зачем идёт читатель (путь, дорога, выход из дома, фонари)")
        if cl_line:
            if art["body"].count("{ОДЕЖДА}") != 1:
                probs.append("поставь {ОДЕЖДА} отдельным абзацем ровно один раз")
            if re.search(r"куртк|шапк|перчатк|шарф|одеж|оден", bl.replace("{одежда}", "")):
                probs.append("про одежду не пиши, на её месте только {ОДЕЖДА}")
        if su_line and art["body"].count("{СУТКИ}") != 1:
            probs.append("поставь {СУТКИ} первым абзацем ровно один раз")
        if "ещё вечер" in bl or "еще вечер" in bl:
            probs.append("фразу «это ещё вечер» не пиши")
        if not probs:
            body_ = str(art["body"]).strip()
            if kind == "evening":
                body_ = "\n\n".join(p for p in body_.split("\n\n") if not p.lstrip().startswith("🎯"))
            if acc_line:
                body_ += "\n\n" + esc(acc_line)
            if cl_line:
                body_ = body_.replace("{ОДЕЖДА}", esc(cl_line))
            if day_line:
                body_ = body_.replace("{ДЕНЬ}", esc(day_line))
            if su_line:
                body_ = body_.replace("{СУТКИ}", su_line)
            return {"headline": str(art["headline"]).strip(), "body": body_, "model": model}
        ch.log("issue: Gemini текст отклонён (%s): %s" % (model, "; ".join(probs)))
        prompt = base + "\nПредыдущий вариант отклонён: %s. Исправь и верни только JSON." % "; ".join(probs)
    return None


def assemble(kind, art, parts):
    emoji = "🌅" if kind == "morning" else "🌙"
    sub = parts["date"] if kind == "morning" else parts["date"]
    foot = ""
    try:   # ссылки на актуальные редкие посты (на неделю, вторая неделя, до конца недели, выходные)
        import weather_tg_links as lk
        from datetime import datetime as _dt, timezone as _tz
        foot = lk.footer(ch.load_env(), _dt.now(_tz.utc), ["week", "prelim", "rest", "weekend"])
    except Exception:
        foot = ""
    lines = [emoji + " <b>%s</b>" % esc(art["headline"]), sub, "", art["body"], "",
             "<blockquote expandable><b>Подробно</b>\n%s</blockquote>" % esc(parts["pro"]), ""]
    if foot:
        lines += [foot, ""]
    return "\n".join(lines + [parts["tag"]])

# ---------- запуск ----------
def load_issue_state():
    try:
        with open(ISSUE_STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_issue_state(s):
    tmp = ISSUE_STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ISSUE_STATE)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = set(a for a in sys.argv[1:] if a.startswith("--"))
    kind = args[0] if args else ""
    if kind not in ("morning", "evening"):
        print("usage: weather_tg_issue.py morning|evening [--dry] [--force]")
        return 2
    dry, force = "--dry" in flags, "--force" in flags
    now = datetime.now(timezone.utc)
    ln = now.astimezone(KYIV)
    target = MORNING_H if kind == "morning" else EVENING_H
    if not force and ln.hour != target:
        return 0   # cron стоит на оба сезона (UTC), лишний запуск молча выходит
    env = ch.load_env()
    if not dry and ("WEATHER_TG_TOKEN" not in env or "WEATHER_TG_CHAT_ID" not in env):
        ch.log("issue: нет токена/канала в %s" % ch.ENV_FILE)
        return 1
    ist = load_issue_state()
    key = ln.strftime("%Y-%m-%d")
    if not force and not dry and ist.get("sent_" + kind) == key:
        return 0
    if not force and not dry and ln.minute < 30:
        # выпуск идёт ПОСЛЕ сводки ГМЦ: ждём, пока канал объявит срок не старше (час выпуска − 1 ч), иначе выпуск оказывается в ленте раньше сводки;
        # после :30 отправляем в любом случае (ГМЦ мог задержаться или не выйти)
        try:
            sy = ch.load_state().get("synop_sent")
            term = ch.parse_iso(sy).astimezone(KYIV) if sy else None
        except Exception:
            term = None
        need = ln.replace(hour=target, minute=0, second=0, microsecond=0) - timedelta(hours=1)
        if term is None or term < need:
            ch.log("issue: %s ждёт сводку ГМЦ (последняя объявленная: %s)" % (kind, term.strftime("%d.%m %H:%M") if term else "нет"))
            return 0
    st = collect(env, now)
    mstate = ch.load_state()   # только чтение: берём свежий кэш Ансамбля
    hours = ch.get_ensemble(mstate, now)
    if kind == "morning":
        if not hours:
            ch.log("issue: Ансамбль не посчитан, утренний выпуск пропущен")
            return 1
        text, rec, parts = build_morning(st, hours, now, ist)
    else:
        text, rec, parts = build_evening(st, hours, now, ist)
    src = "шаблон"
    if text and "--no-ai" not in flags:
        art = ai_text(kind, parts, ist)
        if art:
            text, src = assemble(kind, art, parts), "Gemini " + art["model"]
            parts["headline"] = art["headline"]
    if not text:
        ch.log("issue: %s: мало данных, выпуск пропущен" % kind)
        return 1
    if text and kind == "evening":   # солнечное сияние по датчикам и Луна: готовыми абзацами, без нейросети
        try:
            import weather_tg_sun as sun
            text = sun.add_evening(text, parts, st, ln, save=not dry, log=ch.log)
        except Exception as e:
            ch.log("issue: абзацы о солнце и Луне не добавлены (%s: %s)" % (type(e).__name__, str(e)[:100]))
    if dry:
        print(text)
        print("--- %d символов, текст: %s" % (len(text), src))
        return 0
    if not ch.tg_send(env, text, ISSUE_SILENT):
        ch.log("issue: %s НЕ отправлен" % kind)
        return 1
    ist["sent_" + kind] = key
    ist["headlines"] = (ist.get("headlines", []) + [parts["headline"]])[-12:]
    if kind == "morning":
        ist["today"] = rec
    else:
        days = [x for x in ist.get("days", []) if x.get("date") != key]
        t = ist.get("today")
        if t and t.get("date") == key:
            days.append({"date": key, "pred_tmax": t["pred_tmax"], "obs_tmax": rec["obs_tmax"]})   # вспомогательные поля точности живут только в today
        ist["days"] = days[-HIST_DAYS:]
    save_issue_state(ist)
    ch.log("issue: %s отправлен (%d символов, %s)" % (kind, len(text), src))
    voiced = False
    try:   # вместо аудио выходит видео (решение пользователя 09.12; вечером с 10.12); выключатель CHANNEL_VIDEO=true; сбой видео: обычная озвучка
        import weather_tg_ai as _ai
        if _ai.env_flag("CHANNEL_VIDEO"):
            import weather_tg_video as vid
            voiced = vid.send_issue_video(env, text, parts, hours, ln, ISSUE_SILENT, ch.log,
                                          title="утренний выпуск" if kind == "morning" else "вечерний выпуск", kind=kind, st=st, now=now)
    except Exception as e:
        ch.log("issue: видео недоступно (%s)" % type(e).__name__)
    if not voiced:
        try:   # озвучка отдельным постом после текста; сбой озвучки текстовый пост не затрагивает
            import weather_tg_tts as tts
            tts.speak(env, text, "утренний выпуск" if kind == "morning" else "вечерний выпуск", ISSUE_SILENT, ch.log)
        except Exception as e:
            ch.log("issue: озвучка недоступна (%s)" % type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
