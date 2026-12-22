# -*- coding: utf-8 -*-
"""Официальная сводка ГМЦ: SYNOP станции Одесса (33837).

Источник: data/synop_<год>.txt в репозитории (CSV: станция,год,мес,день,час,мин,телеграмма),
новый срок раз в 3 часа. Разбор групп повторяет synop.js.
"""
import json
import math
import re
import urllib.request
from datetime import datetime, timezone

STATION = "33837"
URL = "https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/data/synop_%d.txt"

BASE_M = {"0": "ниже 50 м", "1": "50–100 м", "2": "100–200 м", "3": "200–300 м", "4": "300–600 м",
          "5": "600–1000 м", "6": "1000–1500 м", "7": "1500–2000 м", "8": "2000–2500 м", "9": None}
BUFR_URL = "https://raw.githubusercontent.com/ruslan591/weather-_Odessa/main/data/bufr_%d.json"
PRECIP_HOURS = {"1": 6, "2": 12, "3": 18, "4": 24, "5": 1, "6": 2, "7": 3, "8": 9, "9": 15}


def ww_text(code):
    """Погода в срок (код ww таблицы 4677), кратко по-русски."""
    try:
        c = int(code)
    except Exception:
        return None
    special = {
        10: "дымка", 11: "позёмный туман", 12: "позёмный туман", 17: "гроза без осадков",
        18: "шквал", 19: "смерч", 45: "туман", 46: "туман", 47: "туман", 48: "туман с изморозью",
        49: "туман с изморозью", 50: "слабая морось", 51: "слабая морось", 52: "морось",
        53: "морось", 54: "сильная морось", 55: "сильная морось", 56: "переохлаждённая морось",
        57: "переохлаждённая морось", 58: "морось с дождём", 59: "морось с дождём",
        60: "слабый дождь", 61: "слабый дождь", 62: "умеренный дождь", 63: "умеренный дождь",
        64: "сильный дождь", 65: "сильный дождь", 66: "переохлаждённый дождь",
        67: "переохлаждённый дождь", 68: "дождь со снегом", 69: "дождь со снегом",
        70: "слабый снег", 71: "слабый снег", 72: "умеренный снег", 73: "умеренный снег",
        74: "сильный снег", 75: "сильный снег", 76: "ледяные иглы", 77: "снежные зёрна",
        78: "снежные кристаллы", 79: "ледяной дождь", 80: "слабый ливневой дождь",
        81: "умеренный ливневой дождь", 82: "сильный ливневой дождь",
        83: "ливневой дождь со снегом", 84: "сильный ливневой дождь со снегом",
        85: "слабый ливневой снег", 86: "сильный ливневой снег", 87: "снежная крупа",
        88: "снежная крупа", 89: "град", 90: "град", 91: "слабый дождь после грозы",
        92: "сильный дождь после грозы", 93: "слабый снег/град после грозы",
        94: "сильный снег/град после грозы", 95: "гроза с дождём", 96: "гроза с градом",
        97: "сильная гроза с дождём", 98: "гроза с пыльной бурей", 99: "сильная гроза с градом",
    }
    if c in special:
        return special[c]
    if 40 <= c <= 44:
        return "туман"
    if 20 <= c <= 29:
        return "явления за последний час"
    return None  # 00-09, 13-16, 30-39: без осадков / не значимо


def cloud_text(n):
    """Общая облачность (окты) словами."""
    if n is None:
        return None
    if n == 9:
        return "небо не видно (туман или осадки)"
    return {0: "ясно", 1: "малооблачно", 2: "малооблачно", 3: "переменная облачность", 4: "переменная облачность",
            5: "облачно с прояснениями", 6: "облачно", 7: "облачно", 8: "пасмурно"}[n]


def sky_text(n, nh=None):
    """Небо словами с учётом ярусов: Nh (нижний и средний ярус, окты). Если низких и средних облаков почти нет (Nh <= 1),
    а общая облачность большая, это верхний ярус, и «пасмурно» писать нельзя."""
    if n is None:
        return None
    if n == 9 or nh is None or nh == 9 or n < 3:
        return cloud_text(n)
    if nh <= 1:
        return "сплошная высокая облачность" if n == 8 else "высокая облачность" if n >= 6 else "переменная высокая облачность"
    if n == 8 and nh < 5:
        return "облачно"
    return cloud_text(n)


def _signed(g):
    if len(g) != 5 or "/" in g[2:]:
        return None
    try:
        v = int(g[2:5]) / 10.0
    except ValueError:
        return None
    return -v if g[1] == "1" else v


def _pressure(g):
    try:
        p = int(g[1:]) / 10.0
    except ValueError:
        return None
    return p + 1000 if p < 500 else p


def _vis_km(vv):
    try:
        v = int(vv)
    except Exception:
        return None
    if v == 0:
        return 0.05
    if v <= 50:
        return v / 10.0
    if 56 <= v <= 80:
        return float(v - 50)
    if 81 <= v <= 88:
        return float(30 + (v - 80) * 5)
    if v == 89:
        return 70.0
    return None


