#!/usr/bin/env python3
"""Короткий ролик для TikTok (выходные): весь прогноз крупно с первого кадра, озвучка в две фразы.
Запуск на VPS из /opt/weather-tg:  python3 weather_tg_short.py [--send]   (только в служебный канал, никуда не публикует)"""
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

from PIL import Image, ImageDraw

import weather_tg_video as v

W, H, FPS = 1080, 1920, 30
ONES = ["ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять", "одиннадцать", "двенадцать", "тринадцать",
        "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать"]
TENS = {2: "двадцать", 3: "тридцать", 4: "сорок"}


def num(n):
    n = abs(int(n))
    return ONES[n] if n < 20 else TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])


def temp_say(t):
    return "ноль" if t == 0 else ("плюс " if t > 0 else "минус ") + num(t)


def sign(t):
    return "0°" if t == 0 else "%+d°" % t


def day_facts(name, d):
    T = [x for x in d["T"] if x is not None]
    G = [x for x in (d.get("G") or d.get("W") or []) if x is not None]
    R = sum(x or 0 for x in d.get("R") or [])
    C = [x for x in d.get("cloud") or [] if x is not None]
    c = sum(C) / len(C) if C else None
    sky = "" if c is None else "ясно" if c < 25 else "переменная облачность" if c < 70 else "пасмурно"
    hi, lo = int(round(max(T))), int(round(min(T)))
    wet = R >= 0.5
    kind = "снег" if hi <= 1 else "дождь"
    return {"name": name, "hi": hi, "lo": lo, "gust": int(round(max(G))), "mm": R, "wet": wet, "kind": kind, "sky": sky}


def headline(days):
    hi = max(x["hi"] for x in days)
    base = "Холодно" if hi <= 7 else "Прохладно" if hi <= 16 else "Тепло" if hi <= 26 else "Жарко"
    wet = [x for x in days if x["wet"]]
    if not wet:
        return base + " и без осадков"
    if len(wet) == len(days):
        return base + ", осадки оба дня"
    return "%s, %s в %s" % (base, wet[0]["kind"], "субботу" if wet[0] is days[0] else "воскресенье")


def say(x):
    g = x["gust"]
    unit = "метр" if g % 10 == 1 and g % 100 != 11 else "метра" if g % 10 in (2, 3, 4) and g % 100 not in (12, 13, 14) else "метров"
    rain = "небольшой %s" % x["kind"] if x["wet"] and x["mm"] < 3 else x["kind"] if x["wet"] else "без осадков"
    return "%s: %s, %s, порывы до %s %s." % (x["name"].capitalize(), temp_say(x["hi"]), rain, {1: "одного"}.get(g, gen(g)), "метра" if unit == "метр" else "метров")


def gen(n):
    """Числительное в родительном падеже («порывы до девяти»)."""
    g = ["нуля", "одного", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти", "десяти", "одиннадцати", "двенадцати", "тринадцати",
         "четырнадцати", "пятнадцати", "шестнадцати", "семнадцати", "восемнадцати", "девятнадцати"]
    if n < 20:
        return g[n]
    t = {2: "двадцати", 3: "тридцати", 4: "сорока"}[n // 10]
    return t + ("" if n % 10 == 0 else " " + g[n % 10])


def fit(d, text, size, maxw, bold=True):
    while size > 30 and d.textlength(text, font=v.F(size, bold)) > maxw:
        size -= 2
    return v.F(size, bold)


def frame(base, days, head, active, t):
    f = base.copy()
    d = ImageDraw.Draw(f, "RGBA")
    d.text((60, 200), "ОДЕССА · ВЫХОДНЫЕ", font=v.F(44, True), fill=(110, 185, 255), anchor="lm")
    d.text((60, 300), head, font=fit(d, head, 84, 840), fill=(255, 255, 255), anchor="lm")
    for i, x in enumerate(days):
        y0 = 400 + i * 620
        on = active == i
        d.rounded_rectangle([60, y0, 900, y0 + 590], 44, fill=(40, 70, 130, 170) if on else (30, 45, 85, 110),
                            outline=(120, 195, 255, 255) if on else (90, 120, 170, 90), width=6 if on else 2)
        if x["wet"]:
            for k in range(34):   # капли внутри карточки
                px = 90 + (k * 137) % 780
                py = y0 + 20 + int((k * 211 + t * 520) % 530)
                d.line([px, py, px - 5, py + 26], fill=(110, 180, 255, 90), width=3)
        d.text((100, y0 + 65), x["name"], font=v.F(56, True), fill=(255, 255, 255), anchor="lm")
        d.text((860, y0 + 65), x["sky"], font=v.F(40), fill=(190, 210, 240), anchor="rm")
        big = sign(x["hi"])
        d.text((100, y0 + 250), big, font=v.F(250, True), fill=(255, 190, 80), anchor="lm")
        d.text((130 + d.textlength(big, font=v.F(250, True)), y0 + 290), "мин. " + sign(x["lo"]), font=v.F(48), fill=(190, 210, 240), anchor="lm")
        d.text((100, y0 + 430), "Порывы %d м/с" % x["gust"], font=v.F(68, True), fill=(110, 225, 190), anchor="lm")
        rain = "%s %s мм" % (x["kind"].capitalize(), v.fnum(x["mm"], 1)) if x["wet"] else "Без осадков"
        d.text((100, y0 + 520), rain, font=v.F(68, True), fill=(120, 190, 255), anchor="lm")
    return f


def main(send):
    import weather_tg_channel as ch
    import weather_tg_outlook as ol
    import weather_tg_tts as tts
    now = datetime.now(timezone.utc)
    hours = ch.get_ensemble(ch.load_state(), now)
    data = v.review_data("weekend", "", now, hours, ol.fetch_extra(ch.log), ch.log)
    days = [day_facts("СУББОТА", data), day_facts("ВОСКРЕСЕНЬЕ", data["alts"][0])]
    head = headline(days)
    spoken = ["Выходные в Одессе. " + say(days[0]), say(days[1])]
    print(head, spoken, sep="\n")
    res = tts.synthesize("\n\n".join(spoken), ch.log)
    if not res:
        raise SystemExit("озвучка не получилась")
    tmp = tempfile.mkdtemp(prefix="wtgshort_")
    mp3, out = os.path.join(tmp, "voice.mp3"), os.path.join(tmp, "short.mp4")
    open(mp3, "wb").write(res[0])
    durs = v.align_paragraphs(mp3, spoken, ch.log)
    total = sum(durs) + 0.6
    base = v.make_base().convert("RGB")
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-",
                          "-i", mp3, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                          "-af", "apad", "-t", "%.2f" % total, "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    for n in range(int(total * FPS)):
        t = n / FPS
        p.stdin.write(frame(base, days, head, 0 if t < durs[0] else 1, t).convert("RGB").tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg")
    print("готово", out, "%.1f с" % total)
    if send:
        env = ch.load_env()
        cap = "📱 <b>TikTok, короткий: выходные</b>\nПодпись (нажми, чтобы скопировать):\n<code>Погода на выходные\n#погодаодесса #одесса #погоданавыходные #прогнозпогоды</code>\nПри загрузке включи метку ИИ."
        print("отправлено:", v.tg_send_video(env, env.get("WEATHER_TG_ADMIN_CHAT_ID"), out, cap, True, duration=total))


if __name__ == "__main__":
    main("--send" in sys.argv[1:])
