# -*- coding: utf-8 -*-
"""Обзорные посты канала: выходные (чт и пт 12:30) и обзор недели (пт, сб, вс 18:30). Время местное (Киев).

  python3 weather_tg_review.py weekend|rest|week [--dry] [--force] [--no-ai]

weekend: суббота и воскресенье по часовому Ансамблю канала (+ облачность/видимость Open-Meteo, море).
week:    следующая неделя пн-вс по дневному прогнозу ECMWF, GFS, GEM (Open-Meteo): Ансамбль канала считает всего 5 суток.
Общий вид: общий обзор + части периода, без разбивки по дням (для недели подробности по дням в раскрывающейся цитате).
Текст пишет ИИ по готовым фактам (ai._ask-подобная проверка чисел), при неудаче собирается шаблон.
"""
import re
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

import weather_tg_ai as ai
import weather_tg_channel as ch
import weather_tg_links as lk
import weather_tg_outlook as outl

KYIV = ch.KYIV
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review_state.json")
SILENT = True
# Слоты отправки: {вид: {weekday (пн=0): местный час}}; минуты задаёт cron (:30). Схема v2 от 27.11:
# ср 09:30 и чт 12:30 «до конца недели», пт 12:30 «на выходные», пт, сб, вс 18:30 «на неделю».
SLOTS = {"weekend": {4: 12}, "rest": {2: 9, 3: 12}, "week": {4: 18, 5: 18, 6: 18}, "noon": {d: 12 for d in range(7)}, "afternoon": {d: 16 for d in range(7)}}
MODELS = ["ecmwf_ifs025", "gfs_global", "gem_global"]
DAILY_URL = ("https://api.open-meteo.com/v1/forecast?latitude=46.43&longitude=30.74&timezone=Europe%2FKyiv&forecast_days=16&wind_speed_unit=ms"
             "&models=" + ",".join(MODELS) + "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,wind_gusts_10m_max")
WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
WD_FULL = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]
MONTH = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def dm(d):
    return "%d %s" % (d.day, MONTH[d.month - 1])


def span_title(a, b):
    if a.month == b.month:
        return "%d–%d %s" % (a.day, b.day, MONTH[a.month - 1])
    return "%s – %s" % (dm(a), dm(b))


def sg(v):
    v = int(round(v))
    return ("+%d" % v if v > 0 else "−%d" % abs(v) if v < 0 else "0")


# ---------- данные для обзора недели ----------
def fetch_daily(log):
    """{date: {tmax:[...], tmin:[...], pr:[...], sn:[...], g:[...]}} по моделям (None отбрасываются); пусто при сбое."""
    try:
        with urllib.request.urlopen(DAILY_URL, timeout=30) as r:
            d = json.load(r)["daily"]
    except Exception as e:
        log("review: Open-Meteo daily недоступен (%s)" % type(e).__name__)
        return {}
    out = {}
    for i, t in enumerate(d["time"]):
        day = datetime.strptime(t, "%Y-%m-%d").date()
        rec = {"tmax": [], "tmin": [], "pr": [], "sn": [], "g": []}
        for key, var in (("tmax", "temperature_2m_max"), ("tmin", "temperature_2m_min"), ("pr", "precipitation_sum"),
                         ("sn", "snowfall_sum"), ("g", "wind_gusts_10m_max")):
            for m in MODELS:
                arr = d.get("%s_%s" % (var, m))
                if arr and i < len(arr) and arr[i] is not None:
                    rec[key].append(arr[i])
        out[day] = rec
    return out