def humidity(t, td):
    if t is None or td is None:
        return None
    def es(x):
        return math.exp(17.625 * x / (243.04 + x))
    return max(0.0, min(100.0, 100.0 * es(td) / es(t)))


def snow_depth(s333):
    """Высота снежного покрова из 4E'sss секции 333 (измерение в 06 UTC): см; 997 = менее 0,5 см (0.0, trace); 998/999 и «нет» = None."""
    for g in s333:
        if re.match(r"^4[0-9/]\d{3}$", g):
            sss = int(g[2:5])
            if sss == 997:
                return 0.0, True
            if sss <= 996:
                return float(sss), False
    return None, False


def parse(line):
    parts = line.strip().split()
    i = parts.index("AAXX")
    irixhvv = parts[i + 3] if len(parts) > i + 3 else ""
    wg = parts[i + 4] if len(parts) > i + 4 else ""
    sec = "main"
    body, s333, s555 = [], [], []
    for g in parts[i + 5:]:
        g = g.rstrip("=")
        if g == "333":
            sec = "333"
            continue
        if g == "444":
            sec = "444"
            continue
        if g == "555":
            sec = "555"
            continue
        if not g:
            continue
        if sec == "main":
            body.append(g)
        elif sec == "333":
            s333.append(g)
        elif sec == "555":
            s555.append(g)
    d = {"temp": None, "dew": None, "p_sea": None, "p_sta": None, "tend": None,
         "wind_dir": None, "wind": None, "gust": None, "vis": None, "ww": None,
         "precip": None, "precip_h": None, "precip_trace": False, "daily": None,
         "tmin": None, "tmax": None, "n_total": None, "base_m": None, "w1": None, "w2": None,
         "n_low": None, "ch_type": None, "globe": None, "globe_src": None, "snow_cm": None, "snow_time": None}
    if len(wg) == 5 and wg[0].isdigit():
        d["n_total"] = int(wg[0])   # общая облачность, окты (9 = небо не видно)
    if len(irixhvv) == 5 and irixhvv[2].isdigit():
        d["base_m"] = BASE_M.get(irixhvv[2])
    if len(wg) == 5 and wg.isdigit():
        rd = int(wg[1:3])
        d["wind_dir"] = None if rd in (0, 99) else rd * 10
        d["wind"] = int(wg[3:5])
    if len(irixhvv) == 5 and "/" not in irixhvv[3:5]:
        d["vis"] = _vis_km(irixhvv[3:5])
    import re
    for g in body:
        if re.match(r"^1[01/]\d{3}$", g):
            d["temp"] = _signed(g)
        elif re.match(r"^2[01/]\d{3}$", g):
            d["dew"] = _signed(g)
        elif re.match(r"^8[0-9/]{4}$", g):   # 8NhCLCMCH: Nh = облачность нижнего и среднего яруса (окты), CH = тип верхнего яруса
            d["n_low"] = int(g[1]) if g[1].isdigit() else None
            d["ch_type"] = int(g[4]) if g[4].isdigit() else None
        elif re.match(r"^3\d{4}$", g):
            d["p_sta"] = _pressure(g)
        elif re.match(r"^4\d{4}$", g):
            d["p_sea"] = _pressure(g)
        elif re.match(r"^5\d{4}$", g):
            v = int(g[2:]) / 10.0
            d["tend"] = -v if g[1] in "5678" else v
        elif re.match(r"^6\d{4}$", g):
            rrr = int(g[1:4])
            d["precip_h"] = PRECIP_HOURS.get(g[4])
            if rrr == 990:
                d["precip"], d["precip_trace"] = 0.0, True
            elif 991 <= rrr <= 999:
                d["precip"] = (rrr - 990) / 10.0
            elif rrr <= 988:
                d["precip"] = float(rrr)
        elif re.match(r"^7\d{4}$", g):
            d["ww"] = g[1:3]
            d["w1"] = int(g[3]) if g[3].isdigit() else None   # прошедшая погода W1, W2 (коды 5-9: морось, дождь, снег, ливень, гроза)
            d["w2"] = int(g[4]) if g[4].isdigit() else None
    for g in s333:
        if re.match(r"^1[01]\d{3}$", g):
            d["tmax"] = _signed(g)
        elif re.match(r"^2[01]\d{3}$", g):
            d["tmin"] = _signed(g)
    gusts = []
    for g in s333 + s555:
        if re.match(r"^(907|910|911)\d{2}$", g):
            gusts.append(int(g[3:]))
    if gusts:
        d["gust"] = max(gusts)
    for g in s555:
        if re.match(r"^6\d{4}$", g):
            amt = int(g[1:4])
            d["daily"] = float(amt) if amt <= 988 else None
    for g in s555:
        # 1EsnTgTg: температура чёрного шара, целые °C; E может быть «/», sn: 0 плюс, 1 минус (21.12.2026: на сайте группа 1/snTT читалась без знака)
        if re.match(r"^1[0-9/][01]\d{2}$", g):
            d["globe"] = float(g[3:5]) * (-1 if g[2] == "1" else 1)
    if d["precip"] is None:
        for g in s555:
            if re.match(r"^6\d{4}$", g) and PRECIP_HOURS.get(g[4]):
                rrr = int(g[1:4])
                if rrr == 990:
                    d["precip"], d["precip_trace"], d["precip_h"] = 0.0, True, PRECIP_HOURS[g[4]]
                elif 991 <= rrr <= 999:
                    d["precip"], d["precip_h"] = (rrr - 990) / 10.0, PRECIP_HOURS[g[4]]
                elif rrr <= 988:
                    d["precip"], d["precip_h"] = float(rrr), PRECIP_HOURS[g[4]]
                break
    d["snow_cm"], d["snow_trace"] = snow_depth(s333)
    if d["ww"] is None and len(irixhvv) == 5 and irixhvv[1] == "2":
        d["ww"] = "00"   # ix=2: группа погоды опущена, значимых явлений нет
    d["ww_text"] = ww_text(d["ww"]) if d["ww"] is not None else None
    d["rh"] = humidity(d["temp"], d["dew"])
    return d


