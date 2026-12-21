import sys, random, json
sys.path.insert(0, "/opt/weather-tg")
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import weather_tg_synop as sy, weather_tg_radio as r
now = datetime.now(timezone.utc)
d = sy.fetch_latest(now)
print({k: d.get(k) for k in ("time", "temp", "wind", "rh", "globe", "precip", "precip_h", "snow_cm", "snow_time")} if d else "SYNOP none")
if d:
    sy.fill_from_bufr(d)
    print("globe after BUFR fill:", d.get("globe"), d.get("globe_src"))
    print("pet grid loaded:", bool(r._pet_grid()))
    fc = r.feel_calc(d["temp"], d["wind"] if d.get("wind") is not None else 1.0, d["rh"], d.get("globe"))
    print({k: (None if v is None else (round(v["u"], 1), v["word"]) if isinstance(v, dict) else v) for k, v in fc.items()})
    K = ZoneInfo("Europe/Kyiv")
    term = d["time"].astimezone(K)
    print(r.bulletin({"lnow": term, "term": term, "sy": d, "sea": None, "between": None, "pws": None, "fc": [], "alerts": [], "rng": random.Random()}))