def day_facts(day, rec, today):
    """Строка фактов по одному дню; None, если данных нет."""
    if not rec["tmax"] or not rec["tmin"]:
        return None
    hi, lo = sum(rec["tmax"]) / len(rec["tmax"]), sum(rec["tmin"]) / len(rec["tmin"])
    spread = max(rec["tmax"]) - min(rec["tmax"])
    n = len(rec["pr"]) or 1
    wet = sum(1 for x in rec["pr"] if x >= 1.0)
    pm = max(rec["pr"]) if rec["pr"] else 0
    snow = sum(1 for x in rec["sn"] if x >= 0.5)
    if wet == 0:
        pr = "осадков не ожидается"
    elif snow and snow >= wet / 2.0:
        pr = "%s снег" % ("вероятен" if wet == n else "возможен")
    else:
        pr = ("осадки, до %d мм" % round(pm)) if wet == n else ("возможны осадки, до %d мм" % round(pm))
    gust = max(rec["g"]) if rec["g"] else 0
    ahead = (day - today).days
    why = []   # причины ненадёжности: где именно прогнозы расходятся (слово «модели» в тексте для читателя не нужно)
    if spread > 2.5:
        why.append("прогнозы расходятся по температуре днём (разброс %d°)" % round(spread))
    if 0 < wet < n:
        why.append("по осадкам нет единого мнения: часть прогнозов их даёт, часть нет")
    gs = (max(rec["g"]) - min(rec["g"])) if len(rec["g"]) > 1 else 0
    if gs >= 6:
        why.append("порывы ветра оценивают по-разному (разница %d м/с)" % round(gs))
    if ahead > 7:
        why.append("день далеко, прогноз на такой срок менее определён")
    if not why:
        conf = "прогноз надёжный"
    else:
        conf = ("прогноз умеренно надёжный" if spread <= 5 and ahead <= 10 else "прогноз ненадёжный") + ": " + "; ".join(why)
    s = "%s %s.%s: днём %s °C, ночью %s °C, %s" % (WD[day.weekday()], "%02d" % day.day, "%02d" % day.month, sg(hi), sg(lo), pr)
    if gust >= 12:
        s += ", порывы до %d м/с" % round(gust)
    return s + ", " + conf + "."


SNAP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prelim_snapshot.json")


def day_stat(rec):
    """Показатели дня по моделям: средние днём и ночью, класс осадков (0 нет, 1 часть моделей, 2 все), снег, максимум, порывы."""
    hi, lo = sum(rec["tmax"]) / len(rec["tmax"]), sum(rec["tmin"]) / len(rec["tmin"])
    n = len(rec["pr"]) or 1
    wet = sum(1 for x in rec["pr"] if x >= 1.0)
    snow = sum(1 for x in rec["sn"] if x >= 0.5)
    return {"hi": hi, "lo": lo, "spread": max(rec["tmax"]) - min(rec["tmax"]),
            "wet": 0 if wet == 0 else (2 if wet == n else 1), "snow": snow >= max(1, wet / 2.0) and wet > 0,
            "pm": max(rec["pr"]) if rec["pr"] else 0, "gust": max(rec["g"]) if rec["g"] else 0}


def save_prelim(week_start, stats, made):
    """Сохраняет воскресный «Предварительный прогноз» недели week_start для сравнения с пятничным «на неделю». stats: {дата: day_stat}."""
    try:
        with open(SNAP_FILE, encoding="utf-8") as f:
            snap = json.load(f)
    except Exception:
        snap = {}
    snap[week_start.isoformat()] = {"made": made.isoformat(),
                                    "days": {d.isoformat(): {"hi": s["hi"], "lo": s["lo"], "wet": s["wet"]} for d, s in stats.items()}}
    for k in sorted(snap)[:-4]:
        del snap[k]
    tmp = SNAP_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SNAP_FILE)


