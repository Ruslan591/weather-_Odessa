#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Закреплённое «табло» канала: только частные станции (PWS) с ощущаемой температурой.

Одно сообщение, которое редактируется каждые 15 минут (cron */15). В ленту ничего не добавляется.
Состояние: /opt/weather-tg/board_state.json (message_id). Если сообщение удалено, создаётся и закрепляется заново.
Запуск: python3 weather_tg_board.py [--dry]
"""
import html as _html
import json
import re
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weather_tg_channel as ch  # noqa: E402
import weather_tg_uk as uk  # noqa: E402

KYIV = ch.KYIV
BOARD_STATE = os.path.join(ch.BASE, "board_state.json")
FRESH_MIN = 45
BOARD_IMAGE = True   # табло картинкой (weather_tg_boardimg.py); False = прежний текст
LAST = {}
# шкала ощущаемой: 10 сегментов от −20 до +40 °C (по 6 °C)
SEGS = ["🟪", "🟦", "🟦", "🟦", "🟩", "🟩", "🟨", "🟧", "🟥", "🟥"]
CATS = [(-100, "сильный мороз"), (-20, "мороз"), (-10, "морозно"), (0, "холодно"), (6, "прохладно"), (14, "умеренно"),
        (22, "комфортно"), (27, "тепло"), (32, "жарко"), (38, "сильная жара")]


def tv(x, nd=0):
    if x is None:
        return "—"
    r = round(x, nd)
    s = ("%.1f" % abs(r)).replace(".", ",") if nd else "%d" % abs(r)
    return "+" + s if r > 0 else ("−" + s if r < 0 else "0")


def feels(t, w, rh):
    """Ощущаемая: охлаждение ветром (T<=10 °C, ветер >4,8 км/ч), иначе кажущаяся температура Стедмана."""
    v = (w or 0.0) * 3.6
    if t <= 10 and v > 4.8:
        return 13.12 + 0.6215 * t - 11.37 * v ** 0.16 + 0.3965 * t * v ** 0.16
    if rh is None:
        return t
    e = rh / 100.0 * 6.105 * math.exp(17.27 * t / (237.7 + t))
    return t + 0.33 * e - 0.70 * (w or 0.0) - 4.00


def scale(f, t=None):
    i = max(0, min(9, int((f + 20) // 6)))
    bar = "".join("⚪" if k == i else seg for k, seg in enumerate(SEGS))
    cat = CATS[0][1]
    for lim, name in CATS:
        if f >= lim:
            cat = name
    if t is not None and t > 0 and cat in ("сильный мороз", "мороз", "морозно"):
        cat = "холодно"   # при плюсовой температуре воздуха «мороз» не пишем
    return bar, cat


def collect(env, now):
    keys = [k for k in env.get("WU_KEYS", "").split(",") if k]
    start = int(time.time() // 600)
    out = []
    for sid, name in ch.STATIONS:
        raw = ch.fetch_station(sid, keys, start)
        time.sleep(0.3)
        obs = [p for p in (ch.parse_obs(o) for o in (raw or [])) if p]
        obs.sort(key=lambda o: o["ts"])
        if not obs or (now - obs[-1]["ts"]) > timedelta(minutes=FRESH_MIN):
            continue
        ch.wet_flags(obs)   # добавляет o["int"] (интенсивность осадков)
        last = obs[-1]
        recent = obs[-2:]
        out.append({"sid": sid, "name": name, "obs": obs, "temp": last["temp"], "hum": last["hum"], "wind": last["wind"], "dir": last["dir"],
                    "p": (last["p"] + ch.P_OFFSET.get(sid, 0.0)) if last["p"] is not None else None,
                    "gust": max((o["gust"] or 0.0) for o in recent), "int": max(o["int"] for o in recent), "ptot": last["ptot"]})
    return out


def med(ok, key):
    v = [s[key] for s in ok if s.get(key) is not None]
    return statistics.median(v) if v else None


def build_board(ok, now):
    ln = now.astimezone(KYIV)
    dist = [s for s in ok if s["sid"] not in ch.SUBURB_SIDS]   # районы города (пригород районом не называем)
    sub = [s for s in ok if s["sid"] in ch.SUBURB_SIDS]
    t = med(ok, "temp")
    if t is None:
        return None
    w, rh, p = med(ok, "wind"), med(ok, "hum"), med(ok, "p")
    f = feels(t, w, rh)
    bar, cat = scale(f, t)
    temps = sorted(s["temp"] for s in dist if s["temp"] is not None)
    L = ["📡 <b>Одесса сейчас</b> · %s" % ln.strftime("%H:%M"), ""]
    L.append("🌡 <b>%s°</b> · ощущается как <b>%s°</b>" % (tv(t, 1), tv(f)))
    L.append("%s %s" % (bar, cat))
    LAST.clear()
    LAST.update(time=ln.strftime("%H:%M"), t=tv(t, 1) + "°", f=tv(f) + "°", cat=cat, fv=f, dist=None)
    if len(temps) >= 3 and temps[-1] - temps[0] >= 1.0:
        L.append("<i>по районам от %s° до %s°</i>" % (tv(temps[0], 1), tv(temps[-1], 1)))
        LAST["dist"] = "по районам от %s° до %s°" % (tv(temps[0], 1), tv(temps[-1], 1))
    L.append("")
    items = [(s["dir"], s["wind"]) for s in ok if s.get("dir") is not None and s.get("wind") is not None]
    md = ch.mean_dir(items) if items else None
    gl = sorted((s["gust"] for s in ok if s.get("gust") is not None), reverse=True)
    g = gl[0] if gl else None
    if len(gl) >= 3 and gl[0] > 1.6 * gl[1]:
        g = gl[1]   # одиночный выброс датчика не показываем
    if w is not None:
        wl = "💨 ветер %s%s м/с" % ((ch.compass(md) + " ") if md is not None else "", ch.f0(w))
        if g is not None and g >= 3:
            wl += ", порывы до %s" % ch.f0(g)
        L.append(wl)
        if t <= 10:
            # в движении: скорость скутера (40) и мотоцикла (60 км/ч) прибавляется к ветру, как на pws.html
            L.append("🛵 в движении: скутер %s°, мотоцикл %s°" % (tv(feels(t, w + 40 / 3.6, rh)), tv(feels(t, w + 60 / 3.6, rh))))
    if rh is not None:
        L.append("💧 влажность %s%%" % ch.f0(rh))
    if p is not None:
        dp = [d for d in (ch.delta(s["obs"], "p", 180) for s in ok) if d is not None]
        s_ = "🧭 давление %s гПа" % ch.f0(p)
        if len(dp) >= 3:
            d = statistics.median(dp)
            s_ += " (%s)" % ("без изменений" if abs(d) < 0.3 else ("↓ %s за 3 ч" % ch.f1(abs(d)) if d < 0 else "↑ %s за 3 ч" % ch.f1(d)))
        L.append(s_)
    rain = [s for s in ok if s.get("int") and s["int"] >= 0.1]
    if rain and all(s["sid"] in ch.RAIN_UNRELIABLE for s in rain):
        rain = []   # один ненадёжный датчик дождя не считается
    rd = ch.rain_day([(s["ptot"], s["name"], s["sid"]) for s in ok if s.get("ptot") is not None])
    if rain:
        top = max(rain, key=lambda s: s["int"])
        L.append("🌧 идёт дождь: до %s мм/ч (%s)" % (ch.f1(top["int"]), ch.esc(top["name"])))
    else:
        L.append("☂ осадков сейчас нет")
    if rd:
        L.append("за сутки с 00:00: до %s мм (%s)" % (ch.f1(rd[0][0]), ch.esc(rd[0][1])))
    sp = ["%s %s°" % (ch.esc(x["name"].replace(" (пригород)", "")), tv(x["temp"], 1)) for x in sub if x.get("temp") is not None]
    if sp:
        L.append("🏘 пригород: " + ", ".join(sp))
    L += ["", "<i>Частные станции, медиана по городу и ближнему пригороду. Обновляется каждые 15 минут.</i>"]
    return "\n".join(L)


def api(env, method, params):
    params = {k: (ch.degc(v) if k in ("text", "caption") and isinstance(v, str) else v) for k, v in params.items()}
    if uk.on():
        params = {k: (uk.L(v) if k in ("text", "caption") else v) for k, v in params.items()}
    url = "https://api.telegram.org/bot%s/%s" % (env["WEATHER_TG_TOKEN"], method)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=urllib.parse.urlencode(params).encode()), timeout=20) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": type(e).__name__}


def load_bs():
    try:
        return json.load(open(BOARD_STATE, encoding="utf-8"))
    except Exception:
        return {}


EMO = ("💨", "🛵", "💧", "🧭", "🌧", "☂", "🏘")


def render_png(text):
    """Картинка табло из тех же строк, что и текст. Возвращает (png, подпись)."""
    import weather_tg_boardimg as bi
    lines, foot = [], ""
    for raw in text.split("\n"):
        l = _html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()
        if l.startswith(EMO):
            lines.append(l[1:].lstrip())
        elif l.startswith("за сутки"):
            lines.append(l)
        elif raw.startswith("<i>Частные"):
            foot = l
    cap = "Одесса сейчас · %s · ощущается %s" % (LAST["time"], LAST["f"])
    if uk.on():   # переводим до переноса строк: по половинкам словарь фразу не узнаёт
        lines, foot = [uk.L(x) for x in lines], uk.L(foot)
    return bi.render(dict(LAST), lines, foot), cap


def photo_api(env, method, fields, png, extra_media=None):
    b = "----wtb%d" % int(time.time() * 1000)
    parts = []
    for k, v in fields.items():
        v = ch.degc(v) if k == "caption" and isinstance(v, str) else v
        v = uk.L(v) if k == "caption" and uk.on() else v
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode("utf-8"))
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"board.png\"\r\nContent-Type: image/png\r\n\r\n" % b).encode() + png + b"\r\n")
    parts.append(("--%s--\r\n" % b).encode())
    req = urllib.request.Request("https://api.telegram.org/bot%s/%s" % (env["WEATHER_TG_TOKEN"], method), data=b"".join(parts),
                                 headers={"Content-Type": "multipart/form-data; boundary=" + b})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"ok": False, "description": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "description": type(e).__name__}


def main_photo(env, bs, png, cap, now):
    cap = ch.degc(cap)
    chat = env["WEATHER_TG_CHAT_ID"]
    mid = bs.get("message_id")
    if mid and bs.get("kind") == "photo":
        media = json.dumps({"type": "photo", "media": "attach://photo", "caption": uk.L(cap) if uk.on() else cap}, ensure_ascii=False)
        r = photo_api(env, "editMessageMedia", {"chat_id": chat, "message_id": mid, "media": media}, png)
        if r.get("ok") or "not modified" in str(r.get("description", "")):
            return 0
        ch.log("board: правка картинки не удалась (%s), создаю заново" % r.get("description"))
    r = photo_api(env, "sendPhoto", {"chat_id": chat, "caption": cap, "disable_notification": "true"}, png)
    if not r.get("ok"):
        ch.log("board: sendPhoto не удался: %s" % r.get("description"))
        return 1
    new = r["result"]["message_id"]
    pr = api(env, "pinChatMessage", {"chat_id": chat, "message_id": new, "disable_notification": "true"})
    if not pr.get("ok"):
        ch.log("board: не закрепилось: %s" % pr.get("description"))
    if mid:
        dr = api(env, "deleteMessage", {"chat_id": chat, "message_id": mid})
        ch.log("board: старое сообщение %s удалено: %s" % (mid, dr.get("ok")))
    json.dump({"message_id": new, "kind": "photo", "created": now.isoformat()}, open(BOARD_STATE, "w", encoding="utf-8"))
    ch.log("board: создана картинка %s (закреплено: %s)" % (new, pr.get("ok")))
    return 0


def main():
    dry = "--dry" in sys.argv
    env = ch.load_env()
    now = datetime.now(timezone.utc)
    ok = collect(env, now)
    if not ok:
        ch.log("board: нет свежих данных PWS")
        return 1
    text = build_board(ok, now)
    if not text:
        return 1
    if dry:
        print(text)
        try:
            png, cap = render_png(text)
            open("/tmp/board_dry.png", "wb").write(png)
            print("png %d байт, подпись: %s" % (len(png), cap))
        except Exception as e:
            print("png не собран: %r" % e)
        return 0
    bs = load_bs()
    chat = env["WEATHER_TG_CHAT_ID"]
    mid = bs.get("message_id")
    if BOARD_IMAGE:
        try:
            png, cap = render_png(text)
        except Exception as e:
            png = None
            ch.log("board: картинка не собралась (%s)" % type(e).__name__)
        if png:
            return main_photo(env, bs, png, cap, now)
        if bs.get("kind") == "photo":
            ch.log("board: нет картинки, сообщение не обновлено")
            return 1
    if mid:
        r = api(env, "editMessageText", {"chat_id": chat, "message_id": mid, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"})
        if r.get("ok") or "not modified" in str(r.get("description", "")):
            return 0
        ch.log("board: правка не удалась (%s), создаю заново" % r.get("description"))
    r = api(env, "sendMessage", {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_notification": "true", "disable_web_page_preview": "true"})
    if not r.get("ok"):
        ch.log("board: sendMessage не удался: %s" % r.get("description"))
        return 1
    mid = r["result"]["message_id"]
    pr = api(env, "pinChatMessage", {"chat_id": chat, "message_id": mid, "disable_notification": "true"})
    if not pr.get("ok"):
        ch.log("board: не закрепилось (нужны права администратора «закреплять сообщения»): %s" % pr.get("description"))
    json.dump({"message_id": mid, "created": now.isoformat()}, open(BOARD_STATE, "w", encoding="utf-8"))
    ch.log("board: создано сообщение %s (закреплено: %s)" % (mid, pr.get("ok")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
