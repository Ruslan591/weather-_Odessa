L=open("/opt/tg-notify/tg_shadow.py",encoding="utf-8").read().split("\n")
for i in range(304,372): print(i+1,L[i].encode("ascii","replace").decode()[:300])
import re
for i,l in enumerate(L):
    if "_entry_block" in l or "def _check" in l or "_pre_filter" in l: print("REF",i+1,l[:200].encode("ascii","replace").decode())