def compare_prelim(days, daily, today):
    """Одна строка «что изменилось с воскресного прогноза» или None, если сравнивать не с чем."""
    try:
        with open(SNAP_FILE, encoding="utf-8") as f:
            snap = json.load(f).get(days[0].isoformat())
    except Exception:
        return None
    if not snap:
        return None
    made = datetime.strptime(snap["made"], "%Y-%m-%d").date()
    if not (0 < (today - made).days <= 14):
        return None
    pairs = []
    for d in days:
        old, rec = snap["days"].get(d.isoformat()), daily.get(d)
        if old and rec and rec["tmax"] and rec["tmin"]:
            pairs.append((d, old, day_stat(rec)))
    if len(pairs) < 4:
        return None
    dhi = sum(n["hi"] - o["hi"] for _, o, n in pairs) / len(pairs)
    dlo = sum(n["lo"] - o["lo"] for _, o, n in pairs) / len(pairs)
    added = [d for d, o, n in pairs if n["wet"] and not o["wet"]]
    gone = [d for d, o, n in pairs if o["wet"] and not n["wet"]]
    acc = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]

    def when(ds):   # «в среду и четверг», «во вторник и среду»
        names = [acc[d.weekday()] for d in ds]
        return ("во " if ds[0].weekday() == 1 else "в ") + (" и ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 2 else " и ".join(names))
    def deg(n):
        return "%d %s" % (n, "градус" if n % 10 == 1 and n % 100 != 11 else "градуса" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "градусов")
    bits = []
    if gone:
        bits.append("ожидавшиеся ранее осадки %s после пересчёта не подтверждаются" % when(gone))
    if added:
        bits.append("добавились осадки %s" % when(added))
    t_hi, t_lo = abs(dhi) >= 2.0, abs(dlo) >= 2.0
    if t_hi and t_lo and (dhi > 0) == (dlo > 0):
        bits.append("в целом %s на %s" % ("теплее" if dhi > 0 else "холоднее", deg(round((abs(dhi) + abs(dlo)) / 2))))
    else:
        if t_hi:
            bits.append("днём %s на %s" % ("теплее" if dhi > 0 else "холоднее", deg(round(abs(dhi)))))
        if t_lo:
            bits.append("ночью %s на %s" % ("теплее" if dlo > 0 else "холоднее", deg(round(abs(dlo)))))
    if not bits:
        return None   # прогноз не изменился: блока нет
    text = "; ".join(bits)
    return "🔄 <b>Прогноз обновлён.</b> По сравнению с прогнозом от %s: %s." % (dm(made), text[0].upper() + text[1:] if False else text)


def week_bounds(ln):
    d = ln.date()
    start = d + timedelta(days=((7 - d.weekday()) % 7) or 7)   # ближайший понедельник строго после сегодня
    return start, start + timedelta(days=6)


def weekend_bounds(ln):
    d = ln.date()
    sat = d + timedelta(days=(5 - d.weekday()) % 7)
    return sat, sat + timedelta(days=1)


# ---------- ИИ ----------
REVIEW_RULES = ("Сильные порывы ветра (в строках указаны от 12 м/с) назови отдельной фразой как заметное явление, например «в пятницу порывистый ветер до 14 м/с», а не как оттенок к температуре. "
                "Фразу «прогноз надёжный» не пиши: о надёжности говори только если в строке дня есть причина ненадёжности, и тогда называй эту причину простыми словами (расходятся по осадкам, по температуре, по порывам), а не просто «умеренно надёжный». "
                "Совет по одежде, если он нужен, одной мягкой фразой в форме «лучше надеть …» (по строке ОДЕЖДА), без «стоит выбирать» и команд. "
                "Слово «осадки» стоит во множественном числе: «осадки пройдут», «ожидаются осадки», а не «пройдёт осадки». Не пиши «ночами», «по ночам», «днями»: пиши «ночью», «днём». "
                "Слова «прохлада» и «прохладно» не используй, если днём не выше +12: пиши «холодно». Температуру пиши в формате «+4°», «−5°», без «°C». ")


def ask_multi(sys_, prompt, fields, facts, log):
    """fields: {имя: макс. длина}. Возвращает {имя: текст} либо None. Проверка чисел/слов как в ai._ask."""
    ai.PURPOSE = "review"
    if not ai.have_model() and not ai.CALLER:
        log("review: нет ключей моделей")
        return None
    p = prompt
    sys_ = sys_ + " " + REVIEW_RULES
    for attempt in (1, 2):
        try:
            art, model = ai.CALLER(sys_, p) if ai.CALLER else ai.smart_call(sys_, p)
        except Exception as e:
            log("review: ИИ ошибка: %s" % e)
            return None
        probs, res = [], {}
        for f, mx in fields.items():
            txt = re.sub(r"(\d)\s?°C", r"\1°", ai.fix_text(str(art.get(f, "")).strip()))
            pr = ai.check(txt, facts, mx)
            res[f] = txt
            if pr:
                probs.append("%s: %s" % (f, "; ".join(pr)))
        if not probs:
            if ai.ERRS:
                log("review: запасной вариант (%s)" % "; ".join(ai.ERRS))
            log("review: текст ok (%s)" % model)
            res["_model"] = model
            ai.note_model(model, "review", res.get(next(iter(fields)), ""))
            return res
        log("review: текст отклонён (%s): %s" % (model, " | ".join(probs)))
        p = prompt + "\nПредыдущий вариант отклонён: %s. Исправь и верни только JSON." % " | ".join(probs)
    return None


def build_weekend(hours, now, state, log, use_ai):
    ln = now.astimezone(KYIV)
    sat, sun = weekend_bounds(ln)
    mid = lambda d: datetime(d.year, d.month, d.day, tzinfo=KYIV)
    extra = outl.fetch_extra(log)
    segs = []
    for lab, day in (("суббота", sat), ("воскресенье", sun)):
        f = outl.seg_facts(lab, mid(day), mid(day) + timedelta(days=1), hours, extra)
        if f:
            segs.append(f)
    if len(segs) < 2:
        log("review: данных по выходным мало (%d), пост пропущен" % len(segs))
        return None
    sea_line = None
    try:
        import weather_tg_issue as iss
        sea_line = iss.sea_line(iss.sea_facts(now))
    except Exception as e:
        log("review: море недоступно (%s)" % type(e).__name__)
    facts = outl.facts_text(segs, sea_line)
    title = "🗓 <b>Погода на выходные, %s</b>" % span_title(sat, sun)
    res = None
    if use_ai:
        ai.budget(150)
        sys_ = ai.BASE + ("Напиши обзор погоды на выходные для Telegram-канала. Поля JSON: overview (общий характер выходных, 1-2 предложения), "
                          "saturday (про субботу, 1-2 предложения), sunday (про воскресенье, 1-2 предложения). Только про будущее; "
                          "про температуру, ветер, облачность, осадки, туман или дымку если они есть, море одной фразой в overview если есть строка о море. "
                          "Формат ответа: только JSON {\"overview\": \"...\", \"saturday\": \"...\", \"sunday\": \"...\"}.")
        pr = "ПРОГНОЗ:\n%s\n" % facts
        rec = state.get("weekend_texts", [])
        if rec:
            pr += "\nНедавние обзоры (не повторяй конструкции):\n- " + "\n- ".join(x[:160] for x in rec[-2:]) + "\n"
        res = ask_multi(sys_, pr + "\nВерни только JSON.", {"overview": 300, "saturday": 330, "sunday": 330}, facts, log)
    if res:
        body = "%s\n\n<b>Суббота, %s</b>\n%s\n\n<b>Воскресенье, %s</b>\n%s" % (
            esc(res["overview"]), dm(sat), esc(res["saturday"]), dm(sun), esc(res["sunday"]))
        state["weekend_texts"] = (state.get("weekend_texts", []) + [res["overview"]])[-3:]
        src = "ИИ " + str(res.get("_model"))
    else:
        body = "\n".join(esc(x) for x in facts.split("\n") if x)
        src = "шаблон"
    return "%s\n\n%s" % (title, body), src


def day_obs(st, ln, now):
    """Факт дня по станциям с 00:00 до сейчас: максимум, минимум, порыв, осадки (дождь только если его подтвердили минимум две станции)."""
    import weather_tg_issue as iss
    t0 = ln.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    t1 = now + timedelta(minutes=1)
    ts = iss.city_series(st, "temp", t0, t1)
    if len(ts) < 12:
        return None
    tmx, tmn = max(ts, key=lambda x: x[1]), min(ts, key=lambda x: x[1])
    gust = iss.station_extreme(st, "gust", t0, t1, max)
    pt = []
    for sid, s_ in st.items():
        v = [o["ptot"] for o in s_["obs"] if o["ts"] >= t0 and o["ptot"] is not None]
        if v:
            pt.append((max(v), s_["name"], sid))
    rd = ch.rain_day(pt)
    return {"tmax": tmx[1], "tmax_t": tmx[0], "tmin": tmn[1], "tmin_t": tmn[0], "now": ts[-1][1],
            "gust": gust[0] if gust else 0.0, "gust_t": gust[2] if gust else None, "rain": rd[0][0] if rd else 0.0}


def build_afternoon(hours, now, state, log, use_ai, obs_st=None):
    """Выпуск 16:00: что было днём (факт станций) и прогноз на вечер, ночь и завтрашнее утро."""
    import weather_tg_issue as iss
    ln = now.astimezone(KYIV)
    if obs_st is None:
        obs_st = iss.collect(ch.load_env(), now)
    ob = day_obs(obs_st, ln, now)
    if not ob:
        log("review: мало наблюдений станций, выпуск 16:00 пропущен")
        return None
    hours = ch.latest_wet_hours(hours, now)
    extra = outl.fetch_extra(log)
    mid = lambda d: datetime(d.year, d.month, d.day, tzinfo=KYIV)
    t1 = mid(ln.date()) + timedelta(days=1)
    spec = [("вечер и ночь (до 06:00)", ln.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1), t1 + timedelta(hours=6)),
            ("завтра утром (06:00-12:00)", t1 + timedelta(hours=6), t1 + timedelta(hours=12))]
    segs = [outl.seg_facts(lab, a, b, hours, extra) for lab, a, b in spec]
    if not all(segs):
        log("review: данных на вечер мало, выпуск 16:00 пропущен")
        return None
    hh = lambda t: t.astimezone(KYIV).strftime("%H:%M")
    fact = "Сегодня до %s: сейчас %s°, максимум %s° в %s, минимум %s° в %s; " % (
        hh(now), iss.tv(ob["now"]), iss.tv(ob["tmax"]), hh(ob["tmax_t"]), iss.tv(ob["tmin"]), hh(ob["tmin_t"]))
    fact += ("осадки за день до %s мм; " % iss.mm_txt(ob["rain"])) if ob["rain"] >= 0.2 else "осадков за день не было; "
    fact += ("порывы до %s м/с (в %s)." % (ch.f0(ob["gust"]), hh(ob["gust_t"]))) if ob["gust"] >= 8 and ob["gust_t"] else "порывы не выше %s м/с." % ch.f0(ob["gust"])
    sea_line = None
    try:
        sea_line = iss.sea_line(iss.sea_facts(now))
    except Exception as e:
        log("review: море недоступно (%s)" % type(e).__name__)
    facts = fact + "\n" + outl.facts_text(segs, sea_line)
    title = "🌆 <b>Вечер и ночь: что ожидать</b>"
    res = None
    if use_ai:
        ai.budget(150)
        sys_ = ai.BASE + ("Напиши выпуск прогноза погоды в 16:00 для Telegram-канала: что было днём и что ждать вечером, ночью и завтра утром. Поля JSON: "
                          "day (что было днём по факту станций: температура, осадки, порывы; 1-2 предложения), evening (вечер и ночь до 06:00; 1-2 предложения), "
                          "morning (завтра утром до 12:00; 1-2 предложения; море одной фразой, если есть строка о море). Про вечер и ночь пиши только то, что есть в строках прогноза. "
                          "Формат ответа: только JSON {\"day\": \"...\", \"evening\": \"...\", \"morning\": \"...\"}.")
        pr = "ДАННЫЕ:\n%s\n" % facts
        rec = state.get("afternoon_texts", [])
        if rec:
            pr += "\nНедавние выпуски (не повторяй конструкции):\n- " + "\n- ".join(x[:160] for x in rec[-2:]) + "\n"
        res = ask_multi(sys_, pr + "\nВерни только JSON.", {"day": 330, "evening": 330, "morning": 330}, facts, log)
    if res:
        body = "<b>Днём</b>\n%s\n\n<b>Вечер и ночь</b>\n%s\n\n<b>Завтра утром</b>\n%s" % (esc(res["day"]), esc(res["evening"]), esc(res["morning"]))
        state["afternoon_texts"] = (state.get("afternoon_texts", []) + [res["day"]])[-3:]
        src = "ИИ " + str(res.get("_model"))
    else:
        body = "\n".join(esc(x) for x in facts.split("\n") if x)
        src = "шаблон"
    return "%s\n\n%s" % (title, body), src, obs_st


