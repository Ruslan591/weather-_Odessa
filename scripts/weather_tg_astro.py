"""Луна для ролика: восход, заход и фаза по дате (алгоритм П. Шлайтера, точность несколько минут). Без сторонних библиотек."""
import math
from datetime import datetime, timedelta, timezone

LAT, LON = 46.48, 30.73   # Одесса
_R, _D = math.radians, math.degrees


def _sin(x):
    return math.sin(_R(x))


def _cos(x):
    return math.cos(_R(x))


def _ecl(d):
    """d — дни от 2000-01-00 UT. -> (долгота Луны, широта, расстояние в радиусах Земли, долгота Солнца, средняя долгота Солнца)."""
    Ms = (356.0470 + 0.9856002585 * d) % 360
    ws = 282.9404 + 4.70935e-5 * d
    es = 0.016709 - 1.151e-9 * d
    E = Ms + _D(es) * _sin(Ms) * (1 + es * _cos(Ms))
    xv, yv = _cos(E) - es, math.sqrt(1 - es * es) * _sin(E)
    lsun = (_D(math.atan2(yv, xv)) + ws) % 360
    Ls = (ws + Ms) % 360
    N = 125.1228 - 0.0529538083 * d
    i, w, a, e = 5.1454, 318.0634 + 0.1643573223 * d, 60.2666, 0.054900
    M = (115.3654 + 13.0649929509 * d) % 360
    E = M + _D(e) * _sin(M) * (1 + e * _cos(M))
    for _ in range(5):
        E -= (E - _D(e) * _sin(E) - M) / (1 - e * _cos(E))
    xv, yv = a * (_cos(E) - e), a * math.sqrt(1 - e * e) * _sin(E)
    v, r = _D(math.atan2(yv, xv)), math.hypot(xv, yv)
    x = r * (_cos(N) * _cos(v + w) - _sin(N) * _sin(v + w) * _cos(i))
    y = r * (_sin(N) * _cos(v + w) + _cos(N) * _sin(v + w) * _cos(i))
    z = r * _sin(v + w) * _sin(i)
    lon, lat = _D(math.atan2(y, x)), _D(math.atan2(z, math.hypot(x, y)))
    Lm = N + w + M
    D, F = Lm - Ls, Lm - N
    lon += (-1.274 * _sin(M - 2 * D) + 0.658 * _sin(2 * D) - 0.186 * _sin(Ms) - 0.059 * _sin(2 * M - 2 * D) - 0.057 * _sin(M - 2 * D + Ms)
            + 0.053 * _sin(M + 2 * D) + 0.046 * _sin(2 * D - Ms) + 0.041 * _sin(M - Ms) - 0.035 * _sin(D) - 0.031 * _sin(M + Ms)
            - 0.015 * _sin(2 * F - 2 * D) + 0.011 * _sin(M - 4 * D))
    lat += -0.173 * _sin(F - 2 * D) - 0.055 * _sin(M - F - 2 * D) - 0.046 * _sin(M + F - 2 * D) + 0.033 * _sin(F + 2 * D) + 0.017 * _sin(2 * M + F)
    r += -0.58 * _cos(M - 2 * D) - 0.46 * _cos(2 * D)
    return lon % 360, lat, r, lsun, Ls


def _days(t):
    return (t - datetime(1999, 12, 31, tzinfo=timezone.utc)).total_seconds() / 86400.0


def _alt(t):
    """Высота верхнего края Луны над горизонтом с рефракцией и параллаксом, градусы (0 — восход или заход)."""
    d = _days(t)
    lon, lat, r, _, Ls = _ecl(d)
    ob = 23.4393 - 3.563e-7 * d
    x, y, z = _cos(lon) * _cos(lat), _sin(lon) * _cos(lat), _sin(lat)
    ye, ze = y * _cos(ob) - z * _sin(ob), y * _sin(ob) + z * _cos(ob)
    ra, dec = _D(math.atan2(ye, x)), _D(math.atan2(ze, math.hypot(x, ye)))
    ha = (Ls + 180 + (d % 1.0) * 360 + LON) - ra
    alt = _D(math.asin(_sin(LAT) * _sin(dec) + _cos(LAT) * _cos(dec) * _cos(ha)))
    par = _D(math.asin(1.0 / r))
    return alt - par * _cos(alt) + 0.5667 + 0.2725 * par


def moon(day, tz, follow=True):
    """day: date, tz: часовой пояс. -> {"rise","set": "ЧЧ:ММ" или "—", "lit": доля 0..1, "waxing": bool, "name": str}."""
    t0 = datetime(day.year, day.month, day.day, tzinfo=tz).astimezone(timezone.utc)
    t1 = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=tz).astimezone(timezone.utc)
    out = {"rise": "—", "set": "—"}
    step = timedelta(minutes=10)
    t, a = t0, _alt(t0)
    while t < t1:
        u = min(t + step, t1)
        b = _alt(u)
        if (a < 0) != (b < 0):
            hit = t + (u - t) * (a / (a - b))
            out["rise" if a < 0 else "set"] = (hit + timedelta(seconds=30)).astimezone(tz).strftime("%H:%M")
        t, a = u, b
    lon, lat, _, lsun, _ = _ecl(_days(t0 + (t1 - t0) / 2))
    el = (lon - lsun) % 360
    out["lit"] = (1 - _cos(lat) * _cos(el)) / 2
    out["waxing"] = el < 180
    if el < 9 or el > 351:
        name = "новолуние"
    elif abs(el - 180) < 9:
        name = "полнолуние"
    elif abs(el - 90) < 7:
        name = "первая четверть"
    elif abs(el - 270) < 7:
        name = "последняя четверть"
    elif el < 90:
        name = "растущий серп"
    elif el < 180:
        name = "растущая луна"
    elif el < 270:
        name = "убывающая луна"
    else:
        name = "старый серп"
    out["name"] = name
    if follow and "—" in (out["rise"], out["set"]):   # в эти сутки восхода или захода нет: показываем ближайший, уже завтрашний
        nxt = moon(day + timedelta(days=1), tz, False)
        for k in ("rise", "set"):
            if out[k] == "—" and nxt[k] != "—":
                out[k] = nxt[k] + " (завтра)"
    return out
