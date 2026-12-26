import os,pickle
d="/opt/weather-tg/video_fixtures/auto_20261226_2106_evening"
fx=pickle.load(open(d+"/fixture.pkl","rb"))
data=fx["data"]
for k,v in data.items():
    if k=="alts": print("alts",len(v)); continue
    s=repr(v); print(k, s[:700])
print("=== SHOWN"); print("\n---\n".join(fx["shown"]))