def build_noon(hours, now, state, log, use_ai):
    """Прогноз в 12:00: остаток сегодня, завтра, послезавтра (почасовой Ансамбль)."""
    ln = now.astimezone(KYIV)
    mid = lambda d: datetime(d.year, d.month, d.day, tzinfo=KYIV)
    hours = ch.latest_wet_hours(hours, now)
    extra = outl.fetch_extra(log)
    t0 = ln.date()
    spec = [("сегодня до конца суток", ln.replace(minute=0, second=0, microsecond=0), mid(t0) + timedelta(days=1)),
            ("завтра", mid(t0) + timedelta(days=1), mid(t0) + timedelta(days=2)),
            ("послезавтра", mid(t0) + timedelta(days=2), mid(t0) + timedelta(days=3))]
    segs = [outl.seg_facts(lab, a, b, hours, extra) for lab, a, b in spec]
    if not all(segs):
        log("review: данных на ближайшие дни мало, пост пропущен")
        return None
    sea_line = None
    try:
        import weather_tg_issue as iss
        sea_line = iss.sea_line(iss.sea_facts(now))
    except Exception as e:
        log("review: море недоступно (%s)" % type(e).__name__)
    facts = outl.facts_text(segs, sea_line)
    title = "🕛 <b>Погода на ближайшие дни</b>"
    d1, d2 = t0 + timedelta(days=1), t0 + timedelta(days=2)
    res = None
    if use_ai:
        ai.budget(150)
        sys_ = ai.BASE + ("Напиши прогноз погоды на сегодняшний остаток дня, завтра и послезавтра для Telegram-канала (выходит в 12:00). Поля JSON: overview (общий характер этих дней и главная перемена, 1-2 предложения; море одной фразой, если есть строка о море), "
                          "today (сегодня до конца суток, 1-2 предложения), tomorrow (завтра, 1-2 предложения), after (послезавтра, 1-2 предложения). Только про будущее; "
                          "про температуру, ветер, облачность, осадки, туман или дымку если они есть. "
                          "Формат ответа: только JSON {\"overview\": \"...\", \"today\": \"...\", \"tomorrow\": \"...\", \"after\": \"...\"}.")
        pr = "ПРОГНОЗ:\n%s\n" % facts
        rec = state.get("noon_texts", [])
        if rec:
            pr += "\nНедавние прогнозы (не повторяй конструкции):\n- " + "\n- ".join(x[:160] for x in rec[-2:]) + "\n"
        res = ask_multi(sys_, pr + "\nВерни только JSON.", {"overview": 300, "today": 330, "tomorrow": 330, "after": 330}, facts, log)
    if res:
        body = "%s\n\n<b>Сегодня, %s</b>\n%s\n\n<b>Завтра, %s</b>\n%s\n\n<b>Послезавтра, %s</b>\n%s" % (
            esc(res["overview"]), dm(t0), esc(res["today"]), dm(d1), esc(res["tomorrow"]), dm(d2), esc(res["after"]))
        state["noon_texts"] = (state.get("noon_texts", []) + [res["overview"]])[-3:]
        src = "ИИ " + str(res.get("_model"))
    else:
        body = "\n".join(esc(x) for x in facts.split("\n") if x)
        src = "шаблон"
    return "%s\n\n%s" % (title, body), src


