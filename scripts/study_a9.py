import subprocess,re
p="/opt/tg-notify/tg_shadow.py"; L=open(p,encoding="utf-8").read().split("\n")
print(len(L))
for i,l in enumerate(L):
    if "width_max" in l or "def _entry_filters" in l or "def _filters" in l or "btc_rsi_filter" in l or "side_filter" in l: print(i+1,l[:260].encode("ascii","replace").decode())
