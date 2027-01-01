# -*- coding: utf-8 -*-
"""Видеоэпизод 9:16 под озвучку поста канала (первый вариант 09.12.2026).

Верх экрана: анимированная панель, что сейчас читает диктор (температура, порывы, осадки, давление, облачность по ярусам),
плюс «главные факты» плашками. Низ: текст поста, бегущий снизу вверх синхронно с чтением, текущая строка подсвечена.
Озвучка делается по абзацам (одним голосом), поэтому длительности абзацев точные, внутри абзаца время делится по числу знаков.

  python3 weather_tg_video.py morning|evening|weekend|rest|week|noon [--out файл.mp4] [--no-ai] [--send] [--at YYYY-MM-DDTHH:MM]   # боевые данные (на VPS); --at: считать, будто сейчас это время (UTC), для проверки
  python3 weather_tg_video.py --demo файл.mp4                                # синтетика и тишина (проверка вёрстки)
"""
import bisect
import difflib
import glob
import html as _html
import math
import os
import random
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FPS = 25
STAGE_Y, STAGE_H = 120, 900
TEXT_TOP, TEXT_BOT = 1060, 1860
READ_Y = 250                       # на какой высоте окна лежит читаемая строка
LINE_H, FONT_PX = 80, 54
TX0, TX1 = 70, W - 70
CHIP_W, CHIP_GAP = 480, 20
TIKTOK_KINDS = ("morning", "evening", "noon", "afternoon", "week", "rest", "weekend", "prelim")   # сводки (radio) не копируем: их много, а рендер долгий
CROSS, ANIM = 0.45, 1.6            # кроссфейд сцен и длительность «въезда» графика, с
import weather_tg_uk as uk
uk.install()

BG_TOP, BG_BOT = (10, 22, 48), (18, 40, 78)
# фоновая музыка: несколько треков, по очереди (смена каждые 3 часа); пути перечислены по приоритету (свой каталог на VPS, потом репозиторий)
MUSIC_TRACKS = [["/opt/weather-pipeline/repo/data/audio/Paper Cup Afternoon.mp3", "data/audio/Paper Cup Afternoon.mp3"],
                ["/opt/weather-tg/audio/Clear_Skips.mp3", "/opt/weather-pipeline/repo/data/audio/Clear_Skips.mp3", "data/audio/Clear_Skips.mp3"]]
MUSIC_GLOB = MUSIC_TRACKS[0]
MUSIC_VOL = 0.13

C_TEMP, C_WIND, C_RAIN, C_PRESS, C_SKY, C_INTRO = (255, 179, 71), (110, 224, 180), (86, 176, 255), (190, 150, 255), (205, 220, 240), (86, 176, 255)
C_SEA = (70, 205, 220)
TOPIC_COLOR = {"temp": C_TEMP, "wind": C_WIND, "rain": C_RAIN, "press": C_PRESS, "sky": C_SKY, "intro": C_INTRO, "sea": C_SEA, "hum": (120, 190, 255), "wave": C_SEA, "days": C_TEMP, "sun": C_TEMP, "districts": C_TEMP, "vs": C_TEMP, "moon": C_SKY, "shine": C_TEMP}
TOPIC_LABEL = {"temp": "ТЕМПЕРАТУРА", "wind": "ВЕТЕР", "rain": "ОСАДКИ", "press": "ДАВЛЕНИЕ", "sky": "ОБЛАЧНОСТЬ", "intro": "ОДЕССА", "sea": "МОРЕ", "hum": "ВЛАЖНОСТЬ", "wave": "ВОЛНЫ", "days": "ТРИ ДНЯ"}


# ---------------------------------------------------------------- шрифты и мелочи
def _font_dir():
    for c in ("/usr/share/fonts/truetype/crosextra", "/usr/share/fonts/crosextra-carlito"):
        if os.path.exists(os.path.join(c, "Carlito-Regular.ttf")):
            return c
    f = glob.glob("/usr/share/fonts/**/Carlito-Regular.ttf", recursive=True)
    if f:
        return os.path.dirname(f[0])
    raise RuntimeError("шрифт Carlito не найден")


_FD = _font_dir()
_FC = {}


def F(size, bold=False):
    k = (size, bold)
    if k not in _FC:
        _FC[k] = ImageFont.truetype(os.path.join(_FD, "Carlito-Bold.ttf" if bold else "Carlito-Regular.ttf"), size)
    return _FC[k]


def ease(x):
    x = max(0.0, min(1.0, x))
    return 4 * x ** 3 if x < 0.5 else 1 - pow(-2 * x + 2, 3) / 2


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


def grad(y):
    return mix(BG_TOP, BG_BOT, y / H)


def fnum(v, nd=0):
    s = ("%.*f" % (nd, v)).replace(".", ",")
    return s.replace("-", "−")


def fsea(v):
    """Температура воды с десятой: +4,1 / −0,5."""
    v = round(v, 1)
    return ("+" if v > 0 else ("−" if v < 0 else "")) + ("%.1f" % abs(v)).replace(".", ",")


def ftemp(v):
    r = round(v)
    return "0" if r == 0 else ("%+d" % r).replace("-", "−")


def ftemp1(v):
    """Температура со знаком и десятыми: +9,5 (целые без ,0)."""
    v = round(v, 1)
    s = ftemp(v) if v == int(v) else ("%+.1f" % v).replace(".", ",").replace("-", "−")
    return s


def hhmm(dt):
    return getattr(dt, "label", None) or dt.strftime("%H:%M")


_WD_IN = {"Пн": "в понедельник", "Вт": "во вторник", "Ср": "в среду", "Чт": "в четверг", "Пт": "в пятницу", "Сб": "в субботу", "Вс": "в воскресенье"}


def when(dt):
    """Момент пика для подписи: «в 12:00» для часа, «в пятницу» для точки графика по дням."""
    lab = getattr(dt, "label", None)
    return _WD_IN.get(lab) or ("в " + (lab or dt.strftime("%H:%M")))