def build_week(now, state, log, use_ai):
    ln = now.astimezone(KYIV)
    a, b = week_bounds(ln)
    daily = fetch_daily(log)
    days = [(a + timedelta(days=i)) for i in range(7)]
    lines = [day_facts(d, daily.get(d, {"tmax": [], "tmin": [], "pr": [], "sn": [], "g": []}), ln.date()) for d in days]
    cmp_line = compare_prelim(days, daily, ln.date())   # блок «Прогноз обновлён» только если прогноз заметно изменился (простыми словами)
    cmp_txt = ("\n\n" + cmp_line) if cmp_line else ""
    if sum(1 for x in lines if x) < 5:
        log("review: данных по неделе мало, пост пропущен")
        return None
    lines = [x for x in lines if x]
    facts = "\n".join(lines)
    title = "🗓 <b>Погода на неделю, %s</b>" % span_title(a, b)
    detail = "<blockquote expandable><b>Подробно по дням</b>\n%s</blockquote>" % esc("\n".join(lines))
    res = None
    if use_ai:
        ai.budget(150)
        sys_ = ai.BASE + ("Напиши обзор погоды на следующую неделю (пн-вс) для Telegram-канала. Поля JSON: overview (общий характер недели, главные перемены, "
                          "самый холодный или тёплый день, 2-3 предложения), first (понедельник-среда, 1-2 предложения), "
                          "second (четверг-воскресенье, 1-2 предложения; если модели расходятся, скажи, что прогноз менее надёжен). "
                          "Не перечисляй дни подряд. Если в строках дня указана неопределённость, не выдавай эти дни за точные. "
                          "Формат ответа: только JSON {\"overview\": \"...\", \"first\": \"...\", \"second\": \"...\"}.")
        pr = "ПРОГНОЗ ПО ДНЯМ:\n%s\n" % facts
        rec = state.get("week_texts", [])
        if rec:
            pr += "\nНедавние обзоры (не повторяй конструкции):\n- " + "\n- ".join(x[:160] for x in rec[-2:]) + "\n"
        res = ask_multi(sys_, pr + "\nВерни только JSON.", {"overview": 380, "first": 300, "second": 330}, facts, log)
    if res:
        body = "%s\n\n<b>Пн–Ср, %s – %s</b>\n%s\n\n<b>Чт–Вс, %s – %s</b>\n%s" % (
            esc(res["overview"]) + cmp_txt, dm(days[0]), dm(days[2]), esc(res["first"]), dm(days[3]), dm(days[6]), esc(res["second"]))
        state["week_texts"] = (state.get("week_texts", []) + [res["overview"]])[-3:]
        src = "ИИ " + str(res.get("_model"))
        return "%s\n\n%s\n\n%s" % (title, body, detail), src
    return "%s%s\n\n%s" % (title, cmp_txt, detail), "шаблон"


