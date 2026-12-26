import os, pickle, sys
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_video as v
d = os.path.join(v.FIX_DIR, "auto_20261226_2106_evening")
fx = pickle.load(open(os.path.join(d, "fixture.pkl"), "rb"))
audio = os.path.join(d, "voice.mp3")
job = {k: fx[k] for k in ("shown", "spoken", "data", "title", "kind")}
job.update(mp3=open(audio, "rb").read(), durs=v.align_paragraphs(audio, fx["spoken"], print), publish=True)
p = "/opt/weather-tg/video_job_buftest.pkl"
pickle.dump(job, open(p, "wb"))
print("result", v.tiktok_job(p))