# ---------------------------------------------------------------- фон
def make_base():
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=grad(y))
    for cx, cy, r, col, a in ((int(W * 0.85), 300, 430, (50, 120, 220), 0.22), (int(W * 0.08), 1250, 520, (50, 120, 220), 0.14)):
        blob = Image.new("L", (r * 2, r * 2), 0)
        bd = ImageDraw.Draw(blob)
        for i in range(r, 0, -4):
            bd.ellipse([r - i, r - i, r + i, r + i], fill=int(255 * a * (1 - i / r) ** 1.6))
        img.paste(Image.new("RGB", (r * 2, r * 2), col), (cx - r, cy - r), blob)
    d = ImageDraw.Draw(img)
    bar_w = W - 96
    for i in range(bar_w):
        f = math.sin(math.pi * i / bar_w)
        bg = grad(67)
        d.line([(48 + i, 64), (48 + i, 69)], fill=mix(bg, C_INTRO, f))
    d.text((W // 2, 100), "ОДЕССА · ПОГОДА", font=F(28, True), fill=(120, 190, 255), anchor="mm")
    return img


TG_NAME = "t.me/odesa_meteo"
END_TAIL = 2.8   # сек после озвучки: финальная карточка с именем канала


END_CARD = True   # в TikTok-копии выключено: там в конце уже есть обложка


def end_card():
    img = make_base()
    d = ImageDraw.Draw(img)
    d.text((W // 2, H // 2 - 170), "Погода Одессы в Telegram", font=F(56, True), fill=(255, 255, 255), anchor="mm")
    d.text((W // 2, H // 2), TG_NAME, font=F(88, True), fill=(255, 214, 120), anchor="mm")
    d.text((W // 2, H // 2 + 160), "Подписывайтесь", font=F(48), fill=(120, 190, 255), anchor="mm")
    return img


def rounded(draw, box, r, fill=None, outline=None, width=2):
    draw.rounded_rectangle(box, r, fill=fill, outline=outline, width=width)


# ---------------------------------------------------------------- графики
def _mono(pts, k=8):
    """Гладкая кривая через точки без выбросов за пределы данных (монотонная кубическая интерполяция Фритча-Карлсона).
    Раньше был Catmull-Rom: он «перелетал» за 100 % и за 0, и линию обрезало краем слоя (19.12)."""
    n = len(pts)
    if n < 3:
        return pts
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    dx = [xs[i + 1] - xs[i] for i in range(n - 1)]
    sl = [(ys[i + 1] - ys[i]) / (dx[i] or 1e-9) for i in range(n - 1)]
    m = [sl[0]] + [0.0] * (n - 2) + [sl[-1]]
    for i in range(1, n - 1):
        m[i] = 0.0 if sl[i - 1] * sl[i] <= 0 else 2.0 / (1.0 / sl[i - 1] + 1.0 / sl[i])
    out = []
    for i in range(n - 1):
        for j in range(k):
            t = j / float(k)
            t2, t3 = t * t, t * t * t
            h00, h10, h01, h11 = 2 * t3 - 3 * t2 + 1, t3 - 2 * t2 + t, -2 * t3 + 3 * t2, t3 - t2
            out.append((xs[i] + dx[i] * t, h00 * ys[i] + h10 * dx[i] * m[i] + h01 * ys[i + 1] + h11 * dx[i] * m[i + 1]))
    out.append(pts[-1])
    return out


def _catmull(pts, k=8):
    """Catmull-Rom: самая плавная линия (кривизна без скачков), но может чуть выходить за соседние точки; для температуры и давления,
    у которых по оси есть запас. Результат всё равно зажимается в область графика в line_layer."""
    if len(pts) < 3:
        return pts
    out = []
    P = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for j in range(k):
            t = j / k
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[c]) + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2 + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3) for c in (0, 1)))
    out.append(pts[-1])
    return out


LPAD = 10   # поле слоя линии сверху и снизу, чтобы линия и точки на краях шкалы не обрезались


def line_layer(vals, vmin, vmax, w, h, color, fill_alpha=120, ss=2, mono=False):
    """Слой линии с заливкой под ней. -> (RGBA w×(h+2·LPAD), плотные точки линии в координатах области графика: y от 0 до h).
    Слой вставлять в (CH_X0, CH_Y0 − LPAD)."""
    n = len(vals)
    span = (vmax - vmin) or 1.0
    pts = [(i / (n - 1) * w, h - min(max((v - vmin) / span, 0.0), 1.0) * h) for i, v in enumerate(vals)]
    dense = (_mono if mono else _catmull)(pts)
    dense = [(x, min(max(y, 0.0), float(h))) for x, y in dense]
    H2 = h + 2 * LPAD
    big = Image.new("RGBA", (w * ss, H2 * ss), (0, 0, 0, 0))
    if fill_alpha:
        mask = Image.new("L", (w * ss, H2 * ss), 0)
        poly = [(x * ss, (y + LPAD) * ss) for x, y in dense] + [(w * ss, (h + LPAD) * ss), (0, (h + LPAD) * ss)]
        ImageDraw.Draw(mask).polygon(poly, fill=255)
        gr = Image.new("L", (1, H2 * ss))
        gr.putdata([int(fill_alpha * max(0.0, 1 - (y / ss - LPAD) / float(h)) ** 0.9) if y / ss >= LPAD else fill_alpha for y in range(H2 * ss)])
        gr = gr.resize((w * ss, H2 * ss))
        m2 = Image.new("L", (w * ss, H2 * ss), 0)
        m2.paste(gr, (0, 0), mask)
        big.paste(Image.new("RGBA", (w * ss, H2 * ss), color + (255,)), (0, 0), m2)
    ld = ImageDraw.Draw(big)
    ld.line([(x * ss, (y + LPAD) * ss) for x, y in dense], fill=color + (255,), width=7 * ss, joint="curve")
    for x, y in (dense[0], dense[-1]):
        y += LPAD
        ld.ellipse([x * ss - 3.5 * ss, y * ss - 3.5 * ss, x * ss + 3.5 * ss, y * ss + 3.5 * ss], fill=color + (255,))
    return big.resize((w, H2), Image.LANCZOS), dense


def y_at(dense, x):
    for i in range(1, len(dense)):
        if dense[i][0] >= x:
            x0, y0 = dense[i - 1]
            x1, y1 = dense[i]
            return lerp(y0, y1, (x - x0) / ((x1 - x0) or 1))
    return dense[-1][1]


CH_X0, CH_X1, CH_Y0, CH_Y1 = 110, 1010, 280, 650    # область графика на панели (координаты панели)


def nice_range(lo, hi, ticks=4):
    """Границы оси так, чтобы шаг был целым (1, 2, 5, 10...)."""
    span = max(hi - lo, ticks)
    step = 1
    for st in (1, 2, 5, 10, 20, 50):
        step = st
        if span / ticks <= st:
            break
    lo = math.floor(lo / step) * step
    return lo, lo + step * ticks


def axes(draw, hours, vmin, vmax, unit_fmt, color, ticks=4, bars=False):
    """Сетка, подписи по Y слева и часы снизу."""
    span = vmax - vmin
    ticks = next((t for t in (ticks, 5, 4, 3, 2) if abs(span / t - round(span / t)) < 1e-6), ticks)   # деления только с целым шагом (0..10 по 2, а не по 2,5)
    for k in range(ticks + 1):
        v = lerp(vmin, vmax, k / ticks)
        y = CH_Y1 - (CH_Y1 - CH_Y0) * k / ticks
        draw.line([(CH_X0, y), (CH_X1, y)], fill=(255, 255, 255, 38), width=2)
        draw.text((CH_X0 - 14, y), unit_fmt(v), font=F(27), fill=(170, 195, 230), anchor="rm")
    n = len(hours)
    for i, dt in enumerate(hours):
        lab = getattr(dt, "label", None)   # обзоры по дням: подпись дня (Пн, Вт...) вместо часа
        if lab:
            x = CH_X0 + (CH_X1 - CH_X0) * ((i + 0.5) / n if bars else i / max(1, n - 1))
            draw.text((x, CH_Y1 + 34), lab, font=F(28), fill=(170, 195, 230), anchor="mm")
            continue
        if dt.hour % 3 == 0 or i in (0, n - 1) and dt.hour % 3 == 0:
            x = CH_X0 + (CH_X1 - CH_X0) * i / (n - 1)
            draw.text((x, CH_Y1 + 34), "%02d" % dt.hour, font=F(28), fill=(170, 195, 230), anchor="mm")


class Scene:
    """Одна сцена панели: умеет рисовать себя при прогрессе p (0..1) и времени tl (с от начала сцены)."""

    def __init__(self, topic, data):
        self.topic, self.data = topic, data
        self.cache = {}

    # --- общее: заголовок темы + большое число
    def head(self, d, label, big, unit, sub, color, p, span=None):
        d.text((54, 54), label, font=F(34, True), fill=color, anchor="lm")
        d.text((54 + d.textlength(label, font=F(34, True)) + 18, 54), "·  " + (span or self.data["span"]), font=F(30), fill=(150, 180, 220), anchor="lm")
        base_y = 150 + (F(150, True).getmetrics()[0] - F(150, True).getmetrics()[1]) // 2   # общая базовая линия
        pre, num = ("до", big[3:]) if big.startswith("до ") else ("", big)
        bw = 0
        if pre:   # «до» мельче: хвост крупной «д» налезал на подпись
            d.text((54, base_y), pre, font=F(90, True), fill=(255, 255, 255), anchor="ls")
            bw = d.textlength(pre + " ", font=F(90, True))
        d.text((54 + bw, base_y), num, font=F(150, True), fill=(255, 255, 255), anchor="ls")
        bw += d.textlength(num, font=F(150, True))
        d.text((54 + bw + 16, 166), unit, font=F(54, True), fill=color, anchor="lm")
        d.text((56, 244), sub, font=F(36), fill=(200, 215, 240), anchor="lm")

    def bands(self, d, n, bars, tl):
        """Полосы за днями, которые сейчас называет диктор («в понедельник порывы…», «Пятница самая дождливая»)."""
        hls = getattr(self, "hls", None)
        if not hls or n < 2:
            return
        cur = []
        for t0_, hl_ in hls:
            if tl >= t0_ - 1e-6:
                cur = hl_ or []
        W = CH_X1 - CH_X0
        for i in cur:
            if i >= n:
                continue
            if bars:
                x0, x1 = CH_X0 + W * i / n, CH_X0 + W * (i + 1) / n
            else:
                c, hw = CH_X0 + W * i / max(1, n - 1), W / (2.0 * max(1, n - 1))
                x0, x1 = max(CH_X0, c - hw), min(CH_X1, c + hw)
            d.rectangle([x0, CH_Y0 - 8, x1, CH_Y1], fill=(255, 255, 255, 34))

    def draw(self, img, tl, p):
        d = ImageDraw.Draw(img, "RGBA")
        getattr(self, "s_" + self.topic)(img, d, tl, p)

    def s_dist(self, d, p):
        """Ночная разница между районами: две полосы с названиями и значениями из текста."""
        (n1, v1), (n2, v2) = self.data["dist"]
        self.head(d, TOPIC_LABEL["temp"], fnum(lerp(0, abs(v1 - v2), p), 1), "°", "разница между районами ночью", C_TEMP, p)
        lo = min(0.0, v1, v2)
        span = (max(v1, v2) - lo) or 1.0
        for k, (name, val) in enumerate(((n1, v1), (n2, v2))):
            y = CH_Y0 + 20 + k * 180
            d.text((CH_X0 - 50, y + 20), name, font=F(40, True), fill=(255, 255, 255), anchor="lm")
            x1 = CH_X0 - 50 + max(12.0, 720.0 * (val - lo) / span * p)
            d.rounded_rectangle([CH_X0 - 50, y + 60, x1, y + 124], radius=14, fill=C_TEMP + ((235,) if k == 0 else (150,)))
            d.text((x1 + 18, y + 92), ftemp1(val) + "°", font=F(44, True), fill=(255, 255, 255), anchor="lm")

    # --- вчера против сегодня: два графика на одной шкале
    def s_vs(self, img, d, tl, p):
        D = self.data
        ts, ys = D["T"], D["T_prev"]
        tmax, ymax = max(ts), D["prev_tmax"]
        diff = round(tmax, 1) - round(ymax, 1)
        vmin, vmax = nice_range(min(ts + ys) - 0.5, max(ts + ys) + 0.5)
        C_PREV = (150, 180, 220)
        sub_ = "сегодня как вчера" if abs(diff) < 0.5 else ("сегодня теплее, чем вчера" if diff > 0 else "сегодня холоднее, чем вчера")
        self.head(d, TOPIC_LABEL["temp"], ftemp1(diff * ease(p)), "°", sub_, C_TEMP, p, span="СЕГОДНЯ И ВЧЕРА")
        axes(d, D["hours"], vmin, vmax, lambda v: ftemp(v), C_TEMP)
        if "vs" not in self.cache:
            w, h = CH_X1 - CH_X0, CH_Y1 - CH_Y0
            self.cache["vs"] = (line_layer(ys, vmin, vmax, w, h, C_PREV, fill_alpha=0)[0], line_layer(ts, vmin, vmax, w, h, C_TEMP)[0])
        prev_lay, lay = self.cache["vs"]
        for l_, q in ((lay, p), (prev_lay, ease((tl - 0.6) / 1.4))):   # вчерашний накладывается после сегодняшнего
            wpx = int(l_.width * q)
            if wpx >= 2:
                c = l_.crop((0, 0, wpx, l_.height))
                img.paste(c, (CH_X0, CH_Y0 - LPAD), c)
        for x, col, txt in ((560, C_TEMP, "сегодня " + ftemp1(tmax) + "°"), (810, C_PREV, "вчера " + ftemp1(ymax) + "°")):
            d.ellipse([x, 139, x + 22, 161], fill=col + (255,))
            d.text((x + 30, 150), txt, font=F(32, True), fill=(255, 255, 255), anchor="lm")

    # --- сколько светило солнце: итог и по часам
    def s_shine(self, img, d, tl, p):
        S = self.data_extra
        h = S["hours"]
        d.text((54, 54), "СОЛНЕЧНОЕ СИЯНИЕ", font=F(34, True), fill=C_TEMP, anchor="lm")
        d.text((54, 165), "%s ч" % fnum(h * ease(p), 0 if h == int(h) else 1), font=F(150, True), fill=(255, 255, 255), anchor="lm")
        d.text((56, 270), "светило солнце сегодня", font=F(36), fill=(200, 215, 240), anchor="lm")
        d.text((56, 322), "световой день %s" % S["day"], font=F(32), fill=(150, 180, 220), anchor="lm")
        x0, w, base_y, top = 70, 940, 660, 390
        for i, hr in enumerate(range(7, 18)):
            x = x0 + i * w / 11.0
            v = S["bars"].get(str(hr), 0.0) * ease(tl / 0.9 - i * 0.12)
            d.rounded_rectangle([x + 8, top, x + w / 11.0 - 8, base_y], radius=14, fill=(255, 255, 255, 22))
            if v > 0.02:
                d.rounded_rectangle([x + 8, base_y - max(16.0, (base_y - top) * v), x + w / 11.0 - 8, base_y], radius=14, fill=C_TEMP + (240,))
            d.text((x + w / 22.0, base_y + 34), "%02d" % hr, font=F(28), fill=(150, 180, 220), anchor="mm")
        y_ = S.get("yesterday")
        if y_ is not None:
            d.text((54, 760), "по метеостанции вчера: %s ч" % fnum(y_, 0 if y_ == int(y_) else 1), font=F(36, True), fill=C_SKY, anchor="lm")

    # --- восход и закат: солнце идёт по дуге, названное диктором время подсвечивается
    def s_sun(self, img, d, tl, p):
        ev = self.data_extra
        mins = lambda k: int(ev[k].split(":")[0]) * 60 + int(ev[k].split(":")[1])
        dur = getattr(self, "dur", 8.0)
        cur = "rise"
        for k, fr in (getattr(self, "marks", None) or []):
            if tl >= fr * dur:
                cur = k
        d.text((54, 54), "СВЕТОВОЙ ДЕНЬ", font=F(34, True), fill=C_TEMP, anchor="lm")
        n = mins("set") - mins("rise")
        d.text((54, 150), "%d:%02d" % (n // 60, n % 60), font=F(130, True), fill=(255, 255, 255), anchor="lm")
        d.text((56, 244), "от восхода до заката", font=F(36), fill=(200, 215, 240), anchor="lm")
        hor, x0, x1, top = 540, 170, 910, 330
        q = ease(tl / max(1.0, dur * 0.92))   # солнце идёт весь абзац: от рассвета до конца сумерек
        u = -0.09 + 1.18 * q
        pos = lambda v: (x0 + (x1 - x0) * v, hor - (hor - top) * math.sin(math.pi * v))
        day = max(0.0, math.sin(math.pi * min(1.0, max(0.0, u))))
        d.rectangle([54, hor, W - 54, hor + 4], fill=(150, 180, 220, 200))
        for i in range(61):
            cx, cy = pos(i / 60.0)
            d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=C_TEMP + ((230,) if i / 60.0 <= u else (60,)))
        sx, sy = pos(u)
        col = (255, int(150 + 80 * day), int(60 + 90 * day))
        for r, a in ((62, 28), (44, 60), (28, 255)):
            d.ellipse([sx - r, sy - r, sx + r, sy + r], fill=col + (a if sy <= hor else a // 3,))
        for k, name, cx, y in (("dawn", "рассвет", x0 - 20, 640), ("rise", "восход", x0 + 120, 590), ("set", "закат", x1 - 120, 590), ("dusk", "сумерки до", x1 + 20, 640)):
            if k not in ev:
                continue
            on = k == cur
            cx = min(max(cx, 150), W - 150)
            d.text((cx, y), "%s %s" % (name, ev[k]), font=F(44 if on else 34, on), fill=(255, 255, 255) if on else (150, 180, 220), anchor="mm")

    # --- Луна: фаза, знак зодиака и проход по небу от восхода до захода
    def s_moon(self, img, d, tl, p):
        mo = self.data_extra
        dur = getattr(self, "dur", 10.0)
        d.text((54, 54), "ЛУНА", font=F(34, True), fill=C_SKY, anchor="lm")

        def disc(cx, cy, r):
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(60, 76, 112, 255))
            k = 1.0 - 2.0 * mo["lit"]   # полуось терминатора: +1 новолуние, -1 полнолуние
            side = 1 if mo["waxing"] else -1   # в северном полушарии растущая освещена справа
            ys_ = [-r + i * r / 24.0 for i in range(49)]
            half = [math.sqrt(max(0.0, r * r - y * y)) for y in ys_]
            pts = [(cx + side * h_, cy + y) for y, h_ in zip(ys_, half)] + [(cx + side * k * h_, cy + y) for y, h_ in reversed(list(zip(ys_, half)))]
            if mo["lit"] > 0.01:
                d.polygon(pts, fill=(236, 238, 245, 255))
        disc(200, 245, 140)
        d.text((390, 150), mo["name"], font=F(48, True), fill=(255, 255, 255), anchor="lm")
        d.text((390, 208), "освещено %d%%" % round(mo["lit"] * 100), font=F(36), fill=(200, 215, 240), anchor="lm")
        d.text((390, 280), "знак зодиака", font=F(34), fill=(150, 180, 220), anchor="lm")
        d.text((390, 345), mo["sign"], font=F(76, True), fill=(255, 214, 120), anchor="lm")
        if "next_at" in mo:
            d.text((390, 405), "с %s — %s" % (mo["next_at"], mo["next"]), font=F(32), fill=(200, 215, 240), anchor="lm")
        hor, x0, x1, top = 700, 150, 930, 500
        total = (mo["p_set"] - mo["p_rise"]).total_seconds()
        t7 = mo["p_rise"].replace(year=mo["day"].year, month=mo["day"].month, day=mo["day"].day, hour=mo.get("hour", 7), minute=0)
        stop = min(1.0, max(0.06, (t7 - mo["p_rise"]).total_seconds() / total)) if mo["up"] else 1.0   # утром Луна там, где она сейчас
        u = stop * ease(tl / max(1.0, dur * 0.6))
        pos = lambda v: (x0 + (x1 - x0) * v, hor - (hor - top) * math.sin(math.pi * v))
        d.rectangle([54, hor, W - 54, hor + 4], fill=(150, 180, 220, 200))
        for i in range(61):
            cx, cy = pos(i / 60.0)
            d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=(205, 220, 240, 230 if i / 60.0 <= u else 70))
        disc(*pos(u), 30)
        for x, name, t in ((x0 + 60, "восход", mo["p_rise"]), (x1 - 60, "заход", mo["p_set"])):
            d.text((x, hor + 52), "%s %s" % (name, t.strftime("%H:%M")), font=F(46, True), fill=(255, 255, 255), anchor="mm")
            d.text((x, hor + 100), t.strftime("%d.%m"), font=F(30), fill=(150, 180, 220), anchor="mm")

    # --- районы города: полосы появляются по мере того, как их называют
    def s_districts(self, img, d, tl, p):
        rows = self.data_extra
        dur = getattr(self, "dur", 10.0)
        starts = [fr * dur for _, fr in (getattr(self, "marks", None) or [])] or [i * dur * 0.6 / len(rows) for i in range(len(rows))]
        vals = [v for _, v in rows]
        d.text((54, 54), "ПО РАЙОНАМ", font=F(34, True), fill=C_TEMP, anchor="lm")
        seen = [i for i in range(len(rows)) if tl >= starts[i]] or [0]
        cur = seen[-1]
        d.text((54, 160), ftemp1(vals[cur]) + "°", font=F(150, True), fill=(255, 255, 255), anchor="lm")
        d.text((56, 256), rows[cur][0], font=F(44, True), fill=C_TEMP, anchor="lm")
        lo = min(0.0, min(vals))
        span = (max(vals) - lo) or 1.0
        step = min(150, 380 // len(rows))
        for i, (name, v) in enumerate(rows):
            if i not in seen:
                continue
            a = ease((tl - starts[i]) / 0.8)
            y = 310 + i * step
            d.text((54, y + 14), name, font=F(32, True), fill=(255, 255, 255), anchor="lm")
            x = 54 + max(16.0, 760.0 * (v - lo) / span * a)
            d.rounded_rectangle([54, y + 34, x, y + step - 12], radius=12, fill=C_TEMP + ((240,) if i == cur else (110,)))
            d.text((x + 18, y + (step + 22) // 2), ftemp1(v) + "°", font=F(40, True), fill=(255, 255, 255), anchor="lm")

    # --- температура
    def s_temp(self, img, d, tl, p):
        D = self.data
        if D.get("dist"):
            return self.s_dist(d, p)
        ts = D["T"]
        marks = D.get("marks")   # (час максимума, час минимума): подписи метеостанции ставятся в эти точки ряда
        tf = ftemp1 if D.get("tdec") else ftemp
        vmin, vmax = nice_range(min(ts) - 0.5, max(ts) + 0.5)
        if "layer" not in self.cache:
            lay, dense = line_layer(ts, vmin, vmax, CH_X1 - CH_X0, CH_Y1 - CH_Y0, C_TEMP)
            self.cache["layer"], self.cache["dense"] = lay, dense
        lay, dense = self.cache["layer"], self.cache["dense"]
        big = lerp(ts[0], ts[marks[0]] if marks else max(ts), p)   # у метеостанции крупно дневной максимум, а не тёплая полночь
        self.head(d, TOPIC_LABEL["temp"], tf(big) if p > 0.97 else ftemp(big), "°", D.get("tsub", "максимум днём · минимум %s°") % tf(D.get("tmin_all", min(ts))), C_TEMP, p)
        axes(d, D["hours"], vmin, vmax, lambda v: ftemp(v), C_TEMP)
        self.bands(d, len(ts), False, tl)
        wpx = max(2, int(lay.width * p))
        img.paste(lay.crop((0, 0, wpx, lay.height)), (CH_X0, CH_Y0 - LPAD), lay.crop((0, 0, wpx, lay.height)))
        x = wpx
        y = y_at(dense, x)
        gx, gy = CH_X0 + x, CH_Y0 + y
        for r, a in ((30, 40), (20, 80)):
            d.ellipse([gx - r, gy - r, gx + r, gy + r], fill=C_TEMP + (a,))
        d.ellipse([gx - 11, gy - 11, gx + 11, gy + 11], fill=(255, 255, 255, 255))
        if p > 0.97:                                   # подписи максимума и минимума после прорисовки
            for fn, tag in ((max, "макс"), (min, "мин")):
                if not marks and tag == "мин" and abs(min(ts) - D.get("tmin_all", min(ts))) > 0.75:
                    continue   # минимум суток ночью, на графике его нет
                i = marks[0 if tag == "макс" else 1] if marks else ts.index(fn(ts))
                px = CH_X0 + (CH_X1 - CH_X0) * i / (len(ts) - 1)
                py = CH_Y0 + y_at(dense, px - CH_X0)
                px = min(max(px, CH_X0 + 40), CH_X1 - 40)
                up = tag == "макс"
                d.text((px, py + (-34 if up else 40)), tf(ts[i]) + "°", font=F(36, True), fill=(255, 255, 255), anchor="mm")

    # --- ветер (порывы)
    def s_wind(self, img, d, tl, p):
        D = self.data
        g = D["G"]
        vmax = max(10, math.ceil(max(g) / 5.0) * 5)
        gm = max(g)
        gshow = D.get("gust_all", gm)   # максимум порыва суток по тексту/станциям (в часовых максимумах он может быть ниже)
        gat = ("в " + D["gust_at"]) if D.get("gust_at") else when(D["hours"][g.index(gm)])
        peak_known = bool(D.get("gust_at")) or gshow <= gm + 0.5   # порыв из текста выше часовых максимумов: момента пика на графике нет
        vmax = max(vmax, math.ceil(gshow / 5.0) * 5)
        nd = 1 if D.get("past") and D.get("gust_at") and abs(gshow - round(gshow)) >= 0.05 else 0   # десятые только у факта, как в тексте
        sub = ("порывы до %s м/с · пик %s" % (fnum(gshow, nd), gat)) if peak_known else ("порывы до %s м/с" % fnum(gshow, nd))
        if D.get("past") and D.get("gust_at"):
            sub = "максимальный порыв за сутки · %s" % gat
        self.head(d, TOPIC_LABEL["wind"], fnum(lerp(0, gshow, p), nd), "м/с", sub, C_WIND, p)
        axes(d, D["hours"], 0, vmax, lambda v: fnum(v), C_WIND, bars=True)
        self.bands(d, len(g), True, tl)
        n = len(g)
        bw = (CH_X1 - CH_X0) / n
        for i, v in enumerate(g):
            q = ease(p * 1.7 - i * 0.045)
            hh = (CH_Y1 - CH_Y0) * v / vmax * q
            x0 = CH_X0 + i * bw + bw * 0.14
            col = C_WIND if v < gm else (255, 255, 255)
            if hh > 2:
                rounded(d, [x0, CH_Y1 - hh, x0 + bw * 0.72, CH_Y1], 6, fill=col + (235,))
        # беговая стрелка направления не нужна: только порывы

    # --- несколько дней сразу («Три дня без осадков, температура держится в пределах от +4 до +10°C»): столбики от минимума до максимума по дням
    def s_days(self, img, d, tl, p):
        D = self.data
        ds = [D] + list(D.get("alts") or [])
        names = ["Сегодня", "Завтра", "Послезавтра"]
        rows = []
        for k, dd in enumerate(ds):
            ts = dd["T"]
            hi = max(ts)
            lo = min(dd.get("tmin_all", min(ts)), hi)    # минимум суток по тексту (ночь), если известен
            rows.append((names[k] if k < len(names) else "День %d" % (k + 1), lo, hi))
        lo_all, hi_all = min(r[1] for r in rows), max(r[2] for r in rows)
        step = 2 if (hi_all - lo_all + 2) <= 12 else 5      # ось плотнее, чем у nice_range: три столбика должны читаться по высоте
        vmin = math.floor((lo_all - 1) / float(step)) * step
        vmax = math.ceil((hi_all + 1) / float(step)) * step
        gust = max(max(dd["G"]) for dd in ds)
        wet = sum(sum(dd["R"]) for dd in ds)
        sub = ("без осадков" if wet < 0.5 else "осадки до %s мм" % fnum(wet, 1)) + " · порывы до %s м/с" % fnum(gust)
        self.head(d, TOPIC_LABEL["days"], "%s…%s" % (ftemp(lo_all), ftemp(hi_all)), "°", sub, C_TEMP, p, span="СЕГОДНЯ – %s" % rows[-1][0].upper())
        nt = int(round((vmax - vmin) / float(step)))
        for k in range(nt + 1):
            v = vmin + step * k
            y = CH_Y1 - (CH_Y1 - CH_Y0) * k / float(nt)
            d.line([(CH_X0, y), (CH_X1, y)], fill=(255, 255, 255, 38), width=2)
            d.text((CH_X0 - 14, y), ftemp(v), font=F(27), fill=(170, 195, 230), anchor="rm")
        n = len(rows)
        cw = (CH_X1 - CH_X0) / float(n)
        yy = lambda v: CH_Y1 - (CH_Y1 - CH_Y0) * (v - vmin) / float(vmax - vmin)
        for i, (nm, lo, hi) in enumerate(rows):
            cx = CH_X0 + cw * (i + 0.5)
            q = ease(p * 1.6 - i * 0.22)
            yh, yl = yy(hi), yy(lo)
            if yl - yh < 40:   # почти без разброса: столбик не тоньше пилюли
                m_ = (yh + yl) / 2.0
                yh, yl = m_ - 20, m_ + 20
            mid = (yh + yl) / 2.0
            top, bot = mid + (yh - mid) * q, mid + (yl - mid) * q
            if bot - top > 2:
                rounded(d, [cx - 44, top, cx + 44, bot], 44, fill=C_TEMP + (225,))
            if q > 0.92:
                d.text((cx, yh - 30), ftemp(hi) + "°", font=F(40, True), fill=(255, 255, 255), anchor="mm")
                d.text((cx, yl + 32), ftemp(lo) + "°", font=F(40, True), fill=(255, 255, 255), anchor="mm")
            d.text((cx, CH_Y1 + 34), nm, font=F(30), fill=(170, 195, 230), anchor="mm")

    # --- осадки
    def precip(self, d, tl, kind):
        """Живые осадки поверх сетки: капли (косые штрихи) или снежинки (дрейфуют), фон области графика. Частицы считаются один раз."""
        if self.data.get("past"):   # факт за прошедшее время: падающих капель быть не должно, осадки уже закончились
            return
        x0, y0, x1, y1 = 110, 284, 1010, 662
        hgt = y1 - y0
        if "parts" not in self.cache:
            rg = random.Random(7)
            n = 70 if kind == "snow" else 95
            self.cache["parts"] = [(rg.uniform(0, x1 - x0), rg.uniform(0, hgt), rg.uniform(0.7, 1.3), rg.uniform(0.6, 1.0), rg.uniform(0, 6.28)) for _ in range(n)]
        a_in = min(1.0, tl / 0.6)
        for px, py, sp, sz, ph in self.cache["parts"]:
            if kind == "snow":
                y = (py + tl * 70 * sp) % hgt
                x = x0 + (px + 26 * math.sin(tl * 1.2 * sp + ph)) % (x1 - x0)
                r_ = 3 + 4 * sz
                d.ellipse([x - r_, y0 + y - r_, x + r_, y0 + y + r_], fill=(235, 245, 255, int(170 * a_in * sz)))
            else:
                y = (py + tl * 520 * sp) % hgt
                x = x0 + (px + y * 0.16) % (x1 - x0)
                ln = 22 + 22 * sz
                d.line([(x, y0 + y), (x - ln * 0.16, y0 + y - ln)], fill=C_RAIN + (int(150 * a_in * sz),), width=3)

    def s_rain(self, img, d, tl, p):
        D = self.data
        r = D["R"]
        tot = sum(r)
        wet = tot >= 0.5
        now_kind = D.get("precip_now")   # «rain» или «snow», если в тексте осадки идут прямо сейчас
        if not wet and now_kind and not D.get("past"):   # прогноз почти сухой, но осадки идут: не показывать «осадков нет», пока они идут
            self.head(d, TOPIC_LABEL["rain"], "<0,5", "мм", "осадки идут · за ближайшие %d ч" % len(r), C_RAIN, p)
            self.precip(d, tl, now_kind)
            return
        if not wet and D.get("expect") and max(r) > 0:   # предупреждение о слабых осадках: не писать «0 мм»
            self.head(d, TOPIC_LABEL["rain"], "<0,5", "мм", "ожидаются слабые осадки", C_RAIN, p)
            self.precip(d, tl, D.get("precip_kind", "rain"))
            return
        daily = bool(getattr(D["hours"][0], "label", None)) and D.get("per") == "период"   # обзоры по дням: столбик = сутки, значение = максимум по прогнозам («до 11 мм»)
        if wet and daily:
            mx = max(r)
            self.head(d, TOPIC_LABEL["rain"], "до " + fnum(lerp(0, mx, p), 0), "мм", "за сутки · больше всего %s" % when(D["hours"][r.index(mx)]).replace("в ", "в ", 1), C_RAIN, p)
        elif wet:
            self.head(d, TOPIC_LABEL["rain"], fnum(lerp(0, tot, p), 1 if tot < 10 else 0), "мм", ("осадки за " + D.get("per", "день") + (" · максимум %s" if not D.get("past") else " · пик %s")) % when(D["hours"][r.index(max(r))]), C_RAIN, p)
        if wet:
            vmax = max(2, int(math.ceil(max(r) / 2.0)) * 2)
            axes(d, D["hours"], 0, vmax, lambda v: fnum(v), C_RAIN, ticks=2 if vmax <= 4 else 4, bars=True)
            self.bands(d, len(r), True, tl)
            self.precip(d, tl, D.get("precip_kind", "rain"))
            n = len(r)
            bw = (CH_X1 - CH_X0) / n
            for i, v in enumerate(r):
                q = ease(p * 1.7 - i * 0.045)
                hh = (CH_Y1 - CH_Y0) * v / vmax * q
                x0 = CH_X0 + i * bw + bw * 0.14
                if hh > 2:
                    rounded(d, [x0, CH_Y1 - hh, x0 + bw * 0.72, CH_Y1], 6, fill=C_RAIN + (235,))
        else:
            self.head(d, TOPIC_LABEL["rain"], "0", "мм", ("осадков не было" if D.get("past") else "местами морось" if any(x > 0.05 for x in r) else "осадков не ожидается"), C_RAIN, p)
            cx, cy = 540, 470
            q = ease(p * 1.3)
            rr = 120 * q
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=C_RAIN + (255,), width=10)
            if q > 0.6:
                k = ease((q - 0.6) / 0.4)
                pts = [(cx - 52, cy + 2), (cx - 14, cy + 42), (cx + 56, cy - 40)]
                d.line([pts[0], (lerp(pts[0][0], pts[1][0], min(1, k * 2)), lerp(pts[0][1], pts[1][1], min(1, k * 2)))], fill=(255, 255, 255, 255), width=14)
                if k > 0.5:
                    kk = (k - 0.5) * 2
                    d.line([pts[1], (lerp(pts[1][0], pts[2][0], kk), lerp(pts[1][1], pts[2][1], kk))], fill=(255, 255, 255, 255), width=14)

    # --- давление
    def s_press(self, img, d, tl, p):
        D = self.data
        ps = D["P"]
        vmin, vmax = nice_range(min(ps) - 0.5, max(ps) + 0.5)
        if "layer" not in self.cache:
            self.cache["layer"], self.cache["dense"] = line_layer(ps, vmin, vmax, CH_X1 - CH_X0, CH_Y1 - CH_Y0, C_PRESS)
        lay, dense = self.cache["layer"], self.cache["dense"]
        self.head(d, TOPIC_LABEL["press"], fnum(lerp(ps[0], ps[-1], p)), "гПа", "от %s до %s гПа · %s" % (fnum(min(ps)), fnum(max(ps)), self.data.get("ptrend", "")), C_PRESS, p)
        axes(d, D["hours"], vmin, vmax, lambda v: fnum(v), C_PRESS)
        wpx = max(2, int(lay.width * p))
        img.paste(lay.crop((0, 0, wpx, lay.height)), (CH_X0, CH_Y0 - LPAD), lay.crop((0, 0, wpx, lay.height)))
        gx, gy = CH_X0 + wpx, CH_Y0 + y_at(dense, wpx)
        for r, a in ((30, 40), (20, 80)):
            d.ellipse([gx - r, gy - r, gx + r, gy + r], fill=C_PRESS + (a,))
        d.ellipse([gx - 11, gy - 11, gx + 11, gy + 11], fill=(255, 255, 255, 255))
        if p > 0.97:
            i = ps.index(min(ps))
            px = CH_X0 + (CH_X1 - CH_X0) * i / (len(ps) - 1)
            d.text((px, CH_Y0 + y_at(dense, px - CH_X0) + 42), fnum(min(ps)), font=F(34, True), fill=(255, 255, 255), anchor="mm")

    # --- влажность воздуха (прогноз)
    def s_hum(self, img, d, tl, p):
        D = self.data
        rh = D["rh"]
        col = TOPIC_COLOR["hum"]
        lo, hi = nice_range(max(0, min(rh) - 3), min(100, max(rh) + 3))
        if hi > 100:
            lo, hi = lo - (hi - 100), 100
        vmin, vmax = max(0, lo), hi
        if "layer" not in self.cache:
            self.cache["layer"], self.cache["dense"] = line_layer(rh, vmin, vmax, CH_X1 - CH_X0, CH_Y1 - CH_Y0, col, mono=True)
        lay, dense = self.cache["layer"], self.cache["dense"]
        dr = rh[-1] - rh[0]
        trend = "почти без изменений" if abs(dr) < 5 else ("растёт" if dr > 0 else "снижается")
        self.head(d, TOPIC_LABEL["hum"], fnum(lerp(rh[0], rh[-1], p)), "%", "от %s до %s %% · %s" % (fnum(min(rh)), fnum(max(rh)), trend), col, p)
        axes(d, D["hours"], vmin, vmax, lambda x: fnum(x), col)
        wpx = max(2, int(lay.width * p))
        img.paste(lay.crop((0, 0, wpx, lay.height)), (CH_X0, CH_Y0 - LPAD), lay.crop((0, 0, wpx, lay.height)))
        gx, gy = CH_X0 + wpx, CH_Y0 + y_at(dense, wpx)
        for r, a in ((30, 40), (20, 80)):
            d.ellipse([gx - r, gy - r, gx + r, gy + r], fill=col + (a,))
        d.ellipse([gx - 11, gy - 11, gx + 11, gy + 11], fill=(255, 255, 255, 255))

    # --- море: бегущие волны, шкала высоты, температура воды и ветер
    def s_sea(self, img, d, tl, p):
        S = self.data["sea"]
        cm, sst, wind = S.get("wave_cm"), S.get("sst"), S.get("wind")
        # большое значение по очереди: ветер, волны, вода (в порядке, как в тексте абзаца), смена плавным перекрытием
        items = [k for k in S.get("order", ["wave", "sst", "wind"]) if (k == "wave" and cm is not None) or (k == "sst" and sst is not None) or (k == "wind" and wind is not None)]
        n = len(items)
        slot = max(1.2, getattr(self, "dur", 9.0) / n)
        idx = min(n - 1, int(tl / slot))
        ph = tl - idx * slot
        mk = getattr(self, "marks", None)
        if mk and n > 1:   # величины меняются в момент, когда диктор начинает про них говорить
            dm = dict(mk)
            if all(k in dm for k in items):
                items.sort(key=lambda k: dm[k])
                tms = [0.0] + [dm[k] * max(0.5, getattr(self, "dur", 9.0)) for k in items[1:]]
                idx = max(q for q in range(n) if tl >= tms[q] - 1e-6)
                ph = tl - tms[idx]
        wsub = "ветер у моря"

        def draw_item(k, fill_p, alpha):
            lay = Image.new("RGBA", (W, 262), (0, 0, 0, 0))
            ld = ImageDraw.Draw(lay, "RGBA")
            if k == "wave":
                big = fnum(lerp(0, cm, fill_p)) if cm < 100 else fnum(lerp(0, cm / 100.0, fill_p), 1)
                self.head(ld, "ВОЛНЫ", big, "см" if cm < 100 else "м", "высота волн", C_SEA, fill_p)
            elif k == "sst":
                self.head(ld, "ВОДА", fsea(lerp(0, sst, fill_p)), "°", "температура морской воды", C_SEA, fill_p)
            else:
                self.head(ld, "ВЕТЕР", fnum(lerp(0, wind, fill_p)), "м/с", wsub, C_WIND, fill_p)
            if alpha < 1:
                lay.putalpha(lay.getchannel("A").point(lambda v: int(v * alpha)))
            img.paste(lay, (0, 0), lay)
        a_in = ease(min(1.0, ph / 0.35))
        if idx > 0 and ph < 0.35:   # предыдущее значение гаснет, новое проявляется
            draw_item(items[idx - 1], 1.0, 1 - a_in)
        draw_item(items[idx], ease(min(1.0, ph / 0.8)) if idx > 0 else p, a_in if idx > 0 else 1.0)
        q = ease(p * 1.4)
        bx0, bx1, by0, by1 = 110, 880, 290, 640            # окно воды (координаты панели)
        bw, bh = bx1 - bx0, by1 - by0
        reg = img.crop((bx0, by0, bx1, by1))
        rd = ImageDraw.Draw(reg, "RGBA")
        amp = (min(44, 8 + 0.22 * cm) if cm is not None else 16) * q
        sp = 0.7 + 0.1 * (wind if wind is not None else 3)
        base_y = 130
        for k, (lam, al, col, off, dr) in enumerate(((520, 80, (40, 140, 190), 0, 1.0), (340, 110, (55, 175, 210), 34, -1.2), (240, 150, C_SEA, 70, 1.5))):
            pts = []
            for x in range(0, bw + 1, 5):
                u = 6.2832 * x / lam
                y = base_y + off + amp * math.sin(u + tl * sp * dr) + amp * 0.18 * math.sin(2.1 * u - tl * sp * dr * 0.6 + k)
                pts.append((x, y))
            rd.polygon(pts + [(bw, bh), (0, bh)], fill=col + (al,))
            rd.line(pts, fill=(235, 250, 255, 110 + 30 * k), width=3)
        a = int(255 * q)
        if sst is not None and cm is not None:
            rd.text((30, bh - 56), "ВОДА", font=F(28, True), fill=(255, 255, 255, int(200 * q)), anchor="lm")
            rd.text((122, bh - 56), fsea(sst) + "°", font=F(58, True), fill=(255, 255, 255, a), anchor="lm")
        if wind is not None:
            rd.text((bw - 30, bh - 56), "м/с", font=F(34, True), fill=(255, 255, 255, int(210 * q)), anchor="rm")
            ux = rd.textlength("м/с", font=F(34, True))
            rd.text((bw - 30 - ux - 10, bh - 56), fnum(wind), font=F(58, True), fill=(255, 255, 255, a), anchor="rm")
            nx = rd.textlength(fnum(wind), font=F(58, True))
            rd.text((bw - 30 - ux - 10 - nx - 18, bh - 56), "ВЕТЕР", font=F(28, True), fill=(255, 255, 255, int(200 * q)), anchor="rm")
        mask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], 34, fill=255)
        img.paste(reg, (bx0, by0), mask)
        d.rounded_rectangle([bx0, by0, bx1, by1], 34, outline=C_SEA + (90,), width=3)
        # шкала высоты волн: 50 см уже заметная волна, выше 1 м шторм
        gx, gt, gb = 955, 300, 640
        gmax = max(150, int(math.ceil(((cm or 0) * 1.2) / 50.0)) * 50)

        def gy(v):
            return gb - (gb - gt) * v / gmax
        d.line([(gx, gb), (gx, gt)], fill=(255, 255, 255, 60), width=4)
        d.line([(gx, gy(100)), (gx, gt)], fill=(255, 110, 110, 120), width=4)
        for v in range(0, gmax + 1, 50):
            d.line([(gx - 12, gy(v)), (gx + 12, gy(v))], fill=(255, 255, 255, 110), width=2)
            d.text((gx - 20, gy(v)), "%d" % v, font=F(24), fill=(170, 195, 230), anchor="rm")
        d.text((gx, gt - 22), "см", font=F(24, True), fill=(170, 195, 230), anchor="mm")
        d.text((gx + 14, gy(100) - 18), "шторм", font=F(22, True), fill=(255, 140, 140, 230), anchor="rm")
        if cm is not None:
            my = gb - (gb - gy(cm)) * q
            d.line([(gx, gb), (gx, my)], fill=C_SEA + (255,), width=8)
            for r_, a_ in ((24, 40), (16, 90)):
                d.ellipse([gx - r_, my - r_, gx + r_, my + r_], fill=C_SEA + (a_,))
            d.ellipse([gx - 10, my - 10, gx + 10, my + 10], fill=(255, 255, 255, 255))

    # --- прогноз высоты волн (хвост регулярной сводки): график по часам, значение как в тексте
    def s_wave(self, img, d, tl, p):
        D = self.data
        ws = D["wave_series"]   # высота, м, по часам окна прогноза
        cms = [x * 100.0 for x in ws]
        mx = max(cms)
        col = C_SEA
        scm = D.get("wave_shown_cm", mx)   # значение как в тексте (то же округление)
        unit_cm = scm < 100
        mx = max(mx, scm)
        top = max(50.0, math.ceil(mx * 1.15 / 50.0) * 50)
        vmin, vmax = 0.0, float(top)
        if "layer" not in self.cache:
            self.cache["layer"], self.cache["dense"] = line_layer(cms, vmin, vmax, CH_X1 - CH_X0, CH_Y1 - CH_Y0, col, mono=True)
        lay, dense = self.cache["layer"], self.cache["dense"]
        big = fnum(lerp(0, scm, p)) if unit_cm else fnum(lerp(0, scm / 100.0, p), 1)
        pk = D["hours"][cms.index(max(cms))] if len(D["hours"]) == len(cms) else None
        sub = "высота волн, см · максимум" + ((" " + when(pk)) if pk else "")
        self.head(d, TOPIC_LABEL["wave"], big, "см" if unit_cm else "м", sub, col, p)
        axes(d, D["hours"], vmin, vmax, lambda v: fnum(v), col)
        if vmax > 100:   # порог шторма
            y = CH_Y1 - (CH_Y1 - CH_Y0) * 100.0 / vmax
            d.line([(CH_X0, y), (CH_X1, y)], fill=(255, 110, 110, 150), width=3)
            d.text((CH_X1 - 8, y - 18), "шторм", font=F(24, True), fill=(255, 140, 140, 230), anchor="rm")
        wpx = max(2, int(lay.width * p))
        img.paste(lay.crop((0, 0, wpx, lay.height)), (CH_X0, CH_Y0 - LPAD), lay.crop((0, 0, wpx, lay.height)))
        gx, gy = CH_X0 + wpx, CH_Y0 + y_at(dense, wpx)
        for r, a in ((30, 40), (20, 80)):
            d.ellipse([gx - r, gy - r, gx + r, gy + r], fill=col + (a,))
        d.ellipse([gx - 11, gy - 11, gx + 11, gy + 11], fill=(255, 255, 255, 255))

    # --- облачность по ярусам
    def s_sky(self, img, d, tl, p):
        D = self.data
        tot, lm, hi = D["cloud"], D.get("cloud_lm"), D.get("cloud_hi")
        word = D.get("sky") or "облачность"
        d.text((54, 54), TOPIC_LABEL["sky"], font=F(34, True), fill=C_SKY, anchor="lm")
        d.text((54 + d.textlength(TOPIC_LABEL["sky"], font=F(34, True)) + 18, 54), "·  " + D["span"], font=F(30), fill=(150, 180, 220), anchor="lm")
        big = word[:1].upper() + word[1:]
        fs_ = 104 if len(big) < 14 else 84
        while fs_ > 40 and d.textlength(big, font=F(fs_, True)) > W - 108:   # длинная подпись («Малооблачно, затем облачно») должна уместиться
            fs_ -= 4
        d.text((54, 150), big, font=F(fs_, True), fill=(255, 255, 255), anchor="lm")
        both = lm is not None and hi is not None
        d.text((56, 232), "облака, %" if both else "доля неба, закрытого облаками, %", font=F(36), fill=(200, 215, 240), anchor="lm")
        axes(d, D["hours"], 0, 100, lambda v: fnum(v), C_SKY)
        w, h = CH_X1 - CH_X0, CH_Y1 - CH_Y0
        if "L" not in self.cache:
            L = []
            if hi is not None:
                L.append(line_layer(hi, 0, 100, w, h, (120, 170, 255), fill_alpha=90, mono=True)[0])
            if lm is not None:
                L.append(line_layer(lm, 0, 100, w, h, (245, 248, 255), fill_alpha=150, mono=True)[0])
            if hi is None and lm is None:
                L.append(line_layer(tot, 0, 100, w, h, (245, 248, 255), fill_alpha=150, mono=True)[0])
            self.cache["L"] = L
        wpx = max(2, int(w * p))
        for lay in self.cache["L"]:
            c = lay.crop((0, 0, wpx, lay.height))
            img.paste(c, (CH_X0, CH_Y0 - LPAD), c)
        if both:   # легенда ярусов в строке подзаголовка (внизу она накладывалась на подписи часов)
            x = 250
            for txt, col in (("низкая и средняя", (245, 248, 255)), ("верхняя", (120, 170, 255))):
                d.ellipse([x, 221, x + 22, 243], fill=col + (255,))
                d.text((x + 32, 232), txt, font=F(30), fill=(210, 225, 245), anchor="lm")
                x += 32 + int(d.textlength(txt, font=F(30))) + 36

    # --- «Сейчас за окном»: окно с видом на небо и по очереди приборы (термометр, роза ветров, барометр, капля, видимость)
    NOW_COL = {"sky": C_SKY, "temp": C_TEMP, "wind": C_WIND, "press": C_PRESS, "hum": (120, 190, 255), "vis": (255, 214, 120), "pmm": C_RAIN, "snow": (225, 236, 255)}

    def s_now(self, img, d, tl, p):
        N = self.data["now"]
        marks = [m for m in (getattr(self, "marks", None) or []) if m[0] in N["items"]] or [(k, 0.0) for k in N["items"]]
        dur = max(1.0, getattr(self, "dur", 20.0))
        starts = [max(0.0, m[1]) * dur for m in marks]
        starts[0] = 0.0
        idx = max(i for i, s0 in enumerate(starts) if tl >= s0 - 1e-6)
        key, ph = marks[idx][0], tl - starts[idx]
        q = ease(ph / 0.9)
        a_in = ease(ph / 0.35)
        col = self.NOW_COL[key]
        span = N.get("time", "")
        cover, kind, vis = N.get("cover", 0.5), N.get("precip"), N.get("vis")
        night = N.get("night", False)
        wsp = N.get("wind") or 0.0
        # ---- заголовок текущего значения
        lay = Image.new("RGBA", (W, 262), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay, "RGBA")
        sub, unit = "", ""
        if key == "sky":
            word = N["sky"][:1].upper() + N["sky"][1:]
            ld.text((54, 54), "СЕЙЧАС", font=F(34, True), fill=col, anchor="lm")
            ld.text((54 + ld.textlength("СЕЙЧАС", font=F(34, True)) + 18, 54), "·  " + span, font=F(30), fill=(150, 180, 220), anchor="lm")
            ld.text((54, 150), word, font=F(104 if len(word) < 14 else 70, True), fill=(255, 255, 255), anchor="lm")
            ld.text((56, 232), N.get("precip_txt", ""), font=F(36), fill=(200, 215, 240), anchor="lm")
        else:
            if key == "temp":
                self.head(ld, "ТЕМПЕРАТУРА", fsea(lerp(0, N["temp"], q)), "°", "воздух за окном", col, q, span)
            elif key == "wind":
                big = fnum(lerp(0, wsp, q))
                self.head(ld, "ВЕТЕР", big, "м/с", ((N.get("wind_word") or "") + (" · порывы до %s" % fnum(N["gust"]) if N.get("gust") else "")).strip(" ·") or "ветер", col, q, span)
            elif key == "press":
                self.head(ld, "ДАВЛЕНИЕ", fnum(lerp(N["press"] - 6, N["press"], q), 1), "гПа", ((N.get("press_word") or "") + (" · " + N["ptrend"] if N.get("ptrend") else "")).strip(" ·"), col, q, span)
            elif key == "hum":
                self.head(ld, "ВЛАЖНОСТЬ", fnum(lerp(0, N["rh"], q)), "%", "влажность воздуха", col, q, span)
            elif key == "pmm":
                pv = N["pmm"]
                ph_ = N.get("pmm_h") or 0
                self.head(ld, "ОСАДКИ", fnum(lerp(0, pv, q), 1 if pv < 10 else 0), "мм", ("за последние %d ч" % ph_) if ph_ > 1 else "за последний час", col, q, span)
            elif key == "snow":
                sv = N["snow"]
                self.head(ld, "СНЕЖНЫЙ ПОКРОВ", fnum(lerp(0, sv, q)) if sv >= 1 else "<1", "см", "высота снега", col, q, span)
            else:
                v = N["vis"]
                self.head(ld, "ВИДИМОСТЬ", fnum(lerp(0, v, q), 0 if v >= 10 else 1) if v >= 1 else "%d" % round(v * 1000 * q), "км" if v >= 1 else "м", N.get("vis_word", "видимость"), col, q, span)
        if a_in < 1 and idx > 0:
            lay.putalpha(lay.getchannel("A").point(lambda v: int(v * (0.35 + 0.65 * a_in))))
        img.paste(lay, (0, 0), lay)
        # ---- окно: небо, облака, осадки, силуэт города
        bx0, bx1, by0, by1 = 54, 1026, 290, 650
        bw, bh = bx1 - bx0, by1 - by0
        sk = ("n" if night else "d", round(cover, 1), bool(kind))
        if self.cache.get("sk") != sk:
            top_c, bot_c = ((14, 24, 54), (34, 52, 92)) if night else ((70, 132, 206), (160, 198, 232))
            ov_t, ov_b = ((40, 46, 62), (70, 78, 96)) if night else ((98, 108, 124), (150, 158, 170))
            k = min(1.0, cover * (1.0 if cover > 0.4 else 0.6) + (0.15 if kind else 0))
            g = Image.new("RGB", (bw, bh))
            gd = ImageDraw.Draw(g)
            for y in range(bh):
                gd.line([(0, y), (bw, y)], fill=mix(mix(top_c, ov_t, k), mix(bot_c, ov_b, k), y / bh))
            self.cache["sk"], self.cache["grad"] = sk, g
            rg = random.Random(11)
            self.cache["clouds"] = [(rg.uniform(0, bw + 400), rg.uniform(20, 190), rg.uniform(0.7, 1.4), rg.uniform(0.5, 1.2)) for _ in range(max(2, int(2 + cover * 9)))]
            self.cache["stars"] = [(rg.uniform(0, bw), rg.uniform(0, bh * 0.6), rg.uniform(1, 2.6)) for _ in range(60)]
            self.cache["bld"] = []
            x = 0
            while x < bw:
                w_ = rg.randint(50, 120)
                self.cache["bld"].append((x, w_, rg.randint(40, 150), rg.random()))
                x += w_ + rg.randint(0, 14)
            self.cache["parts"] = [(rg.uniform(0, bw), rg.uniform(0, bh), rg.uniform(0.7, 1.3), rg.uniform(0.6, 1.0), rg.uniform(0, 6.28)) for _ in range(90)]
        reg = self.cache["grad"].copy()   # RGB: ImageDraw в режиме RGBA смешивает прозрачные фигуры (дымка, облака) только на RGB-основе; на RGBA они затирали пикселы плоским цветом
        rd = ImageDraw.Draw(reg, "RGBA")
        if night and cover < 0.6:
            for sx, sy, sr in self.cache["stars"]:
                rd.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 255, 255, int(200 * (1 - cover))))
        if cover < 0.85 and not N.get("fog"):
            sx_, sy_ = bw * 0.80, 92
            if night:
                rd.ellipse([sx_ - 34, sy_ - 34, sx_ + 34, sy_ + 34], fill=(235, 240, 255, int(255 * (1 - cover))))
                rd.ellipse([sx_ - 14, sy_ - 40, sx_ + 54, sy_ + 28], fill=self.cache["grad"].getpixel((int(sx_), int(sy_))) + (int(255 * (1 - cover)),))
            else:
                for r_, a_ in ((90, 30), (64, 60), (46, 255)):
                    rd.ellipse([sx_ - r_, sy_ - r_, sx_ + r_, sy_ + r_], fill=(255, 236, 160, int(a_ * (1 - cover * 0.9))))
        cc = (200, 206, 218) if cover > 0.7 else (246, 249, 255)
        if night:
            cc = tuple(int(c_ * 0.5) for c_ in cc)
        drift = 10 + 16 * wsp
        for cx0, cy0, sc, al in self.cache["clouds"]:
            cx_ = (cx0 + tl * drift * sc) % (bw + 400) - 200
            a_ = int(min(230, 120 + 160 * cover) * al * (0.6 if cover < 0.4 else 1))
            for ox, oy, rx, ry in ((0, 0, 110, 38), (-70, 12, 80, 30), (72, 10, 90, 32), (10, -22, 70, 34)):
                rd.ellipse([cx_ + (ox - rx) * sc, cy0 + (oy - ry) * sc, cx_ + (ox + rx) * sc, cy0 + (oy + ry) * sc], fill=cc + (a_,))
        if N.get("high"):
            rd.rectangle([0, 0, bw, bh], fill=(235, 240, 250, 38))
        if kind:
            for px, py, sp, sz, ph_ in self.cache["parts"]:
                if kind == "snow":
                    y = (py + tl * 70 * sp) % bh
                    x = (px + 26 * math.sin(tl * 1.2 * sp + ph_)) % bw
                    r_ = 3 + 3 * sz
                    rd.ellipse([x - r_, y - r_, x + r_, y + r_], fill=(240, 247, 255, int(200 * sz)))
                else:
                    y = (py + tl * 520 * sp) % bh
                    x = (px + y * 0.16) % bw
                    ln = 20 + 20 * sz
                    rd.line([(x, y), (x - ln * 0.16, y - ln)], fill=C_RAIN + (int(190 * sz),), width=3)
        hz = 0.75 * max(0.0, 1 - (vis if vis is not None else 20) / 12.0) + (0.35 if N.get("fog") else 0)
        for bx, w_, h_, sh in self.cache["bld"]:
            far = 0.35 + 0.65 * sh
            bc = mix((12, 20, 38), (60, 74, 98), 1 - far) if night else mix((38, 52, 78), (110, 128, 156), 1 - far)
            rd.rectangle([bx, bh - h_ * (0.6 + 0.6 * sh), bx + w_, bh], fill=bc + (255,))
            for wy in range(int(bh - h_ * (0.6 + 0.6 * sh)) + 12, bh - 10, 22):
                for wx in range(int(bx) + 10, int(bx + w_) - 10, 18):
                    if (wx * 7 + wy * 13) % 5 < 2:
                        rd.rectangle([wx, wy, wx + 7, wy + 10], fill=((255, 222, 140, 150) if night else (210, 226, 250, 60)))
        if hz > 0.02:
            rd.rectangle([0, 0, bw, bh], fill=(200, 210, 224, int(255 * min(0.8, hz))))
        # приборная панель справа
        px0, py0, px1, py1 = bw - 360, 20, bw - 20, bh - 20
        rd.rounded_rectangle([px0, py0, px1, py1], 28, fill=(8, 16, 38, 238), outline=col + (150,), width=3)
        cx, cy = (px0 + px1) / 2, (py0 + py1) / 2 + 6
        self.instrument(reg, rd, key, N, cx, cy, q, tl, col)
        # рамка, переплёт и подоконник
        mask = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw - 1, bh - 1], 30, fill=255)
        img.paste(reg, (bx0, by0), mask)
        d.rounded_rectangle([bx0, by0, bx1, by1], 30, outline=(214, 226, 246, 215), width=10)
        d.line([(bx0 + (bw - 380) / 2 - 10, by0), (bx0 + (bw - 380) / 2 - 10, by1)], fill=(214, 226, 246, 190), width=8)
        d.rounded_rectangle([bx0 - 18, by1 + 4, bx1 + 18, by1 + 26], 10, fill=(176, 190, 214, 230))
        # плитки уже прочитанных значений
        names = {"sky": "НЕБО", "temp": "ТЕМПЕРАТУРА", "wind": "ВЕТЕР", "press": "ДАВЛЕНИЕ", "hum": "ВЛАЖНОСТЬ", "vis": "ВИДИМОСТЬ", "pmm": "ОСАДКИ", "snow": "СНЕГ"}
        vals = {"pmm": ("%s мм" % fnum(N["pmm"], 1 if N["pmm"] < 10 else 0)) if "pmm" in N else "", "snow": (("%d см" % round(N["snow"])) if N["snow"] >= 1 else "<1 см") if "snow" in N else "", "sky": N["sky"][:1].upper() + N["sky"][1:] if "sky" in N else "", "temp": ("%s°" % fsea(N["temp"])) if "temp" in N else "",
                "wind": ("%s м/с" % fnum(wsp)) if "wind" in N else "", "press": ("%s гПа" % fnum(N["press"], 0)) if "press" in N else "",
                "hum": ("%d%%" % round(N["rh"])) if "rh" in N else "", "vis": ("%s км" % fnum(N["vis"], 0 if N["vis"] >= 10 else 1)) if N.get("vis") is not None and N["vis"] >= 1 else (("%d м" % round(N["vis"] * 1000)) if N.get("vis") is not None else "")}
        order = [k for k in ("sky", "temp", "wind", "press", "hum", "vis", "pmm", "snow") if k in N["items"]]
        tw, th, gx_, gy_ = 312, 82, 18, 14
        for i, k in enumerate(order):
            t0_ = next((starts[j] for j, m in enumerate(marks) if m[0] == k), None)
            if t0_ is None or tl < t0_:
                continue
            a = ease((tl - t0_) / 0.5)
            r_, c_ = divmod(i, 3)
            x0, y0 = 54 + c_ * (tw + gx_), 698 + r_ * (th + gy_) + (1 - a) * 20
            cl_ = self.NOW_COL[k]
            on = k == key
            rounded(d, [x0, y0, x0 + tw, y0 + th], 24, fill=cl_ + (int((60 if on else 22) * a),), outline=cl_ + (int((255 if on else 110) * a),), width=4 if on else 2)
            d.text((x0 + 22, y0 + 22), names[k], font=F(24, True), fill=cl_ + (int(255 * a),), anchor="lm")
            vf = F(44 if len(vals[k]) < 11 else 34 if len(vals[k]) < 15 else 27, True)
            d.text((x0 + tw / 2, y0 + 56), vals[k], font=vf, fill=(255, 255, 255, int(255 * a)), anchor="mm")

    def instrument(self, reg, rd, key, N, cx, cy, q, tl, col):
        if key == "temp":
            t = N["temp"]
            vmin = min(-20, math.floor(t / 10.0) * 10 - 10)
            vmax = max(40, math.ceil(t / 10.0) * 10 + 10)
            top, bot = cy - 130, cy + 95
            f = (t - vmin) / float(vmax - vmin)
            lvl = bot - (bot - top) * f * q
            rd.rounded_rectangle([cx - 11, top, cx + 11, bot], 11, fill=(255, 255, 255, 40), outline=(255, 255, 255, 120), width=3)
            rd.ellipse([cx - 30, bot - 6, cx + 30, bot + 54], fill=col + (255,))
            rd.rounded_rectangle([cx - 6, lvl, cx + 6, bot + 4], 6, fill=col + (255,))
            for v in range(int(vmin), int(vmax) + 1, 10):
                y = bot - (bot - top) * (v - vmin) / float(vmax - vmin)
                zero = v == 0
                rd.line([(cx + 20, y), (cx + (46 if zero else 34), y)], fill=(255, 255, 255, 230 if zero else 120), width=3 if zero else 2)
                rd.text((cx + 54, y), fnum(v), font=F(26, zero), fill=(210, 224, 246, 255 if zero else 170), anchor="lm")
        elif key == "wind":
            r = 98
            rd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 110), width=4)
            for i, lab in enumerate(("С", "В", "Ю", "З")):
                a = math.radians(90 * i)
                rd.text((cx + (r - 22) * math.sin(a), cy - (r - 22) * math.cos(a)), lab, font=F(30, True), fill=(210, 224, 246, 255), anchor="mm")
            if N.get("wind", 0) >= 0.3 and N.get("wind_dir") is not None:
                th_ = math.radians(N["wind_dir"] - 70 * (1 - q) + 8 * math.sin(tl * 2.2) * q)
                ux, uy = math.sin(th_), -math.cos(th_)
                tip = (cx + ux * 76, cy + uy * 76)       # стрелка как у флюгера: остриё на стороне, ОТКУДА дует ветер
                tail = (cx - ux * 58, cy - uy * 58)
                hx, hy = -uy, ux
                rd.line([tail, (tip[0] - ux * 20, tip[1] - uy * 20)], fill=col + (255,), width=12)
                rd.polygon([tip, (tip[0] - ux * 34 + hx * 24, tip[1] - uy * 34 + hy * 24), (tip[0] - ux * 34 - hx * 24, tip[1] - uy * 34 - hy * 24)], fill=col + (255,))
                rd.ellipse([tail[0] - 9, tail[1] - 9, tail[0] + 9, tail[1] + 9], fill=(255, 255, 255, 255))
                frm = ("с севера", "с северо-востока", "с востока", "с юго-востока", "с юга", "с юго-запада", "с запада", "с северо-запада")[int(round(N["wind_dir"] / 45.0)) % 8]
                rd.text((cx, cy + r + 26), "ветер дует " + frm, font=F(24), fill=(210, 224, 246, 235), anchor="mm")
            else:
                rd.text((cx, cy), "штиль", font=F(40, True), fill=(255, 255, 255, 255), anchor="mm")
        elif key == "press":
            r = 118
            a0, a1 = -120, 120         # градусы по часовой от «вверх»: дуга 240°, просвет снизу
            pv = N["press"]
            lo, hi = 970, 1050
            for v in range(lo, hi + 1, 10):
                a = math.radians(a0 + (a1 - a0) * (v - lo) / float(hi - lo) - 90)
                big = v % 20 == 0
                rd.line([(cx + (r - (18 if big else 10)) * math.cos(a), cy + (r - (18 if big else 10)) * math.sin(a)), (cx + r * math.cos(a), cy + r * math.sin(a))], fill=(255, 255, 255, 190 if big else 100), width=3)
                if v in (980, 1000, 1020, 1040):
                    rd.text((cx + (r - 42) * math.cos(a), cy + (r - 42) * math.sin(a)), str(v), font=F(22), fill=(210, 224, 246, 220), anchor="mm")
            rd.arc([cx - r, cy - r, cx + r, cy + r], a0 - 90, a1 - 90, fill=(255, 255, 255, 90), width=4)
            vv = lo + (min(max(pv, lo), hi) - lo) * q
            a = math.radians(a0 + (a1 - a0) * (vv - lo) / float(hi - lo) - 90)
            rd.line([(cx, cy), (cx + (r - 26) * math.cos(a), cy + (r - 26) * math.sin(a))], fill=col + (255,), width=8)
            rd.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(255, 255, 255, 255))
            tr = N.get("ptrend_dir", 0)
            ax, ay = cx, cy + 82
            if tr:
                dy_ = -26 * tr * q
                rd.line([(ax - 30, ay - dy_), (ax + 30, ay + dy_)], fill=col + (255,), width=8)
                ex, ey = ax + 30, ay + dy_
                ang = math.atan2(dy_ * 2, 60)
                for s_ in (-0.6, 0.6):
                    rd.line([(ex, ey), (ex - 24 * math.cos(ang + s_), ey - 24 * math.sin(ang + s_))], fill=col + (255,), width=8)
            else:
                rd.line([(ax - 30, ay), (ax + 30, ay)], fill=col + (255,), width=8)
        elif key == "hum":
            r = 76
            m = Image.new("L", (int(2 * r + 40), int(2 * r + 130)), 0)
            md = ImageDraw.Draw(m)
            mcx, mcy = r + 20, r + 90
            md.ellipse([mcx - r, mcy - r, mcx + r, mcy + r], fill=255)
            md.polygon([(mcx, 8), (mcx - r * 0.87, mcy - r * 0.5), (mcx + r * 0.87, mcy - r * 0.5)], fill=255)
            fl = Image.new("RGBA", m.size, (255, 255, 255, 30))
            fd = ImageDraw.Draw(fl)
            top_y, bot_y = 8, mcy + r
            lvl = bot_y - (bot_y - top_y) * N["rh"] / 100.0 * q
            pts = [(x, lvl + 5 * math.sin(x / 14.0 + tl * 3)) for x in range(0, m.size[0] + 1, 4)]
            fd.polygon(pts + [(m.size[0], m.size[1]), (0, m.size[1])], fill=col + (235,))
            lay = Image.new("RGBA", m.size, (0, 0, 0, 0))
            lay.paste(fl, (0, 0), m)
            ImageDraw.Draw(lay).line([(mcx - r * 0.87, mcy - r * 0.5), (mcx, 8), (mcx + r * 0.87, mcy - r * 0.5)], fill=(255, 255, 255, 190), width=4)
            ImageDraw.Draw(lay).arc([mcx - r, mcy - r, mcx + r, mcy + r], -30, 210, fill=(255, 255, 255, 190), width=4)
            reg.paste(lay, (int(cx - m.size[0] / 2), int(cy - m.size[1] / 2)), lay)
        elif key == "pmm":
            v = N["pmm"]
            mx = 5 if v <= 5 else 10 if v <= 10 else 20 if v <= 20 else 50 if v <= 50 else 100
            top, bot, w_ = cy - 120, cy + 90, 34
            def ly(fr):
                return bot - 6 - (bot - top - 14) * fr
            rd.rounded_rectangle([cx - w_, top, cx + w_, bot], 14, fill=(255, 255, 255, 28), outline=(255, 255, 255, 190), width=5)
            rd.rounded_rectangle([cx - w_ + 6, ly(min(v / float(mx), 1.0) * q), cx + w_ - 6, bot - 6], 8, fill=col + (235,))
            for k in range(6):
                yy = ly(k / 5.0)
                rd.line([(cx + w_, yy), (cx + w_ + 14, yy)], fill=(255, 255, 255, 170), width=3)
                rd.text((cx + w_ + 22, yy), fnum(mx * k / 5.0, 0 if mx >= 10 else 1), font=F(22), fill=(210, 224, 246, 210), anchor="lm")
            rd.text((cx - w_ - 16, top + 6), "мм", font=F(22, True), fill=(210, 224, 246, 220), anchor="rm")
        elif key == "snow":
            v = N["snow"]
            mx = 10 if v <= 10 else 20 if v <= 20 else 50 if v <= 50 else 100
            base_y, h_ = cy + 90, 200
            rx = cx + 80
            rd.line([(rx, base_y), (rx, base_y - h_)], fill=(255, 255, 255, 170), width=4)
            for k in range(6):
                yy = base_y - h_ * k / 5.0
                rd.line([(rx - 14, yy), (rx, yy)], fill=(255, 255, 255, 170), width=3)
                rd.text((rx + 14, yy), fnum(mx * k / 5.0, 0), font=F(22), fill=(210, 224, 246, 210), anchor="lm")
            rd.text((rx + 14, base_y - h_ - 30), "см", font=F(22, True), fill=(210, 224, 246, 220), anchor="lm")
            sh = max(8.0, h_ * min(max(v, 0.5) / float(mx), 1.0) * q)
            rd.rectangle([cx - 150, base_y, cx + 70, base_y + 14], fill=(120, 100, 80, 230))
            rd.rounded_rectangle([cx - 140, base_y - sh, cx + 60, base_y], 18, fill=(240, 246, 255, 245))
            span_ = max(30.0, (base_y - sh - 12) - (cy - 130))
            for i_ in range(7):
                fx = cx - 120 + i_ * 30
                fy = cy - 130 + ((tl * 55 + i_ * 47) % span_)
                rd.ellipse([fx - 5, fy - 5, fx + 5, fy + 5], fill=(255, 255, 255, 230))
        elif key == "vis":
            v = N["vis"]
            bar_w = 280
            x0, y = cx - bar_w / 2, cy + 40
            rd.rounded_rectangle([x0, y - 7, x0 + bar_w, y + 7], 7, fill=(255, 255, 255, 60))
            ticks = (0, 1, 5, 10, 20, 30)
            def pos(k):
                return x0 + bar_w * math.sqrt(min(max(k, 0.0), 30.0) / 30.0)
            for k in ticks:
                rd.line([(pos(k), y - 14), (pos(k), y + 14)], fill=(255, 255, 255, 150), width=3)
                rd.text((pos(k), y + 34), "%d" % k, font=F(22), fill=(210, 224, 246, 200), anchor="mm")
            rd.text((x0 + bar_w, y + 62), "км", font=F(22, True), fill=(210, 224, 246, 220), anchor="rm")
            mx = x0 + (pos(v) - x0) * q
            rd.ellipse([mx - 14, y - 14, mx + 14, y + 14], fill=col + (255,))
            ey = cy - 60
            rd.ellipse([cx - 70, ey - 36, cx + 70, ey + 36], outline=(255, 255, 255, 230), width=7)
            rd.ellipse([cx - 22, ey - 22, cx + 22, ey + 22], fill=col + (255,))
            rd.ellipse([cx - 8, ey - 8, cx + 8, ey + 8], fill=(10, 18, 40, 255))
        else:   # sky: круг «доля неба в облаках»
            r = 100
            rd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 30), outline=(255, 255, 255, 150), width=4)
            cv = N.get("cover", 0.5) * q
            if cv >= 0.99:
                rd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (235,))
            elif cv > 0.01:
                rd.pieslice([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * cv, fill=col + (235,))
            rd.text((cx, cy + r + 34), "доля неба под облаками", font=F(24), fill=(210, 224, 246, 230), anchor="mm")

    # --- вступление: заголовок и четыре плитки
    def s_intro(self, img, d, tl, p):
        D = self.data
        d.text((54, 54), D.get("label", "УТРЕННИЙ ВЫПУСК"), font=F(34, True), fill=C_INTRO, anchor="lm")
        d.text((54, 112), D["date"], font=F(40), fill=(200, 215, 240), anchor="lm")
        lines = D["headline_lines"]
        y = 200
        for ln in lines:
            d.text((54, y), ln, font=F(70, True), fill=(255, 255, 255), anchor="lm")
            y += 84
        tiles = D["tiles"]
        ty0 = max(y + 40, 440)
        tw, th, gap = 480, 190, 24
        for k, (lab, val, unit, col) in enumerate(tiles):
            c, r = k % 2, k // 2
            q = ease(p * 1.8 - k * 0.22)
            if q <= 0:
                continue
            x0, y0 = 54 + c * (tw + gap), ty0 + r * (th + gap) + (1 - q) * 40
            rounded(d, [x0, y0, x0 + tw, y0 + th], 30, fill=(255, 255, 255, int(26 * q)), outline=col + (int(150 * q),), width=3)
            d.text((x0 + 30, y0 + 40), lab, font=F(32, True), fill=col + (int(255 * q),), anchor="lm")
            shown = val if not isinstance(val, (int, float)) else fnum(lerp(0, val, q), 0 if abs(val) >= 10 else 1)
            if isinstance(val, (int, float)) and lab.startswith("МАКС"):
                shown = ftemp1(val) if D.get("tdec") and q > 0.97 else ftemp(lerp(0, val, q))
            vs = 62 if isinstance(val, str) else 92   # слово («нет»/«немає», «морось») крупнее чисел выглядело грубо
            d.text((x0 + 30, y0 + 124), shown, font=F(vs, True), fill=(255, 255, 255, int(255 * q)), anchor="lm")
            d.text((x0 + 34 + d.textlength(shown, font=F(92, True)), y0 + 140), unit, font=F(40, True), fill=col + (int(255 * q),), anchor="lm")


# ---------------------------------------------------------------- плашки «главные факты»
def draw_chips(d, chips, t, seen, active):
    """chips: [(topic, label, value)]; seen[topic] = время первого показа."""
    cw, chh, gap = CHIP_W, 74, CHIP_GAP
    for k, (topic, lab, val) in enumerate(chips):
        t0 = seen.get(topic)
        if t0 is None or t < t0:
            continue
        a = ease((t - t0) / 0.5)
        c, r = k % 2, k // 2
        x0, y0 = 54 + c * (cw + gap), 712 + r * (chh + gap) + (1 - a) * 24
        col = TOPIC_COLOR[topic]
        on = topic == active
        rounded(d, [x0, y0, x0 + cw, y0 + chh], 24, fill=col + (int((60 if on else 22) * a),), outline=col + (int((255 if on else 110) * a),), width=4 if on else 2)
        d.text((x0 + 26, y0 + chh / 2), lab, font=F(30, True), fill=col + (int(255 * a),), anchor="lm")
        d.text((x0 + cw - 26, y0 + chh / 2), val, font=F(40, True), fill=(255, 255, 255, int(255 * a)), anchor="rm")


# ---------------------------------------------------------------- текст
_NUM = re.compile(r"\d")


def wrap(draw, text, font, maxw):
    out, cur = [], []
    for w in text.split():
        t = " ".join(cur + [w])
        if draw.textlength(t, font=font) > maxw and cur:
            out.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        out.append(" ".join(cur))
    return out


def line_img(draw_ref, line, bright, accent=(255, 214, 120)):
    f, fb = F(FONT_PX), F(FONT_PX, True)
    im = Image.new("RGBA", (TX1 - TX0 + 20, LINE_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.raw = True
    x = 0
    for w in line.split():
        hot = bool(_NUM.search(w))
        ft = fb if hot else f
        col = (accent if hot else (255, 255, 255)) if bright else ((accent[0], accent[1], accent[2]) if hot else (190, 205, 228))
        alpha = 255 if bright else 120
        d.text((x, LINE_H // 2), w, font=ft, fill=col + (alpha,), anchor="lm")
        x += d.textlength(w + " ", font=ft)
    return im


class TextTrack:
    def __init__(self, paragraphs):
        dummy = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        dummy.raw = True
        self.lines, self.paras, self.pw = [], [], []
        y = 0
        for para in paragraphs:
            ls = []
            for sub_ in para.split("\n"):
                ls += wrap(dummy, sub_, F(FONT_PX), TX1 - TX0)
            top = y
            wp = []   # по словам абзаца: (y строки, номер слова в строке, слов в строке)
            for ln in ls:
                self.lines.append((y, ln))
                nw = len(ln.split())
                wp += [(y, j, nw) for j in range(nw)]
                y += LINE_H
            self.pw.append(wp)
            self.paras.append((top, y, len(ls)))
            y += 44
        self.total = y
        self.dim = {}
        self.bri = {}

    def word_y(self, ip, idx, frac):
        """y читаемой точки внутри строки слова idx (frac — доля слова): непрерывно по тексту, строка с подсветкой совпадает со строкой слова."""
        wp = self.pw[ip]
        if not wp:
            return self.anchor(ip, 0.0)
        y, j, n = wp[max(0, min(idx, len(wp) - 1))]
        return y + LINE_H * min(0.98, (j + max(0.0, min(1.0, frac))) / float(n))

    def anchor(self, ip, frac):
        top, bot, _ = self.paras[ip]
        return top + (bot - top) * max(0.0, min(1.0, frac))

    def render(self, img, scroll, cur_y):
        """scroll: y в ленте, лежащий на READ_Y окна; cur_y: y читаемой точки (для подсветки строки)."""
        d_top = scroll - READ_Y
        win = TEXT_BOT - TEXT_TOP
        for i, (y, ln) in enumerate(self.lines):
            py = y - d_top
            if py < -LINE_H or py > win:
                continue
            on = y <= cur_y < y + LINE_H
            store = self.bri if on else self.dim
            if i not in store:
                store[i] = line_img(None, ln, on)
            im = store[i]
            img.paste(im, (TX0, int(py)), im)


def edge_fades(img):
    for k in range(70):
        a = int(255 * (1 - k / 70) ** 1.6)
        ImageDraw.Draw(img).line([(0, TEXT_TOP + k), (W, TEXT_TOP + k)], fill=grad(TEXT_TOP + k))
    # плавное исчезновение текста у краёв делаем маской поверх готового кадра (см. render_video)


def make_fade_mask():
    h = TEXT_BOT - TEXT_TOP
    m = Image.new("L", (W, h), 255)
    d = ImageDraw.Draw(m)
    for k in range(90):
        d.line([(0, k), (W, k)], fill=int(255 * (k / 90) ** 1.3))
    for k in range(150):
        d.line([(0, h - 1 - k), (W, h - 1 - k)], fill=int(255 * (k / 150) ** 1.3))
    return m


# ---------------------------------------------------------------- сценарий (темы по предложениям)
KEYS = [("hum", r"влажност"),
        ("wave", r"волн|море почти гладк|рябь"),
        ("rain", r"дожд|осадк|снег|ливен|морос|гроз|зонт|мокр|сухо|без осадков"),
        ("wind", r"ветер|ветр|порыв|м/с|шторм|штиль|сквозняк"),
        ("press", r"давлен|гпа|фронт|барометр|ложбин|циклон|антициклон"),
        ("temp", r"градус|°|тепл|холод|температур|мороз|заморозк|термометр|прохлад|жар|потепл|похолод"),
        ("sky", r"облач|ясно|пасмурн|солнц|небо|тучи|прояснен|перист|высок\w+ облач")]


def topic_of(sentence, prev):
    s = sentence.lower()
    if _SEA_SENT(sentence):
        return "sea"
    best, bc = None, 0
    for t, pat in KEYS:
        c = len(re.findall(pat, s))
        if t == "rain":   # «осадков не наблюдается», «без осадков», «сухо» про небо не меньше, чем про дождь: вес вдвое меньше
            c -= 0.5 * len(re.findall(r"без осадков|осадков не |нет осадков|сухо", s))
        if c > bc:
            best, bc = t, c
    return best or ("press" if prev == "hum" else prev)   # фраза про волны после влажности возвращается к давлению


MULTI_DAY = re.compile(r"\bтри дня\b|\bтри дней\b|\bтрёх дней\b|\b3 дня\b|ближайш\w+\s+(?:три\s+)?дн", re.I)
SEA_HDR = re.compile(r"\s*(на море|на побережье|над морем)\b", re.I)


def is_sea_para(p):
    """Абзац целиком про море: «На море…», «На побережье…» или начинается словом «Море» и говорит о волнах («Море дало +3,3°C, волны…»)."""
    return bool(SEA_HDR.match(p) or (re.match(r"\W*мор(?:е|я)\b", p, re.I) and re.search(r"волн", p, re.I)))


def _SEA_SENT(x):
    """Предложение про море, где названы и волны, и вода: «Море неспокойное: волны 1,4 м, вода +4,3°C»."""
    low = x.lower()
    return bool(re.search(r"\bмор(?:е|я|ем|ю)\b|морск", low) and re.search(r"волн", low) and re.search(r"\bвод[аы]\b", low))   # и в показанном тексте (цифры), и в озвучке (числа словами)


def sea_facts(paras):
    """Морские числа из показанного текста: высота волн (см), температура воды, ветер у моря. -> dict или None."""
    txt = "\n\n".join(paras)
    sp = next((p for p in paras if is_sea_para(p)), "")
    if not sp:   # нет абзаца «На море»: фраза про море с числами внутри общего абзаца («Море неспокойное: волны 1,4 м, вода +4,3°C»)
        sp = next((x for x in split_sentences(txt) if _SEA_SENT(x)), "")
    out = {}
    WV = re.compile(r"(\d+(?:[.,]\d+)?)\s*(сантиметр\w*|см\b|метр\w*|м\b(?!/))")

    def _cm(m):
        v = float(m.group(1).replace(",", "."))
        return v * (100 if m.group(2).startswith(("метр", "м")) and not m.group(2).startswith("мм") else 1)
    for s_ in split_sentences(sp):   # абзац «На море»: «высота около 1,2 метра», «волны около 40 сантиметров»
        if re.search(r"волн|высот", s_.lower()):
            m = WV.search(s_)
            if m:
                out["wave_cm"] = _cm(m)
                break
    if "wave_cm" not in out:
        for s_ in split_sentences(txt):
            if "волн" in s_.lower() and not re.search(r"останутся|поднимутся|уменьшатся|усилятся|ослабнут", s_.lower()):
                m = WV.search(s_)
                if m:
                    out["wave_cm"] = _cm(m)
                    break
    m = re.search(r"воды\s*[—–-]\s*([+\-−–]?\d+(?:[.,]\d+)?)\s*°", txt) or re.search(r"\bвода\s*([+\-−–]?\d+(?:[.,]\d+)?)\s*°", txt)
    if m:
        out["sst"] = float(m.group(1).replace(",", ".").replace("−", "-").replace("–", "-"))
    lead = re.match(r"\W*Мор[ея][^,.;:\d+\-−]*?([+\-−]\d+(?:,\d+)?)\s*°", sp)   # «Море дало +3,3°C»: вода названа первой
    if lead and "sst" not in out:
        out["sst"] = float(lead.group(1).replace(",", ".").replace("−", "-"))
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*м/с", sp)
    if m:
        out["wind"] = float(m.group(1).replace(",", "."))
    spl = sp.lower()
    pos = {"wind": sp.find("м/с"), "sst": min([i for i in (spl.find("воды"), spl.find("вода")) if i >= 0] or [-1])}
    wp = min([i for i in (spl.find("волн"), spl.find("высот"), spl.find("гладк")) if i >= 0] or [-1])
    if wp < 0:   # «Море почти гладкое» и т. п.: между ветром и водой, как в тексте
        a_, b_ = pos["wind"], pos["sst"]
        wp = (a_ + b_) / 2.0 if a_ >= 0 and b_ >= 0 else (a_ + 0.5 if a_ >= 0 else (b_ - 0.5 if b_ >= 0 else 0))
    pos["wave"] = wp
    if lead:
        pos["sst"] = 0
    out["order"] = [k for k, _ in sorted(((k, x) for k, x in pos.items() if x >= 0 and (k != "wave" or "wave_cm" in out) and (k == "wave" or k in out)), key=lambda kv: kv[1])]
    return out if len(out) > 1 else None


def precip_facts(paras):
    """Идут ли осадки сейчас (по предложениям вида «идёт дождь», «моросит») и какого они вида: -> (now_kind или None, kind для прогноза)."""
    txt = " ".join(paras)
    now = None
    for s in split_sentences(txt):
        sl = s.lower()
        if re.search(r"\b(идёт|идут|моросит|накрапывает|льёт|сыплет)\b", sl) and re.search(r"дожд|снег|морос|ливен|осадк|град|крупа", sl) and "не идёт" not in sl and "не идут" not in sl and not re.search(r"тает|таян|осадков нет|нет осадков|осадков не |без осадков", sl):
            now = "snow" if re.search(r"снег|крупа|снеж", sl) else "rain"
            break
    low = txt.lower()
    kind = "snow" if len(re.findall(r"снег|снеж|метел", low)) > len(re.findall(r"дожд|ливен|морос|гроз", low)) else "rain"
    return now, kind


def split_sentences(text):
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    return [p for p in parts if p]


NOW_HDR = re.compile(r"\s*сейчас\s+(за окном|в городе)", re.I)
COMPASS = {"северный": 0, "северо-восточный": 45, "восточный": 90, "юго-восточный": 135, "южный": 180, "юго-западный": 225, "западный": 270, "северо-западный": 315}


def _fl(x):
    return float(x.replace(",", ".").replace("−", "-").replace("–", "-"))


def now_uk(N, ru, uk_paras):
    """Свободный текст «сейчас» (небо, осадки у окна) берём из украинского абзаца; числа и картинка остаются по русскому."""
    i = next((k for k, p in enumerate(ru) if k > 0 and NOW_HDR.match(p)), None)
    if i is None or i >= len(uk_paras) or "sky" not in N:
        return
    txt = re.sub(r"^\s*(зараз|наразі)\s+(за вікном|у місті|в місті):?\s*", "", uk_paras[i], flags=re.I).replace("\n", " ").strip()
    first = (split_sentences(txt) or [""])[0]
    part = [x.strip() for x in re.split(r"[,.]", first) if x.strip()]
    if part:
        N["sky"] = part[0].lower()
        if N.get("precip_txt"):
            N["precip_txt"] = (part[1] if len(part) > 1 else "")[:40]


def now_facts(paras):
    """Наблюдения «сейчас» из показанного абзаца «Сейчас за окном / в городе»: -> dict или None, если чисел слишком мало."""
    i = next((k for k, p in enumerate(paras) if k > 0 and NOW_HDR.match(p)), None)
    if i is None:
        return None
    txt = re.sub(r"^\s*сейчас\s+(за окном|в городе):?\s*", "", paras[i], flags=re.I).replace("\n", " ").strip()
    N = {"items": []}
    mt = re.search(r"(\d{1,2}):(\d\d)", paras[0])
    if mt:
        N["time"] = "%02d:%02d" % (int(mt.group(1)), int(mt.group(2)))
        N["night"] = int(mt.group(1)) >= 19 or int(mt.group(1)) < 7
    sents = split_sentences(txt)
    first = sents[0] if sents else ""
    low = first.lower()
    sky = re.split(r"[,.]", first)[0].strip().lower()
    if sky:
        N["sky"] = sky
        cov = 0.5
        for pat, v in ((r"\bясно\b", 0.05), (r"малооблачн", 0.25), (r"переменн", 0.5), (r"с прояснениями", 0.65), (r"пасмурн", 1.0), (r"облачно", 0.85), (r"высок\w+ облачн|перист", 0.7), (r"не видно|туман", 1.0)):
            if re.search(pat, sky):
                cov = v
                break
        N["cover"] = cov
        N["high"] = bool(re.search(r"высок|перист", sky))
        N["fog"] = bool(re.search(r"туман|не видно", sky))
        pk, _ = precip_facts([first])
        N["precip"] = pk
        pt = [x.strip() for x in re.split(r",", first)[1:]]
        N["precip_txt"] = (pt[0].rstrip(".") if pt else "")[:40]
        N["items"].append("sky")
    m = re.search(r"([+\-−–]?\d+(?:[.,]\d+)?)\s*°", txt)
    if m:
        N["temp"] = _fl(m.group(1))
        N["items"].append("temp")
    m = re.search(r"Ветер\s+([а-яё\-]+)[ ,]", txt)
    if re.search(r"штиль|Ветра почти нет", txt):
        N["wind"], N["wind_word"] = 0.0, "штиль"
        N["items"].append("wind")
    elif m and re.search(r"(\d+)\s*м/с", txt):
        N["wind"] = float(re.search(r"(\d+)\s*м/с", txt[m.start():]).group(1))
        N["wind_dir"] = COMPASS.get(m.group(1))
        mw = re.search(r"Ветер\s+[а-яё\-]+,\s*([а-яё ]+?)\s*[—–-]", txt)
        N["wind_word"] = (mw.group(1) if mw else "")
        mg = re.search(r"порывами до\s*(\d+)", txt)
        N["gust"] = float(mg.group(1)) if mg else None
        N["items"].append("wind")
    m = re.search(r"давление\s+([а-яё ]+?)\s*[—–-]\s*(\d{3,4}(?:[.,]\d+)?)\s*гПа(?:,\s*([а-яё ]+?))?(?:,|\.|$)", txt, re.I)
    if m:
        N["press"], N["press_word"] = _fl(m.group(2)), m.group(1).strip()
        tr = (m.group(3) or "").strip()
        N["ptrend"] = tr
        N["ptrend_dir"] = 1 if "раст" in tr else -1 if "пада" in tr else 0
        N["items"].append("press")
    m = re.search(r"влажность воздуха\s+(\d+)\s*%", txt)
    if m:
        N["rh"] = float(m.group(1))
        N["items"].append("hum")
    m = re.search(r"видимость\s+([а-яё]+)\s*[—–-]\s*(\d+(?:[.,]\d+)?)\s*(км|метр\w*|м\b)", txt)
    if m:
        v = _fl(m.group(2))
        N["vis"], N["vis_word"] = (v if m.group(3) == "км" else v / 1000.0), "видимость " + m.group(1)
        N["items"].append("vis")
    m = re.search(r"выпало\s+(\d+(?:[.,]\d+)?)\s*мм\s+осадков", txt)
    if m:
        N["pmm"] = _fl(m.group(1))
        mh = re.search(r"за\s+(?:последние|прошедшие)\s+(\d+)\s+час", txt, re.I)
        N["pmm_h"] = int(mh.group(1)) if mh else 1
        N["items"].append("pmm")
    m = re.search(r"снежн\w+\s+покров\w*\s*[—–-]\s*(\d+)\s*см", txt, re.I)
    if m:
        N["snow"] = _fl(m.group(1))
        N["items"].append("snow")
    elif re.search(r"снежный покров тонкий", txt, re.I):
        N["snow"] = 0.0
        N["items"].append("snow")
    return N if len(N["items"]) >= 3 else None



# ---------------------------------------------------------------- синхронизация с озвучкой (по паузам и слогам, не по знакам)
_VOWELS = set("аеёиоуыэюяіїєАЕЁИОУЫЭЮЯІЇЄ")
_STRONG = set(".!?:\n")
_SP_SPLIT = re.compile(r"[^.,;:!?—–\n]+(?:[.,;:!?—–\n]+[ \t]*)?")


def _syl(x):
    return sum(1 for c in x if c in _VOWELS)


def asr_times(audio, paras, log=print):
    try:
        import weather_tg_asr
        return weather_tg_asr.word_times(audio, paras, log)
    except Exception as e:
        log("видео: модуль распознавания недоступен (%s)" % e)
        return None


def detect_silences(voice, noise="-32dB", d=0.09):
    r = subprocess.run(["ffmpeg", "-i", voice, "-af", "silencedetect=noise=%s:d=%s" % (noise, d), "-f", "null", "-"], capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [(max(a, 0.0), en[k] if k < len(en) else 1e9) for k, a in enumerate(st)]


def _spoken_clauses(sp):
    out = []
    for m in _SP_SPLIT.finditer(sp):
        t = m.group(0)
        if not re.search(r"[A-Za-zА-Яа-яЁё0-9]", t):
            continue
        strong = any(ch in _STRONG for ch in t if not ch.isalnum() and ch != " ")
        out.append((m.start(), m.end(), t.strip(), strong))
    return out


def _para_clause_times(sp, t0, t1, sils):
    """Начало и конец речи каждой клаузы озвучки (между знаками препинания) внутри абзаца [t0, t1] -> [(cs, ce, ts, te)].
    Модель: время ~ число слогов (цифры в озвучке уже словами) + условная пауза после знака; границы клауз прикрепляются
    к реальным паузам звука (динамическое программирование, монотонно), остальные интерполируются между якорями."""
    cl = _spoken_clauses(sp)
    if not cl:
        return None
    inner = [(a, b) for a, b in sils if b > t0 and a < t1]
    lead, tail = t0, t1
    for a, b in inner:
        if a <= t0 + 0.08 and b < t1:
            lead = max(lead, b)
        if b >= t1 - 0.08 and a > t0:
            tail = min(tail, a)
    if tail - lead < 0.5:
        lead, tail = t0, t1
    n = len(cl)
    w = [max(1.0, float(_syl(c[2]))) for c in cl]
    pw = [(2.0 if cl[k][3] else 0.7) for k in range(n - 1)]
    tot = sum(w) + sum(pw)
    acc, T = 0.0, []
    for k in range(n - 1):
        acc += w[k] + pw[k]
        T.append(lead + acc / tot * (tail - lead))
    cand = [(a, b) for a, b in inner if a > lead + 0.25 and b < tail - 0.1 and b - a >= 0.09]
    m = len(cand)
    best = {-1: (0.0, [])}
    for k in range(n - 1):
        strong = cl[k][3]
        cu = 1.6 if strong else 0.35
        new = {}
        for last, (cst, asg) in best.items():
            v = cst + cu
            if last not in new or v < new[last][0]:
                new[last] = (v, asg + [None])
            for j in range(last + 1, m):
                a, b = cand[j]
                dev = abs((a + b) / 2 - T[k])
                if dev > 2.2:
                    continue
                v = cst + dev * 0.55 - (0.6 if strong else 0.25) * min(b - a, 0.6) / 0.6
                if j not in new or v < new[j][0]:
                    new[j] = (v, asg + [j])
        best = new
    asg = min(best.values(), key=lambda x: x[0])[1]
    cw = [0.0]
    for k in range(n):
        cw.append(cw[-1] + w[k] + (pw[k] if k < n - 1 else 0.0))
    anchors = [(0.0, lead)]
    be, bs = [None] * (n - 1), [None] * (n - 1)
    for k, j in enumerate(asg):
        if j is not None:
            be[k], bs[k] = cand[j][0], cand[j][1]
            anchors.append((cw[k + 1] - pw[k], be[k]))
            anchors.append((cw[k + 1], bs[k]))
    anchors.append((cw[n], tail))
    anchors.sort()
    xs = [a for a, _ in anchors]

    def tw(x):
        i = max(0, min(bisect.bisect_right(xs, x) - 1, len(anchors) - 2))
        (x0, y0), (x1, y1) = anchors[i], anchors[i + 1]
        return y0 + (y1 - y0) * ((x - x0) / ((x1 - x0) or 1e-9))
    out = []
    for k in range(n):
        ts = bs[k - 1] if k > 0 and bs[k - 1] is not None else tw(cw[k])
        te = be[k] if k < n - 1 and be[k] is not None else tw(cw[k] + w[k])
        out.append((cl[k][0], cl[k][1], ts, max(te, ts + 0.05)))
    return out


_FOLD = str.maketrans("ёіїєґы", "еииеги")


def _wkey(w):
    return re.sub(r"[^а-яa-z]", "", w.lower().translate(_FOLD))


class Speech:
    """Время слов озвучки по абзацам: t_char(i, позиция в озвучке) и times_shown(i, показанный текст) -> время начала каждого показанного слова."""

    def __init__(self, voice, ptimes, spoken, log=print):
        self.sils = detect_silences(voice)
        self.words = []   # по абзацам: [(char_start, key, t_start, t_end)]
        real = asr_times(voice, spoken, log)   # реальное время слов по распознаванию; нет: расчёт по паузам и слогам ниже
        if real:
            self.words = real[0]
        for i, sp in enumerate([] if real else spoken):
            a, b = ptimes[i]
            sp = re.sub(r"\.{2,}|…", lambda m_: " " * len(m_.group(0)), sp)   # «плюс пять...плюс шесть»: диапазон читается без паузы, это не граница предложения (позиции знаков те же)
            tl = _para_clause_times(sp, a, b, self.sils)
            ws = []
            if tl:
                for cs, ce, ts, te in tl:
                    toks = [(m.start() + cs, m.group(0)) for m in re.finditer(r"\S+", sp[cs:ce])]
                    wt = [max(1.0, float(_syl(t))) for _, t in toks]
                    tt, acc = sum(wt) or 1.0, 0.0
                    for (p, t), x in zip(toks, wt):
                        ws.append([p, _wkey(t), ts + (te - ts) * acc / tt, ts + (te - ts) * (acc + x) / tt])
                        acc += x
            self.words.append(ws)
        log("видео: озвучка: %d пауз, слов по абзацам: %s" % (len(self.sils), ", ".join(str(len(x)) for x in self.words)))

    def t_char(self, i, pos, default=None):
        ws = self.words[i] if i < len(self.words) else []
        if not ws:
            return default
        k = bisect.bisect_left([x[0] for x in ws], pos)
        return ws[min(k, len(ws) - 1)][2]

    def times_shown(self, i, shown):
        """Время начала каждого слова показанного абзаца (shown.split()) или None, если сопоставить не удалось."""
        ws = self.words[i] if i < len(self.words) else []
        sw = shown.replace("\n", " ").split()
        if not ws or not sw:
            return None
        A = [("#%d" % k) if (re.search(r"\d", w) or not _wkey(w)) else _wkey(w) for k, w in enumerate(sw)]
        B = [x[1] for x in ws]
        sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
        u = [None] * len(sw)
        for bl in sm.get_matching_blocks():
            if bl.size == 1 and len(A[bl.a]) <= 2:
                continue
            for q in range(bl.size):
                u[bl.a + q] = float(bl.b + q)
        # непривязанные участки (числа, единицы, тире): пропорционально по длине слов между соседними якорями
        i0 = 0
        while i0 < len(sw):
            if u[i0] is not None:
                i0 += 1
                continue
            i1 = i0
            while i1 < len(sw) and u[i1] is None:
                i1 += 1
            j0 = int(u[i0 - 1]) + 1 if i0 > 0 else 0
            j1 = int(u[i1]) if i1 < len(sw) else len(ws)
            j1 = max(j1, j0)
            wts = [0.05 if sw[q] in ("—", "–", "-", "|") else float(max(1, len(sw[q]))) for q in range(i0, i1)]
            tot, acc = sum(wts), 0.0
            for q, x in zip(range(i0, i1), wts):
                u[q] = j0 + (acc / tot) * (j1 - j0)
                acc += x
            i0 = i1
        out = []
        for x in u:
            k = int(x)
            fr = x - k
            if k >= len(ws):
                out.append(ws[-1][3])
            else:
                nxt = ws[k + 1][2] if k + 1 < len(ws) else ws[k][3]
                out.append(ws[k][2] + fr * (nxt - ws[k][2]))
        for q in range(1, len(out)):   # монотонность
            out[q] = max(out[q], out[q - 1])
        return out


def _sent_offsets(sp, sents):
    offs, p = [], 0
    for x in sents:
        q = sp.find(x, p)
        q = p if q < 0 else q
        offs.append(q)
        p = q + len(x)
    return offs


def _marks_by_speech(sp, keys_pos, t0, dur, speech, i):
    """[(ключ, доля абзаца)] по времени начала клаузы озвучки; keys_pos [(ключ, позиция в озвучке)]."""
    out = []
    for k, pos in keys_pos:
        t = speech.t_char(i, pos)
        fr = (pos / float(len(sp) or 1)) if t is None else max(0.0, (t - t0) / dur)
        out.append((k, min(fr, 0.97)))
    if out:
        out[0] = (out[0][0], 0.0)
    return out


_CL_RAIN = re.compile(r"осадк|дожд|снег|\bсух|ливн|зонт|гроз|мокр")
_CL_TEMP = re.compile(r"температур|градус|\bднём\b|\bднем\b|\bночью\b|тепл|холод|мороз|заморозк|прохладн|жар")
_CL_WIND = re.compile(r"ветер|ветра|ветр|порыв|штормов")
_DAY_PATS = [r"понедельник", r"вторник", r"\bсред[ауеы]\b", r"четверг", r"пятниц", r"суббот", r"воскресень"]


def _clause_segments(s, default):
    """Фразы предложения (по запятым, точкам с запятой, двоеточиям и тире) с темой по первому названному явлению: осадки, температура, ветер.
    Фраза без своего слова продолжает прежнюю тему. -> [(тема, позиция начала)] с объединёнными соседями или None, если тема одна."""
    low = s.lower()
    out = []
    for m in re.finditer(r"[^,;:—]+", low):
        txt = m.group(0)
        if not txt.strip():
            continue
        hits = [(x.start(), t) for t, pat in (("rain", _CL_RAIN), ("temp", _CL_TEMP), ("wind", _CL_WIND)) for x in [pat.search(txt)] if x]
        tp = min(hits)[1] if hits else None
        out.append([tp, m.start() + (len(txt) - len(txt.lstrip()))])
    prev = None
    for o in out:
        if o[0] is None:
            o[0] = prev
        prev = o[0]
    first = next((o[0] for o in out if o[0]), default)
    for o in out:
        if o[0] is None:
            o[0] = first
    merged = []
    for tp, pos in out:
        if not merged or merged[-1][0] != tp:
            merged.append((tp, pos))
    if len(merged) < 2:
        return None
    merged[0] = (merged[0][0], 0)
    return merged


def make_hl_fn(labels):
    """Функция «текст -> индексы дней недели на графике» для обзоров по дням (подписи Пн, Вт...). «с понедельника по среду» даёт диапазон."""
    idx = {l_: i for i, l_ in enumerate(labels)}
    def fn(text):
        low = text.lower()
        found = sorted((m.start(), k) for k, pat in enumerate(_DAY_PATS) for m in re.finditer(pat, low))
        days = set(k for _, k in found)
        for (p1, k1), (p2, k2) in zip(found, found[1:]):
            if k1 <= k2 and re.search(r"\bпо\b", low[p1:p2]):
                days.update(range(k1, k2 + 1))
        return sorted(idx[_WD[k]] for k in days if _WD[k] in idx)
    return fn


def _temp_wind_cut(s):
    """Предложение, где названы и температура, и ветер: (первая тема, вторая тема, позиция начала второй фразы) или None."""
    low = s.lower()
    mt = re.search(r"температур|градус", low)
    mw = re.search(r"ветер|ветра|порыв", low)
    if not mt or not mw:
        return None
    first, second, m_second = ("temp", "wind", mw) if mt.start() < mw.start() else ("wind", "temp", mt)
    pos = max(low.rfind(c, 0, m_second.start()) for c in ",;:") + 1
    pos = max(pos, 0)
    while pos < len(low) and low[pos] == " ":
        pos += 1
    if pos <= min(mt.start(), mw.start()):
        pos = m_second.start()
    return first, second, pos


def now_marks(sp, as_pos=False):
    """Доли абзаца (по знакам озвучки), с которых читается каждая величина: [(ключ, доля)]. Метка — на начале предложения/фразы, где названа величина.
    as_pos=True: вместо долей позиции в тексте озвучки."""
    low = sp.lower()
    pos = [("sky", 0)]
    for k, pat in (("temp", r"термометр|температур"), ("wind", r"ветер|ветра"), ("press", r"давлен"), ("hum", r"влажност"), ("vis", r"видимост"),
                 ("pmm", r"выпал\w*[^.]*?миллиметр\w*\s+осадков"), ("snow", r"снежн\w+ покров")):
        m = re.search(pat, low)
        if m:
            j = max(low.rfind(c, 0, m.start()) for c in ".,;:!?")
            pos.append((k, j + 1 if j >= 0 else m.start()))
    pos.sort(key=lambda x: x[1])
    if as_pos:
        return pos
    return [(k, v / float(len(sp) or 1)) for k, v in pos]


def sea_marks_pos(sp):
    """Позиции в озвучке морского абзаца, где начинается каждая величина: ветер, волны, вода."""
    low = sp.lower()
    out = []
    m = re.search(r"ветер|ветра", low)
    if m:
        out.append(("wind", max(low.rfind(c, 0, m.start()) for c in ".,;:!?\n") + 1))
    m = re.search(r"волн|высот|гладк", low)
    if m:
        out.append(("wave", max(low.rfind(c, 0, m.start()) for c in ".,;:!?\n") + 1))   # волны: начало фразы («волны 1,4 м», «высота около 1,2 метра»)
    m = re.search(r"температур\w*\s+(морской\s+)?вод|вод\w+\s+(\w+\s+)?градус|\bвод[аы]\b\s*(?:плюс|минус|ноль|[+\-−–]?\d)|температур", low)
    if m:
        out.append(("sst", max(low.rfind(c, 0, m.start()) for c in ".,;:!?\n") + 1))
    lead = re.match(r"\W*мор[ея][^,.;:]*?градус", low)
    if lead:
        out = [x for x in out if x[0] != "sst"] + [("sst", 0)]
    out.sort(key=lambda x: x[1])
    return out


_DIST = ((r"Котовск\w*", "пос. Котовского"), (r"[Цц]ентр\w*(?: города)?", "Центр города"), (r"Среднефонтанск\w+ площад\w+", "Среднефонтанская площадь"),
         (r"Адмиральск\w+", "Адмиральский"), (r"Аркади\w+", "Аркадия"), (r"Таиров\w+", "Таирова"), (r"[Юю]жн\w+ окраин\w+", "Южная окраина"),
         (r"[Зз]ападн\w+ част\w+", "Западная часть"), (r"[Сс]еверн\w+ окраин\w+", "Северная окраина"), (r"Черёмушк\w+|Черемушк\w+", "Черёмушки"))


def district_facts(para):
    """Абзац о температуре по районам, в любой формулировке: район и ближайшее следующее за ним значение. -> [(имя, t)] или []."""
    hits = sorted((m.start(), m.end(), name) for pat, name in _DIST for m in re.finditer(pat, para))
    out = []
    for k, (a, b, name) in enumerate(hits):
        nxt = hits[k + 1][0] if k + 1 < len(hits) else len(para)
        m = re.search(r"([+−-]\d+(?:,\d+)?|(?<![\d,])0(?:,0)?)\s*°", para[b:min(nxt, b + 60)])
        if m and name not in [n for n, _ in out]:
            out.append((name, float(m.group(1).replace(",", ".").replace("−", "-"))))
    return out if len(out) >= 2 else []


def sun_facts(para):
    """Абзац о восходе и закате -> {"dawn","rise","set","dusk": "ЧЧ:ММ"} или None."""
    ev = {}
    for k, pat in (("dawn", r"(?:[Сс]ветать|[Рр]ассвет)"), ("rise", r"[Вв]осход"), ("set", r"(?:[Зз]акат|[Зз]аход)"), ("dusk", r"(?:[Сс]умерки|[Сс]темнеет)")):
        m = re.search(pat + r"[^.;\d]*?(\d{1,2}:\d{2})", para)
        if m:
            ev[k] = m.group(1)
    return ev if "rise" in ev and "set" in ev else None


def _extra_scene(sp, shown, t, dur, speech, i):
    """Свои картинки для абзацев про солнце и районы. -> сцена или None."""
    if re.match(r"\W*Солн(?:це светило|ца сегодня)", shown):
        return {"t0": t, "t1": t + dur, "topic": "shine", "day": 0, "extra": None, "marks": []}
    if re.match(r"\W*Луна\b", shown):
        return {"t0": t, "t1": t + dur, "topic": "moon", "day": 0, "extra": None, "marks": []}
    ev = sun_facts(shown)
    if ev:
        topic, extra = "sun", ev
        pats = (("dawn", r"светать|рассвет"), ("rise", r"восход"), ("set", r"закат|заход"), ("dusk", r"сумерки|стемнеет"))
    else:
        extra = district_facts(shown)
        if not extra:
            return None
        topic = "districts"
        lookup = {name: pat for pat, name in _DIST}
        pats = tuple((name, lookup[name]) for name, _ in extra)
    pos = []
    for k, pat in pats:
        m = re.search(pat, sp, re.I)
        if m:
            pos.append((k, m.start()))
    pos.sort(key=lambda x: x[1])
    marks = [(k, q / float(len(sp) or 1)) for k, q in pos]
    if speech and pos:
        try:
            marks = _marks_by_speech(sp, pos, t, dur, speech, i)
        except Exception:
            pass
    if topic == "districts" and len(marks) != len(extra):
        marks = []
    return {"t0": t, "t1": t + dur, "topic": topic, "day": 0, "extra": extra, "marks": marks}


def build_scenes(paras_spoken, durations, display_paras, day_pats=None, skip=None, sentence_only=(), day_paras=None, speech=None, days_ok=False, day0_skip=(), clause_split=False, hl_fn=None):
    """-> (scenes[{t0,t1,topic,day}], para_times[(t0,t1)]).
    day_pats: [regex для дня 1, regex для дня 2, ...]; предложение с совпадением переключает данные панели на этот день
    (до конца абзаца), на новом абзаце день сбрасывается и определяется по его первому предложению."""
    scenes, ptimes = [], []
    t = 0.0
    prev = "intro"
    pats = [re.compile(x, re.I) for x in (day_pats or [])]
    for i, (sp, dur) in enumerate(zip(paras_spoken, durations)):
        ptimes.append((t, t + dur))
        if i == 0:
            scenes.append({"t0": t, "t1": t + dur, "topic": "intro", "day": 0})
            prev = "intro"
        else:
            sents = split_sentences(sp) or [sp]
            tot = sum(len(s) for s in sents) or 1
            tt = t
            offs = None
            sst = None   # начала предложений по озвучке (иначе по числу знаков)
            if speech:
                try:
                    offs = _sent_offsets(sp, sents)
                    sst = [t] + [max(t, min(t + dur, (speech.t_char(i, o, t + dur * o / float(len(sp) or 1)) or t) - 0.08)) for o in offs[1:]]
                    sst.append(t + dur)
                except Exception:
                    sst = None
            base = (day_paras or {}).get(i, 0)   # день абзаца целиком (например, прогноз после факта)
            day = base
            own = _extra_scene(sp, display_paras[i], t, dur, speech, i) if len(display_paras) == len(paras_spoken) else None
            if own and not (skip and own["topic"] in skip):
                scenes.append(own)
                prev = "temp"
                t += dur
                continue
            if NOW_HDR.match(sp) and not (skip and "now" in skip):   # абзац «Сейчас за окном» целиком: окно с приборами, величины по очереди синхронно с текстом
                mk = now_marks(sp)
                if speech:
                    try:
                        mk = _marks_by_speech(sp, now_marks(sp, True), t, dur, speech, i)
                    except Exception:
                        pass
                scenes.append({"t0": t, "t1": t + dur, "topic": "now", "day": 0, "marks": mk, "synced": bool(speech)})
                prev = "now"
                t += dur
                continue
            sea_para = is_sea_para(sp) and not (skip and "sea" in skip)   # абзац «На море / На побережье» целиком показывает морскую сцену
            for si_, s in enumerate(sents):
                dt = (sst[si_ + 1] - sst[si_]) if sst else dur * len(s) / tot
                tt = sst[si_] if sst else tt
                if i in sentence_only:   # общий абзац (про несколько дней): день действует только для предложения, где он назван
                    day = base
                for k, pt in enumerate(pats):
                    if pt.search(s):
                        day = k + 1
                day_hdr = "\n" in sp and any(pt.search(sp.split("\n")[0]) for pt in pats)   # абзац одного дня («Воскресенье, 27 декабря»): день держится до конца
                if day != base and not day_hdr and re.search(r"цифра дня|за сутки|по частным|порыв|вчера", s, re.I):   # после «завтра» снова про прошедший день
                    day = base
                tp = "sea" if sea_para else topic_of(s, prev if prev != "intro" else "temp")
                if days_ok and i in sentence_only and MULTI_DAY.search(s):   # фраза про несколько дней сразу: обзор по дням, а не график одного дня
                    tp, day = "days", 0
                if not sea_para and day == 0 and re.search(r"вчера", s, re.I) and re.search(r"максимум|тепл|холодн", s, re.I) and "vs" not in (skip or ()):
                    tp = "vs"   # сравнение с вчера: вчерашний график поверх сегодняшнего
                segs = [(tp, tt, dt, s)]
                parts = None
                if not sea_para:
                    if clause_split:   # обзоры по дням: фраза «осадки … , днём от +9» — сцены по смыслу каждой фразы
                        parts = _clause_segments(s, tp)
                    elif tp in ("temp", "wind"):
                        cut = _temp_wind_cut(s)
                        if cut:   # в одном предложении названы и температура, и ветер: сцены меняются на границе фразы
                            parts = [(cut[0], 0), (cut[1], cut[2])]
                if parts and len(parts) >= 2:
                    bnd = []
                    for k_, (tp_k, pos_k) in enumerate(parts):
                        if k_ == 0:
                            bnd.append((tp_k, tt, pos_k))
                            continue
                        tc = None
                        if sst and offs:
                            tc = speech.t_char(i, offs[si_] + pos_k)
                            tc = None if tc is None else tc - 0.08
                        if tc is None:
                            tc = tt + dt * pos_k / float(len(s) or 1)
                        if tc - bnd[-1][1] >= 1.0 and tt + dt - tc >= 1.0:
                            bnd.append((tp_k, tc, pos_k))
                    if len(bnd) >= 2:
                        segs = []
                        for k_, (tp_k, t_k, pos_k) in enumerate(bnd):
                            t_e = bnd[k_ + 1][1] if k_ + 1 < len(bnd) else tt + dt
                            p_e = bnd[k_ + 1][2] if k_ + 1 < len(bnd) else len(s)
                            segs.append((tp_k, t_k, t_e - t_k, s[pos_k:p_e]))
                for tp, tt, dt, stxt in segs:
                    if skip and tp in skip:   # для этого вида данных панели такой темы нет (например, давление в обзоре по дням)
                        tp = prev if prev not in skip and prev != "intro" else "temp"
                    if day == 0 and tp in day0_skip:   # факт дня: облачности по наблюдениям нет, график модели противоречил бы тексту
                        tp = "rain" if "осадк" in s.lower() else ("temp" if prev in ("intro", "now") or prev in day0_skip else prev)
                    if scenes and scenes[-1]["topic"] == tp and scenes[-1].get("day", 0) == day:
                        scenes[-1]["t1"] = tt + dt
                    else:
                        scenes.append({"t0": tt, "t1": tt + dt, "topic": tp, "day": day, "short_ok": len(segs) > 1})   # фраза из разделённого предложения: от 1,2 с
                    if hl_fn:   # дни недели, названные в этой фразе, подсвечиваются на графике
                        scenes[-1].setdefault("hls", []).append((max(0.0, tt - scenes[-1]["t0"]), hl_fn(stxt.split("\n")[-1])))
                    if tp == "sea" and speech and sea_para and "marks" not in scenes[-1] and (len(scenes) < 2 or scenes[-2].get("topic") != "sea"):
                        try:
                            scenes[-1]["marks"] = _marks_by_speech(sp, sea_marks_pos(sp), t, dur, speech, i)
                        except Exception:
                            pass
                    if tp == "sea" and speech and not sea_para and offs:   # морская фраза внутри абзаца: величины по порядку речи
                        try:
                            scenes[-1]["marks"] = _marks_by_speech(sp, [(k_, offs[si_] + q_) for k_, q_ in sea_marks_pos(s)], scenes[-1]["t0"], max(0.5, scenes[-1]["t1"] - scenes[-1]["t0"]), speech, i)
                        except Exception:
                            pass
                    prev = "temp" if tp == "vs" else tp
                tt = segs[-1][1] + segs[-1][2]
        t += dur
    # слишком короткие сцены (меньше 2 с) присоединяем к предыдущей
    merged = []
    for sc in scenes:
        if merged and sc["t1"] - sc["t0"] < (1.2 if sc["topic"] in ("press", "hum", "wave") or sc.get("short_ok") else 2.0) and sc["topic"] not in ("intro", "now") and merged[-1]["topic"] != "now":
            merged[-1]["t1"] = sc["t1"]
        else:
            merged.append(sc)
    return merged, ptimes


# ---------------------------------------------------------------- сборка видео
def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    return float(r.stdout.strip())


def align_paragraphs(audio, paras, log=print):
    """Одна озвучка на весь пост (меньше запросов к Gemini): границы абзацев ищем по паузам в звуке.
    Ожидаемое время границы считаем по числу знаков и прикрепляем к ближайшей паузе от 0,3 с."""
    real = asr_times(audio, paras, log)
    if real:
        log("видео: границы абзацев по словам: %s" % ", ".join("%.1f" % sum(real[1][:i]) for i in range(1, len(real[1]))))
        return list(real[1])
    total = probe(audio)
    r = subprocess.run(["ffmpeg", "-i", audio, "-af", "silencedetect=noise=-32dB:d=0.25", "-f", "null", "-"], capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    sil = [((a + b) / 2, b - a) for a, b in zip(st, en) if b - a >= 0.3]
    lead = en[0] if st and st[0] < 0.05 and en else 0.0
    tail = st[-1] if st and len(en) < len(st) else total          # хвостовая тишина без silence_end
    speech = max(1.0, tail - lead)
    chars = [len(x) for x in paras]
    cum, acc = [], 0
    for c in chars[:-1]:
        acc += c
        cum.append(acc / (sum(chars) or 1))
    bounds, last = [], lead
    tol = max(2.5, total * 0.12)
    for f in cum:
        exp = lead + speech * f
        cand = [(abs(m - exp), m) for m, ln in sil if abs(m - exp) <= tol and m > last + 1.0]
        b = min(cand)[1] if cand else max(exp, last + 1.0)
        bounds.append(b)
        last = b
    edges = [0.0] + bounds + [total]
    durs = [edges[i + 1] - edges[i] for i in range(len(paras))]
    log("видео: границы абзацев по паузам: %s" % ", ".join("%.1f" % b for b in bounds))
    return durs


def snap_now_marks(voice, scenes, objs, log=print):
    """Моменты смены величин в «Сейчас…» привязываем к реальным паузам озвучки: ближайшая к ожидаемому времени пауза (от 0,12 с),
    смена — в конце паузы, когда начинается следующее слово. Нет подходящей паузы — остаётся оценка по числу знаков."""
    for sc, o in zip(scenes, objs):
        if sc["topic"] != "now" or not sc.get("marks"):
            continue
        t0, t1 = sc["t0"], sc["t1"]
        dur = max(0.5, t1 - t0)
        r = subprocess.run(["ffmpeg", "-ss", "%.2f" % t0, "-t", "%.2f" % dur, "-i", voice, "-af", "silencedetect=noise=-30dB:d=0.12", "-f", "null", "-"], capture_output=True, text=True)
        st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
        en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
        sils = [(max(a, 0.0), b) for a, b in zip(st, en) if 0.3 < b < dur - 0.2]
        new, last = [], 0.0
        for k, (key, fr) in enumerate(sc["marks"]):
            if k == 0:
                new.append((key, 0.0))
                continue
            exp = fr * dur
            cand = [(abs(b - exp) - 1.5 * min(b - a, 0.6), b) for a, b in sils if abs(b - exp) <= 3.0 and b > last + 0.8]
            tt = max(min(cand)[1] - 0.1, last + 0.8) if cand else max(exp, last + 0.8)
            new.append((key, min(tt, dur - 0.8) / dur))
            last = tt
        log("видео: «сейчас»: смена величин по паузам: %s" % ", ".join("%s %.1f" % (k, f * dur) for k, f in new))
        sc["marks"] = new
        o.marks = new


def snap_scene_bounds(voice, scenes, ptimes, objs, log=print):
    """Границы сцен внутри абзаца считались по числу знаков, и на коротких предложениях («Давление будет слабо падать.», «Влажность …»)
    картинка уходила от слов на секунду и больше: слышно про влажность, на экране давление (19.12). Теперь каждую такую границу
    прикрепляем к ближайшей паузе озвучки (не дальше 1,6 с); нет подходящей паузы — остаётся оценка по знакам."""
    r = subprocess.run(["ffmpeg", "-i", voice, "-af", "silencedetect=noise=-30dB:d=0.1", "-f", "null", "-"], capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    sils = [(max(a, 0.0), b) for a, b in zip(st, en) if b - max(a, 0.0) >= 0.1]
    pb = [a for a, _ in ptimes] + [b for _, b in ptimes]
    moved = []
    for k in range(1, len(scenes)):
        a, b = scenes[k - 1], scenes[k]
        t = b["t0"]
        if any(abs(t - x) < 0.05 for x in pb) or "now" in (a["topic"], b["topic"]):
            continue
        cand = [(abs(e - 0.08 - t) - 1.0 * min(e - s0, 0.5), e - 0.08) for s0, e in sils if abs(e - 0.08 - t) <= 1.6]
        if not cand:
            continue
        nt = min(cand)[1]
        if nt - a["t0"] < 0.9 or b["t1"] - nt < 0.9:
            continue
        moved.append("%s %.1f→%.1f" % (b["topic"], t, nt))
        a["t1"] = b["t0"] = nt
    for o_, s_ in zip(objs, scenes):
        o_.dur = s_["t1"] - s_["t0"]
    if moved:
        log("видео: границы сцен по паузам озвучки: %s" % ", ".join(moved))


def declick_voice(path, log=print):
    """Gemini TTS оставляет одиночные щелчки на краях фрагмента: короткий (около 1 мс) выброс в самом начале озвучки (до слова)
    и всплеск перед тишиной в конце. Они слышны как «кнопка микрофона». Ищем изолированные выбросы там, где рядом тихо с обеих сторон
    (начало речи и конец, а также края цифровых пауз между фрагментами), и вырезаем их; края дорожки гасим за 6 мс. Файл перезаписывается."""
    import numpy as np
    from scipy.io import wavfile
    sr, x = wavfile.read(path)
    if x.dtype != np.int16:
        return 0
    f = x.astype(np.float32) / 32768.0
    mono = np.abs(f).max(axis=1) if f.ndim == 2 else np.abs(f)
    n = len(mono)
    w = max(1, sr // 1000)
    m = n // w
    pk = mono[:m * w].reshape(m, w).max(axis=1)          # пик по миллисекундам
    quiet = np.abs(mono) < 1e-4
    # края цифровой тишины длиннее 0,3 с: после неё начало фрагмента, перед ней конец
    zs = []
    lim = int(0.3 * sr)
    i = 0
    qs = np.flatnonzero(np.diff(np.r_[0, quiet.astype(np.int8), 0]))
    for a, b in zip(qs[0::2], qs[1::2]):
        if b - a >= lim:
            zs.append((a, b))
    zones = [(0, 120)]                                  # мс: начало файла (щелчок идёт до первого слова)
    for a, b in zs:
        zones.append((b // w, b // w + 120))              # начало фрагмента после паузы
        zones.append((max(0, a // w - 60), a // w))       # конец фрагмента перед паузой: щелчок сразу перед тишиной
    zones.append((max(0, m - 60), m))                     # конец файла
    bad = []
    for lo, hi in zones:
        for k in range(max(lo, 1), min(hi, m - 1)):
            before = pk[max(0, k - 14):max(0, k - 2)]
            after = pk[k + 3:k + 15]
            if len(before) < 6 and len(after) < 6:
                continue
            # изолированный выброс: тихо с обеих сторон (там, где есть соседи); внутри речи выбросов не ищем
            qb = len(before) < 6 or float(np.median(before)) < 0.03
            qa = len(after) < 6 or float(np.median(after)) < 0.03
            if qb and qa and pk[k] > 0.05 and pk[k] > 9.0 * max(float(np.median(before)) if len(before) >= 6 else 0.0, float(np.median(after)) if len(after) >= 6 else 0.0, 0.0015):
                bad.append(k)
    if bad:
        bad = sorted(set(bad))
        clusters, cur = [], [bad[0], bad[0]]
        for k in bad[1:]:
            if k - cur[1] <= 4:
                cur[1] = k
            else:
                clusters.append(cur)
                cur = [k, k]
        clusters.append(cur)
        clusters = [c for c in clusters if c[1] - c[0] <= 14][:8]   # настоящие щелчки короткие; длинное — это речь
        for a, b in clusters:
            i0, i1 = max(0, (a - 2) * w), min(n, (b + 3) * w)
            f[i0:i1] = 0.0
            if f.ndim == 2:
                f[i0:i1, :] = 0.0
        if clusters:
            log("видео: убраны щелчки озвучки (мс от начала): %s" % ", ".join("%d–%d" % ((a - 2) * w * 1000.0 / sr, (b + 3) * w * 1000.0 / sr) for a, b in clusters))
    # края дорожки: плавное включение и выключение голоса
    ff = int(0.006 * sr)
    if n > 4 * ff:
        ramp = np.linspace(0.0, 1.0, ff, dtype=np.float32)
        if f.ndim == 2:
            f[:ff] *= ramp[:, None]
            f[-ff:] *= ramp[::-1, None]
        else:
            f[:ff] *= ramp
            f[-ff:] *= ramp[::-1]
    wavfile.write(path, sr, np.clip(np.round(f * 32768.0), -32768, 32767).astype(np.int16))
    return len(bad)


def tiktok_layout():
    """Ужатая вёрстка для TikTok: справа у него столбец кнопок, снизу ник и хештеги."""
    global TEXT_BOT, TX1, CHIP_W, CHIP_GAP, END_CARD
    END_CARD = False
    TEXT_BOT, TX1, CHIP_W, CHIP_GAP = 1640, W - 180, 415, 16


def spawn_tiktok(shown, spoken, data, mp3, durs, title, log=print, kind="", draft=False, publish=False):
    """Второй вариант ролика (для TikTok) отдельным процессом, чтобы не задерживать выпуск и тревоги. Уходит в служебный канал."""
    import pickle
    import time
    jf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tiktok_job_%d.pkl" % int(time.time() * 1000))
    with open(jf, "wb") as f_:
        pickle.dump({"shown": shown, "spoken": spoken, "data": data, "mp3": mp3, "durs": durs, "title": title, "kind": kind, "draft": draft, "publish": publish}, f_)
    lg = open(os.path.join(os.path.dirname(jf), "video_job.log"), "a")
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--tiktok-job", jf], stdout=lg, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
    log("видео: вариант для TikTok отдан фоновому процессу")


COVER_SEC = 1.0   # обложка TikTok: беззвучный кадр после конца ролика


_MON_RU = ("января февраля марта апреля мая июня июля августа сентября октября ноября декабря").split()
_MON_ANY = "(?:%s|січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)" % "|".join(_MON_RU)


def cover_sets(data):
    """Наборы часов, о которых ролик. В выпуске 16:00 первый набор это факт дня, прогноз лежит в alts."""
    alts = list(data.get("alts") or [])
    if data.get("past"):
        return alts if alts and data.get("label") == REVIEW_LABELS.get("afternoon") else [data]
    return [data] + alts


def cover_dates(data):
    """Числа, на которые ролик: «1 января», «1–3 января», «30 декабря – 2 января»."""
    ds = sorted(h.date() for x in cover_sets(data) for h in x.get("hours") or [])
    if not ds:
        return ""
    a, b = ds[0], ds[-1]
    if a == b:
        return "%d %s" % (a.day, _MON_RU[a.month - 1])
    if a.month == b.month:
        return "%d–%d %s" % (a.day, b.day, _MON_RU[a.month - 1])
    return "%d %s – %d %s" % (a.day, _MON_RU[a.month - 1], b.day, _MON_RU[b.month - 1])


def cover_card(data, label="ПОГОДА В ОДЕССЕ", now=None):
    """Кадр-обложка: время выпуска, числа прогноза, диапазон температуры, опасная погода крупно и цветом.
    Всё внутри центра 3:4 (y 240..1680), низ свободен под счётчик просмотров."""
    import zoneinfo
    img = make_base().convert("RGB")
    d = ImageDraw.Draw(img)
    tiles = data["tiles"]
    sets = cover_sets(data)
    now = now or datetime.now(zoneinfo.ZoneInfo("Europe/Kyiv"))
    ORANGE, RED, ICE = (255, 150, 40), (255, 75, 75), (150, 215, 255)

    def fit(s, size, maxw=960):
        while size > 30 and d.textlength(s, font=F(size, True)) > maxw:
            size -= 4
        return F(size, True)

    def put(y, s, size, col):
        d.text((W // 2, y), s, font=fit(s, size), fill=col, anchor="mm")

    put(285, label, 56, (120, 190, 255))
    put(360, "Выпуск %d %s, %02d:%02d" % (now.day, _MON_RU[now.month - 1], now.hour, now.minute), 42, (170, 185, 210))
    dates = cover_dates(data)
    head = " ".join(data["headline_lines"])
    head = re.sub(r",?\s*(?:на\s+)?\d{1,2}(?:\s*[–-]\s*\d{1,2})?\s+%s(?=\s*(?::|$))" % _MON_ANY, "", head).strip()
    if dates and not re.search(r"\d\s*" + _MON_ANY, head):
        put(470, uk.L(dates).upper(), 104, (255, 255, 255))
    for size in (76, 66, 56, 48):
        lines, cur = [], ""
        for w in head.split():
            t = (cur + " " + w).strip()
            if cur and d.textlength(t, font=F(size, True)) > 940:
                lines.append(cur)
                cur = w
            else:
                cur = t
        lines.append(cur)
        if len(lines) <= 3:
            break
    for i, ln in enumerate(lines[:3]):
        put(600 + i * 92, ln, size, (220, 230, 245))

    # числа: по всем наборам прогноза; у обзоров «по дням» минимум лежит в tmin_all, у итогов дня тоже
    T = [t for x in sets for t in x.get("T") or []]
    G = [g for x in sets for g in x.get("G") or []]
    R = [r for x in sets for r in x.get("R") or []]
    hi, lo = max(T), min(T)
    gust, rain = tiles[1][1], tiles[2][1]
    rain_label = tiles[2][0]
    if data.get("past") and sets[0] is data:   # итоги дня: факты из плиток
        if not isinstance(tiles[0][1], str):
            hi = tiles[0][1]
        lo = data.get("tmin_all", lo)
    elif data.get("per"):   # по дням: точка это максимум дня, минимум отдельно
        lo = data.get("tmin_all", lo)
    else:
        gust, rain = round(max(G)), round(sum(R), 1)
        rain_label = "ОСАДКИ"
        if rain < 0.5:
            rain = "нет"
    a_, b_ = ftemp(lo), ftemp(hi)
    t_col = RED if hi >= 35 or lo <= -10 else ORANGE if hi >= 30 else ICE if lo <= 0 else (255, 214, 120)
    put(990, (b_ if a_ == b_ else a_ + "…" + b_) + "°", 210, t_col)

    def val(v):
        return v if isinstance(v, str) else fnum(v, 0 if abs(v) >= 10 or v == int(v) else 1)

    def row(y, text, level, col):
        if level:
            put(y, text, 108, RED if level > 1 else ORANGE)
        else:
            put(y, text, 68, col)

    row(1205, "Порывы до %s м/с" % val(gust), 2 if gust >= 20 else 1 if gust >= 15 else 0, C_WIND)
    wet = 0 if isinstance(rain, str) else 2 if rain >= 15 else 1 if rain >= 5 else 0
    row(1330, "%s %s %s" % (rain_label.capitalize(), val(rain), "" if isinstance(rain, str) else "мм"), wet, C_RAIN)

    # прочие опасности (по часам прогноза): снег, гололёд, мороз, жара
    flags = []
    hours_tr = [(t, r) for x in sets for t, r in zip(x.get("T") or [], x.get("R") or [])]
    if any(r >= 0.1 and t <= 1 for t, r in hours_tr):
        flags.append(("Снег или гололёд", RED))
    if lo <= 0:
        flags.append(("Мороз", ICE))
    if hi >= 30:
        flags.append(("Сильная жара" if hi >= 35 else "Жара", RED if hi >= 35 else ORANGE))
    if flags:
        put(1445, " · ".join(f for f, _ in flags[:2]), 84, flags[0][1])
    put(1570, "Telegram: " + TG_NAME, 56, (120, 190, 255))
    return img


def add_cover(video, data, tmpd):
    """Добавляет обложку в самый конец, без звука. -> (путь, смещение обложки в мс, длительность в с)."""
    png, out = os.path.join(tmpd, "cover.png"), os.path.join(tmpd, "episode_cover.mp4")
    cover_card(data).save(png)

    def dur(p):
        return float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "csv=p=0", p],
                                    capture_output=True, text=True, check=True).stdout.strip().strip(","))

    d = dur(video)
    norm = "fps=25,format=yuv420p,setsar=1"
    snd = "aformat=sample_rates=44100:channel_layouts=stereo"
    fc = ("[0:v]%s[v0];[1:v]%s[v1];[0:a]%s,apad,atrim=end=%.3f[a0];[2:a]%s[a1];[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]" % (norm, norm, snd, d, snd))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-loop", "1", "-framerate", "25", "-t", str(COVER_SEC), "-i", png,
                    "-f", "lavfi", "-t", str(COVER_SEC), "-i", "anullsrc=r=44100:cl=stereo", "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out], check=True, timeout=600)
    return out, int((d + COVER_SEC / 2) * 1000), d + COVER_SEC


def tiktok_once(now=None):
    """Разовая отправка в TikTok вида, который обычно не копируется. Файл tiktok_once.json: {"kind", "date", "hours"}."""
    import datetime
    import json
    import zoneinfo
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tiktok_once.json")
    try:
        o = json.load(open(p))
        t = now or datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Kyiv"))
        return p, o["kind"], t.strftime("%Y-%m-%d") == o["date"] and t.hour in o["hours"]
    except Exception:
        return p, None, False


def cover_title(title, data):
    """Текст поста: если в заголовке нет чисел прогноза, добавляем их."""
    try:
        dates = cover_dates(data)
        if dates and not re.search(r"\d\s*" + _MON_ANY, title):
            return "%s, %s" % (title, dates)
    except Exception:
        pass
    return title


def tiktok_job(path):
    import fcntl
    import pickle
    import shutil
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import weather_tg_channel as ch
    job = pickle.load(open(path, "rb"))
    os.remove(path)
    lk = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "video.lock"), "w")
    fcntl.flock(lk, fcntl.LOCK_EX)
    os.nice(10)
    env = ch.load_env()
    chat = env.get("WEATHER_TG_ADMIN_CHAT_ID")
    if not chat:
        ch.log("видео TikTok: нет WEATHER_TG_ADMIN_CHAT_ID")
        return 2
    tiktok_layout()
    tmpd = tempfile.mkdtemp(prefix="wtgvid_")
    try:
        audio, out = os.path.join(tmpd, "voice.mp3"), os.path.join(tmpd, "episode.mp4")
        open(audio, "wb").write(job["mp3"])
        render_video(out, job["shown"], job["spoken"], [audio], job["data"], log=ch.log, durs=job["durs"])
        t_ = job["title"]
        cover_ms, total = 2500, sum(job["durs"])
        try:
            out, cover_ms, total = add_cover(out, job["data"], tmpd)
        except Exception as ex:
            ch.log("обложка TikTok: сбой %s: %s" % (type(ex).__name__, str(ex)[:200]))
        ok = tg_send_video(env, chat, out, "📱 <b>TikTok: %s</b>" % (t_[:1].upper() + t_[1:]), True, duration=total)
        ch.log("видео TikTok: %s, отправлено: %s" % (t_, ok))
        draft = bool(job.get("draft"))
        kinds = (env.get("BUFFER_KINDS") or "morning").split(",")   # по умолчанию одно напоминание в день
        if draft or job.get("publish") or (env.get("BUFFER_AUTO", "").lower() == "true" and job.get("kind") in kinds):   # отправка через Buffer
            try:
                import weather_tg_buffer as buf
                pid = buf.publish(env, out, buf.caption(cover_title(t_, job["data"]), job.get("kind", "")), draft=draft, cover_ms=cover_ms)
                ch.log("Buffer: %s %s (%s)" % ("черновик" if draft else "пост", pid, t_))
            except Exception as e:
                ch.log("Buffer: сбой %s: %s" % (type(e).__name__, str(e)[:200]))
        return 0 if ok is True else 3
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def render_video(out, paras_display, paras_spoken, audio_files, data, log=print, durs=None):
    durs = durs or [probe(f) for f in audio_files]
    total = sum(durs)
    uk_shown, uk_spoken = data.get("uk") or (None, None)
    skip = list(data.get("skip") or [])
    nowf = now_facts(paras_display)
    if not nowf and "now" not in skip:
        skip.append("now")
    if not sea_facts(paras_display) and "sea" not in skip:
        skip.append("sea")   # в тексте нет морских чисел: морскую сцену не показываем
    if "hum" not in skip and not all(dd.get("rh") for dd in [data] + list(data.get("alts") or [])):
        skip.append("hum")   # нет ряда влажности: график не рисуем
    if "wave" not in skip and not all(len(dd.get("wave_series") or []) >= 3 for dd in [data] + list(data.get("alts") or [])):
        skip.append("wave")   # нет часового ряда волн: график не рисуем (фраза про волны остаётся на соседнем графике)
    # аудио: склейка абзацев (нужна и для синхронизации сцен и текста с озвучкой)
    tmpd = tempfile.mkdtemp(prefix="wtgvid_")
    lst = os.path.join(tmpd, "l.txt")
    open(lst, "w").write("".join("file '%s'\n" % f for f in audio_files))
    voice = os.path.join(tmpd, "voice.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-ar", "44100", "-ac", "2", voice], check=True)
    try:
        declick_voice(voice, log)
    except Exception as e:
        log("видео: щелчки озвучки не обработаны (%s)" % e)
    speech = None
    try:
        pt0, acc_ = [], 0.0
        for d_ in durs:
            pt0.append((acc_, acc_ + d_))
            acc_ += d_
        speech = Speech(voice, pt0, uk_spoken or paras_spoken, log)
        if uk_spoken:
            speech = uk.SpeechMap(speech, paras_spoken, uk_spoken)
    except Exception as e:
        log("видео: синхронизация по озвучке недоступна (%s), оценка по знакам" % e)
    if not data.get("T_prev") and "vs" not in skip:
        skip.append("vs")
    if not data.get("shine") and "shine" not in skip:
        skip.append("shine")
    scenes, ptimes = build_scenes(paras_spoken, durs, paras_display, data.get("day_pats"), skip, data.get("sentence_only", ()), data.get("day_paras"), speech, days_ok=(len(data.get("alts") or []) >= 2 and "days" not in skip), day0_skip=(("sky",) if data.get("past") else ()),
                                  clause_split=bool(data.get("clause_split")),
                                  hl_fn=(make_hl_fn([getattr(h_, "label", None) for h_ in data["hours"]]) if all(getattr(h_, "label", None) for h_ in data["hours"]) else None))
    log("видео: %d абзацев, %.1f с, сцены: %s" % (len(paras_spoken), total, ", ".join("%s%s %.0f–%.0f" % (s["topic"], ("/д%d" % s["day"]) if s.get("day") else "", s["t0"], s["t1"]) for s in scenes)))
    for s_ in scenes:
        if s_["topic"] == "moon":
            import weather_tg_astro as astro
            h0_ = data["hours"][0]
            s_["extra"] = astro.card(h0_.date(), h0_.tzinfo, 21 if data.get("past") else 7)
        elif s_["topic"] == "shine":
            s_["extra"] = data["shine"]
    alts = data.get("alts") or []
    sea = sea_facts(paras_display)
    pnow, pkind = precip_facts(paras_display)
    if nowf and uk_shown:
        now_uk(nowf, paras_display, uk_shown)
    for dd in [data] + list(alts):
        dd["sea"], dd["precip_now"], dd["precip_kind"] = sea, pnow, pkind
        dd["now"] = nowf

    def day_data(k):
        return data if k == 0 or k > len(alts) else alts[k - 1]
    if data.get("past") and "gust_all" not in data:   # факт дня: порыв и время пика из текста («Порывы ветра до 15 м/с, самый сильный в 12:59»)
        for para_ in paras_display[1:]:
            m_ = re.search(r"[Пп]орывы(?: ветра)?\s+(?:до|не выше|не более|достигали|достигали до)\s+(\d+(?:[.,]\d+)?)\s*м/с(?:[^.]*?\bв\s+(\d{1,2}:\d{2}))?", para_)
            if m_:
                data["gust_all"] = float(m_.group(1).replace(",", "."))
                if m_.group(2):
                    data["gust_at"] = m_.group(2)
                break
    if data.get("day_pats"):   # «от +5 до +10°C» в абзаце дня: минимум суток (ночь) на панели берём из текста, а не из дневных часов графика
        for k_, pt_ in enumerate([r"\bсегодня"] + list(data["day_pats"])):
            dd_ = day_data(k_)
            for para_ in paras_display[1:]:
                hdr_ = para_.split("\n")[0]
                if "\n" in para_ and len(hdr_) < 45 and re.search(pt_, hdr_, re.I):   # только заголовок дня («Завтра, 20 декабря»), не общая фраза
                    m_ = re.search(r"от\s+([+\-−–]?\d+(?:,\d+)?)\s*°?C?\s+до\s+([+\-−–]?\d+)", para_)
                    if m_ and "tmin_all" not in dd_:
                        dd_["tmin_all"] = float(m_.group(1).replace("−", "-").replace("–", "-").replace(",", "."))
                    break
    def scene_data(s_):
        d_ = day_data(s_.get("day", 0))
        return data if d_.get("marks") and s_["topic"] != "temp" else d_   # на графике метеостанции есть только температура: ветер, осадки и прочее берём из городских данных
    objs = [Scene(s["topic"], scene_data(s)) for s in scenes]
    for o_, s_ in zip(objs, scenes):
        o_.dur = s_["t1"] - s_["t0"]
        o_.marks = s_.get("marks")
        o_.hls = s_.get("hls")
        o_.data_extra = s_.get("extra")
    starts = [s["t0"] for s in scenes]
    seen = {}   # день -> {тема: время первого показа}
    for s in scenes:
        seen.setdefault(s.get("day", 0), {}).setdefault(s["topic"], s["t0"])
    base = make_base()
    base_stage = base.crop((0, STAGE_Y, W, STAGE_Y + STAGE_H))
    track = TextTrack(uk_shown or paras_display)
    fade = make_fade_mask()
    win_bg = base.crop((0, TEXT_TOP, W, TEXT_BOT))

    if not speech:
        try:
            snap_scene_bounds(voice, scenes, ptimes, objs, log)
            starts[:] = [s_["t0"] for s_ in scenes]
            seen.clear()
            for s_ in scenes:
                seen.setdefault(s_.get("day", 0), {}).setdefault(s_["topic"], s_["t0"])
        except Exception as e:
            log("видео: границы сцен по паузам не привязаны (%s)" % e)
        try:
            snap_now_marks(voice, scenes, objs, log)
        except Exception as e:
            log("видео: пауза для «сейчас» не найдена (%s), оставляю оценку по знакам" % e)
    # время показанных слов (подсветка и прокрутка текста)
    wtimes = {}
    if speech:
        for i_, para_ in enumerate(uk_shown or paras_display):
            try:
                wt_ = speech.times_shown(i_, para_)
                if wt_ and len(wt_) == len(track.pw[i_]):
                    wtimes[i_] = wt_
            except Exception as e:
                log("видео: слова абзаца %d не сопоставлены (%s)" % (i_, e))
        log("видео: подсветка по словам озвучки: абзацы %s" % (sorted(wtimes) or "нет"))
    music = pick_music(log)
    tail = END_TAIL if END_CARD else 0.4
    card = end_card()
    vid_len = total + tail
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-", "-i", voice]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music, "-filter_complex",
                "[1:a]apad=pad_dur=%.2f[v];[2:a]volume=%.2f,afade=t=out:st=%.2f:d=1.4[m];[v][m]amix=inputs=2:duration=first:normalize=0,afade=t=in:st=0:d=0.25[a]" % (tail, MUSIC_VOL, vid_len - 1.4),
                "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-af", "apad=pad_dur=%.2f,afade=t=in:st=0:d=0.25" % tail, "-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-t", "%.2f" % vid_len, "-movflags", "+faststart", out]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    nfr = int(vid_len * FPS)
    scroll = None
    for fi in range(nfr):
        t = fi / FPS
        # --- панель
        si = max(0, bisect.bisect_right(starts, t) - 1)
        sc = scenes[si]
        tl = t - sc["t0"]
        p = ease(tl / min(ANIM, max(0.6, (sc["t1"] - sc["t0"]) * 0.8)))
        stage = base_stage.copy()
        objs[si].draw(stage, tl, p)
        if si > 0 and tl < CROSS:
            prev = base_stage.copy()
            objs[si - 1].draw(prev, 99, 1.0)
            stage = Image.blend(prev, stage, ease(tl / CROSS))
        if sc["topic"] in ("now", "moon", "shine"):   # пока читают «сейчас», прогноза на экране нет
            pass
        elif sc["topic"] != "intro" or t > scenes[0]["t1"]:
            draw_chips(ImageDraw.Draw(stage, "RGBA"), day_data(sc.get("day", 0))["chips"], t, seen[sc.get("day", 0)], "press" if sc["topic"] == "hum" else "wind" if sc["topic"] == "wave" else "temp" if sc["topic"] in ("days", "vs") else sc["topic"])
        frame = base.copy()
        frame.paste(stage, (0, STAGE_Y))
        # --- текст
        ip = 0
        for k, (a, b) in enumerate(ptimes):
            if t >= a:
                ip = k
        a, b = ptimes[ip]
        frac = (t - a) / ((b - a) or 1)
        wt_ = wtimes.get(ip)
        if wt_:
            wi = bisect.bisect_right(wt_, t) - 1
            if wi < 0:
                cur_y = track.word_y(ip, 0, 0.0)
            else:
                nxt_ = wt_[wi + 1] if wi + 1 < len(wt_) else wt_[wi] + 0.5
                cur_y = track.word_y(ip, wi, (t - wt_[wi]) / ((nxt_ - wt_[wi]) or 1.0))
        else:
            cur_y = track.anchor(ip, min(frac, 0.999))
        scroll = cur_y if scroll is None else scroll + (cur_y - scroll) * 0.16
        win = win_bg.copy().convert("RGBA")
        track.render(win, scroll, cur_y)
        win_rgb = win.convert("RGB")
        win_rgb = Image.composite(win_rgb, win_bg, fade)
        frame.paste(win_rgb, (0, TEXT_TOP))
        if END_CARD and t > total + 0.2:
            frame = Image.blend(frame, card, ease(min(1.0, (t - total - 0.2) / 0.5)))
        try:
            ff.stdin.write(frame.tobytes())
        except BrokenPipeError:
            break
        if fi % (FPS * 10) == 0:
            log("видео: кадр %d из %d" % (fi, nfr))
    ff.stdin.close()
    ff.wait()
    log("видео: готово %s, %.1f МБ, %.1f с" % (out, os.path.getsize(out) / 1e6, vid_len))
    return out


# ---------------------------------------------------------------- данные
def facts_from(hours_day, extra, d, headline, date_str):
    """hours_day: [{dt,T,P,W,G,R}] за 07–23; extra: {'YYYY-MM-DDTHH': (...)}; d: dayfc."""
    hrs = [h["dt"] for h in hours_day]
    T = [h["T"] for h in hours_day]
    P = [h["P"] if h["P"] is not None else (hours_day[0]["P"] or 1013) for h in hours_day]
    G = [max(h["G"] or 0, h["W"] or 0) for h in hours_day]
    R = [h["R"] if (h["R"] or 0.0) >= 0.1 else 0.0 for h in hours_day]   # как в тексте: час слабее 0,1 мм сухой (среднее моделей даёт «следы»)
    cl = [extra.get(h.strftime("%Y-%m-%dT%H")) for h in hrs]
    ok = all(e and e[0] is not None for e in cl)
    cloud = [e[0] for e in cl] if ok else [50] * len(hrs)
    lm = [e[3] for e in cl] if ok and all(len(e) > 3 and e[3] is not None for e in cl) else None
    hi = [e[4] for e in cl] if ok and all(len(e) > 4 and e[4] is not None for e in cl) else None
    rhs = [e[2] if e and len(e) > 2 else None for e in cl]
    rh = [float(x) for x in rhs] if all(x is not None for x in rhs) else None
    sky = (d or {}).get("sky")
    if ok:   # подпись над графиком облачности по тем же рядам, что рисуются на графике (и что берёт текст прогноза)
        try:
            import weather_tg_outlook as _ol
            _pr = _ol.sky_profile(cloud, lm, hi)
            if _pr:
                sky = _pr["title"]
        except Exception:
            pass
    tot = sum(R)
    dp = P[-1] - P[0]
    ptrend = "почти без изменений" if abs(dp) < 1.5 else ("падает" if dp < 0 else "растёт")
    gm = max(G)
    wrap_d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    hl = wrap(wrap_d, re.sub(r"[^\w\s,.:%°−+–/-]", "", headline).strip(), F(70, True), W - 108)[:3]
    tiles = [("МАКС. ТЕМПЕРАТУРА", max(T), "°", C_TEMP), ("ПОРЫВЫ ДО", round(gm), "м/с", C_WIND),
             ("ОСАДКИ", round(tot, 1) if tot >= 0.5 else "нет", "мм" if tot >= 0.5 else "", C_RAIN), ("ДАВЛЕНИЕ", round(sum(P) / len(P)), "гПа", C_PRESS)]
    chips = [("temp", "Максимум", ftemp(max(T)) + "°"), ("wind", "Порывы", fnum(gm) + " м/с"),
             ("rain", "Осадки", (fnum(tot, 1) + " мм") if tot >= 0.5 else ("морось" if tot > 0 else "без осадков")), ("press", "Давление", fnum(sum(P) / len(P)) + " гПа")]
    return {"hours": hrs, "T": T, "P": P, "G": G, "R": R, "cloud": cloud, "cloud_lm": lm, "cloud_hi": hi, "rh": rh, "sky": sky,
            "span": "%02d:00–%02d:00" % (hrs[0].hour, hrs[-1].hour), "date": date_str, "headline_lines": hl, "tiles": tiles, "chips": chips, "ptrend": ptrend}


def demo_data():
    KY = timezone(timedelta(hours=2))
    base = datetime(2026, 12, 9, 7, tzinfo=KY)
    rng = random.Random(3)
    hours = []
    for i in range(17):
        hrs = base + timedelta(hours=i)
        hours.append({"dt": hrs, "T": 2 + 5 * math.sin((i - 3) / 17 * math.pi * 1.05) + rng.random() * 0.3, "P": 1016 - i * 0.35 + rng.random() * 0.2,
                      "W": 3 + rng.random() * 3, "G": 6 + 8 * math.sin(i / 16 * math.pi) + rng.random() * 2, "R": (1.2 if 9 <= i <= 12 else 0.0) * rng.random() + (0.8 if i == 15 else 0)})
    extra = {h["dt"].strftime("%Y-%m-%dT%H"): (88, 20000, 70, 12 + (i % 5) * 3, 85) for i, h in enumerate(hours)}
    d = {"sky": "высокая облачность"}
    return facts_from(hours, extra, d, "Облачно и ветрено: днём до +7°", "9 декабря, среда"), [
        "Облачно и ветрено: днём до плюс семи градусов. Девятое декабря, среда.",
        "Сегодня в Одессе высокая облачность, днём температура поднимется до плюс семи градусов, а к вечеру опустится.",
        "Ветер будет усиливаться, порывы днём достигнут четырнадцати метров в секунду. Берегите головные уборы.",
        "Днём возможен небольшой дождь, в сумме около одного миллиметра. Зонт лучше взять с собой.",
        "Атмосферное давление медленно падает, от тысяча шестнадцати до тысяча десяти гектопаскалей."]


def demo(out):
    data, spoken = demo_data()
    display = [s for s in spoken]
    display[0] = "Облачно и ветрено: днём до +7°\n9 декабря, среда"
    tmpd = tempfile.mkdtemp(prefix="wtgdemo_")
    files = []
    for i, s in enumerate(spoken):
        f = os.path.join(tmpd, "p%d.mp3" % i)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=%d:duration=%.2f" % (180 + 20 * i, max(3.0, len(s) / 13.5)), "-b:a", "64k", f], check=True)
        files.append(f)
    render_video(out, display, spoken, files, data)


# ---------------------------------------------------------------- подготовка выпуска и отправка
_WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


class DayPt(datetime):
    """Точка графика «по дням»: полдень дня с подписью (Пн, Вт...). Подпись по умолчанию из дня недели (pickle её не хранит)."""
    _label = None

    @property
    def label(self):
        return self._label or _WD[self.weekday()]

    @label.setter
    def label(self, v):
        self._label = v


REVIEW_TITLES = {"weekend": "прогноз на выходные", "rest": "погода до конца недели", "week": "обзор недели", "noon": "дневной прогноз", "afternoon": "прогноз на вечер и ночь", "prelim": "прогноз на 8–14 дней"}
REVIEW_LABELS = {"weekend": "ВЫХОДНЫЕ", "rest": "ДО КОНЦА НЕДЕЛИ", "week": "ПОГОДА НА НЕДЕЛЮ", "noon": "ДНЕВНОЙ ПРОГНОЗ", "afternoon": "ВЕЧЕР И НОЧЬ", "prelim": "ПОГОДА НА 8–14 ДНЕЙ"}


def afternoon_alts(hd, extra, headline, dayfc=None):
    """Прогноз выпуска 16:00 делится так же, как текст: «Вечером и ночью до 06:00» и «Завтра утром до 12:00». Раньше обоим абзацам давался один график
    до 12:00 завтра, и диапазон +4…+6 в тексте не совпадал с графиком (3,9…9,1). -> ([ночь, утро], {абзац: день}) или None, если часов мало.
    hd: часы от ближайшего часа до завтрашних 12:00 включительно."""
    end = hd[-1]["dt"]
    t06 = end.replace(hour=6, minute=0, second=0, microsecond=0)
    ev = [h for h in hd if h["dt"] < t06]
    mo = [h for h in hd if t06 <= h["dt"] < end]
    if len(ev) < 3 or len(mo) < 3:
        return None
    out = []
    for lab, part, a_, b_ in (("ВЕЧЕР И НОЧЬ", ev, ev[0]["dt"], t06 - timedelta(hours=1)), ("УТРО", mo, t06, end - timedelta(hours=1))):
        alt = facts_from(part, extra, dayfc(a_, b_) if dayfc else None, headline, "")
        alt["span"] = _day_label(lab, part[0]["dt"], part[-1]["dt"])
        alt["tsub"] = "максимум за период · минимум %s°"
        out.append(alt)
    return out, {2: 1, 3: 2}


def review_data(kind, headline, now, hours, extra, log, st=None):
    """Данные панелей для обзоров. weekend: почасовой прогноз Ансамбля, суббота и воскресенье (день 1 = воскресенье по слову в тексте);
    rest, week: по дням (средние по моделям: максимум, порывы, осадки); давления и облачности по дням нет, такие сцены заменяются на соседние."""
    import weather_tg_issue as iss
    import weather_tg_review as rv
    ln = now.astimezone(rv.KYIV)
    if kind == "weekend":
        if not hours:
            raise RuntimeError("Ансамбль не посчитан")
        sat, sun = rv.weekend_bounds(ln)

        def one(d):
            a = datetime(d.year, d.month, d.day, 0, tzinfo=rv.KYIV)   # сутки целиком, как в тексте (порывы и температура ночи)
            b = a.replace(hour=23)
            hd = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
            if len(hd) < 6:
                raise RuntimeError("мало часов прогноза на %s (%d)" % (d, len(hd)))
            return hd, iss.dayfc(hours, a, b)
        (hs, ds), (hu, du) = one(sat), one(sun)
        data = facts_from(hs, extra, ds, headline, "")
        alt = facts_from(hu, extra, du, headline, "")
        both = facts_from(hs + hu, extra, None, headline, "")
        data["tiles"] = both["tiles"]
        data.update({"label": REVIEW_LABELS[kind], "span": _day_label("СУББОТА", hs[0]["dt"], hs[-1]["dt"]), "alts": [alt], "day_pats": [r"воскресен"], "sentence_only": {1}, "clause_split": True})
        alt["span"] = _day_label("ВОСКРЕСЕНЬЕ", hu[0]["dt"], hu[-1]["dt"])
        return data
    if kind == "afternoon":   # факт дня по станциям (до сейчас) и прогноз до завтрашних 12:00; абзацы после факта показывают прогноз
        if st is None or not hours:
            raise RuntimeError("для выпуска 16:00 нужны наблюдения станций и Ансамбль")
        ob = rv.day_obs(st, ln, now)
        if not ob:
            raise RuntimeError("мало наблюдений станций")
        hobs = obs_hours(st, ln, now, {"obs": ob})
        if len(hobs) < 5:
            raise RuntimeError("мало фактических часов для графиков (%d)" % len(hobs))
        data = facts_from(hobs, extra, {"sky": None}, headline, "")
        _obs_overrides(data, ob)
        data.update({"label": REVIEW_LABELS[kind], "past": True, "span": _day_label("ФАКТ", hobs[0]["dt"], hobs[-1]["dt"])})
        a = ln.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        b = datetime(ln.year, ln.month, ln.day, 12, tzinfo=rv.KYIV) + timedelta(days=1)
        hd = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
        if len(hd) < 6:
            raise RuntimeError("мало часов прогноза на вечер (%d)" % len(hd))
        split = afternoon_alts(hd, extra, headline, lambda x, y: iss.dayfc(hours, x, y))
        if split:
            data.update({"alts": split[0], "day_paras": split[1]})
            return data
        alt = facts_from(hd, extra, iss.dayfc(hours, a, b), headline, "")
        alt["span"] = "ДАЛЕЕ ДО 12:00 ЗАВТРА"
        alt["tsub"] = "максимум за период · минимум %s°"
        data.update({"alts": [alt], "day_paras": {2: 1, 3: 1}})
        return data
    if kind == "noon":   # сегодня (остаток), завтра, послезавтра: почасовой Ансамбль, день сцены по словам «завтра» / «послезавтра»
        if not hours:
            raise RuntimeError("Ансамбль не посчитан")
        t0 = ln.date()
        sets = []
        for k, lab in enumerate(("СЕГОДНЯ", "ЗАВТРА", "ПОСЛЕЗАВТРА")):
            d = t0 + timedelta(days=k)
            a = datetime(d.year, d.month, d.day, 7, tzinfo=rv.KYIV)
            b = a.replace(hour=23)
            if k == 0:
                a = max(a, ln.replace(minute=0, second=0, microsecond=0))
            hd = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
            if len(hd) < 5:
                raise RuntimeError("мало часов прогноза на %s (%d)" % (d, len(hd)))
            sets.append((lab, hd, iss.dayfc(hours, a, b)))
        ds = [facts_from(hd, extra, dfc, headline, "") for _, hd, dfc in sets]
        data = ds[0]
        data["tiles"] = facts_from(sum((hd for _, hd, _ in sets), []), extra, None, headline, "")["tiles"]
        for (lab, hd, _), x in zip(sets, ds):
            x["span"] = _day_label(lab, hd[0]["dt"], hd[-1]["dt"])
        data.update({"label": REVIEW_LABELS[kind], "alts": ds[1:], "day_pats": [r"\bзавтра", r"послезавтра"], "sentence_only": {1}})
        return data
    daily = rv.fetch_daily(log)
    if kind in ("week", "prelim"):
        if kind == "week":
            a, b = rv.week_bounds(ln)
        else:
            import weather_tg_2weeks as tw
            a, b = tw.second_week(ln)
        days = [a + timedelta(days=i) for i in range(7)]
    else:
        d0 = ln.date()
        sun = d0 + timedelta(days=(6 - d0.weekday()) % 7)
        days = [d0 + timedelta(days=i) for i in range(1, (sun - d0).days + 1)]
    pts, lows = [], []
    for d in days:
        rec = daily.get(d)
        if not rec or not rec["tmax"] or not rec["tmin"]:
            continue
        st_ = rv.day_stat(rec)
        dt = DayPt(d.year, d.month, d.day, 12, tzinfo=rv.KYIV)
        dt.label = rv.WD[d.weekday()]
        pr = st_["pm"] if st_["wet"] else 0.0   # как в тексте: «осадки, до N мм» (максимум по прогнозам), а не среднее
        pts.append({"dt": dt, "T": st_["hi"], "P": 1013.0, "W": 0.0, "G": st_["gust"], "R": pr})
        lows.append(st_["lo"])
    if len(pts) < 2:
        raise RuntimeError("мало дней для графиков (%d)" % len(pts))
    data = facts_from(pts, {}, {"sky": None}, headline, "")
    tmin = min(lows)
    data["tiles"][3] = ("МИН. ТЕМПЕРАТУРА", ftemp(tmin), "°", C_TEMP)
    rmax = max(p_["R"] for p_ in pts)
    data["tiles"][2] = ("ОСАДКИ В ДЕНЬ ДО", int(round(rmax)), "мм", C_RAIN) if rmax >= 0.5 else ("ОСАДКИ", "нет", "", C_RAIN)
    data["chips"][2] = ("rain", "Осадки", ("до %d мм" % round(rmax)) if rmax >= 0.5 else "нет")
    data["chips"][3] = ("temp", "Минимум", ftemp(tmin) + "°")
    f0, f1 = pts[0]["dt"], pts[-1]["dt"]
    data.update({"label": REVIEW_LABELS[kind], "per": "период", "tmin_all": tmin, "tsub": "максимум по дням · минимум %s°", "skip": {"press", "sky"}, "clause_split": True,
                 "span": "%s %02d.%02d – %s %02d.%02d" % (f0.label.upper(), f0.day, f0.month, f1.label.upper(), f1.day, f1.month)})
    return data


def obs_hours(st, ln, now, parts, first=7):
    """Фактические часы вечернего выпуска: 07:00..последний полный час (Киев) -> [{dt,T,P,W,G,R}].
    Температура и давление: медиана станций в 10-минутных корзинах (как в тексте), порывы: максимум по станциям за час,
    осадки: по часам, «второй по величине» прирост суммы среди станций (дождь подтверждён минимум двумя датчиками)."""
    import weather_tg_channel as ch
    import weather_tg_issue as iss
    d0 = ln.replace(hour=0, minute=0, second=0, microsecond=0)
    u0, u1 = d0.astimezone(timezone.utc), now + timedelta(minutes=1)
    ts_ = iss.city_series(st, "temp", u0, u1)
    ps_ = iss.city_series(st, "p", u0, u1)
    bad = set(getattr(ch, "RAIN_UNRELIABLE", ()))
    ob = parts.get("obs") or {}

    def near(series, t):
        if not series:
            return None
        x = min(series, key=lambda r: abs((r[0] - t).total_seconds()))
        return x[1] if abs((x[0] - t).total_seconds()) <= 1800 else None

    def rain(ta, tb):
        dif = []
        for sid, s_ in st.items():
            if sid in bad:
                continue
            v = [o["ptot"] for o in s_["obs"] if o.get("ptot") is not None and ta <= o["ts"] <= tb]
            if len(v) >= 2:
                dif.append(max(0.0, max(v) - min(v)))
        dif.sort(reverse=True)
        return dif[1] if len(dif) >= 2 else 0.0
    last = min(ln.hour, 21)
    out = []
    for h in range(first, last + 1):
        dt = ln.replace(hour=h, minute=0, second=0, microsecond=0)
        ta = dt.astimezone(timezone.utc)
        tb = ta + timedelta(hours=1)
        T, P = near(ts_, ta), near(ps_, ta)
        if T is None:
            continue
        ge = iss.station_extreme(st, "gust", ta, tb, max)
        out.append({"dt": dt, "T": T, "P": P, "W": 0.0, "G": ge[0] if ge else 0.0, "R": rain(ta, tb) if ob.get("rain", 0) > 0 else 0.0})
    if ob.get("tmax") is not None and out:   # точные суточные экстремумы из текста: максимум ставим в час, где он был (по ряду)
        i = max(range(len(out)), key=lambda k: out[k]["T"])
        out[i]["T"] = max(out[i]["T"], ob["tmax"])
    return out


def _obs_overrides(data, ob):
    """Суточные числа факта (из текста / day_obs) в плитки и плашки вступления."""
    if ob.get("tmin") is not None:
        data["tmin_all"] = ob["tmin"]
    if ob.get("gust") is not None:
        data["tiles"][1] = ("ПОРЫВЫ ДО", round(ob["gust"]), "м/с", C_WIND)
        data["chips"][1] = ("wind", "Порывы", fnum(ob["gust"], 0 if ob["gust"] == int(ob["gust"]) else 1) + " м/с")
    if ob.get("rain") is not None:
        r_ = ob["rain"]
        data["tiles"][2] = ("ОСАДКИ", round(r_, 1) if r_ >= 0.5 else "нет", "мм" if r_ >= 0.5 else "", C_RAIN)
        data["chips"][2] = ("rain", "Осадки", (fnum(r_, 1) + " мм") if r_ >= 0.5 else "без осадков")
    if ob.get("tmax") is not None:
        data["chips"][0] = ("temp", "Максимум", ftemp(ob["tmax"]) + "°")
        data["tiles"][0] = ("МАКС. ТЕМПЕРАТУРА", ob["tmax"], "°", C_TEMP)
    data["tiles"][3] = ("ДАВЛЕНИЕ", data["tiles"][3][1], "гПа", C_PRESS)


def evening_exact(data, hobs, st, ln, now, gmc):
    """Вечерние панели: те же значения, что в тексте (десятые, порыв в своём часе, плитка максимума по ГМЦ)."""
    import weather_tg_issue as iss
    data["tdec"] = True
    data["tsub"] = "по городу: максимум · минимум %s°"
    data["chips"][0] = ("temp", "Максимум", ftemp1(max(data["T"])) + "°")
    t0 = ln.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    gx = iss.station_extreme(st, "gust", t0, now + timedelta(minutes=1), max)   # тот же отбор, что и в тексте
    if gx:
        at = gx[2].astimezone(ln.tzinfo)
        for i, h in enumerate(hobs):
            if h["dt"].hour == at.hour:
                data["G"][i] = gx[0]   # часовой фильтр одиночных выбросов мог срезать суточный максимум
        data["gust_all"], data["gust_at"] = gx[0], at.strftime("%H:%M")
    hi = (gmc or {}).get("tmax")
    data["tiles"][0] = ("МАКС. ТЕМПЕРАТУРА", round(hi if hi is not None else max(data["T"]), 1), "°", C_TEMP)


def gmc_alt(gmc, ln, extra, data, head, dstr):
    """График метеостанции ГМЦ за сегодня (по срокам, между ними по прямой) с отметками минимума и максимума. -> dict или None."""
    if not gmc or gmc.get("tmin") is None or gmc.get("tmax") is None:
        return None
    day0 = ln.replace(hour=0, minute=0, second=0, microsecond=0)
    ser = sorted(((t.astimezone(ln.tzinfo) - day0).total_seconds() / 3600.0, v) for t, v in gmc.get("series") or [])
    if len(ser) < 4:
        return None
    hrs = list(range(0, int(min(23, ser[-1][0])) + 1))
    if len(hrs) < 6 or ser[0][0] > 0:
        return None
    # максимальный и минимальный термометры дают значения между сроками: ставим их опорными точками рядом с самым тёплым
    # (днём) и самым холодным (ночью) сроком, кривую ведём плавно без выбросов (PCHIP), в опорных точках она округлая
    pts, marks = dict(ser), []
    for target, lo_, hi_, pick_ in ((gmc["tmax"], 8, 20, max), (gmc["tmin"], 0, 8, min)):
        cand = [x for x in ser if lo_ <= x[0] <= hi_ and all(abs(x[0] - m_) >= 1.5 for m_ in marks)]   # минимум не должен затирать точку максимума
        if not cand:
            return None
        k = int(round(pick_(cand, key=lambda x: x[1])[0]))
        for t_ in [t_ for t_ in pts if abs(t_ - k) < 1.5 and t_ not in marks]:
            del pts[t_]
        pts[float(k)] = target
        marks.append(k)
    xs = sorted(pts)
    from scipy.interpolate import PchipInterpolator
    curve = PchipInterpolator(xs, [pts[x] for x in xs])
    sel = [{"dt": day0 + timedelta(hours=h), "T": float(curve(h)), "P": 1013.0, "W": 0.0, "G": 0.0, "R": 0.0} for h in hrs]
    alt = facts_from(sel, extra, None, head, dstr)
    chips = list(data["chips"])
    chips[0] = ("temp", "Максимум", ftemp1(gmc["tmax"]) + "°")
    alt.update({"span": _day_label("ГИДРОМЕТЦЕНТР", sel[0]["dt"], sel[-1]["dt"]), "marks": marks, "tdec": True, "past": True,
                "tsub": "максимум днём · минимум ночью %s°", "tmin_all": gmc["tmin"], "label": data.get("label"), "chips": chips})
    return alt


def _day_label(prefix, a, b=None):
    return "%s %02d:00–%02d:00" % (prefix, a.hour, (b or a).hour)


def morning_exact(data, shown):
    """Утренний выпуск: максимум с десятыми, как в тексте; под фразой о разнице между районами ночью панель районов."""
    data["tdec"] = True
    data["chips"][0] = ("temp", "Максимум", ftemp1(max(data["T"])) + "°")
    m = re.search(r"ночью[^.]*?районам?[^:]*?|ночью температура[^.]*?по городу", " ".join(shown), re.I)
    txt = " ".join(shown)
    v = r"([+−-]?\d+(?:,\d+)?)\s*°C?"
    m = (re.search(r"ночью[^:]*: в ([А-ЯЁ][^,:]*?) было " + v + r", в ([А-ЯЁ][^,:]*?) " + v, txt)
         or re.search(r"ночью между районами[^:]*: ([^—]+?) — " + v + r", ([^—]+?) — " + v, txt))
    if not m or data.get("alts"):
        return
    num = lambda x: float(x.replace(",", ".").replace("−", "-"))
    def short(x):   # «в Центре города», «в Западной части» -> подписи в именительном падеже
        x = re.sub(r"\s*города$", "", x.strip())
        x = re.sub(r"^Центре$", "Центр", x)
        return re.sub(r"^(\S+?)ой части$", r"\1ая часть", x)
    alt = dict(data, span="ПО РАЙОНАМ НОЧЬЮ", dist=[(short(m.group(1)), num(m.group(2))), (short(m.group(3)), num(m.group(4)))])
    data["alts"], data["day_pats"] = [alt], [r"прошедшей ночью|между районами|такой перепад"]


def rain_alt(hours, ln, extra, head, dstr, b):
    """Данные графика для предупреждения об осадках, если они выходят за окно остальных графиков (b): часы вокруг самого эпизода.
    22.12: дождь с 23:00, а на экране было окно 11:00-23:00 и «0 мм, осадков не ожидается». -> dict или None."""
    import weather_tg_channel as ch
    ro = ch.rain_outlook(hours, ln)
    if not ro or ro["end"] <= b:
        return None
    wa = max(ln.replace(minute=0, second=0, microsecond=0), ro["start"] - timedelta(hours=3))
    wb = max(ro["end"] + timedelta(hours=2), wa + timedelta(hours=8))
    sel = [dict(h, dt=h["dt"].astimezone(ln.tzinfo)) for h in hours if wa <= h["dt"] <= wb and h["T"] is not None]
    if len(sel) < 6:
        return None
    for h in sel:   # сумма на графике та же, что в тексте: только часы эпизода
        if not ro["start"] < h["dt"] <= ro["end"]:
            h["R"] = 0.0
    alt = facts_from(sel, extra, None, head, dstr)
    alt.update({"per": "период", "expect": True, "label": "СВОДКА"})
    return alt


def prepare_issue(text, parts, hours, ln, log=print, kind="morning", st=None, now=None):
    """Данные для панели и абзацы (на экран и для озвучки) по готовому тексту выпуска.
    morning: панели по прогнозу на сегодня. evening: сегодняшние панели по фактическим данным станций, «завтра» по прогнозу."""
    import weather_tg_ai as ai
    import weather_tg_issue as iss
    import weather_tg_outlook as ol
    import weather_tg_tts as tts
    extra = ol.fetch_extra(log)
    head = parts["headline"]
    dstr = re.sub(r"<[^>]+>", "", parts["date"])
    if kind == "evening":
        if st is None or now is None:
            raise RuntimeError("для вечернего видео нужны наблюдения станций")
        hobs = obs_hours(st, ln, now, parts, first=0)   # сутки целиком: ночной минимум и ночные порывы видны на графиках
        if len(hobs) < 6:
            raise RuntimeError("мало фактических часов для графиков (%d)" % len(hobs))
        data = facts_from(hobs, extra, {"sky": None}, head, dstr)
        ob = parts.get("obs") or {}
        data["shine"] = parts.get("shine")
        data.update({"label": "ВЕЧЕРНИЕ ИТОГИ", "past": True, "span": _day_label("ФАКТ", hobs[0]["dt"], hobs[-1]["dt"])})
        _obs_overrides(data, ob)
        evening_exact(data, hobs, st, ln, now, parts.get("gmc"))
        if hours:   # завтра: прогноз Ансамбля, сцены со словом «завтра»
            tom = (ln + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
            a, b = tom.replace(hour=7), tom.replace(hour=23)
            hday = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
            if len(hday) >= 6:
                alt = facts_from(hday, extra, iss.dayfc(hours, a, b), head, dstr)
                alt["span"] = _day_label("ЗАВТРА", hday[0]["dt"], hday[-1]["dt"])
                alt["tdec"] = True   # десятые, как в тексте и озвучке (25.12)
                alt["chips"] = list(alt["chips"])
                alt["chips"][0] = ("temp", "Максимум", ftemp1(max(alt["T"])) + "°")
                data["alts"] = [alt]
                data["day_pats"] = [r"завтра|на следующ"]
        g_alt = gmc_alt(parts.get("gmc"), ln, extra, data, head, dstr)
        if g_alt:   # фразы про метеостанцию показывают её график, а не городской
            al_ = list(data.get("alts") or [])
            pats_ = list(data.get("day_pats") or [])
            if not al_:
                al_, pats_ = [data], [r"(?!)"]
            data["alts"], data["day_pats"] = al_ + [g_alt], pats_ + [r"метеостанци|ГМЦ"]
    elif kind in REVIEW_TITLES:
        if now is None:
            now = ln.astimezone(timezone.utc)
        data = review_data(kind, head, now, hours, extra, log, st)
    elif kind == "radio":   # регулярная сводка ГМЦ: панели по прогнозу Ансамбля на ближайшие 12 часов
        a = ln.replace(minute=0, second=0, microsecond=0)
        b = a + timedelta(hours=12)
        d = iss.dayfc(hours, a, b)
        hday = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
        if len(hday) < 6:
            raise RuntimeError("мало часов прогноза для графиков (%d)" % len(hday))
        data = facts_from(hday, extra, d, head, dstr)
        data["label"] = "СВОДКА"
        try:   # часовой ряд высоты волн на то же окно, что и остальные графики: сцена для фразы «Волны останутся / поднимутся …»
            marine = ol.fetch_marine(log)
            ws = [(marine.get(h["dt"].strftime("%Y-%m-%dT%H")) or (None,))[0] for h in hday]
            if ws and all(x is not None for x in ws):
                data["wave_series"] = [float(x) for x in ws]
                hm = max(x for x, h in zip(ws, hday) if h["dt"] < b)
                data["wave_shown_cm"] = float(max(5, int(round(hm * 100 / 5.0)) * 5)) if hm < 1.0 else round(hm, 1) * 100.0   # как в тексте (wave_cm)
        except Exception as e:
            log("видео: ряд волн недоступен (%s)" % type(e).__name__)
    else:
        a = ln.replace(hour=7, minute=0, second=0, microsecond=0)
        b = ln.replace(hour=23, minute=0, second=0, microsecond=0)
        d = iss.dayfc(hours, a, b)
        hday = [h for h in hours if a <= h["dt"] <= b and h["T"] is not None]
        if len(hday) < 6:
            raise RuntimeError("мало часов прогноза для графиков (%d)" % len(hday))
        data = facts_from(hday, extra, d, head, dstr)
    if re.search(r"морос", text):   # текст говорит о мороси: плашки не должны показывать «нет»
        for d_ in [data] + list(data.get("alts") or []):
            d_["chips"] = [(c[0], c[1], "морось") if c[0] == "rain" and c[2] in ("без осадков", "нет") else c for c in d_.get("chips", [])]
            d_["tiles"] = [("ОСАДКИ", "морось", "", t[3]) if t[0] == "ОСАДКИ" and t[1] == "нет" else t for t in d_.get("tiles", [])]
    spoken_all = tts.voice_text(text)
    spoken = [p.strip() for p in re.split(r"\n\s*\n", spoken_all) if p.strip()]
    shown_raw = text.split("<blockquote")[0]
    ls = [x for x in shown_raw.split("\n") if "href=" not in x and "t.me/" not in x and not x.strip().startswith(("🔗", "#"))]
    shown_all = re.sub("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]", "", _html.unescape(re.sub(r"<[^>]+>", "", ai.degc("\n".join(ls)))))
    shown = ["\n".join(re.sub(r"\s+", " ", x).strip() for x in p.split("\n") if x.strip()) for p in re.split(r"\n\s*\n", shown_all) if p.strip()]
    shown = [re.sub(r"^\s*Совет:\s*", "", p) for p in shown]   # слово «Совет» в ролике не нужно (17.12)
    spoken = [re.sub(r"^\s*Совет[:,.]?\s*", "", p) for p in spoken]
    if len(shown) != len(spoken):
        log("видео: абзацы текста и озвучки не совпали (%d и %d): показываю озвучиваемый текст" % (len(shown), len(spoken)))
        shown = [re.sub(r"\s+", " ", p) for p in spoken]
    if kind == "morning":
        try:
            add_moon(shown, spoken, data["hours"][0])
        except Exception as e:
            log("видео: абзац о Луне не добавлен (%s: %s)" % (type(e).__name__, str(e)[:100]))
        try:
            morning_exact(data, shown)
        except Exception as e:
            log("видео: уточнения утренних панелей не построены (%s: %s)" % (type(e).__name__, str(e)[:100]))
    if kind in ("morning", "evening") and "вчера" in text.lower():
        try:
            add_yesterday(data, log)
        except Exception as e:
            log("видео: вчерашний график не построен (%s: %s)" % (type(e).__name__, str(e)[:100]))
    if kind == "radio":
        try:
            for i, sp in enumerate(spoken):
                if sp.startswith("Обратите внимание") and re.search(r"дожд|снег|осадк", sp):
                    alt = rain_alt(hours, ln, extra, head, dstr, ln.replace(minute=0, second=0, microsecond=0) + timedelta(hours=12))
                    if alt:
                        data["alts"], data["day_paras"] = [alt], {i: 1}
                    break
        except Exception as e:
            log("видео: график для предупреждения об осадках не построен (%s: %s)" % (type(e).__name__, str(e)[:100]))
    return shown, spoken, data


def add_moon(shown, spoken, h0):
    """Абзац о Луне сразу после абзаца о восходе и закате Солнца: в бегущий текст и в озвучку (в пост канала не идёт)."""
    import weather_tg_astro as astro
    import weather_tg_tts as tts
    if any(re.match(r"\W*Луна\b", p) for p in shown):
        return
    i = next((k for k, p in enumerate(shown) if sun_facts(p)), None)
    if i is None:
        return
    text = astro.paragraph(h0.date(), h0.tzinfo)
    shown.insert(i + 1, text)
    spoken.insert(i + 1, tts.voice_text(text).strip())


def smooth_day(vals, tmax):
    """Сглаживает часовой ряд станций (ступеньки и мелкие горбы), вершину оставляет равной суточному максимуму из текста."""
    n = len(vals)
    s = list(vals)
    for _ in range(3):
        s = [(s[max(0, i - 1)] + 2 * s[i] + s[min(n - 1, i + 1)]) / 4.0 for i in range(n)]
    k = s.index(max(s))
    add = tmax - s[k]
    return [v + add * math.exp(-((i - k) / 2.0) ** 2) for i, v in enumerate(s)]


def add_yesterday(data, log=print):
    """Температура вчерашних суток по тем же частным станциям (история Weather Underground), на те же часы, что и data."""
    import json
    import time
    import urllib.parse
    import urllib.request
    import weather_tg_channel as ch
    import weather_tg_issue as iss
    hrs = data["hours"]
    day = hrs[0].date() - timedelta(days=1)
    keys = [k for k in ch.load_env().get("WU_KEYS", "").split(",") if k]
    st = {}
    for n, (sid, name) in enumerate(ch.STATIONS):
        for i in range(len(keys)):
            url = "https://api.weather.com/v2/pws/history/all?" + urllib.parse.urlencode({"stationId": sid, "format": "json", "units": "m",
                                                                                          "numericPrecision": "decimal", "date": day.strftime("%Y%m%d"), "apiKey": keys[(n + i) % len(keys)]})
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                    raw = json.loads(r.read() or b"{}").get("observations") or []
                obs = [x for x in (ch.parse_obs(o) for o in raw) if x]
                if obs:
                    st[sid] = {"name": name, "obs": obs}
                break
            except Exception as e:
                if getattr(e, "code", None) not in (401, 403, 429):
                    break
        time.sleep(0.3)
    t0 = datetime(day.year, day.month, day.day, tzinfo=hrs[0].tzinfo)
    ser = iss.city_series(st, "temp", t0.astimezone(timezone.utc), (t0 + timedelta(days=1)).astimezone(timezone.utc))
    out = []
    for h in hrs:
        t = (h - timedelta(days=1)).astimezone(timezone.utc)
        x = min(ser, key=lambda r: abs((r[0] - t).total_seconds()), default=None)
        if not x or abs((x[0] - t).total_seconds()) > 3600:
            log("видео: вчерашние наблюдения неполные, сравнения на графике не будет")
            return
        out.append(x[1])
    tmax = max(v for _, v in ser)
    data["T_prev"], data["prev_tmax"] = smooth_day(out, tmax), tmax
    log("видео: вчера по станциям максимум %.1f (станций %d)" % (data["prev_tmax"], len(st)))


def video_cover(path, at=2.5):   # для TikTok-копии с обложкой кадр 2,5 с в Telegram остаётся прежним
    """JPEG-кадр первой карточки ролика. -> bytes или None."""
    import subprocess
    try:
        p = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", "-q:v", "4", "-f", "mjpeg", "-"], capture_output=True, timeout=60)
        return p.stdout or None
    except Exception:
        return None


def tg_send_video(env, chat, path, caption, silent, duration=None):
    if not caption.startswith(("📱", "🎬 <b>Повтор")):
        caption = uk.html(caption)
    """sendVideo в чат. -> True или строка с причиной."""
    import json
    import time
    import urllib.error
    import urllib.request
    b = "----wtgv%d" % int(time.time() * 1000)
    fields = [("chat_id", chat), ("caption", caption), ("parse_mode", "HTML"), ("supports_streaming", "true"), ("width", str(W)), ("height", str(H)),
              ("disable_notification", "true" if silent else "false")]
    if duration:
        fields.append(("duration", str(int(duration))))
    parts = [("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode() for k, v in fields]
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"video\"; filename=\"weather.mp4\"\r\nContent-Type: video/mp4\r\n\r\n" % b).encode() + open(path, "rb").read() + b"\r\n")
    cover = video_cover(path)
    if cover:   # обложка с уже набежавшими цифрами: без неё Telegram берёт первый кадр с «0°»
        parts.insert(-1, ("--%s\r\nContent-Disposition: form-data; name=\"cover\"\r\n\r\nattach://coverfile\r\n" % b).encode())
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"coverfile\"; filename=\"cover.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n" % b).encode() + cover + b"\r\n")
    parts.append(("--%s--\r\n" % b).encode())
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendVideo" % env["WEATHER_TG_TOKEN"], data=b"".join(parts), headers={"Content-Type": "multipart/form-data; boundary=" + b})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return bool(json.loads(r.read().decode()).get("ok"))
    except urllib.error.HTTPError as e:
        return "HTTP %s %s" % (e.code, e.read()[:160].decode("utf-8", "replace"))
    except Exception as e:
        return type(e).__name__


WL_SEC = {"intro": 4.5, "temp": 6.0, "wind": 6.0, "rain": 6.0, "sky": 6.0, "press": 6.0, "sea": 9.0}
WL_ORDER = ["temp", "wind", "rain", "sky", "press", "sea"]
WL_Y = 330   # верх панели в кадре (под панелью ряд плашек-тем)
WL_MUSIC_VOL = 0.7


def pick_music(log=print):
    """Трек для ролика: по очереди (меняется каждые 3 часа); WTG_MUSIC=часть имени файла выбирает трек принудительно (для проб)."""
    avail = [next((p for p in tr if os.path.exists(p)), None) for tr in MUSIC_TRACKS]
    avail = [p for p in avail if p]
    if not avail:
        return None
    want = os.environ.get("WTG_MUSIC")
    forced = [p for p in avail if want and want.lower() in os.path.basename(p).lower()]
    m = forced[0] if forced else avail[int(datetime.now().timestamp() // 10800) % len(avail)]
    log("видео: музыка %s" % os.path.basename(m))
    return m


def render_wordless(out, shown, data, log=print):
    """Ролик без озвучки и бегущего текста: только панели и музыка. Длительность сцен фиксированная, внизу ряд плашек-тем с подсветкой текущей."""
    sea = sea_facts(shown)
    pnow, pkind = precip_facts(shown)
    alts = data.get("alts") or []
    days = [data] + list(alts)   # выходные, неделя: у каждого дня свои данные панели
    for dd in days:
        dd["sea"], dd["precip_now"], dd["precip_kind"] = sea, pnow, pkind
    plan = [("intro", 0)]
    for k, dd in enumerate(days):
        skip = set(dd.get("skip") or [])
        plan += [(t, k) for t in WL_ORDER if t not in skip and (t != "sea" or sea)]
    k_sec = min(1.0, 70.0 / sum(WL_SEC[t] for t, _ in plan))   # длинные обзоры сжимаем, чтобы ролик не затягивался
    scenes, t0 = [], 0.0
    for tp, k in plan:
        scenes.append({"t0": t0, "t1": t0 + WL_SEC[tp] * k_sec, "topic": tp, "day": k})
        t0 += WL_SEC[tp] * k_sec
    topics = [t for t in WL_ORDER if any(s["topic"] == t for s in scenes)]
    tail = END_TAIL
    card = end_card()
    total = t0
    vid_len = total + tail
    log("видео без слов: %.1f с, сцены: %s" % (vid_len, ", ".join("%s %.0f–%.0f" % (s["topic"], s["t0"], s["t1"]) for s in scenes)))
    objs = [Scene(s["topic"], days[s["day"]]) for s in scenes]
    for o_, s_ in zip(objs, scenes):
        o_.dur = s_["t1"] - s_["t0"]
    starts = [s["t0"] for s in scenes]
    seen = {}   # день -> {тема: время первого показа}
    for s in scenes:
        seen.setdefault(s["day"], {}).setdefault(s["topic"], s["t0"])
    seen_any = {}
    for s in scenes:
        seen_any.setdefault(s["topic"], s["t0"])
    base = make_base()
    base_stage = base.crop((0, STAGE_Y, W, STAGE_Y + STAGE_H))
    music = pick_music(log)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-"]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music, "-filter_complex", "[1:a]volume=%.2f,afade=t=in:d=0.8,afade=t=out:st=%.2f:d=1.6[a]" % (WL_MUSIC_VOL, vid_len - 1.6), "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p"] + (["-c:a", "aac", "-b:a", "160k"] if music else []) + ["-t", "%.2f" % vid_len, "-movflags", "+faststart", out]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    pills = [t for t in topics]
    pw, ph, pgap = 320, 92, 20
    nfr = int(vid_len * FPS)
    for fi in range(nfr):
        t = fi / FPS
        si = max(0, bisect.bisect_right(starts, t) - 1)
        sc = scenes[si]
        tl = t - sc["t0"]
        p = ease(tl / min(ANIM, max(0.6, (sc["t1"] - sc["t0"]) * 0.8)))
        stage = base_stage.copy()
        objs[si].draw(stage, tl, p)
        if si > 0 and tl < CROSS:
            prev = base_stage.copy()
            objs[si - 1].draw(prev, 99, 1.0)
            stage = Image.blend(prev, stage, ease(tl / CROSS))
        if sc["topic"] != "intro":
            draw_chips(ImageDraw.Draw(stage, "RGBA"), days[sc["day"]]["chips"], t, seen[sc["day"]], sc["topic"])
        frame = base.copy()
        frame.paste(stage, (0, WL_Y))
        d = ImageDraw.Draw(frame, "RGBA")
        # ряд плашек-тем: текущая подсвечена, пройденные слабее, будущие тусклые
        for k, tp in enumerate(pills):
            c, r = k % 3, k // 3
            x0 = 40 + c * (pw + pgap)
            y0 = 1390 + r * (ph + pgap)
            col = TOPIC_COLOR[tp]
            on = sc["topic"] == tp
            done = seen_any[tp] < sc["t0"] and not on
            rounded(d, [x0, y0, x0 + pw, y0 + ph], 28, fill=col + ((70 if on else (34 if done else 12)),), outline=col + ((255 if on else (150 if done else 70)),), width=5 if on else 2)
            d.text((x0 + pw / 2, y0 + ph / 2), TOPIC_LABEL[tp], font=F(34, True), fill=(255, 255, 255, 255) if on else (col + ((220 if done else 120),)), anchor="mm")
        # общий прогресс
        d.rounded_rectangle([40, 1700, W - 40, 1708], 4, fill=(255, 255, 255, 30))
        d.rounded_rectangle([40, 1700, 40 + (W - 80) * min(1.0, t / total), 1708], 4, fill=C_INTRO + (230,))
        if t > total + 0.2:
            frame = Image.blend(frame, card, ease(min(1.0, (t - total - 0.2) / 0.5)))
        try:
            ff.stdin.write(frame.tobytes())
        except BrokenPipeError:
            break
        if fi % (FPS * 10) == 0:
            log("видео без слов: кадр %d из %d" % (fi, nfr))
    ff.stdin.close()
    ff.wait()
    log("видео без слов: готово %s, %.1f МБ, %.1f с" % (out, os.path.getsize(out) / 1e6, vid_len))
    return out, total


def job_main(path):
    """Фоновая сборка ролика (процесс, отделённый от основного запуска канала, чтобы рендер не держал его блокировку и не задерживал тревоги).
    Задание: pickle с text, parts, hours, ln, silent, title, kind, now. Роликов одновременно не больше одного (flock)."""
    import fcntl
    import pickle
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import weather_tg_channel as ch
    job = pickle.load(open(path, "rb"))
    try:
        os.remove(path)
    except OSError:
        pass
    lk = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "video.lock"), "w")
    fcntl.flock(lk, fcntl.LOCK_EX)   # ждём очереди: на VPS два ядра, два рендера сразу не нужны
    env = ch.load_env()
    ok = send_issue_video(env, job["text"], job["parts"], job["hours"], job["ln"], job["silent"], ch.log, chat=job.get("chat"), title=job["title"], kind=job["kind"], now=job["now"])
    ch.log("видео (фон): %s, отправлено: %s" % (job["title"], ok))
    return 0 if ok else 3


def send_wordless(env, text, parts, hours, ln, log, chat, now=None):
    """Пробный ролик без слов в служебный канал. Gemini не нужен."""
    import shutil
    tmpd = tempfile.mkdtemp(prefix="wtgvid_")
    try:
        shown, spoken, data = prepare_issue(text, parts, hours, ln, log, kind="radio", now=now)
        out, total = render_wordless(os.path.join(tmpd, "episode.mp4"), shown, data, log)
        ok = tg_send_video(env, chat, out, "🎬 <b>Пробный ролик без слов</b>", True, duration=total)
        log("видео без слов: отправлено: %s" % ok)
        return ok is True
    except Exception as e:
        log("видео без слов: сбой %s: %s" % (type(e).__name__, str(e)[:160]))
        return False
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


FIX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "video_fixtures")
FIX_KEEP = 24   # сколько последних автосохранений (auto_*) держать; закреплённые (pin_*) не удаляются


def save_fixture(name, shown, spoken, data, text, title, kind):
    """Все входы ролика: показанный и произносимый текст, данные графиков, полный текст поста. Озвучку докладывает send_issue_video."""
    import pickle
    import shutil
    d = os.path.join(FIX_DIR, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "fixture.pkl"), "wb") as f:
        pickle.dump({"shown": shown, "spoken": spoken, "data": data, "title": title, "kind": kind}, f)
    open(os.path.join(d, "text.txt"), "w", encoding="utf-8").write(text)
    for x in sorted(x for x in os.listdir(FIX_DIR) if x.startswith("auto_"))[:-FIX_KEEP]:
        shutil.rmtree(os.path.join(FIX_DIR, x), ignore_errors=True)
    return d


def replay(name, send):
    """Пересобрать ролик из сохранённого: текст, данные и озвучка те же, Gemini не нужен (если озвучка уже сохранена)."""
    import pickle
    import shutil
    import weather_tg_channel as ch
    import weather_tg_tts as tts
    d = os.path.join(FIX_DIR, name)
    fx = pickle.load(open(os.path.join(d, "fixture.pkl"), "rb"))
    shown, spoken, data = fx["shown"], fx["spoken"], fx["data"]
    if fx.get("kind") in ("week", "rest", "weekend", "prelim"):
        data.setdefault("clause_split", True)
    if fx.get("kind") == "afternoon" and len(data.get("alts") or []) == 1 and data["alts"][0].get("span", "").startswith("ДАЛЕЕ"):
        try:
            al = data["alts"][0]
            hd_ = [{"dt": h_, "T": al["T"][k_], "P": al["P"][k_], "W": 0.0, "G": al["G"][k_], "R": al["R"][k_]} for k_, h_ in enumerate(al["hours"])]
            ex_ = {h_.strftime("%Y-%m-%dT%H"): (al["cloud"][k_], None, (al["rh"][k_] if al.get("rh") else None), (al["cloud_lm"][k_] if al.get("cloud_lm") else None), (al["cloud_hi"][k_] if al.get("cloud_hi") else None)) for k_, h_ in enumerate(al["hours"])}
            sp_ = afternoon_alts(hd_, ex_, "")
            if sp_:
                data["alts"], data["day_paras"] = sp_
                print("повтор: вечер и ночь поделён на два окна по тексту")
        except Exception as e:
            print("повтор: окна вечера и утра не собраны (%s)" % e)
    if fx.get("kind") == "morning":
        add_moon(shown, spoken, data["hours"][0])
    if fx.get("kind") in ("morning", "evening") and not data.get("T_prev") and "вчера" in " ".join(shown).lower():
        add_yesterday(data)
    if not uk.on():
        data.pop("uk", None)
    said = data["uk"][1] if uk.issue(shown, spoken, data) else spoken
    vp = os.path.join(d, "voice_uk.mp3" if data.get("uk") else "voice.mp3")
    if not os.path.exists(vp):
        res = tts.synthesize("\n\n".join(said), print)
        if not res:
            print("озвучка не получилась")
            return 3
        open(vp, "wb").write(res[0])
        open(os.path.join(d, "voice.txt"), "w", encoding="utf-8").write("%s %s" % (res[1], res[2]))
    durs = align_paragraphs(vp, said, print)
    tmpd = tempfile.mkdtemp(prefix="wtgvid_")
    try:
        out = os.path.join(tmpd, "episode.mp4")
        render_video(out, shown, spoken, [vp], data, log=print, durs=durs)
        if send:
            env = ch.load_env()
            chat = env.get("WEATHER_TG_ADMIN_CHAT_ID")
            if not chat:
                print("нет WEATHER_TG_ADMIN_CHAT_ID")
                return 2
            ok = tg_send_video(env, chat, out, "🎬 <b>Повтор: %s</b>" % name, True, duration=sum(durs))
            print("отправлено:", ok)
            return 0 if ok is True else 3
        shutil.copy(out, "/tmp/episode.mp4")
        print("готово: /tmp/episode.mp4")
        return 0
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def send_issue_video(env, text, parts, hours, ln, silent, log, chat=None, title="утренний выпуск", kind="morning", st=None, now=None):
    """Озвучить выпуск, собрать видео и отправить его вместо аудио. Никогда не бросает исключений.
    -> True, если видео отправлено (тогда отдельное аудио не нужно); False: вызывающий отправит обычную озвучку."""
    import shutil
    import time
    import weather_tg_tts as tts
    tmpd = None
    try:
        t0 = time.time()
        shown, spoken, data = prepare_issue(text, parts, hours, ln, log, kind=kind, st=st, now=now)
        if sum(len(x) for x in spoken) < tts.MIN_CHARS:
            log("видео: текст слишком короткий, пропущено")
            return False
        fx = None
        try:   # входы ролика сохраняем для повторной сборки без Gemini (последние FIX_KEEP; закрепить: --pin)
            fx = save_fixture("auto_%s_%s" % (ln.strftime("%Y%m%d_%H%M"), kind), shown, spoken, data, text, title, kind)
        except Exception as e:
            log("видео: входы не сохранены: %s" % str(e)[:100])
        said = data["uk"][1] if uk.issue(shown, spoken, data, log) else spoken
        res = tts.synthesize("\n\n".join(said), log)
        if not res:
            # озвучки нет (Gemini и запасной голос недоступны): запасной вариант, ролик без слов только с музыкой
            log("видео: озвучки нет, собираю ролик без слов")
            tmpd = tempfile.mkdtemp(prefix="wtgvid_")
            out, total = render_wordless(os.path.join(tmpd, "episode.mp4"), shown, data, log)
            ok = tg_send_video(env, chat or env["WEATHER_TG_CHAT_ID"], out, "🎬 <b>%s</b>" % (title[:1].upper() + title[1:]), silent, duration=total)
            log("видео без слов: %s, %d КБ, %.0f с, отправлено: %s" % (title, os.path.getsize(out) // 1024, time.time() - t0, ok))
            return ok is True
        mp3, engine, voice = res
        if fx:
            try:
                open(os.path.join(fx, "voice.mp3"), "wb").write(mp3)
                open(os.path.join(fx, "voice.txt"), "w", encoding="utf-8").write("%s %s" % (engine, voice))
            except Exception:
                pass
        tmpd = tempfile.mkdtemp(prefix="wtgvid_")
        audio = os.path.join(tmpd, "voice.mp3")
        open(audio, "wb").write(mp3)
        durs = align_paragraphs(audio, said, log)
        out = os.path.join(tmpd, "episode.mp4")
        render_video(out, shown, spoken, [audio], data, log=log, durs=durs)
        ok = tg_send_video(env, chat or env["WEATHER_TG_CHAT_ID"], out, "🎬 <b>%s</b>" % (title[:1].upper() + title[1:]), silent, duration=sum(durs))
        log("видео: %s, %s %s, %d КБ, %.0f с, отправлено: %s" % (title, engine, voice, os.path.getsize(out) // 1024, time.time() - t0, ok))
        if ok is True and chat is None and kind in TIKTOK_KINDS and env.get("TIKTOK_COPY", "true").lower() != "false":   # только боевые выпуски
            try:
                spawn_tiktok(shown, spoken, data, mp3, durs, title, log, kind=kind)
            except Exception as e:
                log("видео: вариант для TikTok не запущен: %s" % str(e)[:100])
        once_p, once_kind, once_now = tiktok_once()
        if ok is True and chat is None and once_now and kind == once_kind and env.get("TIKTOK_COPY", "true").lower() != "false":   # разовая проба
            os.remove(once_p)
            try:
                spawn_tiktok(shown, spoken, data, mp3, durs, title, log, kind=kind, publish=True)
            except Exception as e:
                log("видео: разовая отправка TikTok не запущена: %s" % str(e)[:100])
        return ok is True
    except Exception as e:
        log("видео: сбой %s: %s" % (type(e).__name__, str(e)[:160]))
        return False
    finally:
        if tmpd:
            shutil.rmtree(tmpd, ignore_errors=True)


# ---------------------------------------------------------------- пробный запуск на VPS (в служебный канал)
def review_parts(text):
    """parts для обзора: заголовок из первой строки поста (без эмодзи и HTML), даты отдельной нет."""
    first = re.sub(r"<[^>]+>", "", text.split("\n")[0])
    return {"headline": re.sub("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]", "", first).strip(), "date": ""}


def live(kind, out, no_ai, send, at=None):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import weather_tg_channel as ch
    import weather_tg_issue as iss
    now = datetime.now(timezone.utc)
    env = ch.load_env()
    st = iss.collect(env, now)
    if at:   # проверка вечернего видео в другое время суток: считать так, будто сейчас at (UTC, YYYY-MM-DDTHH:MM), данные станций те же живые
        now = datetime.strptime(at, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
    ln = now.astimezone(iss.KYIV)
    hours = ch.get_ensemble(ch.load_state(), now)
    if not hours and kind == "morning":
        raise RuntimeError("Ансамбль не посчитан")
    ist = iss.load_issue_state()
    if kind in REVIEW_TITLES:
        import weather_tg_review as rv
        rst = rv.load_state()
        if kind == "afternoon":
            r = rv.build_afternoon(hours, now, rst, ch.log, not no_ai, st)
            r = (r[0], r[1]) if r else None
        else:
            r = {"weekend": rv.build_weekend, "rest": rv.build_rest, "week": rv.build_week, "noon": rv.build_noon}[kind](*((hours, now, rst, ch.log, not no_ai) if kind in ("weekend", "noon") else (now, rst, ch.log, not no_ai)))
        if not r:
            print("мало данных для обзора")
            return 4
        text, parts = r[0], review_parts(r[0])
        no_ai = True   # текст обзора уже написан build_*, второй раз ИИ не зовём
    elif kind == "morning":
        text, rec, parts = iss.build_morning(st, hours, now, ist)
    else:
        text, rec, parts = iss.build_evening(st, hours, now, ist)
    if not text:
        print("мало данных для выпуска")
        return 4
    if not no_ai:
        art = iss.ai_text(kind, parts, ist)
        if art:
            text = iss.assemble(kind, art, parts)
            parts["headline"] = art["headline"]
    chat = env.get("WEATHER_TG_ADMIN_CHAT_ID") if send else None
    if send and not chat:
        print("нет WEATHER_TG_ADMIN_CHAT_ID")
        return 2
    if send:
        ok = send_issue_video(env, text, parts, hours, ln, True, print, chat=chat, title="пробный видеоэпизод (%s)" % {"evening": "вечер", "morning": "утро"}.get(kind, REVIEW_TITLES.get(kind, kind)), kind=kind, st=st, now=now)
        return 0 if ok else 3
    shown, spoken, data = prepare_issue(text, parts, hours, ln, print, kind=kind, st=st, now=now)
    print("\n\n".join(spoken))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    out = a[a.index("--out") + 1] if "--out" in a else "/tmp/episode.mp4"
    if "--tiktok-job" in a:
        sys.exit(tiktok_job(a[a.index("--tiktok-job") + 1]))
    elif "--job" in a:
        sys.exit(job_main(a[a.index("--job") + 1]))
    elif "--list" in a:
        for x in sorted(os.listdir(FIX_DIR)) if os.path.isdir(FIX_DIR) else []:
            print(x, "с озвучкой" if os.path.exists(os.path.join(FIX_DIR, x, "voice.mp3")) else "без озвучки")
    elif "--pin" in a:   # --pin auto_... новое_имя: закрепить (переименовать в pin_новое_имя), автоочистка не тронет
        src, dst = a[a.index("--pin") + 1], a[a.index("--pin") + 2]
        os.rename(os.path.join(FIX_DIR, src), os.path.join(FIX_DIR, "pin_" + dst))
        print("закреплено: pin_" + dst)
    elif "--wordless-replay" in a:   # ролик без слов из сохранённого (данные те же, что были в выпуске)
        import pickle
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import weather_tg_channel as ch
        nm = a[a.index("--wordless-replay") + 1]
        fx = pickle.load(open(os.path.join(FIX_DIR, nm, "fixture.pkl"), "rb"))
        tmp_ = tempfile.mkdtemp(prefix="wtgvid_")
        o_, tot_ = render_wordless(os.path.join(tmp_, "episode.mp4"), fx["shown"], fx["data"], print)
        env_ = ch.load_env()
        print("отправлено:", tg_send_video(env_, env_.get("WEATHER_TG_ADMIN_CHAT_ID"), o_, "🎬 <b>Пробный ролик без слов</b>", True, duration=tot_) if "--send" in a else "не отправляли")
    elif "--replay" in a:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        sys.exit(replay(a[a.index("--replay") + 1], "--send" in a))
    elif "--demo" in a:
        demo(a[a.index("--demo") + 1])
    elif a and a[0] in ("morning", "evening", "weekend", "rest", "week", "noon", "afternoon"):
        sys.exit(live(a[0], out, "--no-ai" in a, "--send" in a, a[a.index("--at") + 1] if "--at" in a else None))
    else:
        print(__doc__)
