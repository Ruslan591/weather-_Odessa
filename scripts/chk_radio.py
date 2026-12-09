import sys, random
sys.path.insert(0, "/opt/weather-tg")
from datetime import datetime, timezone
import weather_tg_radio as r, weather_tg_synop as sy
s = sy.fetch_latest(datetime.now(timezone.utc))
term = s["time"].astimezone(r.ch.KYIV) if hasattr(r, "ch") else s["time"]
for melt in (True, False):
    for seed in (1, 2):
        c = {"lnow": term, "term": term, "sy": s, "sea": {"wind": 5.0, "wave": 0.5, "sst": 10.0}, "between": None, "fc": [], "alerts": [], "rng": random.Random(seed), "melt": melt}
        t = r.bulletin(c)
        print("--- melt=%s seed=%d" % (melt, seed))
        print("\n".join(t.split("\n")[:12]))
