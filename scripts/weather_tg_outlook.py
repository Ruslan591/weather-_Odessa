# -*- coding: utf-8 -*-
"""Краткосрочный прогноз в конце поста ГМЦ (когда ничего существенного не ожидается).

Горизонт по часу выхода поста (местное время, сроки ГМЦ 02,05,08,11,14,17,20,23):
  08-14 -> до конца суток;  15-22 -> вечер и завтра;  23, 02, 05 -> остаток ночи и завтра.
Данные: Ансамбль (температура, ветер, порывы, осадки, код погоды) + Open-Meteo (облачность, видимость, влажность)
+ прогноз моря из Open-Meteo Marine (волны, вода с поправкой ГМЦ ЧАМ из weather_tg_issue.sea_facts). Видимость всегда не ниже 0. Текст пишет ИИ, при неудаче собирается шаблон.
"""
import json
import urllib.request
from datetime import datetime, timedelta

import weather_tg_ai as ai

OM_URL = ("https://api.open-meteo.com/v1/forecast?latitude=46.43&longitude=30.74&hourly=cloud_cover,visibility,"
          "relative_humidity_2m,cloud_cover_low,cloud_cover_mid,cloud_cover_high&timezone=Europe%2FKyiv&forecast_days=5")
MARINE_URL = ("https://marine-api.open-meteo.com/v1/marine?latitude=46.35&longitude=30.90"
              "&hourly=wave_height,sea_surface_temperature&timezone=Europe%2FKyiv&forecast_days=3")
SNOW_CODES = {71, 73, 75, 77, 85, 86}
MAX_LEN = {"day": 330, "evening": 420, "night": 380}


def kind_for(lnow):
    h = lnow.hour
    if 15 <= h <= 22:
        return "evening"
    if 8 <= h <= 14:
        return "day"
    return "night"


_EXTRA = {"t": 0.0, "v": {}}


def fetch_extra(log):
    """{ 'YYYY-MM-DDTHH': (облачность %, видимость м (>=0), влажность %, низкая+средняя %, верхняя %) }; пусто при сбое. Кэш 10 минут."""
    import time as _t
    if _EXTRA["v"] and _t.time() - _EXTRA["t"] < 600:
        return _EXTRA["v"]
    try:
        with urllib.request.urlopen(OM_URL, timeout=20) as r:
            d = json.load(r)["hourly"]
        out = {}
        for i, t in enumerate(d["time"]):
            vis = d["visibility"][i]
            lo, mi, hi = d["cloud_cover_low"][i], d["cloud_cover_mid"][i], d["cloud_cover_high"][i]
            lm = None if lo is None or mi is None else max(lo, mi)
            out[t[:13]] = (d["cloud_cover"][i], None if vis is None else max(0.0, vis), d["relative_humidity_2m"][i], lm, hi)
        _EXTRA["t"], _EXTRA["v"] = _t.time(), out
        return out
    except Exception as e:
        log("outlook: Open-Meteo недоступен (%s)" % type(e).__name__)
        return {}


def fetch_marine(log):
    """{ 'YYYY-MM-DDTHH': (высота волн м, температура воды модели °C) } из Open-Meteo Marine (прогноз, точка как в marine_history); пусто при сбое."""
    try:
        with urllib.request.urlopen(MARINE_URL, timeout=20) as r:
            d = json.load(r)["hourly"]
        return {t[:13]: (d["wave_height"][i], d["sea_surface_temperature"][i]) for i, t in enumerate(d["time"])}
    except Exception as e:
        log("outlook: Open-Meteo Marine недоступен (%s)" % type(e).__name__)
        return {}


