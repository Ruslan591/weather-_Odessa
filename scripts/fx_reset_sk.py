import json, time, shutil
P = "/opt/trading-bot/positions_fx/sk_state.json"
shutil.copy(P, P + ".bak_reset1218")
S = json.load(open(P)); starts = {"5m": 15.25, "15m": 20.0, "30m": 25.0, "1h": 30.0, "2h": 35.0, "4h": 45.0}; now = int(time.time() * 1000)
for tf, T in S["tfs"].items():
    print(tf, "было: закрыто", len(T["closed"]), "открыто", len(T["open"]), "заявок", len(T["pend"]), "старт", T["start"])
    T["pend"] = []; T["open"] = []; T["closed"] = []; T["skipped"] = 0; T["signals"] = 0; T["peak_open"] = 0; T["peak_margin"] = 0.0; T["start"] = starts.get(tf, T["start"]); T["t0"] = now
json.dump(S, open(P + ".tmp", "w"), ensure_ascii=False); import os; os.replace(P + ".tmp", P); print("RESET_OK")