def clothes_hint(days, daily):
    """Строка ОДЕЖДА для ИИ: набор вещей в самый холодный и самый тёплый день периода (по средней за сутки)."""
    st = []
    for d in days:
        rec = daily.get(d)
        if rec and rec["tmax"] and rec["tmin"]:
            s = day_stat(rec)
            st.append((d, (s["hi"] + s["lo"]) / 2.0))
    if len(st) < 2:
        return ""
    cold, warm = min(st, key=lambda x: x[1]), max(st, key=lambda x: x[1])
    a, b = ai.outfit(cold[1]), ai.outfit(warm[1])
    if a is None:
        return ""
    ta = ai.join_items([a[1]] + list(a[3]))
    if b is None or (b[0], b[1]) == (a[0], a[1]) or warm[1] - cold[1] < 3:
        return "\nОДЕЖДА: лучше надеть %s." % ta
    tb = ai.join_items([b[1]] + list(b[3]))
    return "\nОДЕЖДА: в %s лучше надеть %s, а в %s достаточно надеть %s." % (WD_FULL[cold[0].weekday()], ta, WD_FULL[warm[0].weekday()], tb)


def build_rest(now, state, log, use_ai):
    """«Погода до конца недели»: завтра..воскресенье (ср: чт–вс, чт: пт–вс) по дневному прогнозу трёх моделей."""
    ln = now.astimezone(KYIV)
    d0 = ln.date()
    sun = d0 + timedelta(days=(6 - d0.weekday()) % 7)
    days = [d0 + timedelta(days=i) for i in range(1, (sun - d0).days + 1)]
    if len(days) < 2:
        log("review: до конца недели меньше двух дней, пост пропущен")
        return None
    daily = fetch_daily(log)
    lines = [day_facts(d, daily.get(d, {"tmax": [], "tmin": [], "pr": [], "sn": [], "g": []}), d0) for d in days]
    lines = [x for x in lines if x]
    if len(lines) < len(days) - 1:
        log("review: данных до конца недели мало, пост пропущен")
        return None
    facts = "\n".join(lines)
    facts_ai = facts.replace(", прогноз надёжный.", ".").replace(" °C", "°") + clothes_hint(days, daily)
    title = "🗓 <b>Погода до конца недели, %s</b>" % span_title(days[0], days[-1])
    detail = "<blockquote expandable><b>Подробно по дням</b>\n%s</blockquote>" % esc(facts)
    res = None
    if use_ai:
        ai.budget(150)
        sys_ = ai.BASE + ("Напиши обзор погоды до конца недели для Telegram-канала (период указан в фактах). Поле JSON overview: 3-4 предложения, "
                          "общий характер, когда холоднее или теплее, осадки, а если в строках указана неопределённость, скажи об этом. "
                          "Не перечисляй дни подряд. Формат ответа: только JSON {\"overview\": \"...\"}.")
        pr = "ПРОГНОЗ ПО ДНЯМ:\n%s\n" % facts_ai
        rec = state.get("rest_texts", [])
        if rec:
            pr += "\nНедавние обзоры (не повторяй конструкции):\n- " + "\n- ".join(x[:160] for x in rec[-2:]) + "\n"
        res = ask_multi(sys_, pr + "\nВерни только JSON.", {"overview": 450}, facts_ai, log)
    if res:
        state["rest_texts"] = (state.get("rest_texts", []) + [res["overview"]])[-3:]
        return "%s\n\n%s\n\n%s" % (title, esc(res["overview"]), detail), "ИИ " + str(res.get("_model"))
    return "%s\n\n%s" % (title, detail), "шаблон"


