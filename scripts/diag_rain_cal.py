# -*- coding: utf-8 -*-
# Калибровка фильтра таяния на настоящих осадках: дни по архиву Open-Meteo, импульсы станций из истории WU.
import json, sys, time, urllib.request, urllib.parse, urllib.error
from collections import defaultdict
from datetime import datetime, timedelta
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_channel as ch
env = ch.load_env()
keys = [k for k in env.get("WU_KEYS", "").split(",") if k]
KY = ch.KYIV
a = "https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode({"latitude": 46.48, "longitude": 30.73, "start_date": "2026-10-01", "end_date": "2026-12-06", "hourly": "precipitation,temperature_2m,snowfall", "timezone": "Europe/Kyiv"})
d = json.load(urllib.request.urlopen(a, timeout=60))["hourly"]
mod = {}
perday = defaultdict(float)
for i, t in enumerate(d["time"]):
    mod[(t[:10], int(t[11:13]))] = (d["precipitation"][i] or 0.0, d["temperature_2m"][i], d["snowfall"][i] or 0.0)
    perday[t[:10]] += d["precipitation"][i] or 0.0
days = sorted([k for k, v in perday.items() if v >= 3.0], key=lambda k: -perday[k])[:14]
days.sort()
print("дни с осадками по модели:", ", ".join("%s %.1f мм" % (k[5:], perday[k]) for k in days))
rows = defaultdict(list)
for sid, name in ch.STATIONS:
    for day in days:
        got = []
        for k in keys:
            url = "https://api.weather.com/v2/pws/history/all?" + urllib.parse.urlencode({"stationId": sid, "format": "json", "units": "m", "numericPrecision": "decimal", "date": day.replace("-", ""), "apiKey": k})
            try:
                body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read().decode()
                got = (json.loads(body).get("observations") if body.strip() else []) or []
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    continue
                break
            except Exception:
                break
        time.sleep(0.12)
        obs = [p for p in (ch.parse_obs(o) for o in got) if p]
        obs.sort(key=lambda o: o["ts"])
        prev = None
        for o in obs:
            if prev is not None and o["ptot"] is not None and prev["ptot"] is not None and o["ptot"] > prev["ptot"] and o["ptot"] - prev["ptot"] < 20:
                t = o["ts"].astimezone(KY)
                dt_h = max((o["ts"] - prev["ts"]).total_seconds() / 3600.0, 5 / 60.0)
                rows[(t.strftime("%Y-%m-%d"), t.hour)].append((sid, o["temp"], o["hum"], (o["ptot"] - prev["ptot"]) / dt_h, o["ptot"] - prev["ptot"]))
            prev = o
print("\nчасы с импульсами при осадках модели >= 0,3 мм (настоящие осадки), по температуре:")
bands = {"ниже -1": [], "-1..+5": [], "выше +5": []}
for key, v in sorted(rows.items()):
    m = mod.get(key)
    if not m or m[0] < 0.3:
        continue
    ts = [x[1] for x in v if x[1] is not None]
    rh = [x[2] for x in v if x[2] is not None]
    if not ts or not rh:
        continue
    tmean = sum(ts) / len(ts)
    b = "ниже -1" if tmean < -1 else ("-1..+5" if tmean <= 5 else "выше +5")
    bands[b].append((key, len(v), tmean, min(rh), max(rh), max(x[3] for x in v), m[0], m[2]))
for b, L in bands.items():
    print("\n== T %s: часов %d" % (b, len(L)))
    for r in L[:40]:
        print("%s %02dч ст.%d T%.1f RH %3.0f..%3.0f инт.макс %.1f мм/ч модель %.1f мм снег %.1f см" % (r[0][0][5:], r[0][1], r[1], r[2], r[3], r[4], r[5], r[6], r[7]))
    if L:
        low = sum(1 for r in L if r[4] < 88)
        print("-> часов, где RH макс < 88 (фильтр убил бы дождь): %d из %d; интенсивность < 5 мм/ч: %d из %d" % (low, len(L), sum(1 for r in L if r[5] < 5), len(L)))
