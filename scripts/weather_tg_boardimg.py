# -*- coding: utf-8 -*-
"""Картинка закреплённого «табло» канала (тёмный фон, градиентная шкала ощущаемой).
render(info, lines) -> PNG bytes. info: time, t, f, cat, fv (ощущаемая, число), dist (строка или None),
lines: готовые строки (без эмодзи и тегов), foot: подпись курсивом. Pillow + DejaVu Sans."""
import io
from PIL import Image, ImageDraw, ImageFont
import weather_tg_uk as uk
uk.install()

FD = "/usr/share/fonts/truetype/dejavu/"
S = 2
W = 1080
INK, DIM, BLUE = (232, 232, 232), (150, 150, 150), (154, 212, 255)   # тёмная тема, цвета как на сайте
BG, CARD, EDGE = (18, 18, 18), (30, 30, 30), (68, 68, 68)   # рамки светлее сайтовых, чтобы не сливаться с фоном чата
STOPS = [(0, (120, 60, 200)), (.12, (60, 90, 230)), (.33, (70, 170, 255)), (.5, (90, 210, 150)),
         (.62, (250, 214, 80)), (.78, (255, 150, 50)), (1, (230, 50, 50))]


def F(sz, b=False, i=False):
    n = "DejaVuSans-Oblique.ttf" if i else ("DejaVuSans-Bold.ttf" if b else "DejaVuSans.ttf")
    try:
        return ImageFont.truetype(FD + n, int(sz * S))
    except OSError:   # на VPS может не быть курсива: берём обычный
        return ImageFont.truetype(FD + "DejaVuSans.ttf", int(sz * S))


def gc(t):
    t = max(0.0, min(1.0, t))
    for k in range(1, len(STOPS)):
        o0, c0 = STOPS[k - 1]
        o1, c1 = STOPS[k]
        if t <= o1:
            u = (t - o0) / (o1 - o0)
            return tuple(int(c0[j] + (c1[j] - c0[j]) * u) for j in range(3))
    return STOPS[-1][1]


def wrap(text, font, maxw):
    out, cur = [], ""
    for w in text.split(" "):
        t = (cur + " " + w).strip()
        if font.getlength(t) / S <= maxw or not cur:
            cur = t
        else:
            out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    return out


def render(info, lines, foot):
    x0 = 70
    tw = W - 2 * x0
    f32, f24 = F(32), F(24, i=True)
    body = []
    for s in lines:
        body += wrap(s, f32, tw)
    foot_l = wrap(foot, f24, tw)
    H = 450 + 70 * len(body) + 10 + 36 * len(foot_l) + 50   # подпись не должна вылезать за карточку
    img = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W * S - 1, H * S - 1], outline=EDGE, width=3 * S)
    def T(x, y, s, f, c=INK, a="la"):
        d.text((x * S, y * S), s, font=f, fill=c, anchor=a)
    d.rounded_rectangle([28 * S, 28 * S, (W - 28) * S, (H - 28) * S], radius=36 * S, fill=CARD, outline=EDGE, width=3 * S)
    T(x0, 64, "Одесса сейчас · %s" % info["time"], F(40, True))
    fb = F(84, True)
    T(x0, 142, info["t"], fb, BLUE)
    wt = fb.getlength(info["t"]) / S
    T(x0 + wt + 22, 172, "ощущается как", F(32), INK)
    T(x0 + wt + 22 + F(32).getlength("ощущается как") / S + 18, 160, info["f"], F(56, True), BLUE)
    if info.get("dist"):
        T(x0, 236, info["dist"], F(26, i=True), DIM)
    bx, by, bw, bh = x0, 350, tw, 26
    bar = Image.new("RGB", (bw * S, bh * S))
    bd = ImageDraw.Draw(bar)
    for x in range(bw * S):
        bd.line([(x, 0), (x, bh * S)], fill=gc(x / (bw * S)))
    mask = Image.new("L", (bw * S, bh * S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw * S - 1, bh * S - 1], radius=13 * S, fill=255)
    img.paste(bar, (bx * S, by * S), mask)
    for v in range(-20, 41, 10):
        xx = bx + (v + 20) / 60 * bw
        d.line([(xx * S, (by + bh + 4) * S), (xx * S, (by + bh + 14) * S)], fill=(100, 100, 100), width=2 * S)
        T(xx, by + bh + 34, ("%+d" % v).replace("-", "−") if v else "0", F(20), DIM, "ma")
    fv = max(-20.0, min(40.0, info["fv"]))
    mx = bx + (fv + 20) / 60 * bw
    d.ellipse([(mx - 17) * S, (by + bh / 2 - 17) * S, (mx + 17) * S, (by + bh / 2 + 17) * S], fill=(255, 255, 255), outline=BG, width=4 * S)
    T(min(max(mx, x0 + 60), x0 + tw - 60), by - 14, info["cat"], F(28, True), INK, "ms")
    y = 450
    for s in body:
        T(x0, y, s, f32, INK)
        y += 70
    y += 10
    for s in foot_l:
        T(x0, y, s, f24, DIM)
        y += 36
    img = img.resize((W, H), Image.LANCZOS)
    b = io.BytesIO()
    img.save(b, "PNG", optimize=True)
    return b.getvalue()


if __name__ == "__main__":
    info = {"time": "02:15", "t": "−1,4°", "f": "−6°", "cat": "морозно", "fv": -6.0, "dist": "по районам от −1,8° до −0,8°"}
    lines = ["ветер СВ 4 м/с, порывы до 13", "влажность 72%", "давление 1036 гПа", "осадков сейчас нет", "пригород: Южная окраина −0,6°, Северная окраина −1,8°"]
    open("/tmp/board_test.png", "wb").write(render(info, lines, "Частные станции, медиана по городу и ближнему пригороду. Обновляется каждые 15 минут."))
