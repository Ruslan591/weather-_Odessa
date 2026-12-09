# -*- coding: utf-8 -*-
import json, sys, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_channel as ch
env = ch.load_env()
keys = [k for k in env.get("WU_KEYS", "").split(",") if k]
KY = ch.KYIV
for sid, name in ch.STATIONS:
    raw = ch.fetch_station(sid, keys, 0)
    if not raw:
        print(sid, name, "нет данных"); continue
    print("== %s %s" % (sid, name))
    rows = []
    for o in raw:
        m = o.get("metric") or {}
        try:
            ts = datetime.strptime(o["obsTimeUtc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(KY)
        except Exception:
            continue
        if ts.hour < 8 or (ts.hour == 8 and ts.minute < 30) or ts.hour > 12:
            continue
        rows.append("%s T%s RH%s Td%s sol%s uv%s rate%s tot%s" % (ts.strftime("%H:%M"), m.get("tempAvg"), o.get("humidityAvg"), m.get("dewptAvg"), o.get("solarRadiationHigh"), o.get("uvHigh"), m.get("precipRate"), m.get("precipTotal")))
    print("\n".join(rows[::2]))
print("== ОМ (Одесса): снег и осадки за вчера-сегодня")
url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({"latitude": 46.48, "longitude": 30.73, "hourly": "temperature_2m,precipitation,rain,snowfall,snow_depth,cloud_cover,relative_humidity_2m,weather_code", "past_days": 2, "forecast_days": 1, "timezone": "Europe/Kyiv"})
d = json.load(urllib.request.urlopen(url, timeout=30))["hourly"]
for i, t in enumerate(d["time"]):
    if t.endswith(":00") and (t[11:13] in ("00", "06", "09", "10", "11", "12") ):
        print(t, "T", d["temperature_2m"][i], "P", d["precipitation"][i], "snowfall", d["snowfall"][i], "snow_depth_m", d["snow_depth"][i], "cloud", d["cloud_cover"][i], "RH", d["relative_humidity_2m"][i], "code", d["weather_code"][i])
try:
    import weather_tg_synop as sy
    s = sy.fetch_latest(datetime.now(timezone.utc))
    print("== SYNOP", s and (s.get("time"), s.get("ww"), s.get("ww_text"), s.get("w1"), s.get("w2"), s.get("temp"), s.get("rh"), s.get("n_total"), s.get("precip_mm") or s.get("precip")))
except Exception as e:
    print("synop", e)