def sea_forecast_line(kind, lnow, now, log):
    """«🌊 Море: до конца суток волны до 0,8 м, умеренное волнение, вода +5,5°C; завтра ...» по тем же отрезкам, что и прогноз. None, если данных нет.
    Температура воды: модель минус поправка по ГМЦ ЧАМ (как для текущего моря); без поправки температуру воды не пишем."""
    marine = fetch_marine(log)
    if not marine:
        return None
    import weather_tg_issue as iss
    bias = None
    try:
        sea = iss.sea_facts(now)
        bias = sea.get("bias") if sea else None
    except Exception as e:
        log("outlook: поправка моря недоступна (%s)" % type(e).__name__)
    parts = []
    for label, a, b in segments(kind, lnow):
        ws, ss = [], []
        t = a.replace(minute=0, second=0, microsecond=0)
        while t < b:
            e = marine.get(t.strftime("%Y-%m-%dT%H"))
            if e:
                if e[0] is not None:
                    ws.append(e[0])
                if e[1] is not None:
                    ss.append(e[1])
            t += timedelta(hours=1)
        bits = []
        if ws:
            bits.append("волны до %s м, %s" % (ai_f1(max(ws)), iss.wave_word(max(ws))))
        if ss and bias is not None:
            bits.append("вода %s°C" % iss.tv(sum(ss) / len(ss) - bias, 1))
        if bits:
            parts.append("%s %s" % (label, ", ".join(bits)))
    return ("🌊 Море: " + "; ".join(parts) + ".") if parts else None


def ai_f1(x):
    return ("%.1f" % x).replace(".", ",")


def segments(kind, lnow):
    """[(подпись, начало, конец)] в местном времени."""
    mid = lnow.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "day":
        return [("до конца суток", lnow, mid + timedelta(days=1))]
    if kind == "evening":   # вечер и завтра; дальше начинается среднесрочный прогноз (посты «до конца недели», «на неделю»)
        return [("сегодня до конца суток", lnow, mid + timedelta(days=1)),
                ("завтра", mid + timedelta(days=1), mid + timedelta(days=2))]
    # ночные посты: остаток ночи до 06:00 и завтрашний день
    if lnow.hour >= 12:   # 23:00 -> ночь до 06:00 следующего дня, «завтра» это следующий день
        night_end = mid + timedelta(days=1, hours=6)
        tomorrow = mid + timedelta(days=1)
    else:                 # 02:00, 05:00 -> «завтра» это сегодняшний день
        night_end = mid + timedelta(hours=6)
        tomorrow = mid
    return [("остаток ночи", lnow, night_end), ("днём и вечером", tomorrow + timedelta(hours=6), tomorrow + timedelta(days=1))]


def sky_word(total, lm=None):
    """Небо словами; lm = облачность нижнего и среднего яруса (%). Только верхний ярус не называем «пасмурно»."""
    if total is not None and lm is not None:
        if total >= 50 and lm < 30:
            return "сплошная высокая облачность" if total >= 80 else "высокая облачность"
        if total >= 80 and lm < 50:
            return "облачно"
    return cloud_word(total)


SKY_WEATHER = {"ясно": "ясная погода", "малооблачно": "малооблачная погода", "облачно с прояснениями": "облачная погода с прояснениями",
               "пасмурно": "пасмурная погода", "облачно": "облачная погода", "высокая облачность": "погода с высокой облачностью",
               "сплошная высокая облачность": "погода со сплошной высокой облачностью"}


