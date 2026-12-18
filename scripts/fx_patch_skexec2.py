# -*- coding: utf-8 -*-
import py_compile, subprocess
P = "/opt/trading-bot/fx/sk_exec.py"; s = open(P, encoding="utf-8").read()
A = 'cls[k].get("why"), stp))'
NEW = A + '\n                            elif k not in pend:\n                                stp, _ = call("DELETE", "/api/v1/accounts/%s/deals/%s" % (acc, m["real_deal"])); log("%s #%s: виртуальная позиция исчезла без закрытия, закрытие у брокера: %s" % (tf, k, stp))'
if "виртуальная позиция исчезла" in s: print("ALREADY")
else:
    assert s.count(A) == 1; open(P, "w", encoding="utf-8").write(s.replace(A, NEW)); py_compile.compile(P, doraise=True)
print(subprocess.run("systemctl restart sk-exec-fx; sleep 3; systemctl is-active sk-exec-fx", shell=True, capture_output=True, text=True).stdout); print("PATCH_OK")
