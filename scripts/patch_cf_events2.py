# -*- coding: utf-8 -*-
import re, shutil, time, sys
D = "/opt/trading-bot/live/"; ts = time.strftime("%Y%m%d%H%M%S")
s = open(D + "index.html", encoding="utf-8").read(); shutil.copy(D + "index.html", D + "index.html.bak_cfev_" + ts)
m = re.findall(r"tp_ext:\['[^']*','#2ebd85'\]", s)
if len(m) != 1: print("MISS EK", len(m)); sys.exit(1)
s = s.replace(m[0], m[0] + ",stop:['\u2191','#f6465d']")
a = "['be','be2','sr','swing','mgr_ladder'].includes(e.k)"
if s.count(a) != 1: print("MISS list", s.count(a)); sys.exit(1)
s = s.replace(a, "['be','be2','sr','swing','mgr_ladder','stop'].includes(e.k)")
open(D + "index.html", "w", encoding="utf-8").write(s); print("index ok")
