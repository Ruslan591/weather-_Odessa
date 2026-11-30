import sys
d = sys.argv[1]; pw = d + "/live_web.py"
s = open(pw, encoding="utf-8").read()
if "BALFILE_V1" in s:
    print("ALREADY"); sys.exit(0)
a = "def _evc"
assert s.count(a) == 1, "a"
helper = '''def _dump_bal(bl):    # BALFILE_V1: линии баланса ③④⑤ (ids, строки сделок, открытые) для tg_chron (хроника в Telegram)
    try:
        if not bl: return
        o = {"t": int(time.time() * 1000), "start": bl.get("start"), "risk_cap": bl.get("risk_cap"), "skip_syms": bl.get("skip_syms"),
             "lines": {l["k"]: {"ids": l.get("ids"), "tl": l.get("tl"), "open_list": l.get("open_list")} for l in bl.get("lines", []) if l.get("k") in ("l3", "l2", "l1")}}
        p = "/opt/trading-bot/live/data/bal_lines.json"; tmp = p + ".tmp"
        json.dump(o, open(tmp, "w"), ensure_ascii=False); os.replace(tmp, p)
    except Exception as e: log("bal_lines: %s" % e)


'''
s = s.replace(a, helper + a)
b = '                if bsig != ST.get("bsig"): ST["bsig"] = bsig; ST["bal"] = bl; await bcast({"t": "bal", "a": bl})\n'
assert s.count(b) == 1, "b"
s = s.replace(b, b + '                if bsig != ST.get("bsig_f"): ST["bsig_f"] = bsig; _dump_bal(bl)\n')
open(pw, "w", encoding="utf-8").write(s); print("PATCHED")
