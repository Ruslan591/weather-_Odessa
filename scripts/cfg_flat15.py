import json,shutil,time
P="/opt/trading-bot/positions_regr/shadow_cfg.json"
shutil.copy2(P,P+".bak_flat15_"+time.strftime("%Y%m%d_%H%M%S"))
c=json.load(open(P,encoding="utf-8")); print("before",c.get("block_flat_tfs"))
c["block_flat_tfs"]=[x for x in (c.get("block_flat_tfs") or []) if x!="15m"]
with open(P,"w",encoding="utf-8") as f: json.dump(c,f,ensure_ascii=False,indent=1)
print("after",json.load(open(P,encoding="utf-8"))["block_flat_tfs"],"break",json.load(open(P,encoding="utf-8"))["block_break_tfs"])
