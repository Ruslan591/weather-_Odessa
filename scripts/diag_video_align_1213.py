import os, sys, pickle, re, subprocess, glob
sys.path.insert(0, "/opt/weather-tg")
FIX = "/opt/weather-tg/video_fixtures"
def probe(p):
    r = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1",p],capture_output=True,text=True)
    return float(r.stdout.strip())
for d in sorted(os.listdir(FIX), key=lambda x: os.path.getmtime(os.path.join(FIX,x)))[-8:]:
    p = os.path.join(FIX, d)
    try:
        fx = pickle.load(open(os.path.join(p,"fixture.pkl"),"rb"))
    except Exception as e:
        print(d, "no pkl", e); continue
    sp = fx["spoken"]; v = os.path.join(p,"voice.mp3")
    dur = probe(v) if os.path.exists(v) else None
    print("==", d, fx.get("kind"), "paras", len(sp), "chars", sum(map(len,sp)), "audio", dur, "chars/s", (sum(map(len,sp))/dur if dur else None))
    if os.path.exists(v):
        r = subprocess.run(["ffmpeg","-i",v,"-af","silencedetect=noise=-32dB:d=0.25","-f","null","-"],capture_output=True,text=True)
        st=[float(x) for x in re.findall(r"silence_start: ([\d.]+)",r.stderr)]
        en=[float(x) for x in re.findall(r"silence_end: ([\d.]+)",r.stderr)]
        print("  silences>=0.3:", [(round(a,1),round(b-a,2)) for a,b in zip(st,en) if b-a>=0.3])
    if any("слезавтра" in x for x in sp):
        for i,x in enumerate(sp): print("  P%d [%d] %s" % (i,len(x),x[:90].replace("\n"," ")))
