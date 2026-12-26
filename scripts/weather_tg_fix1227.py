# Пересборка вечерних итогов 26.12: fix.py render main|tiktok ; fix.py send
import os, pickle, sys, copy, base64, subprocess
sys.path.insert(0, "/opt/weather-tg")
import weather_tg_video as v
import weather_tg_channel as ch
FX = os.path.join(v.FIX_DIR, "auto_20261226_2106_evening")
def out(n): return "/opt/weather-tg/fix1227_%s.mp4" % n
if sys.argv[1] == "render":
    fx = pickle.load(open(FX + "/fixture.pkl", "rb"))
    data = fx["data"]
    # фикстура сохранена со старым графиком станции: восстанавливаем точку дневного максимума
    for a in data.get("alts") or []:
        if a.get("marks"):
            i, j = a["marks"]
            if i == j:
                tmax = 2.6
                i = 13
                a["T"][i - 1:i + 2] = [min(a["T"][i - 1], tmax), tmax, min(a["T"][i + 1], tmax)]
                a["marks"] = [i, j]
    if sys.argv[2] == "tiktok":
        v.tiktok_layout()
    audio = FX + "/voice.mp3"
    durs = v.align_paragraphs(audio, fx["spoken"], print)
    v.render_video(out(sys.argv[2]), fx["shown"], fx["spoken"], [audio], data, log=print, durs=durs)
    print("done", sum(durs))
else:
    import weather_tg_buffer as buf
    env = ch.load_env()
    print("tg", v.tg_send_video(env, env["WEATHER_TG_CHAT_ID"], out("main"), "\U0001F3AC <b>Вечерний выпуск</b> (исправленный ролик)", True, duration=v.probe(out("main"))))
    print("buffer", buf.publish(env, out("tiktok"), buf.caption("вечерний выпуск", "evening")))
