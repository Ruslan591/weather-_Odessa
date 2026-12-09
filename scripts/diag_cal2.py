# -*- coding: utf-8 -*-
import json, sys, time, statistics, urllib.request, urllib.parse, urllib.error
from collections import defaultdict
from datetime import datetime, timedelta, timezone
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_channel as ch
env = ch.load_env()
keys = [k for k in env.get("WU_KEYS", "").split(",") if k]
KY = ch.KYIV
DAYS = ["2026-11-23", "2026-11-27", "2026-10-30", "2026-12-09"]
def get(sid, day):
    for k in keys:
        url = "https://api.weather.com/v2/pws/history/all?" + urllib.parse.urlencode({"stationId": sid, "format": "json", "units": "m", "numericPrecision": "decimal", "date": day.replace("-", ""), "apiKey": k})
        try:
            body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read().decode()
            return (json.loads(body).get("observations") if body.strip() else []) or []
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                continue
            return []
        except Exception:
            return []
    return []
for day in DAYS:
    per = {}
    for sid, name in ch.STATIONS:
        obs = [p for p in (ch.parse_obs(o) for o in get(sid, day)) if p]
        obs.sort(key=lambda o: o["ts"])
        per[sid] = obs
        time.sleep(0.12)
    # городская медиана влажности по 10-минутным корзинам
    bins = defaultdict(list)
    for sid, obs in per.items():
        for o in obs:
            if o["hum"] is not None:
                bins[int(o["ts"].timestamp() // 600)].append(o["hum"])
    city = {b: statistics.median(v) for b, v in bins.items() if len(v) >= 3}
    ev = []
    for sid, obs in per.items():
        prev = None
        for o in obs:
            if prev and o["ptot"] is not None and prev["ptot"] is not None and 0 < o["ptot"] - prev["ptot"] < 20 and o["hum"] is not None:
                ev.append((o["ts"].astimezone(KY), sid, o["temp"], o["hum"], city.get(int(o["ts"].timestamp() // 600)), o["ptot"] - prev["ptot"]))
            prev = o
    print("\n=== %s: импульсов %d" % (day, len(ev)))
    if not ev:
        continue
    own = [e[3] for e in ev]
    cm = [e[4] for e in ev if e[4] is not None]
    print("своя влажность на станции при импульсах: мин %.0f, медиана %.0f, доля < 88: %.0f%%" % (min(own), statistics.median(own), 100.0 * sum(1 for x in own if x < 88) / len(own)))
    if cm:
        print("городская медиана влажности при импульсах: мин %.0f, медиана %.0f, доля < 88: %.0f%%" % (min(cm), statistics.median(cm), 100.0 * sum(1 for x in cm if x < 88) / len(cm)))
    bys = defaultdict(list)
    for e in ev:
        bys[e[1]].append(e[3])
    print("по станциям (своя RH при импульсах: мин/медиана): " + "; ".join("%s %.0f/%.0f (n=%d)" % (s, min(v), statistics.median(v), len(v)) for s, v in sorted(bys.items())))
