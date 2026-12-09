# -*- coding: utf-8 -*-
# Проверка фильтра таяния на неделе: по часам, где хоть одна станция дала импульс осадков.
import json, sys, time, urllib.request, urllib.parse
from collections import defaultdict
from datetime import datetime, timezone
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_channel as ch
env = ch.load_env()
keys = [k for k in env.get("WU_KEYS", "").split(",") if k]
KY = ch.KYIV
tips = defaultdict(list)   # (дата, час) -> [(sid, T, RH, rate, dp, ts)]
for sid, name in ch.STATIONS:
    got = None
    for k in keys:
        url = "https://api.weather.com/v2/pws/observations/all/7day?" + urllib.parse.urlencode({"stationId": sid, "format": "json", "units": "m", "numericPrecision": "decimal", "apiKey": k})
        try:
            body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read().decode()
            got = json.loads(body).get("observations") if body.strip() else []
            break
        except Exception as e:
            continue
    time.sleep(0.4)
    if not got:
        print("нет данных", sid); continue
    obs = [p for p in (ch.parse_obs(o) for o in got) if p]
    obs.sort(key=lambda o: o["ts"])
    prev = None
    for o in obs:
        if prev is not None and o["ptot"] is not None and prev["ptot"] is not None:
            d = o["ptot"] - prev["ptot"] if o["ptot"] >= prev["ptot"] else o["ptot"]
            if 0 < d < 20:
                t = o["ts"].astimezone(KY)
                tips[(t.strftime("%m-%d"), t.hour)].append((sid, o["temp"], o["hum"], o["rate"], d, t))
        prev = o
url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({"latitude": 46.48, "longitude": 30.73, "hourly": "precipitation,snowfall,weather_code", "past_days": 7, "forecast_days": 1, "timezone": "Europe/Kyiv"})
d = json.load(urllib.request.urlopen(url, timeout=30))["hourly"]
mod = {(t[5:10], int(t[11:13])): (d["precipitation"][i], d["snowfall"][i], d["weather_code"][i]) for i, t in enumerate(d["time"])}
print("дата час | станций импульсов мм | T мин..макс | RH мин..макс | модель: осадки мм, снег см, код")
for key in sorted(tips):
    v = tips[key]
    sids = {x[0] for x in v}
    ts = [x[1] for x in v if x[1] is not None]
    rh = [x[2] for x in v if x[2] is not None]
    m = mod.get(key, (None, None, None))
    print("%s %02d | %d  %2d  %.2f | %5.1f..%5.1f | %3.0f..%3.0f | %s" % (key[0], key[1], len(sids), len(v), sum(x[4] for x in v), min(ts), max(ts), min(rh) if rh else -1, max(rh) if rh else -1, m))
