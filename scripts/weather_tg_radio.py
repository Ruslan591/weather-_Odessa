"""Радио-выпуск ГМЦ («радиоэфир»): текст собирается кодом из SYNOP, станций города, моря и прогноза; случайны только формулировки.
Решения пользователя 05.12.2026, шкалы и шаблон: docs/topics/weather_tg_channel.md.
UTCI: многочлен из pythermalcomfort (MIT, Bröde et al.), вшит без numpy. Tmrt = Ta (в тени) или из измеренной температуры чёрного шара (SYNOP 555 / BUFR, ISO 7726).
PET (Matzarakis-Mayer): таблица weather_tg_petgrid.json (Walther & Goestchel 2018), многолинейная интерполяция. Шкала ощущений 21.12.2026: docs/topics/weather_tg_channel.md."""
import json
import math
import os
import random
import re

# ---------------------------------------------------------------- UTCI

def _utci_poly(tdb, v, delta_t_tr, pa):
    return (
        tdb
        + 0.607562052
        + (-0.0227712343) * tdb
        + (8.06470249 * (10 ** (-4))) * tdb * tdb
        + (-1.54271372 * (10 ** (-4))) * tdb * tdb * tdb
        + (-3.24651735 * (10 ** (-6))) * tdb * tdb * tdb * tdb
        + (7.32602852 * (10 ** (-8))) * tdb * tdb * tdb * tdb * tdb
        + (1.35959073 * (10 ** (-9))) * tdb * tdb * tdb * tdb * tdb * tdb
        + (-2.25836520) * v
        + 0.0880326035 * tdb * v
        + 0.00216844454 * tdb * tdb * v
        + (-1.53347087 * (10 ** (-5))) * tdb * tdb * tdb * v
        + (-5.72983704 * (10 ** (-7))) * tdb * tdb * tdb * tdb * v
        + (-2.55090145 * (10 ** (-9))) * tdb * tdb * tdb * tdb * tdb * v
        + (-0.751269505) * v * v
        + (-0.00408350271) * tdb * v * v
        + (-5.21670675 * (10 ** (-5))) * tdb * tdb * v * v
        + (1.94544667 * (10 ** (-6))) * tdb * tdb * tdb * v * v
        + (1.14099531 * (10 ** (-8))) * tdb * tdb * tdb * tdb * v * v
        + 0.158137256 * v * v * v
        + (-6.57263143 * (10 ** (-5))) * tdb * v * v * v
        + (2.22697524 * (10 ** (-7))) * tdb * tdb * v * v * v
        + (-4.16117031 * (10 ** (-8))) * tdb * tdb * tdb * v * v * v
        + (-0.0127762753) * v * v * v * v
        + (9.66891875 * (10 ** (-6))) * tdb * v * v * v * v
        + (2.52785852 * (10 ** (-9))) * tdb * tdb * v * v * v * v
        + (4.56306672 * (10 ** (-4))) * v * v * v * v * v
        + (-1.74202546 * (10 ** (-7))) * tdb * v * v * v * v * v
        + (-5.91491269 * (10 ** (-6))) * v * v * v * v * v * v
        + 0.398374029 * delta_t_tr
        + (1.83945314 * (10 ** (-4))) * tdb * delta_t_tr
        + (-1.73754510 * (10 ** (-4))) * tdb * tdb * delta_t_tr
        + (-7.60781159 * (10 ** (-7))) * tdb * tdb * tdb * delta_t_tr
        + (3.77830287 * (10 ** (-8))) * tdb * tdb * tdb * tdb * delta_t_tr
        + (5.43079673 * (10 ** (-10))) * tdb * tdb * tdb * tdb * tdb * delta_t_tr
        + (-0.0200518269) * v * delta_t_tr
        + (8.92859837 * (10 ** (-4))) * tdb * v * delta_t_tr
        + (3.45433048 * (10 ** (-6))) * tdb * tdb * v * delta_t_tr
        + (-3.77925774 * (10 ** (-7))) * tdb * tdb * tdb * v * delta_t_tr
        + (-1.69699377 * (10 ** (-9))) * tdb * tdb * tdb * tdb * v * delta_t_tr
        + (1.69992415 * (10 ** (-4))) * v * v * delta_t_tr
        + (-4.99204314 * (10 ** (-5))) * tdb * v * v * delta_t_tr
        + (2.47417178 * (10 ** (-7))) * tdb * tdb * v * v * delta_t_tr
        + (1.07596466 * (10 ** (-8))) * tdb * tdb * tdb * v * v * delta_t_tr
        + (8.49242932 * (10 ** (-5))) * v * v * v * delta_t_tr
        + (1.35191328 * (10 ** (-6))) * tdb * v * v * v * delta_t_tr
        + (-6.21531254 * (10 ** (-9))) * tdb * tdb * v * v * v * delta_t_tr
        + (-4.99410301 * (10 ** (-6))) * v * v * v * v * delta_t_tr
        + (-1.89489258 * (10 ** (-8))) * tdb * v * v * v * v * delta_t_tr
        + (8.15300114 * (10 ** (-8))) * v * v * v * v * v * delta_t_tr
        + (7.55043090 * (10 ** (-4))) * delta_t_tr * delta_t_tr
        + (-5.65095215 * (10 ** (-5))) * tdb * delta_t_tr * delta_t_tr
        + (-4.52166564 * (10 ** (-7))) * tdb * tdb * delta_t_tr * delta_t_tr
        + (2.46688878 * (10 ** (-8))) * tdb * tdb * tdb * delta_t_tr * delta_t_tr
        + (2.42674348 * (10 ** (-10))) * tdb * tdb * tdb * tdb * delta_t_tr * delta_t_tr
        + (1.54547250 * (10 ** (-4))) * v * delta_t_tr * delta_t_tr
        + (5.24110970 * (10 ** (-6))) * tdb * v * delta_t_tr * delta_t_tr
        + (-8.75874982 * (10 ** (-8))) * tdb * tdb * v * delta_t_tr * delta_t_tr
        + (-1.50743064 * (10 ** (-9))) * tdb * tdb * tdb * v * delta_t_tr * delta_t_tr
        + (-1.56236307 * (10 ** (-5))) * v * v * delta_t_tr * delta_t_tr
        + (-1.33895614 * (10 ** (-7))) * tdb * v * v * delta_t_tr * delta_t_tr
        + (2.49709824 * (10 ** (-9))) * tdb * tdb * v * v * delta_t_tr * delta_t_tr
        + (6.51711721 * (10 ** (-7))) * v * v * v * delta_t_tr * delta_t_tr
        + (1.94960053 * (10 ** (-9))) * tdb * v * v * v * delta_t_tr * delta_t_tr
        + (-1.00361113 * (10 ** (-8))) * v * v * v * v * delta_t_tr * delta_t_tr
        + (-1.21206673 * (10 ** (-5))) * delta_t_tr * delta_t_tr * delta_t_tr
        + (-2.18203660 * (10 ** (-7))) * tdb * delta_t_tr * delta_t_tr * delta_t_tr
        + (7.51269482 * (10 ** (-9))) * tdb * tdb * delta_t_tr * delta_t_tr * delta_t_tr
        + (9.79063848 * (10 ** (-11)))
        * tdb
        * tdb
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (1.25006734 * (10 ** (-6))) * v * delta_t_tr * delta_t_tr * delta_t_tr
        + (-1.81584736 * (10 ** (-9))) * tdb * v * delta_t_tr * delta_t_tr * delta_t_tr
        + (-3.52197671 * (10 ** (-10)))
        * tdb
        * tdb
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (-3.36514630 * (10 ** (-8))) * v * v * delta_t_tr * delta_t_tr * delta_t_tr
        + (1.35908359 * (10 ** (-10)))
        * tdb
        * v
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (4.17032620 * (10 ** (-10)))
        * v
        * v
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (-1.30369025 * (10 ** (-9)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (4.13908461 * (10 ** (-10)))
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (9.22652254 * (10 ** (-12)))
        * tdb
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (-5.08220384 * (10 ** (-9)))
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (-2.24730961 * (10 ** (-11)))
        * tdb
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (1.17139133 * (10 ** (-10)))
        * v
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (6.62154879 * (10 ** (-10)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (4.03863260 * (10 ** (-13)))
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (1.95087203 * (10 ** (-12)))
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + (-4.73602469 * (10 ** (-12)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        + 5.12733497 * pa
        + (-0.312788561) * tdb * pa
        + (-0.0196701861) * tdb * tdb * pa
        + (9.99690870 * (10 ** (-4))) * tdb * tdb * tdb * pa
        + (9.51738512 * (10 ** (-6))) * tdb * tdb * tdb * tdb * pa
        + (-4.66426341 * (10 ** (-7))) * tdb * tdb * tdb * tdb * tdb * pa
        + 0.548050612 * v * pa
        + (-0.00330552823) * tdb * v * pa
        + (-0.00164119440) * tdb * tdb * v * pa
        + (-5.16670694 * (10 ** (-6))) * tdb * tdb * tdb * v * pa
        + (9.52692432 * (10 ** (-7))) * tdb * tdb * tdb * tdb * v * pa
        + (-0.0429223622) * v * v * pa
        + 0.00500845667 * tdb * v * v * pa
        + (1.00601257 * (10 ** (-6))) * tdb * tdb * v * v * pa
        + (-1.81748644 * (10 ** (-6))) * tdb * tdb * tdb * v * v * pa
        + (-1.25813502 * (10 ** (-3))) * v * v * v * pa
        + (-1.79330391 * (10 ** (-4))) * tdb * v * v * v * pa
        + (2.34994441 * (10 ** (-6))) * tdb * tdb * v * v * v * pa
        + (1.29735808 * (10 ** (-4))) * v * v * v * v * pa
        + (1.29064870 * (10 ** (-6))) * tdb * v * v * v * v * pa
        + (-2.28558686 * (10 ** (-6))) * v * v * v * v * v * pa
        + (-0.0369476348) * delta_t_tr * pa
        + 0.00162325322 * tdb * delta_t_tr * pa
        + (-3.14279680 * (10 ** (-5))) * tdb * tdb * delta_t_tr * pa
        + (2.59835559 * (10 ** (-6))) * tdb * tdb * tdb * delta_t_tr * pa
        + (-4.77136523 * (10 ** (-8))) * tdb * tdb * tdb * tdb * delta_t_tr * pa
        + (8.64203390 * (10 ** (-3))) * v * delta_t_tr * pa
        + (-6.87405181 * (10 ** (-4))) * tdb * v * delta_t_tr * pa
        + (-9.13863872 * (10 ** (-6))) * tdb * tdb * v * delta_t_tr * pa
        + (5.15916806 * (10 ** (-7))) * tdb * tdb * tdb * v * delta_t_tr * pa
        + (-3.59217476 * (10 ** (-5))) * v * v * delta_t_tr * pa
        + (3.28696511 * (10 ** (-5))) * tdb * v * v * delta_t_tr * pa
        + (-7.10542454 * (10 ** (-7))) * tdb * tdb * v * v * delta_t_tr * pa
        + (-1.24382300 * (10 ** (-5))) * v * v * v * delta_t_tr * pa
        + (-7.38584400 * (10 ** (-9))) * tdb * v * v * v * delta_t_tr * pa
        + (2.20609296 * (10 ** (-7))) * v * v * v * v * delta_t_tr * pa
        + (-7.32469180 * (10 ** (-4))) * delta_t_tr * delta_t_tr * pa
        + (-1.87381964 * (10 ** (-5))) * tdb * delta_t_tr * delta_t_tr * pa
        + (4.80925239 * (10 ** (-6))) * tdb * tdb * delta_t_tr * delta_t_tr * pa
        + (-8.75492040 * (10 ** (-8))) * tdb * tdb * tdb * delta_t_tr * delta_t_tr * pa
        + (2.77862930 * (10 ** (-5))) * v * delta_t_tr * delta_t_tr * pa
        + (-5.06004592 * (10 ** (-6))) * tdb * v * delta_t_tr * delta_t_tr * pa
        + (1.14325367 * (10 ** (-7))) * tdb * tdb * v * delta_t_tr * delta_t_tr * pa
        + (2.53016723 * (10 ** (-6))) * v * v * delta_t_tr * delta_t_tr * pa
        + (-1.72857035 * (10 ** (-8))) * tdb * v * v * delta_t_tr * delta_t_tr * pa
        + (-3.95079398 * (10 ** (-8))) * v * v * v * delta_t_tr * delta_t_tr * pa
        + (-3.59413173 * (10 ** (-7))) * delta_t_tr * delta_t_tr * delta_t_tr * pa
        + (7.04388046 * (10 ** (-7))) * tdb * delta_t_tr * delta_t_tr * delta_t_tr * pa
        + (-1.89309167 * (10 ** (-8)))
        * tdb
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (-4.79768731 * (10 ** (-7))) * v * delta_t_tr * delta_t_tr * delta_t_tr * pa
        + (7.96079978 * (10 ** (-9)))
        * tdb
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (1.62897058 * (10 ** (-9)))
        * v
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (3.94367674 * (10 ** (-8)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (-1.18566247 * (10 ** (-9)))
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (3.34678041 * (10 ** (-10)))
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (-1.15606447 * (10 ** (-10)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        + (-2.80626406) * pa * pa
        + 0.548712484 * tdb * pa * pa
        + (-0.00399428410) * tdb * tdb * pa * pa
        + (-9.54009191 * (10 ** (-4))) * tdb * tdb * tdb * pa * pa
        + (1.93090978 * (10 ** (-5))) * tdb * tdb * tdb * tdb * pa * pa
        + (-0.308806365) * v * pa * pa
        + 0.0116952364 * tdb * v * pa * pa
        + (4.95271903 * (10 ** (-4))) * tdb * tdb * v * pa * pa
        + (-1.90710882 * (10 ** (-5))) * tdb * tdb * tdb * v * pa * pa
        + 0.00210787756 * v * v * pa * pa
        + (-6.98445738 * (10 ** (-4))) * tdb * v * v * pa * pa
        + (2.30109073 * (10 ** (-5))) * tdb * tdb * v * v * pa * pa
        + (4.17856590 * (10 ** (-4))) * v * v * v * pa * pa
        + (-1.27043871 * (10 ** (-5))) * tdb * v * v * v * pa * pa
        + (-3.04620472 * (10 ** (-6))) * v * v * v * v * pa * pa
        + 0.0514507424 * delta_t_tr * pa * pa
        + (-0.00432510997) * tdb * delta_t_tr * pa * pa
        + (8.99281156 * (10 ** (-5))) * tdb * tdb * delta_t_tr * pa * pa
        + (-7.14663943 * (10 ** (-7))) * tdb * tdb * tdb * delta_t_tr * pa * pa
        + (-2.66016305 * (10 ** (-4))) * v * delta_t_tr * pa * pa
        + (2.63789586 * (10 ** (-4))) * tdb * v * delta_t_tr * pa * pa
        + (-7.01199003 * (10 ** (-6))) * tdb * tdb * v * delta_t_tr * pa * pa
        + (-1.06823306 * (10 ** (-4))) * v * v * delta_t_tr * pa * pa
        + (3.61341136 * (10 ** (-6))) * tdb * v * v * delta_t_tr * pa * pa
        + (2.29748967 * (10 ** (-7))) * v * v * v * delta_t_tr * pa * pa
        + (3.04788893 * (10 ** (-4))) * delta_t_tr * delta_t_tr * pa * pa
        + (-6.42070836 * (10 ** (-5))) * tdb * delta_t_tr * delta_t_tr * pa * pa
        + (1.16257971 * (10 ** (-6))) * tdb * tdb * delta_t_tr * delta_t_tr * pa * pa
        + (7.68023384 * (10 ** (-6))) * v * delta_t_tr * delta_t_tr * pa * pa
        + (-5.47446896 * (10 ** (-7))) * tdb * v * delta_t_tr * delta_t_tr * pa * pa
        + (-3.59937910 * (10 ** (-8))) * v * v * delta_t_tr * delta_t_tr * pa * pa
        + (-4.36497725 * (10 ** (-6))) * delta_t_tr * delta_t_tr * delta_t_tr * pa * pa
        + (1.68737969 * (10 ** (-7)))
        * tdb
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        * pa
        + (2.67489271 * (10 ** (-8)))
        * v
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        * pa
        + (3.23926897 * (10 ** (-9)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        * pa
        + (-0.0353874123) * pa * pa * pa
        + (-0.221201190) * tdb * pa * pa * pa
        + 0.0155126038 * tdb * tdb * pa * pa * pa
        + (-2.63917279 * (10 ** (-4))) * tdb * tdb * tdb * pa * pa * pa
        + 0.0453433455 * v * pa * pa * pa
        + (-0.00432943862) * tdb * v * pa * pa * pa
        + (1.45389826 * (10 ** (-4))) * tdb * tdb * v * pa * pa * pa
        + (2.17508610 * (10 ** (-4))) * v * v * pa * pa * pa
        + (-6.66724702 * (10 ** (-5))) * tdb * v * v * pa * pa * pa
        + (3.33217140 * (10 ** (-5))) * v * v * v * pa * pa * pa
        + (-0.00226921615) * delta_t_tr * pa * pa * pa
        + (3.80261982 * (10 ** (-4))) * tdb * delta_t_tr * pa * pa * pa
        + (-5.45314314 * (10 ** (-9))) * tdb * tdb * delta_t_tr * pa * pa * pa
        + (-7.96355448 * (10 ** (-4))) * v * delta_t_tr * pa * pa * pa
        + (2.53458034 * (10 ** (-5))) * tdb * v * delta_t_tr * pa * pa * pa
        + (-6.31223658 * (10 ** (-6))) * v * v * delta_t_tr * pa * pa * pa
        + (3.02122035 * (10 ** (-4))) * delta_t_tr * delta_t_tr * pa * pa * pa
        + (-4.77403547 * (10 ** (-6))) * tdb * delta_t_tr * delta_t_tr * pa * pa * pa
        + (1.73825715 * (10 ** (-6))) * v * delta_t_tr * delta_t_tr * pa * pa * pa
        + (-4.09087898 * (10 ** (-7)))
        * delta_t_tr
        * delta_t_tr
        * delta_t_tr
        * pa
        * pa
        * pa
        + 0.614155345 * pa * pa * pa * pa
        + (-0.0616755931) * tdb * pa * pa * pa * pa
        + 0.00133374846 * tdb * tdb * pa * pa * pa * pa
        + 0.00355375387 * v * pa * pa * pa * pa
        + (-5.13027851 * (10 ** (-4))) * tdb * v * pa * pa * pa * pa
        + (1.02449757 * (10 ** (-4))) * v * v * pa * pa * pa * pa
        + (-0.00148526421) * delta_t_tr * pa * pa * pa * pa
        + (-4.11469183 * (10 ** (-5))) * tdb * delta_t_tr * pa * pa * pa * pa
        + (-6.80434415 * (10 ** (-6))) * v * delta_t_tr * pa * pa * pa * pa
        + (-9.77675906 * (10 ** (-6))) * delta_t_tr * delta_t_tr * pa * pa * pa * pa
        + 0.0882773108 * pa * pa * pa * pa * pa
        + (-0.00301859306) * tdb * pa * pa * pa * pa * pa
        + 0.00104452989 * v * pa * pa * pa * pa * pa
        + (2.47090539 * (10 ** (-4))) * delta_t_tr * pa * pa * pa * pa * pa
        + 0.00148348065 * pa * pa * pa * pa * pa * pa
    )


def utci(t, v, rh, dtr=0.0):
    """UTCI, °C. t воздух °C, v ветер на 10 м, м/с, rh %, dtr = Tmrt − Ta (0 в тени). Вне области модели значения ограничиваются (ветер 0,5…17 м/с, dtr −30…+70)."""
    if t is None or rh is None:
        return None
    v = min(max(v if v is not None else 0.5, 0.5), 17.0)
    t = min(max(t, -50.0), 50.0)
    tk = t + 273.15
    g = [-2836.5744, -6028.076559, 19.54263612, -0.02737830188, 0.000016261698, 7.0229056e-10, -1.8680009e-13]
    es = 2.7150305 * math.log(tk)
    for n, c in enumerate(g):
        es += c * tk ** (n - 2)
    es = math.exp(es) * 0.01            # гПа
    pa = es * (rh / 100.0) / 10.0       # кПа
    return _utci_poly(t, v, min(max(dtr or 0.0, -30.0), 70.0), pa)


# ---------------------------------------------------------------- слова и числа

MINUS = "−"


def plural(n, forms):
    n = abs(int(n))
    if 11 <= n % 100 <= 14:
        return forms[2]
    return forms[0] if n % 10 == 1 else forms[1] if 2 <= n % 10 <= 4 else forms[2]


def num(x, nd=0):
    return ("%.*f" % (nd, x)).replace(".", ",")


def tsg(x, nd=0):
    """Температура со знаком: +7 / −3 / 0."""
    r = round(x, nd)
    s = num(abs(r), nd)
    return "+" + s if r > 0 else (MINUS + s if r < 0 else "0")


def tdeg(x, nd=0):
    return tsg(x, nd) + "°C"


def ms(v):
    """«3 метра в секунду» (целое число)."""
    n = int(round(v))
    return "%d %s в секунду" % (n, plural(n, ("метр", "метра", "метров")))


def ms_short(v):
    return "%d м/с" % int(round(v))


def compass(deg):
    if deg is None:
        return None
    names = ["северный", "северо-восточный", "восточный", "юго-восточный", "южный", "юго-западный", "западный", "северо-западный"]
    return names[int((deg + 22.5) // 45) % 8]


# Шкала ощущений (решение пользователя 21.12.2026). Вне зоны «без нагрузки» UTCI (+9…+26) берём официальные ступени UTCI
# (Bröde 2012, COST 730), слово «стресс» заменено мягкими формулировками. Внутри зоны +9…+26 UTCI одной ступенью, поэтому там PET (Matzarakis-Mayer 1996).
FEEL_UTCI = [(46, "нестерпимая жара"), (38, "сильная жара"), (32, "очень жарко"), (26, "жарко"), (9, None),
             (0, "прохладно"), (-13, "холодно"), (-27, "очень холодно"), (-40, "сильный мороз")]
FEEL_PET = [(29, "жарко"), (23, "тепло"), (18, "комфортно"), (13, "свежо")]   # ниже 13: «прохладно»
FEEL_OLD = [(20, "тепло"), (13, "комфортно"), (9, "свежо")]                     # запасной вариант без таблицы PET


def feel_word(u, pet=None):
    """Ступень ощущений: ключ-слово по UTCI (вне +9…+26) или по PET (внутри)."""
    for lim, w in FEEL_UTCI:
        if u >= lim:
            if w:
                return w
            break
    else:
        return "лютый мороз"
    if pet is None:
        for lim, w in FEEL_OLD:
            if u >= lim:
                return w
        return "прохладно"
    for lim, w in FEEL_PET:
        if pet >= lim:
            return w
    return "прохладно"


_PET = None


def _pet_grid():
    global _PET
    if _PET is None:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "weather_tg_petgrid.json"), encoding="utf-8") as f_:
                _PET = json.load(f_)
        except Exception:
            _PET = False
    return _PET or None


def _axis(vals, x):
    """Индекс слева и доля между соседними узлами оси (вне оси значение прижимается к краю)."""
    if x <= vals[0]:
        return 0, 0.0
    if x >= vals[-1]:
        return len(vals) - 2, 1.0
    for i in range(len(vals) - 1):
        if vals[i] <= x <= vals[i + 1]:
            return i, (x - vals[i]) / float(vals[i + 1] - vals[i])
    return 0, 0.0


def pet(t, v, rh, dtr=0.0):
    """PET, °C (стандартный человек, 80 Вт работы, 0,9 clo) по таблице; None, если таблицы нет."""
    g = _pet_grid()
    if not g or t is None or rh is None:
        return None
    Ts = [g["T0"] + g["Tstep"] * k for k in range(g["nT"])]
    ax = [_axis(Ts, t), _axis(g["V"], min(max(v if v is not None else 1.0, 0.5), 17.0)), _axis(g["RH"], rh), _axis(g["D"], min(max(dtr or 0.0, 0.0), 70.0))]
    nV, nR, nD = len(g["V"]), len(g["RH"]), len(g["D"])
    tot = 0.0
    for corner in range(16):
        w, idx = 1.0, []
        for k, (i0, f) in enumerate(ax):
            hi = (corner >> k) & 1
            w *= f if hi else (1.0 - f)
            idx.append(i0 + hi)
        if w == 0.0:
            continue
        tot += w * g["pet"][((idx[0] * nV + idx[1]) * nR + idx[2]) * nD + idx[3]]
    return tot


def tmrt_globe(tg, ta, eps=0.95, d=0.15):
    """Средняя радиационная температура из температуры чёрного шара (ISO 7726, шар 150 мм), естественная конвекция.
    Шар на станции стоит в защищённом месте, ветер у него мал (проверка по данным 2026: при вынужденной конвекции с ветром SYNOP Tmrt получался до +120 °C)."""
    if tg is None or ta is None:
        return None
    dt = tg - ta
    h = 0.25e8 / eps * (abs(dt) / d) ** 0.25
    x = (tg + 273.15) ** 4 + h * dt
    return x ** 0.25 - 273.15 if x > 0 else None


def feel_calc(t, v, rh, tg=None):
    """Ощущения в тени и (если измеренный шар заметно горячее воздуха) на солнце: {shade: {u, pet, word}, sun: {...}|None, tg}."""
    if t is None or rh is None:
        return None
    v = v if v is not None else 1.0
    out = {"tg": tg}
    for key, dtr in (("shade", 0.0), ("sun", None)):
        if key == "sun":
            tm = tmrt_globe(tg, t) if (tg is not None and tg - t >= 4) else None
            if tm is None:
                out["sun"] = None
                continue
            dtr = min(tm - t, 70.0)
        u = utci(t, v, rh, dtr)
        pt = pet(t, v, rh, dtr) if 9 <= u <= 26 else None
        out[key] = {"u": u, "pet": pt, "word": feel_word(u, pt), "dtr": dtr}
    if out["sun"] and out["sun"]["u"] - out["shade"]["u"] < 3:
        out["sun"] = None   # солнце почти не меняет ощущение (тонкая дымка, облака): отдельно не пишем
    return out


FEEL_LEADS = ["Ощущается как", "Воспринимается как", "Эквивалентная температура по ощущениям"]
FEEL_LEADS_SHADE = ["В тени ощущается как", "В тени воспринимается как", "В тени эквивалентная температура по ощущениям"]


def feel_paragraph(fc, advice, rng):
    """Первое предложение абзаца «💡»: значение и слово, затем совет и (при сильном нагреве шара) строка про поверхности."""
    sh, sun = fc["shade"], fc.get("sun")
    if sun:
        lead = rng.choice(FEEL_LEADS_SHADE)
        if sh["word"] == sun["word"]:
            s1 = "%s %s, на солнце как %s, в обоих случаях %s" % (lead, tdeg(sh["u"]), tdeg(sun["u"]), sh["word"])
        elif lead.endswith("ощущениям"):
            s1 = "%s %s, %s, а на солнце %s, %s" % (lead, tdeg(sh["u"]), sh["word"], tdeg(sun["u"]), sun["word"])
        else:
            s1 = "%s %s, %s, а на солнце как %s, %s" % (lead, tdeg(sh["u"]), sh["word"], tdeg(sun["u"]), sun["word"])
    else:
        s1 = "%s %s, %s" % (rng.choice(FEEL_LEADS), tdeg(sh["u"]), sh["word"])
    sep = ". " if ":" in advice.split(".")[0] else ": "
    txt = s1 + sep + (advice if sep == ". " else advice[:1].lower() + advice[1:])
    tg = fc.get("tg")
    t_air = fc.get("t")
    if tg is not None and t_air is not None and tg >= 40 and tg - t_air >= 10:
        txt += " На открытом солнце тёмные поверхности нагреваются до %s." % tdeg(tg)
        if tg >= 50:
            txt += " Металл, тёмный пластик и салон машины раскалены, обжечься можно за секунды."
    return txt


def wind_adj(v):
    """Ветер словами (Бофорт, упрощённые названия)."""
    if v < 0.3:
        return "штиль"
    if v < 3.4:
        return "лёгкий"
    if v < 5.5:
        return "слабый"
    if v < 8.0:
        return "умеренный"
    if v < 10.8:
        return "довольно сильный"
    if v < 13.9:
        return "сильный"
    if v < 20.8:
        return "очень сильный"
    return "штормовой"


def _gen(n, one, many):
    """Родительный падеж после «около»/«до»: 1 метра, 21 метра, 2 метров, 5 метров."""
    n = int(n)
    return one if n % 10 == 1 and n % 100 != 11 else many


def wave_cm(h):
    """Высота волн (родительный падеж, ставится после «около»/«до»): до 1 м сантиметрами с шагом 5, от 1 м метрами."""
    if h < 1.0:
        c = max(5, int(round(h * 100 / 5.0)) * 5)
        if c < 100:
            return "%d %s" % (c, _gen(c, "сантиметра", "сантиметров"))
        return "1 метра"
    m = round(h, 1)
    if abs(m - round(m)) < 1e-9:
        n = int(round(m))
        return "%d %s" % (n, _gen(n, "метра", "метров"))
    return "%s метра" % num(m, 1)


def wave_phrase(h):
    """(описание, высота). Единая шкала волнения (прибойная зона, видимая акватория):
    до 10 см гладкое; 10–30 лёгкая рябь; 30–50 небольшие; 50–100 заметные (уже видимая волна);
    выше 1 м шторм; выше 2 м сильный шторм."""
    if h < 0.1:
        return "Море почти гладкое", None
    if h < 0.3:
        return "Лёгкая рябь", wave_cm(h)
    if h < 0.5:
        return "Небольшие волны", wave_cm(h)
    if h <= 1.0:
        return "Заметные волны", wave_cm(h)
    if h <= 2.0:
        return "Шторм", wave_cm(h)
    return "Сильный шторм", wave_cm(h)


def pressure_word(p):
    return "пониженное" if p < 1000 else "в пределах нормы" if p < 1020 else "повышенное" if p < 1030 else "высокое"


def trend_word(d):
    """Тенденция за 3 ч (гПа): None если нет данных."""
    if d is None:
        return None
    a = abs(d)
    if a < 0.1:
        return "почти не меняется"
    sgn = "растёт" if d > 0 else "падает"
    if a <= 1.5:
        return "слабо " + sgn
    if a <= 3.5:
        return "заметно " + sgn
    if a <= 6.0:
        return "быстро " + sgn
    return "очень быстро " + sgn


def vis_word(km):
    return "отличная" if km >= 10 else "хорошая" if km >= 4 else "ограниченная" if km >= 1 else "плохая"


def vis_value(km):
    """Видимость числом: от 1 км — в километрах, меньше километра — в метрах (шаг 50 м)."""
    if km >= 1:
        r = round(km, 1)
        return "%s км" % (num(r, 0) if r == int(r) else num(r, 1))
    m = max(50, int(round(km * 1000 / 50.0)) * 50)
    if m >= 1000:
        return "1 км"
    return "%d %s" % (m, plural(m, ("метр", "метра", "метров")))


def part_of_day(h):
    return "ночью" if h < 5 or h >= 23 else "утром" if h < 11 else "днём" if h < 17 else "вечером"


def hhmm(t):
    return t.strftime("%H:%M")


WET_GROUND = False   # лежит мокрый снег или он тает: слово «сухо» не пишем (09.12), только «без осадков»


def dry_word(rng, words):
    ws = [w for w in words if w != "сухо"] if WET_GROUND else list(words)
    return rng.choice(ws)


def cap(s):
    return s[:1].upper() + s[1:]


# ---------------------------------------------------------------- «Сейчас за окном»

LOW_BASE = ("ниже 50 м", "50–100 м", "100–200 м", "200–300 м", "300–600 м")


def sky_phrase(sy):
    n = sy.get("n_total")
    if n is None:
        return None
    low = sy.get("base_m") in LOW_BASE
    if n == 9:
        return "небо не видно из-за тумана или осадков"
    nh = sy.get("n_low")
    if n >= 3 and nh is not None and nh != 9 and (nh <= 1 or (n == 8 and nh < 5)):
        import weather_tg_synop as _sy
        return _sy.sky_text(n, nh)   # верхний ярус или смешанная облачность: не «пасмурно»
    if n == 8:
        return "пасмурно, небо плотно закрыто низкими облаками" if low else "пасмурно"
    if n >= 6:
        return "облачно, низкая облачность" if low else "облачно"
    return {0: "ясно", 1: "малооблачно", 2: "малооблачно", 3: "переменная облачность", 4: "переменная облачность", 5: "облачно с прояснениями"}.get(n)


PAST = {5: "морось", 6: "дождь", 7: "снег", 8: "ливень", 9: "гроза"}


def rain_adj(maxint):
    return "слабый" if maxint < 2.5 else "умеренный" if maxint < 7.6 else "сильный"


def between_phrase(b, term_hour):
    """Осадки между сроками: b = {kind, start, end, mm, maxint} или None."""
    if not b:
        return None
    kind = b.get("kind") or "осадки"
    mi = b.get("maxint")
    if kind == "морось":
        what, verb = ("слабая морось" if (mi or 0) < 1.0 else "морось"), "наблюдалась"
    elif kind == "дождь":
        what, verb = (("%s дождь" % rain_adj(mi)) if mi is not None else "дождь"), "шёл"
    elif kind == "снег":
        what, verb = "снег", "шёл"
    elif kind == "ливень":
        what, verb = "ливень", "шёл"
    elif kind == "гроза":
        what, verb = "гроза", "наблюдалась"
    else:
        what, verb = "осадки", "наблюдались"
    amount = ""
    mm = b.get("mm")
    if mm is not None and mm >= 0.2:
        amount = ", выпало %s мм" % num(mm, 1)
    elif mm is not None and mm > 0:
        amount = ", выпало менее 0,2 мм"
    if b.get("start") and b.get("end"):
        return "%s, с %s до %s, %s %s%s." % (cap(part_of_day(b["start"].hour)), hhmm(b["start"]), hhmm(b["end"]), verb, what, amount)
    return "%s %s %s%s." % (cap(part_of_day(term_hour)), verb, what, amount)


def _snowy(sy):
    wt = (sy.get("ww_text") or "").lower()
    return "снег" in wt or "снеж" in wt or any(w == 7 for w in (sy.get("w1"), sy.get("w2")))


def _hours_txt(h):
    return "последний час" if h == 1 else "последние %d %s" % (h, plural(h, ("час", "часа", "часов")))


def precip_amount_phrase(sy, rng):
    """Сумма осадков за период SYNOP (группа 6RRRtR): «За последние 6 часов выпало 4,2 мм осадков». Без периода или без осадков фразы нет."""
    p, h = sy.get("precip"), sy.get("precip_h")
    if p is None or not h:
        return None
    word = rng.choice(["последние", "прошедшие"]) if h > 1 else "последний"
    per = ("%s %d %s" % (word, h, plural(h, ("час", "часа", "часов")))) if h > 1 else "последний час"
    if p > 0:
        tail = " (в пересчёте на воду)" if _snowy(sy) else ""
        return "За %s выпало %s мм осадков%s." % (per, num(p, 1), tail)
    if sy.get("precip_trace"):
        return "За %s выпали лишь следы осадков." % per
    return None


def snow_phrase(sy, term, rng):
    """Высота снежного покрова (SYNOP 4E'sss в 333, измеряется утром). Старое измерение показываем, пока температура не ушла в плюс."""
    sc = sy.get("snow_cm")
    if sc is None:
        return None
    t = sy.get("temp")
    st = sy.get("snow_time")
    old = st is not None and sy.get("time") is not None and st != sy["time"]
    if old and (t is None or t > 3.0):
        return None
    if sc <= 0:
        return "Снежный покров тонкий, менее сантиметра."
    n = int(round(sc))
    if old:
        return "По измерению в %s высота снежного покрова — %d см." % (hhmm(st.astimezone(term.tzinfo)), n)
    return rng.choice(["Высота снежного покрова — %d см.", "Снежный покров — %d см."]) % n


def pws_phrase(note, rng):
    """Частные станции против SYNOP: note = {kind: more|liquid, names: [«на Таирова»], mm}. Решение 21.12: только жидкая фаза, подтверждение по сводкам станции."""
    if not note or not note.get("names"):
        return None
    where = " и ".join(note["names"][:2])
    if note.get("kind") == "liquid":
        return "Частные станции, которые фиксируют только жидкие осадки, отметили дождь %s — до %s мм." % (where, num(note["mm"], 1))
    return rng.choice(["По данным частных станций, больше всего осадков выпало %s — до %s мм.",
                       "Частные станции показывают больше: %s до %s мм."]) % (where, num(note["mm"], 1))


def now_precip(sy):
    """Фраза про осадки в момент срока (ww) или None. 'dry' если явных осадков нет."""
    ww = sy.get("ww")
    txt = sy.get("ww_text")
    try:
        c = int(ww)
    except Exception:
        return None, None
    if c in (10,):
        return "dry", "дымка"
    if 40 <= c <= 49:
        return "dry", "туман"
    if c >= 50 and txt:
        return "wet", txt
    return "dry", None


# ---------------------------------------------------------------- совет

ADVICE = {
    "нестерпимая жара": ["Жара опасная: без нужды лучше не выходить, а если придётся, то с водой и в головном уборе."],
    "изнуряющая жара": ["Днём лучше оставаться в прохладе, а на улицу выходить с водой и в головном уборе."],
    "очень жарко": ["Нужны лёгкая светлая одежда, головной убор и вода с собой.", "Выходите в лёгком и светлом, воду берите с собой, а в полдень держитесь в тени."],
    "жарко": ["Подойдёт лёгкая одежда из натуральных тканей, воду лучше иметь при себе.", "Оденьтесь полегче и не забывайте пить воду."],
    "тепло": ["Достаточно лёгкой одежды, куртка не нужна.", "Можно выходить налегке, а на вечер взять тонкую кофту."],
    "комфортно": ["Подойдёт любая повседневная одежда.", "Хватит лёгкой куртки или свитера."],
    "свежо": ["Лучше накинуть лёгкую куртку или кофту.", "Пригодится что-нибудь с длинным рукавом."],
    "прохладно": ["Подойдёт куртка средней плотности и закрытая обувь.", "Лучше надеть куртку и закрытую обувь."],
    "холодновато": ["Лучше надеть тёплую куртку.", "Подойдёт тёплая куртка и закрытая обувь.", "Не помешает тёплый свитер под куртку.",
                    "Для прогулки пригодится тёплая куртка, а уши лучше прикрыть.", "Стоит одеться потеплее: куртка и тёплый шарф будут кстати.",
                    "Тёплая куртка и удобная закрытая обувь сегодня в самый раз.", "Лучше выбрать куртку поплотнее и не выходить налегке.",
                    "Пригодятся тёплая куртка и шапка."],
    "холодно": ["Если собираетесь на улицу, одевайтесь потеплее.", "Лучше выбрать тёплую куртку и закрытую обувь.", "Пригодятся тёплая куртка, шарф и перчатки.",
                "Одевайтесь в несколько слоёв: так теплее, чем в одной толстой вещи.", "Тёплая куртка сегодня обязательна, а руки лучше спрятать в перчатки.",
                "На улице без тёплой куртки будет неуютно."],
    "очень холодно": ["Нужна тёплая зимняя одежда: пуховик, шапка, шарф и перчатки.", "Оденьтесь в несколько слоёв и не забудьте шарф и тёплые перчатки.", "Лучше надеть пуховик и тёплую обувь, а шею и руки закрыть.", "На улице пригодится всё тёплое: пуховик, шарф и перчатки."],
    "сильный холод": ["Одевайтесь максимально тепло, в тёплой обуви, шапке и перчатках, и надолго на улице не задерживайтесь.",
                      "Нужны пуховик, шапка, шарф и тёплая обувь, а на улице лучше долго не задерживаться."],
    "опасный мороз": ["Без нужды лучше не выходить, а если придётся, закрывайте лицо, уши и руки."],
}
ADVICE["прохладно"] = ADVICE["прохладно"] + ADVICE.pop("холодновато")
ADVICE["сильный мороз"] = ADVICE.pop("сильный холод")
ADVICE["лютый мороз"] = ADVICE.pop("опасный мороз")
ADVICE["сильная жара"] = ADVICE.pop("изнуряющая жара")
RAIN_ADD = ["Возьмите зонт и обувь, которая не промокает.", "Пригодятся зонт и непромокаемая обувь.", "Зонт сегодня лишним не будет."]
DRIZZLE_ADD = ["Пригодится куртка с капюшоном: морось промочит быстрее, чем кажется.", "От мороси спасёт капюшон или небольшой зонт."]
SNOW_ADD = ["Обувь лучше выбрать непромокаемую.", "Пригодится непромокаемая обувь с рифлёной подошвой."]
SLIP_ADD = ["На тротуарах возможна наледь, ступайте осторожнее.", "Местами скользко, особенно на тротуарах и ступенях."]
WIND_ADD = ["Ветер порывистый и продувает, капюшон или шарф не помешают.", "Порывы ветра заметны, лучше надеть что-нибудь ветрозащитное."]
FOG_ADD = ["Видимость плохая, пешеходам лучше надеть что-нибудь светлое."]


def wet_kind(kind, ptxt, fc):
    """Осадки сейчас или в ближайшие часы для совета: None | 'drizzle' | 'rain' | 'snow'."""
    t = (ptxt or "").lower() if kind == "wet" else ""
    if "морос" in t:
        return "drizzle"
    if "снег" in t or "снеж" in t:
        return "snow"
    if t:
        return "rain"
    for f in fc or []:
        if f.get("rain_sum", 0) >= 0.5:
            return "snow" if f.get("snow") else "rain"
        if f.get("snow"):
            return "snow"
    return None


def advice_text(word, u, wind, gust, temp, vis, wet, rng):
    """Совет: одежда по ступени ощущений, затем до двух уточнений (осадки, скользко, ветер, туман)."""
    out = [rng.choice(ADVICE[word])]
    extra = []
    if wet == "rain":
        extra.append(rng.choice(RAIN_ADD))
    elif wet == "drizzle":
        extra.append(rng.choice(DRIZZLE_ADD))
    elif wet == "snow":
        extra.append(rng.choice(SNOW_ADD))
    if wet and temp is not None and -4 <= temp <= 1:
        extra.append(rng.choice(SLIP_ADD))
    elif (wind is not None and wind >= 8 and u < 13) or (gust is not None and gust >= 12 and u < 13):
        extra.append(rng.choice(WIND_ADD))
    if vis is not None and vis < 1 and len(extra) < 2:
        extra.append(rng.choice(FOG_ADD))
    return " ".join(out + extra[:2])


# ---------------------------------------------------------------- прогноз

def trend_verbs(d, up, down, same, thr):
    return up if d >= thr else down if d <= -thr else same


def temp_phrase(lo, hi):
    """«колебаться» только при небольшом размахе: до 2 градусов; 3-4 «в пределах»; от 5 «составит»."""
    a, b = round(lo), round(hi)
    if a == b:
        a, b = a - 1, b + 1
    spread = b - a
    if spread <= 2:
        return "Температура воздуха будет колебаться от %s до %s." % (tdeg(a), tdeg(b))
    if spread < 5:
        return "Температура воздуха будет в пределах от %s до %s." % (tdeg(a), tdeg(b))
    return "Температура воздуха составит от %s до %s." % (tdeg(a), tdeg(b))


def end_label(h):
    return "к ночи" if (h >= 21 or h <= 2) else "к утру" if h <= 10 else "к полудню" if h <= 13 else "к вечеру"


def temp_story(f):
    """Температура с ходом, как на графике: «будет понижаться: от 0°C днём до −2°C к ночи», «поднимется до … около 14:00, затем снизится до …».
    None, если ряда нет или ход неоднозначный (тогда прежняя фраза про диапазон)."""
    ts, dts = f.get("ts"), f.get("tdts")
    if not ts or len(ts) < 3 or not dts:
        return None
    lo, hi, first, last = min(ts), max(ts), ts[0], ts[-1]
    span = hi - lo
    if span < 1.0:
        return "Температура почти не изменится, около %s." % tdeg(sum(ts) / len(ts))
    tol = max(0.7, 0.25 * span)
    start, end = part_of_day(dts[0].hour), end_label(dts[-1].hour)
    peak, valley = hi - first >= tol and hi - last >= tol, first - lo >= tol and last - lo >= tol
    if peak and not valley:
        return "Температура поднимется до %s около %s, затем снизится до %s %s." % (tdeg(hi), hhmm(dts[ts.index(hi)]), tdeg(last), end)
    if valley and not peak:
        return "Температура опустится до %s около %s, затем поднимется до %s %s." % (tdeg(lo), hhmm(dts[ts.index(lo)]), tdeg(last), end)
    if not peak and not valley and abs(last - first) >= tol:
        return "Температура будет %s: от %s %s до %s %s." % ("понижаться" if last < first else "повышаться", tdeg(first), start, tdeg(last), end)
    return None


def seg_sentences(f, cur_wind, cur_wave, rng):
    """Предложения про один отрезок прогноза (будущее время). f из outlook.seg_facts + p0, p1, hours, rh0, rh1, wave_max."""
    S = []
    c = f.get("cloud")
    sky = None
    lm = f.get("cloud_lm")
    prof = None
    if f.get("cl_tot"):
        try:
            import weather_tg_outlook as _ol
            prof = _ol.sky_profile(f["cl_tot"], f.get("cl_lm"), f.get("cl_hi"))
        except Exception:
            prof = None
    if prof and prof.get("change") and f.get("cl_h1") is not None:
        w1, w2 = prof["change"]
        up = (sum(f["cl_tot"][-3:]) > sum(f["cl_tot"][:3]))
        sky = "Сначала %s, %s облачность %s, будет %s" % (w1, end_label(f["cl_h1"]), "уплотнится" if up else "поредеет", w2)
    elif prof:
        sky = "Ожидается " + prof["weather"] + ((" с " + prof["layers"]) if prof["layers"] else "")
    elif c is not None and lm is not None and c >= 50 and lm < 30:
        sky = "Ожидается погода со сплошной высокой облачностью" if c >= 80 else "Ожидается погода с высокой облачностью"
    elif c is not None and lm is not None and c >= 80 and lm < 50:
        sky = "Ожидается облачная погода"
    elif c is not None:
        sky = ("Ожидается ясная погода" if c < 20 else "Ожидается малооблачная погода" if c < 50
               else "Ожидается облачная погода с прояснениями" if c < 80 else "Ожидается пасмурная погода")
    if f.get("rain_sum", 0) >= 0.5:
        rng_txt = ("с %s до %s" % (hhmm(f["rain_from"]), hhmm(f["rain_to"]))) if f.get("rain_from") and f["rain_from"] != f["rain_to"] else ("около %s" % hhmm(f["rain_from"]))
        if f.get("snow"):
            ph = "будет идти снег %s" % rng_txt
        else:
            ph = "будет идти дождь %s, около %s мм" % (rng_txt, num(f["rain_sum"], 1))
    elif f.get("snow"):
        ph = "возможен небольшой снег"
    else:
        ph = "местами возможна морось" if f.get("rain_sum", 0) > 0 else dry_word(rng, ["осадков не ожидается", "без осадков", "сухо"])
    S.append(("%s, %s." % (sky, ph)) if sky else cap(ph) + ".")
    if prof and prof["trend"] and not prof.get("change") and f.get("cl_h1") is not None:
        S.append("%s облачность %s." % (cap(end_label(f["cl_h1"])), "уплотнится" if prof["trend"] == "up" else "поредеет"))
    if f.get("fog"):
        vm = max(50, int(round(f["vis_min"] / 50.0)) * 50) if f["vis_min"] is not None else None
        S.append("Туман %s%s." % (
            ("с %s до %s" % (hhmm(f["fog"][0]), hhmm(f["fog"][-1]))) if f["fog"][0] != f["fog"][-1] else "около %s" % hhmm(f["fog"][0]),
            (", видимость до %d метров" % vm) if vm and vm < 1000 else ""))
    elif f.get("haze"):
        S.append("%s опустится дымка." % ("С %s" % hhmm(f["haze"][0]) if f["haze"][0] != f["haze"][-1] else "Около %s" % hhmm(f["haze"][0])))
    if f.get("tmin") is not None:
        S.append(temp_story(f) or temp_phrase(f["tmin"], f["tmax"]))
    if f.get("w") is not None:
        w = round(f["w"])
        g = round(f.get("g") or f["w"])
        gust = (", с порывами до %d м/с" % g) if g >= w + 3 else ""
        verb = trend_verbs(w - cur_wind, "усилится", "ослабнет", "сохранится", 2) if cur_wind is not None else "составит"
        if verb in ("усилится", "ослабнет"):
            S.append("Ветер %s до %d м/с%s." % (verb, w, gust))
        else:
            S.append("Ветер %s, %d м/с%s." % (verb, w, gust))
    if f.get("p0") is not None and f.get("p1") is not None and f.get("hours", 0) >= 2:
        rate = (f["p1"] - f["p0"]) * 3.0 / max(f["hours"], 1)
        tw = trend_word(rate)
        if tw == "почти не меняется":
            S.append("Давление почти не изменится.")
        else:
            S.append("Давление будет %s." % tw.replace("растёт", "расти").replace("падает", "падать"))
    if f.get("rh0") is not None and f.get("rh1") is not None:
        d = f["rh1"] - f["rh0"]
        if abs(d) >= 10:
            S.append("Влажность воздуха %s до %d%%." % ("вырастет" if d > 0 else "снизится", round(f["rh1"])))
        else:
            S.append("Влажность существенно не изменится.")
    if f.get("wave_max") is not None:
        h = f["wave_max"]
        d = h - cur_wave if cur_wave is not None else None
        verb = "останутся" if d is None or abs(d) < 0.1 else ("поднимутся" if d > 0 else "уменьшатся")
        if h < 0.1:
            S.append("Море почти гладкое.")
        elif verb == "останутся":
            S.append("Волны останутся около %s." % wave_cm(h))
        else:
            S.append("Волны %s до %s." % (verb, wave_cm(h)))
    return S


# ---------------------------------------------------------------- выпуск

def _precip_family(txt):
    t = (txt or "").lower()
    return "снег" if ("снег" in t or "снеж" in t) else ("дождь" if ("дожд" in t or "ливен" in t or "ливн" in t or "морос" in t) else None)


def bulletin(c):
    """c: {lnow, term (datetime местное), sy, sea, between, fc (список отрезков), alerts (список строк), rng}. Возвращает текст.
    Заголовки разделов жирным (решение пользователя 09.12: убрать повтор «за окном / в городе», а не выделение)."""
    global WET_GROUND
    WET_GROUND = bool(c.get("wet_ground") or c.get("melt"))
    rng = c.get("rng") or random.Random()
    sy = c["sy"]
    term = c["term"]
    out = ["🎙 <b>Сводка погоды в Одессе | %s</b>" % hhmm(term), ""]   # источники указаны в описании канала (решение пользователя 13.12)
    # --- сейчас
    kind, ptxt = now_precip(sy)
    sky = sky_phrase(sy)
    if ptxt:
        pr = ptxt
    elif c.get("melt"):   # тает снег: «сухо» не пишем (09.12)
        pr = rng.choice(["осадков не наблюдается", "без осадков"])   # «идёт таяние снега» убрано (17.12): это догадка по датчикам, а не наблюдение
    else:
        pr = dry_word(rng, ["осадков не наблюдается", "без осадков"])
    first = cap("%s, %s." % (sky, pr)) if sky else cap("%s." % pr)   # «в городе» теперь в заголовке или «за окном», не в первой фразе
    now_parts = [first]
    b = c.get("between")
    if b and kind == "wet" and _precip_family(b.get("kind")) and _precip_family(b.get("kind")) == _precip_family(ptxt):
        b = None   # осадки того же вида идут и сейчас: «шёл снег» рядом с «идёт снег» только путает
    bp = between_phrase(b, (term.hour - 2) % 24)
    if bp:
        now_parts.append(bp)
    pa_ = precip_amount_phrase(sy, rng)
    if pa_:
        now_parts.append(pa_)
        pw_ = pws_phrase(c.get("pws"), rng)
        if pw_:
            now_parts.append(pw_)
    sn_ = snow_phrase(sy, term, rng)
    if sn_:
        now_parts.append(sn_)
    t = sy.get("temp")
    if t is not None:
        now_parts.append("%s %s." % (rng.choice(["Столбики термометров показывают", "Термометры показывают", "Температура воздуха"]), tdeg(t, 1)))
    w = sy.get("wind")
    if w is not None:
        if w < 0.3:
            now_parts.append("Ветра почти нет, штиль.")
        else:
            d = compass(sy.get("wind_dir"))
            gust = sy.get("gust")
            g = (", с порывами до %s" % ms_short(gust)) if gust is not None and gust >= w + 4 else ""
            now_parts.append("Ветер %s%s — %s%s." % ((d + ", ") if d else "", wind_adj(w), ms_short(w), g))
    pr_bits = []
    if sy.get("p_sea") is not None:
        s_ = "Атмосферное давление %s — %s гПа" % (pressure_word(sy["p_sea"]), num(sy["p_sea"], 1))
        tw = trend_word(sy.get("tend"))
        if tw:
            s_ += ", " + tw
        pr_bits.append(s_)
    if sy.get("rh") is not None:
        pr_bits.append("влажность воздуха %d%%" % round(sy["rh"]))
    if sy.get("vis") is not None:
        pr_bits.append("видимость %s — %s" % (vis_word(sy["vis"]), vis_value(sy["vis"])))
    if pr_bits:
        now_parts.append(", ".join(pr_bits) + ".")
    out += ["<b>%s</b>" % rng.choice(["Сейчас за окном:", "Сейчас в городе:"]), " ".join(now_parts), ""]
    # --- море
    sea = c.get("sea")
    if sea:
        sp = []
        if sea.get("wind") is not None:
            sp.append("Ветер %s, %s." % (wind_adj(sea["wind"]), ms_short(sea["wind"])))
        if sea.get("wave") is not None:
            wp, hh = wave_phrase(sea["wave"])
            sp.append("%s%s." % (wp, (", высота около " + hh) if hh else ""))
        if sea.get("sst") is not None:
            sp.append("Температура морской воды — %s." % tdeg(sea["sst"], 1))
        if sp:
            out += ["<b>%s</b>" % rng.choice(["На море:", "На побережье:"]), " ".join(sp), ""]
    # --- прогноз
    fc = c.get("fc") or []
    if fc:
        out.append("<b>Прогноз на ближайшие часы:</b>")
        cur_wind = round(sy["wind"]) if sy.get("wind") is not None else None
        cur_wave = sea.get("wave") if sea else None
        for f in fc:
            txt = " ".join(seg_sentences(f, cur_wind, cur_wave, rng))
            if len(fc) > 1:
                txt = cap(f["label"]) + ": " + txt[:1].lower() + txt[1:]
            out.append(txt)
        out.append("")
    # --- совет
    fc_ = None
    if t is not None and sy.get("rh") is not None:
        fc_ = feel_calc(t, sy.get("wind") if sy.get("wind") is not None else 1.0, sy["rh"], sy.get("globe"))
    if fc_:
        fc_["t"] = t
        wet = wet_kind(kind, ptxt, fc)
        sh_, sn2 = fc_["shade"], fc_.get("sun")
        pick = sh_
        if sn2 and abs(sn2["u"] - 17.5) > abs(sh_["u"] - 17.5):
            pick = sn2   # совет по более суровому из двух значений
        adv = advice_text(pick["word"], pick["u"], sy.get("wind"), sy.get("gust"), t, sy.get("vis"), wet, rng)
        out.append("💡 " + feel_paragraph(fc_, adv, rng))
    if c.get("alerts"):
        out += ["", "⚠️ Обратите внимание:"] + list(c["alerts"])
    return "\n".join(out).strip()


# ---------------------------------------------------------------- текст для озвучки

_ONES = {"m": ["ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"],
         "f": ["ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]}
_ONES_G = {"m": ["нуля", "одного", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти"],
           "f": ["нуля", "одной", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти"]}
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
_TEENS_G = ["десяти", "одиннадцати", "двенадцати", "тринадцати", "четырнадцати", "пятнадцати", "шестнадцати", "семнадцати", "восемнадцати", "девятнадцати"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_TENS_G = ["", "", "двадцати", "тридцати", "сорока", "пятидесяти", "шестидесяти", "семидесяти", "восьмидесяти", "девяноста"]
_HUND = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]
_HUND_G = ["", "ста", "двухсот", "трёхсот", "четырёхсот", "пятисот", "шестисот", "семисот", "восьмисот", "девятисот"]


def words(n, gen=False, fem=False):
    """Целое 0…9999 прописью, именительный или родительный падеж; fem: женский род (одна, две)."""
    n = int(n)
    if n == 0:
        return "ноля" if gen and False else ("нуля" if gen else "ноль")
    g = "f" if fem else "m"
    ones = (_ONES_G if gen else _ONES)[g]
    teens, tens, hund = (_TEENS_G, _TENS_G, _HUND_G) if gen else (_TEENS, _TENS, _HUND)
    parts = []
    th, rest = divmod(n, 1000)
    if th:
        t = words(th, gen, True)
        last = th % 10
        if gen:
            form = "тысяча" if False else ("тысячи" if last == 1 and th % 100 != 11 else "тысяч")
        else:
            form = "тысяча" if last == 1 and th % 100 != 11 else "тысячи" if 2 <= last <= 4 and not 11 <= th % 100 <= 14 else "тысяч"
        parts.append(("тысяча" if (th == 1 and not gen) else t + " " + form) if not (th == 1 and not gen) else "тысяча")
    h, r2 = divmod(rest, 100)
    if h:
        parts.append(hund[h])
    if r2:
        if r2 < 10:
            parts.append(ones[r2])
        elif r2 < 20:
            parts.append(teens[r2 - 10])
        else:
            parts.append(tens[r2 // 10])
            if r2 % 10:
                parts.append(ones[r2 % 10])
    return " ".join(parts)


def _noun(n_int, frac, gen, one, few, many, one_gen=None):
    """Форма существительного при числе: после дроби родительный ед.; целое: 1 / 2-4 / 5+ (в родительном 1 → one_gen)."""
    if frac:
        return few
    n = abs(n_int)
    if gen:
        return (one_gen or few) if n % 10 == 1 and n % 100 != 11 else many
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 11 <= n % 100 <= 14:
        return few
    return many


def _num_words(whole, frac_digit, gen, acc=False):
    """«ноль целых четыре десятых» / «одна целая три десятых» / целое."""
    if frac_digit is None:
        return words(whole, gen, False)
    w = words(whole, gen, True)
    if gen:
        wn = "целой" if whole % 10 == 1 and whole % 100 != 11 else "целых"
        fr = words(frac_digit, True, True) + (" десятой" if frac_digit == 1 else " десятых")
    else:
        wn = "целая" if whole % 10 == 1 and whole % 100 != 11 else "целых"
        fr = words(frac_digit, False, True) + (" десятая" if frac_digit == 1 else " десятых")
        if acc:   # «на одну целую шесть десятых»
            if w.endswith("одна"):
                w = w[:-4] + "одну"
            if wn == "целая":
                wn = "целую"
            if fr.endswith("одна десятая"):
                fr = fr[:-12] + "одну десятую"
    return "%s %s %s" % (w, wn, fr)


_GEN_PREV = {"от", "до", "около", "с", "со", "без", "из", "у", "после"}
_UNIT = {
    "°C": ("градус", "градуса", "градусов", "градуса", " Цельсия"),
    "м/с": ("метр", "метра", "метров", "метра", " в секунду"),
    "гПа": ("гектопаскаль", "гектопаскаля", "гектопаскалей", "гектопаскаля", ""),
    "%": ("процент", "процента", "процентов", "процента", ""),
    "мм": ("миллиметр", "миллиметра", "миллиметров", "миллиметра", ""),
    "км/ч": ("километр", "километра", "километров", "километра", " в час"),
    "км": ("километр", "километра", "километров", "километра", ""),
    "м": ("метр", "метра", "метров", "метра", ""),
    "см": ("сантиметр", "сантиметра", "сантиметров", "сантиметра", ""),
}
_ABBR = [(r"\bна пос\.\s", "на посёлке "), (r"\bв пос\.\s", "в посёлке "), (r"\bпос\.\s", "посёлок "),
         (r"\bул\.\s", "улица "), (r"\bг\.\s", "город "), (r"\bр-н\b", "район"), (r"\bобл\.", "область")]


def _temp_abs(sign, whole, frac, gen, pw, decimals=False):
    """Абсолютная температура для эфира: округляем до целых («минус семь»), полградуса как «полтора» и «два с половиной»,
    меньше полуградуса «около нуля». Возвращает текст с маркером единицы (см. _units_pass)."""
    neg = sign in ("−", "-")
    v = whole + (frac / 10.0 if frac else 0.0)
    half = frac == 5
    if decimals and frac and not (half and whole >= 1):   # выпуски с видео (25.12): читаем десятые, как на экране
        pre = "минус " if neg else ("плюс " if sign == "+" else "")
        form = _noun(whole, frac, gen, "градус", "градуса", "градусов", "градуса")
        return pre + _num_words(whole, frac, gen) + "\x01" + form + "|a\x02"
    if v < 0.5:
        txt = "нуля" if pw in ("около", "от", "до") else "около нуля"
        return txt + "\x01градусов|a\x02"
    pre = "минус " if neg else ("плюс " if sign == "+" else "")
    if half and whole >= 1:
        if whole == 1:
            body = "полутора" if gen else "полтора"
        else:
            body = words(whole, gen, False) + " с половиной"
        form = "градусов" if gen else "градуса"
        return pre + body + "\x01" + form + "|a\x02"
    n = whole + (1 if (frac or 0) >= 5 else 0)
    if v < 1.0 and n == 1:
        n = 1
    body = words(n, gen, False)
    form = _noun(n, None, gen, "градус", "градуса", "градусов", "градуса")
    return pre + body + "\x01" + form + "|a\x02"


def _units_pass(t):
    """Единицу «градусов» не повторяем: в предложении остаётся у последней абсолютной температуры (и у разностей),
    у предыдущих убирается, если они стоят рядом (перечисление, диапазон). «Цельсия» один раз за весь текст."""
    marks = list(re.finditer("\x01([^|\x02]+)\\|([ad])\x02", t))
    if not marks:
        return t
    # границы предложений
    bounds = [m.end() for m in re.finditer(r"[.!?\n]", t)]
    def sent_id(pos):
        return sum(1 for b in bounds if b <= pos)
    keep = {}
    for i, m in enumerate(marks):
        k = True
        if m.group(2) == "a":
            for m2 in marks[i + 1:]:
                if sent_id(m2.start()) != sent_id(m.start()):
                    break
                if m2.group(2) == "a":
                    if m2.start() - m.end() <= 110:
                        k = False
                    break
        keep[i] = k
    out, last, first_done = [], 0, False
    for i, m in enumerate(marks):
        out.append(t[last:m.start()])
        if keep[i]:
            word = " " + m.group(1)
            if not first_done:
                word += " Цельсия"
                first_done = True
            out.append(word)
        last = m.end()
    out.append(t[last:])
    return "".join(out)


def tts_text(text, decimals=False):
    """Текст для озвучки: убирает разметку и эмодзи, числа, знаки и единицы пишет словами в нужном падеже."""
    import html as _html
    t = re.sub(r"<[^>]+>", "", text)
    t = _html.unescape(t)
    t = re.sub("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]", "", t)
    for pat, rep_ in _ABBR:
        t = re.sub(pat, rep_, t)
    t = re.sub(r"(?:\b[Оо]коло\s+)?~\s*", "около ", t)   # «~» вслух не читается
    t = re.sub(r"(?:\b[сС]\s+)?\(?(?<!\d)(\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2})\)?", r"с \1 до \2", t)
    t = t.replace("|", ",").replace(" — ", ", ").replace("—", ",")

    def prev_word(s, pos):
        m = re.search(r"([А-Яа-яЁё]+)\W*$", s[:pos])
        return m.group(1).lower() if m else ""

    months = "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
    ORD = {1: "первого", 2: "второго", 3: "третьего", 4: "четвёртого", 5: "пятого", 6: "шестого", 7: "седьмого", 8: "восьмого", 9: "девятого", 10: "десятого",
           11: "одиннадцатого", 12: "двенадцатого", 13: "тринадцатого", 14: "четырнадцатого", 15: "пятнадцатого", 16: "шестнадцатого",
           17: "семнадцатого", 18: "восемнадцатого", 19: "девятнадцатого", 20: "двадцатого", 30: "тридцатого"}

    def ord_gen(d):
        return ORD.get(d) or ({2: "двадцать ", 3: "тридцать "}[d // 10] + ORD[d % 10])

    def ord_nom(d):
        w = ord_gen(d)
        return w[:-3] + "ое" if w.endswith("ого") else w[:-4] + "ье"   # первого -> первое, третьего -> третье

    DAYS_GEN = ["понедельника", "вторника", "среды", "четверга", "пятницы", "субботы", "воскресенья"]
    DAYS_ACC = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]
    ABB = {"пн": 0, "вт": 1, "ср": 2, "чт": 3, "пт": 4, "сб": 5, "вс": 6}
    WD_WORDS = ("понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресен")
    t = re.sub(r"\b(Пн|Вт|Ср|Чт|Пт|Сб|Вс)\s*[–-]\s*(Пн|Вт|Ср|Чт|Пт|Сб|Вс)\b",
               lambda m: "с %s по %s" % (DAYS_GEN[ABB[m.group(1).lower()]], DAYS_ACC[ABB[m.group(2).lower()]]), t)
    t = re.sub(r"\b(Пн|Вт|Ср|Чт|Пт|Сб|Вс)\b(?![.\w])", lambda m: ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"][ABB[m.group(1).lower()]], t)
    MONTHS_G = months.split("|")
    t = re.sub(r"(?<![\d.,])(\d{1,2})\.(\d{2})(?!\d|\.\d)",
               lambda m: ("%d %s" % (int(m.group(1)), MONTHS_G[int(m.group(2)) - 1])) if 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31 else m.group(0), t)
    t = re.sub(r"(?<![\d,])(?:\b[сС]\s+)?(\d{1,2})\s+(%s)\s*[–-]\s*(\d{1,2})\s+(%s)" % (months, months),
               lambda m: "с %s%s по %s %s" % (ord_gen(int(m.group(1))), (" " + m.group(2)) if m.group(2) != m.group(4) else "", ord_nom(int(m.group(3))), m.group(4)), t)
    # диапазоны дат: «12–13 декабря» и «с 17 по 20 декабря» -> «с двенадцатого по тринадцатое декабря»
    t = re.sub(r"(?<![\d,])(?:\b[сС]\s+)?(\d{1,2})\s*(?:[–-]|по)\s*(\d{1,2})\s+(%s)" % months,
               lambda m: "с %s по %s %s" % (ord_gen(int(m.group(1))), ord_nom(int(m.group(2))), m.group(3)), t)

    def date_sub(m):
        d = int(m.group(1))
        pw = prev_word(m.string, m.start())
        before = m.string[:m.start()].rstrip(" ")
        after = m.string[m.end():m.end() + 24].lower()
        nom = (pw in ("на", "по", "за", "через", "сегодня", "завтра", "вчера", "послезавтра") or pw.startswith(WD_WORDS)
               or before == "" or before.endswith("\n") or re.match(r",?\s*(%s)" % "|".join(WD_WORDS), after) is not None)
        if pw in ("с", "до", "от", "после", "к", "числа"):
            nom = False
        return (ord_nom(d) if nom else ord_gen(d)) + " " + m.group(2)

    t = re.sub(r"(?<![\d,])(\d{1,2})\s+(%s)" % months, date_sub, t)

    def time_sub(m):
        h, mi = int(m.group(1)), int(m.group(2))
        pw = prev_word(m.string, m.start())
        gen = pw in _GEN_PREV
        if mi == 0 and h == 1:   # не «с одного до двух», «до одного часа»: в эфире «с часа ночи», «до часа ночи» (22.12)
            return "часа ночи" if gen else "часу ночи" if pw == "к" else "час ночи"
        if mi == 0 and h == 0:
            return "полуночи" if gen or pw == "к" else "полночь"
        hw = words(h, gen, False) + (" часа" if gen and h % 10 == 1 and h % 100 != 11 else " часов") if gen else words(h, False, False) + " " + (
            "час" if h % 10 == 1 and h % 100 != 11 else "часа" if 2 <= h % 10 <= 4 and not 11 <= h % 100 <= 14 else "часов")
        if mi == 0:
            return hw
        mw = words(mi, gen, True) + " " + (("минуты" if mi % 10 == 1 and mi % 100 != 11 else "минут") if gen else (
            "минута" if mi % 10 == 1 and mi % 100 != 11 else "минуты" if 2 <= mi % 10 <= 4 and not 11 <= mi % 100 <= 14 else "минут"))
        return hw + " " + mw

    t = re.sub(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", time_sub, t)

    def num_sub(m):
        sign, whole_s, frac_s, unit = m.group("sign"), m.group("w"), m.group("f"), m.group("u")
        gen = prev_word(m.string, m.start()) in _GEN_PREV
        whole = int(whole_s)
        frac = int(frac_s[0]) if frac_s and frac_s.strip("0") else None
        pw = prev_word(m.string, m.start())
        if unit == "км" and whole == 0 and frac:
            mt = frac * 100
            return "%s %s" % (words(mt, gen, False), _noun(mt, None, gen, "метр", "метра", "метров", "метра"))
        if unit == "м" and whole == 0 and frac:
            cm = frac * 10
            return "%s %s" % (words(cm, gen, False), _noun(cm, None, gen, "сантиметр", "сантиметра", "сантиметров", "сантиметра"))
        if unit == "°C":
            delta = pw in ("на", "за", "через", "разница", "разницу", "перепад")
            if not delta:
                return _temp_abs(sign, whole, frac, gen, pw, decimals)
        out = ""
        ctx = m.string[max(0, m.start() - 30):m.start()].lower()
        if unit == "°C" and ((sign in ("−", "-") and re.search(r"падени|снижен|понижен|уменьш|похолодан|упал|опустил|снизил|похолодал", ctx)) or
                             (sign == "+" and re.search(r"рост|повышен|увеличен|потеплен|вырос|поднял|потеплел|прибавил", ctx))):
            sign = None   # направление уже названо словом
        if sign == "+":
            out = "плюс "
        elif sign in ("−", "-") and (whole or frac):
            out = "минус "
        # после знака «минус/плюс» число стоит в том же падеже, что и вся группа
        out += _num_words(whole, frac, gen, acc=prev_word(m.string, m.start()) in ("на", "за", "через"))
        if unit == "°C":   # разность температур: единица остаётся всегда, «Цельсия» добавит последний проход
            one, few, many, gsg, tail = _UNIT[unit]
            out += "\x01" + _noun(whole, frac, gen, one, few, many, gsg) + "|d\x02"
        elif unit in _UNIT:
            one, few, many, gsg, tail = _UNIT[unit]
            out += " " + _noun(whole, frac, gen, one, few, many, gsg) + tail
        elif unit:
            out += " " + unit
        return out

    t = re.sub(r"(?P<sign>[+−-])?(?P<w>\d+)(?:,(?P<f>\d+))?(?:\s?(?P<u>°C|м/с|км/ч|гПа|%|мм|км(?![\w/])|см(?![\w/])|м(?![\w/])|сантиметр\w*|метр\w*|километр\w*))?", num_sub, t)
    t = _units_pass(t)
    t = re.sub(r"(миллиметр\w*)/ч\b", r"\1 в час", t)
    t = re.sub(r"\b([сС]|от) ([а-яё]+(?: [а-яё]+)?) час(?:ов|а) (до|по) ([а-яё]+(?: [а-яё]+)?) (час(?:ов|а))\b", r"\1 \2 \3 \4 \5", t)
    t = re.sub(r"(^|\n)([а-яё])", lambda m: m.group(1) + m.group(2).upper(), t)
    t = re.sub(r"\s+,", ",", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\n[ \t]+", "\n", t)
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()
