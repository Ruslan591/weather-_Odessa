import os,sys,json,copy,calendar,time
os.chdir("/opt/trading-bot/fx"); sys.path.insert(0,".")
import sk_engine as E
E.save=lambda S: (_ for _ in ()).throw(RuntimeError("no save"))
S=copy.deepcopy(E.load())
print("open",{t:len(v["open"]) for t,v in S["tfs"].items()},"pend",{t:len(v["pend"]) for t,v in S["tfs"].items()})
E.flatten(S,E.cfg(),int(time.time()*1000),"all")
print("after",{t:len(v["open"]) for t,v in S["tfs"].items()},"pend",{t:len(v["pend"]) for t,v in S["tfs"].items()})
print("mode_now",E.fx_sched.close_mode(),"mode_mon_2140",E.fx_sched.close_mode(1798494000))