def sky_profile(tot, lm=None, hi=None):
    """Небо по тем же часовым рядам, что рисуются на графике облачности (общая, нижняя+средняя, верхняя, %).
    Единый источник для текста прогноза и подписи над графиком: «ясно» только если ни в одном ярусе нигде нет облаков от 20%.
    -> {word, weather, layers (облака каких ярусов добавляются к «малооблачно»), trend (up/down/None), avg, mx} или None."""
    tot = [x for x in (tot or []) if x is not None]
    if not tot:
        return None
    lmv = [x for x in (lm or []) if x is not None]
    hiv = [x for x in (hi or []) if x is not None]
    avg, mx = sum(tot) / len(tot), max(tot)
    word = sky_word(avg, sum(lmv) / len(lmv) if lmv else None)
    lm_mx, hi_mx = (max(lmv) if lmv else 0), (max(hiv) if hiv else 0)
    if word == "ясно" and max(mx, lm_mx, hi_mx) >= 20:
        word = "малооблачно"
    layers = None
    if word == "малооблачно":
        a, b = lm_mx >= 25, hi_mx >= 25
        layers = "облаками разных ярусов" if a and b else "облаками верхнего яруса" if b else "облаками нижнего и среднего яруса" if a else None
    k = max(1, len(tot) // 3)
    d = sum(tot[-k:]) / k - sum(tot[:k]) / k
    trend = "up" if d >= 25 else "down" if d <= -25 else None

    def _w(sl_t, sl_l, sl_h):
        w = sky_word(sum(sl_t) / len(sl_t), (sum(sl_l) / len(sl_l)) if sl_l else None)
        if w == "ясно" and max(max(sl_t), max(sl_l or [0]), max(sl_h or [0])) >= 20:
            w = "малооблачно"
        return w
    change = None
    if trend:
        same = len(lmv) == len(tot)
        w1 = _w(tot[:k], lmv[:k] if same else None, hiv[:k] if len(hiv) == len(tot) else None)
        w2 = _w(tot[-k:], lmv[-k:] if same else None, hiv[-k:] if len(hiv) == len(tot) else None)
        if w1 != w2:
            change = (w1, w2)
    title = ("%s, затем %s" % change) if change else word
    return {"word": word, "title": title, "change": change, "weather": SKY_WEATHER.get(word, word), "layers": layers, "trend": trend, "avg": avg, "mx": mx}


def window_sky(a, b, extra):
    """Небо за окно [a, b] по часовым данным Open-Meteo с учётом ярусов; None если данных нет."""
    tot, lm = [], []
    t = a.replace(minute=0, second=0, microsecond=0)
    while t <= b:
        e = extra.get(t.strftime("%Y-%m-%dT%H"))
        if e and e[0] is not None and len(e) > 3 and e[3] is not None:
            tot.append(e[0])
            lm.append(e[3])
        t += timedelta(hours=1)
    if not tot:
        return None
    return sky_word(sum(tot) / len(tot), sum(lm) / len(lm))


def cloud_word(c):
    if c is None:
        return None
    if c < 20:
        return "ясно"
    if c < 50:
        return "малооблачно"
    if c < 80:
        return "облачно с прояснениями"
    return "пасмурно"


def wind_word(g):
    return "лёгкий" if g < 3.4 else "слабый" if g < 5.5 else "умеренный" if g < 8.0 else "довольно сильный" if g < 10.8 else "сильный" if g < 13.9 else "очень сильный"


def seg_facts(label, a, b, hours, extra):
    hs = [h for h in hours if a <= h["dt"] < b]
    if len(hs) < 2:
        return None
    ts = [h["T"] for h in hs if h["T"] is not None]
    ws = [h["W"] for h in hs if h["W"] is not None]
    gs = [h["G"] for h in hs if h["G"] is not None]
    rain = [(h["dt"], h["R"]) for h in hs if h["R"] is not None and h["R"] >= 0.1]
    snow = [h["dt"] for h in hs if h["C"] in SNOW_CODES]
    f = {"label": label, "tmin": min(ts) if ts else None, "tmax": max(ts) if ts else None,
         "w": max(ws) if ws else None, "g": max(gs) if gs else None,
         "rain_sum": sum(r for _, r in rain), "rain_from": rain[0][0] if rain else None, "rain_to": rain[-1][0] if rain else None,
         "snow": bool(snow), "cloud": None, "cloud_lm": None, "vis_min": None, "fog": [], "haze": [],
         "ts": [h["T"] for h in hs if h["T"] is not None], "tdts": [h["dt"] for h in hs if h["T"] is not None],
         "cl_tot": [], "cl_lm": [], "cl_hi": [], "cl_h1": None}
    ex = [(h["dt"], extra.get(h["dt"].strftime("%Y-%m-%dT%H"))) for h in hs]
    ex = [(t, e) for t, e in ex if e]
    if ex:
        cl = [e[0] for _, e in ex if e[0] is not None]
        f["cloud"] = sum(cl) / len(cl) if cl else None
        lml = [e[3] for _, e in ex if len(e) > 3 and e[3] is not None]
        f["cl_tot"] = cl
        f["cl_lm"] = lml
        f["cl_hi"] = [e[4] for _, e in ex if len(e) > 4 and e[4] is not None]
        f["cl_h1"] = ex[-1][0].hour
        f["cloud_lm"] = sum(lml) / len(lml) if lml else None
        for t, e in ex:
            vis, rh = e[1], e[2]
            if vis is None:
                continue
            f["vis_min"] = vis if f["vis_min"] is None else min(f["vis_min"], vis)
            if vis < 1000:
                f["fog"].append(t)
            elif vis < 10000 and (rh or 0) > 80:
                f["haze"].append(t)
    return f


def _t(v):
    return "+%d" % v if v > 0 else ("−%d" % abs(v) if v < 0 else "0")


def temp_range(a, b):
    """Диапазон «знач...знач»: равные значения расширяются на ±1; в минус от нуля вниз (-1...-3), в плюс от нуля вверх (+1...+3)."""
    lo, hi = min(a, b), max(a, b)
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    if hi <= 0:
        first, second = hi, lo
    else:
        first, second = lo, hi
    return "%s...%s" % (_t(first), _t(second))


def _span(ts):
    if not ts:
        return ""
    a, b = ts[0], ts[-1]
    return "около %s" % a.strftime("%H:%M") if a == b else "с %s до %s" % (a.strftime("%H:%M"), b.strftime("%H:%M"))


def facts_text(segs, sea_line):
    """Факты для ИИ и для шаблона: по строке на отрезок."""
    L = []
    for f in segs:
        p = ["%s:" % f["label"]]
        if f["tmin"] is not None:
            a, b = round(f["tmin"]), round(f["tmax"])
            p.append("температура %s°C" % temp_range(a, b))
        if f["w"] is not None:
            p.append("%s ветер %d м/с, порывы до %d м/с" % (wind_word(f["w"]), round(f["w"]), round(f["g"] or f["w"])))
        cw = sky_word(f["cloud"], f.get("cloud_lm"))
        if cw:
            p.append(cw)
        if f["rain_sum"] >= 0.5:
            p.append(("осадки %s, всего около %.1f мм" % (_span([f["rain_from"], f["rain_to"]]), f["rain_sum"])).replace(".", ","))
        elif f["snow"]:
            p.append("возможен снег")
        else:
            p.append("возможна слабая морось" if f["rain_sum"] > 0 else "осадков не ожидается")
        if f["fog"]:
            vk = "менее 0,1 км" if f["vis_min"] < 100 else ("до %.1f км" % (f["vis_min"] / 1000.0)).replace(".", ",")
            p.append("туман %s, видимость %s" % (_span([f["fog"][0], f["fog"][-1]]), vk))
        elif f["haze"]:
            p.append("дымка %s" % _span([f["haze"][0], f["haze"][-1]]))
        elif f["vis_min"] is not None:
            p.append("видимость хорошая")
        L.append(" ".join(p[:1]) + " " + ", ".join(p[1:]) + ".")
    if sea_line:
        L.append(sea_line)
    return "\n".join(L)


def template(facts):
    return facts   # шаблон = сами факты по отрезкам (читаемы без ИИ)


def ask_ai(facts, kind, recent, log, lnow):
    sys_ = ai.BASE + ("Дан краткосрочный прогноз по отрезкам времени. Напиши связный прогноз для горожанина: 2-3 предложения, "
                      "по порядку отрезков, без перечисления всех цифр: главное про температуру, ветер, облачность, осадки, туман или дымку если они есть, и море одной фразой, если есть строка о море (это прогноз моря, текущее море не упоминай). "
                      "Скорость ветра пиши без слова «до» («ветер слабый, 2 м/с»), слово «до» ставь только перед порывами («порывы до 5 м/с»). Не упоминай купание и любые занятия на воде. Не пиши про сейчас, только про будущее. Формат ответа: только JSON {\"outlook\": \"...\"}.")
    pr = "ПРОГНОЗ ПО ОТРЕЗКАМ:\n%s\n" % facts
    if recent:
        pr += "\nНедавние прогнозы (не повторяй конструкции):\n- " + "\n- ".join(r[:160] for r in recent[-3:]) + "\n"
    return ai._ask(sys_, pr + "\nВерни только JSON.", "outlook", facts, MAX_LEN[kind], log)


def radio_segments(hours, now, log):
    """Отрезки прогноза для радио-выпуска: seg_facts + давление, влажность в начале и конце отрезка, максимум волн."""
    from weather_tg_ensemble import KYIV
    lnow = now.astimezone(KYIV)
    kind = kind_for(lnow)
    extra = fetch_extra(log)
    marine = fetch_marine(log)
    out = []
    a0 = lnow.replace(minute=0, second=0, microsecond=0)
    # текст и графики ролика описывают один и тот же отрезок: ближайшие 12 часов (раньше «завтра» целиком при графике на ночь)
    for label, a, b in [("ближайшие 12 часов", a0, a0 + timedelta(hours=12))]:
        f = seg_facts(label, a, b, hours, extra)
        if not f:
            continue
        hs = [h for h in hours if a <= h["dt"] < b]
        ps = [h["P"] for h in hs if h.get("P") is not None]
        f["p0"], f["p1"] = (ps[0], ps[-1]) if len(ps) >= 2 else (None, None)
        f["hours"] = len(hs)
        rhs = [extra.get(h["dt"].strftime("%Y-%m-%dT%H")) for h in hs]
        rhs = [e[2] for e in rhs if e and e[2] is not None]
        f["rh0"], f["rh1"] = (rhs[0], rhs[-1]) if len(rhs) >= 2 else (None, None)
        ws = []
        t = a.replace(minute=0, second=0, microsecond=0)
        while t < b:
            e = marine.get(t.strftime("%Y-%m-%dT%H"))
            if e and e[0] is not None:
                ws.append(e[0])
            t += timedelta(hours=1)
        f["wave_max"] = max(ws) if ws else None
        out.append(f)
    return out


def outlook_lines(hours, now, state, log, use_ai=True):
    """Строки для блока «Прогноз» в конце поста ГМЦ или None. now: aware UTC/любое, hours: Ансамбль (dt в KYIV)."""
    from weather_tg_ensemble import KYIV
    lnow = now.astimezone(KYIV)
    kind = kind_for(lnow)
    extra = fetch_extra(log)
    segs = [s for s in (seg_facts(l, a, b, hours, extra) for l, a, b in segments(kind, lnow)) if s]
    if not segs:
        return None
    sea_line = None
    try:
        sea_line = sea_forecast_line(kind, lnow, now, log)
    except Exception as e:
        log("outlook: прогноз моря недоступен (%s)" % type(e).__name__)
    facts = facts_text(segs, sea_line)
    txt = None
    if use_ai:
        ai.budget(120)
        try:
            txt = ask_ai(facts, kind, state.get("outlooks", []), log, lnow)
        except Exception as e:
            log("outlook: ИИ сбой %s" % type(e).__name__)
    if txt:
        state["outlooks"] = (state.get("outlooks", []) + [txt])[-4:]
        return [txt]
    return [ln for ln in template(facts).split("\n") if ln]