# ---------- запуск ----------
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(s):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = set(a for a in sys.argv[1:] if a.startswith("--"))
    kind = args[0] if args else ""
    if kind not in SLOTS:
        print("usage: weather_tg_review.py weekend|rest|week|noon|afternoon [--dry] [--force] [--no-ai]")
        return 2
    dry, force = "--dry" in flags, "--force" in flags
    now = datetime.now(timezone.utc)
    ln = now.astimezone(KYIV)
    if not force and SLOTS[kind].get(ln.weekday()) != ln.hour:
        return 0   # cron стоит на оба сезона (UTC), лишний запуск молча выходит
    env = ch.load_env()
    if not dry and ("WEATHER_TG_TOKEN" not in env or "WEATHER_TG_CHAT_ID" not in env):
        ch.log("review: нет токена/канала")
        return 1
    st = load_state()
    key = "%s_%s" % (kind, ln.strftime("%Y-%m-%d"))
    if not force and not dry and st.get("sent_" + key):
        return 0
    use_ai = "--no-ai" not in flags
    hours = None
    obs_st = None
    if kind in ("weekend", "noon", "afternoon"):
        hours = ch.get_ensemble(ch.load_state(), now)
        if not hours:
            ch.log("review: Ансамбль не посчитан, пост (%s) пропущен" % kind)
            return 1
        if kind == "afternoon":
            import weather_tg_issue as iss
            obs_st = iss.collect(env, now)
            r = build_afternoon(hours, now, st, ch.log, use_ai, obs_st)
            if r:
                r = (r[0], r[1])
        else:
            r = (build_weekend if kind == "weekend" else build_noon)(hours, now, st, ch.log, use_ai)
    elif kind == "rest":
        r = build_rest(now, st, ch.log, use_ai)
    else:
        r = build_week(now, st, ch.log, use_ai)
    if not r:
        return 1
    text, src = r
    if dry:
        print(text)
        print("--- %d символов, текст: %s" % (len(text), src))
        return 0
    if kind == "week":   # внизу «на неделю»: ссылка на актуальный «Предварительный прогноз»
        foot = lk.footer(env, now, ["prelim"])
        if foot:
            text += "\n\n" + foot
    mid = ch.tg_send(env, text, SILENT)
    if not mid:
        ch.log("review: %s НЕ отправлен" % kind)
        return 1
    if mid is not True and kind in lk.KINDS:
        lk.record(kind, mid, now)
    ch.notify_models(env, kind)
    st["sent_" + key] = True
    st = {k: v for k, v in st.items() if not k.startswith("sent_") or k[-10:] >= (ln - timedelta(days=10)).strftime("%Y-%m-%d")}
    save_state(st)
    ch.log("review: %s отправлен (%d символов, %s)" % (kind, len(text), src))
    title = {"weekend": "прогноз на выходные", "rest": "погода до конца недели", "week": "обзор недели", "noon": "дневной прогноз", "afternoon": "прогноз на вечер и ночь"}[kind]
    voiced = False
    try:   # вместо аудио выходит видео (с 10.12, как у выпусков); выключатель CHANNEL_VIDEO=true; сбой видео: обычная озвучка
        if ai.env_flag("CHANNEL_VIDEO"):
            import weather_tg_video as vid
            voiced = vid.send_issue_video(env, text, vid.review_parts(text), hours, ln, SILENT, ch.log, title=title, kind=kind, st=obs_st, now=now)
    except Exception as e:
        ch.log("review: видео недоступно (%s)" % type(e).__name__)
    if not voiced:
        try:   # озвучка отдельным постом после текста
            import weather_tg_tts as tts
            tts.speak(env, text, title, SILENT, ch.log)
        except Exception as e:
            ch.log("review: озвучка недоступна (%s)" % type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