def fetch_latest(now_utc, log=print):
    """Последняя телеграмма станции 33837 (dict с полем time в UTC) или None."""
    for year in (now_utc.year, now_utc.year - 1):
        try:
            req = urllib.request.Request(URL % year, headers={"User-Agent": "weather-tg/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                text = r.read().decode("utf-8", "replace")
        except Exception as e:
            log("SYNOP %d: %s" % (year, type(e).__name__))
            continue
        best, best_t = None, None
        morning = []
        for raw in text.split("\n"):
            l = raw.strip()
            if not l.startswith(STATION + ","):
                continue
            p = l.split(",")
            if len(p) < 7:
                continue
            try:
                ts = datetime(int(p[1]), int(p[2]), int(p[3]), int(p[4]), int(p[5]), tzinfo=timezone.utc)
            except Exception:
                continue
            if best_t is None or ts > best_t:
                best_t, best = ts, ",".join(p[6:]).strip()
            if ts.hour == 6 and ts.minute == 0:
                morning.append((ts, ",".join(p[6:]).strip()))
        if best:
            try:
                d = parse(best)
            except Exception as e:
                log("SYNOP parse: %s" % type(e).__name__)
                return None
            d["time"] = best_t
            if d.get("snow_cm") is not None:
                d["snow_time"] = best_t
            else:
                # высота снега измеряется один раз в сутки (06 UTC): берём последнее измерение не старше 26 часов
                for ts, tele in sorted(morning, reverse=True):
                    if ts <= best_t and (best_t - ts).total_seconds() <= 26 * 3600:
                        try:
                            q = parse(tele)
                        except Exception:
                            continue
                        if q.get("snow_cm") is not None:
                            d["snow_cm"], d["snow_trace"], d["snow_time"] = q["snow_cm"], q.get("snow_trace", False), ts
                        break
            return d
    return None


def fetch_terms(since, log=print):
    """Все телеграммы 33837 начиная с since (aware UTC): {срок UTC: разобранный dict}."""
    out = {}
    for year in sorted({since.year, datetime.now(timezone.utc).year}):
        try:
            req = urllib.request.Request(URL % year, headers={"User-Agent": "weather-tg/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                text = r.read().decode("utf-8", "replace")
        except Exception as e:
            log("SYNOP %d: %s" % (year, type(e).__name__))
            continue
        for raw in text.split("\n"):
            p = raw.strip().split(",")
            if len(p) < 7 or p[0] != STATION:
                continue
            try:
                ts = datetime(int(p[1]), int(p[2]), int(p[3]), int(p[4]), int(p[5]), tzinfo=timezone.utc)
                if ts >= since:
                    out[ts] = parse(",".join(p[6:]).strip())
            except Exception:
                continue
    return out


def fill_from_bufr(d, log=print):
    """Телеграмма BUFR заменяет SYNOP там, где SYNOP пуст: температура шара (дескриптор 012120, поле ground_temp).
    BUFR приходит в 03, 09, 15, 21 UTC, а температура шара в SYNOP есть не во всех таких сроках (проверка 2026: 28% против 80% в 00/06/12/18).
    Осадки и снежный покров из BUFR сейчас не берём: в data/bufr_2026.json эти поля пусты (21.12.2026)."""
    if not d or d.get("globe") is not None or not d.get("time") or d["time"].hour not in (3, 9, 15, 21):
        return d
    t = d["time"]
    try:
        req = urllib.request.Request(BUFR_URL % t.year, headers={"User-Agent": "weather-tg/1.0"})
        with urllib.request.urlopen(req, timeout=40) as r:
            recs = json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        log("BUFR: %s" % type(e).__name__)
        return d
    key = t.strftime("%Y-%m-%dT%H:00")
    for r_ in reversed(recs):
        if str(r_.get("dt", ""))[:16] == key and r_.get("ground_temp") is not None:
            d["globe"], d["globe_src"] = float(r_["ground_temp"]), "BUFR"
            log("температура шара из BUFR: %.1f" % d["globe"])
            break
    return d
