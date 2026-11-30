import sys
P = sys.argv[1]
s = open(P, encoding="utf-8").read()
if "TL_LOG_V1" in s:
    print("ALREADY"); sys.exit(0)
a = "def sync_loop(once=False):"
assert s.count(a) == 1, "a"
wrap = '''# TL_LOG_V1: журнал событий позиции с меткой времени бота (tl_log.py); удалить блок, чтобы вернуть прежнее поведение
try:
    import tl_log as _tl_log
    _step_raw = step
    def step(p, k):
        _b = _tl_log.snap(p)
        _r = _step_raw(p, k)
        try: _tl_log.diff(p, _b, k)
        except Exception as _e: print("tl_log:", _e, flush=True)
        return _r
except Exception as _e: print("tl_log import:", _e, flush=True)


'''
s = s.replace(a, wrap + a)
open(P, "w", encoding="utf-8").write(s); print("PATCHED")
