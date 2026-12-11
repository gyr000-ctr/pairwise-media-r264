# -*- coding: utf-8 -*-
"""行为验收：与只读参照一致、非法输入被拒、资源与耗时。"""
import base64
import json
import sys
import time
import tracemalloc

import cases
import core

# -*- coding: utf-8 -*-
import base64


def _canon(x):
    """把任意返回值折叠成可比较的 JSON 结构。"""
    if isinstance(x, (bytes, bytearray, memoryview)):
        return {"b": base64.b64encode(bytes(x)).decode("ascii")}
    if isinstance(x, dict):
        return {"d": [[str(k), _canon(v)] for k, v in sorted(x.items())]}
    if isinstance(x, (list, tuple)):
        return {"l": [_canon(v) for v in x]}
    if isinstance(x, float):
        return {"f": repr(x)}
    if isinstance(x, int):
        return {"i": int(x)}
    return {"s": str(x)}


_GOLD = json.loads(base64.b64decode("eyJhIjp7ImQiOltbImRlbiIseyJpIjoxMDM1ODU3NH1dLFsia2V5cyIseyJsIjpbeyJsIjpbeyJpIjowfSx7ImkiOjEyNzk0Njl9LHsiaSI6MTMzMDMzMH1dfSx7ImwiOlt7ImkiOjF9LHsiaSI6MTI3MjAwMH0seyJpIjoxMjUzMjM4fV19LHsibCI6W3siaSI6Mn0seyJpIjoxMjU4MzU4fSx7ImkiOjEzMzY4NjN9XX0seyJsIjpbeyJpIjozfSx7ImkiOjE0MTA4Mzl9LHsiaSI6MTM3ODc2Nn1dfSx7ImwiOlt7ImkiOjR9LHsiaSI6MTIzNjI0Mn0seyJpIjoxMjM4NDcyfV19LHsibCI6W3siaSI6NX0seyJpIjoxMjM2NjMyfSx7ImkiOjEyNDMxNzF9XX0seyJsIjpbeyJpIjo2fSx7ImkiOjEyNjc2Mzd9LHsiaSI6MTMyNjMyMn1dfSx7ImwiOlt7ImkiOjd9LHsiaSI6MTIxNjc2N30seyJpIjoxMjUxNDEyfV19XX1dLFsibnVtIix7ImkiOjEwMTc3OTQ0fV0sWyJyYXRpbyIseyJmIjoiMC45ODI1NjIyNzE2MDIyNDk1In1dLFsicmVjb3JkcyIseyJpIjo0MDk2fV0sWyJzcGFuIix7ImkiOjI0NTc2fV1dfSwiYiI6eyJkIjpbWyJkZW4iLHsiaSI6NTEyMjgwMH1dLFsia2V5cyIseyJsIjpbeyJsIjpbeyJpIjowfSx7ImkiOjYxOTAwNn0seyJpIjo2NTk1Mzl9XX0seyJsIjpbeyJpIjoxfSx7ImkiOjYzNjYzNn0seyJpIjo2MDE2MjB9XX0seyJsIjpbeyJpIjoyfSx7ImkiOjYzMjcwM30seyJpIjo2MTg2NTB9XX0seyJsIjpbeyJpIjozfSx7ImkiOjYyNjcyMH0seyJpIjo2Mjc3NTV9XX0seyJsIjpbeyJpIjo0fSx7ImkiOjU4Njg4MH0seyJpIjo1NzEyMDN9XX0seyJsIjpbeyJpIjo1fSx7ImkiOjY1NzkyMn0seyJpIjo3MDQyNTR9XX0seyJsIjpbeyJpIjo2fSx7ImkiOjY0Mjg4Mn0seyJpIjo2NjUwNTR9XX0seyJsIjpbeyJpIjo3fSx7ImkiOjY4MjAzN30seyJpIjo2NzQ3MjV9XX1dfV0sWyJudW0iLHsiaSI6NTA4NDc4Nn1dLFsicmF0aW8iLHsiZiI6IjAuOTkyNTc5NDQ4NzM4OTcwOSJ9XSxbInJlY29yZHMiLHsiaSI6MjA0OH1dLFsic3BhbiIseyJpIjoxMjI4OH1dXX0sImMiOnsiZCI6W1siZGVuIix7ImkiOjI1Mjc1OTN9XSxbImtleXMiLHsibCI6W3sibCI6W3siaSI6MH0seyJpIjoyOTAyMzB9LHsiaSI6MzM3MDIyfV19LHsibCI6W3siaSI6MX0seyJpIjoyNDg3MTZ9LHsiaSI6MjcwMzU5fV19LHsibCI6W3siaSI6Mn0seyJpIjozNzMzMjV9LHsiaSI6MzQ2OTY0fV19LHsibCI6W3siaSI6M30seyJpIjoyNjAyNTB9LHsiaSI6MjI3NzU1fV19LHsibCI6W3siaSI6NH0seyJpIjozMjk5NTF9LHsiaSI6MzU1OTI4fV19LHsibCI6W3siaSI6NX0seyJpIjozMTEzOTh9LHsiaSI6MzI4NDA2fV19LHsibCI6W3siaSI6Nn0seyJpIjozMTczMzF9LHsiaSI6MzMyOTkyfV19LHsibCI6W3siaSI6N30seyJpIjozMzI4NTJ9LHsiaSI6MzI4MTY3fV19XX1dLFsibnVtIix7ImkiOjI0NjQwNTN9XSxbInJhdGlvIix7ImYiOiIwLjk3NDg2MTQ1OTEwMzU4MTkifV0sWyJyZWNvcmRzIix7ImkiOjEwMjR9XSxbInNwYW4iLHsiaSI6NjE0NH1dXX19").decode("utf-8"))
_ENTRY = getattr(core, "reduce_ratio")


def _call(kwargs):
    return _ENTRY(**kwargs)


def main():
    bad = []
    nvar = 0
    for name in cases.NAMES:
        want = _GOLD[name]
        if _canon(_call(cases.build(name))) != want:
            bad.append("case:" + name)
        for i, var in enumerate(cases.variants(name)):
            nvar += 1
            if _canon(_call(var)) != want:
                bad.append("var:%s:%d" % (name, i))
    for name in sorted(cases.BAD):
        try:
            _call(cases.BAD[name]())
        except ValueError:
            pass
        except Exception as exc:            # noqa: BLE001
            bad.append("raised:%s:%s" % (name, type(exc).__name__))
        else:
            bad.append("accepted:" + name)
    first = cases.NAMES[0]
    if _canon(_call(cases.build(first))) != _GOLD[first]:
        bad.append("after-reject")
    budget = cases.BUDGET
    kwargs = cases.build(budget["case"])
    tracemalloc.start()
    _call(kwargs)
    tracemalloc.stop()
    tracemalloc.start()
    tracemalloc.reset_peak()
    t0 = time.perf_counter()
    _call(kwargs)
    dt = time.perf_counter() - t0
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    if peak > budget["peak"]:
        bad.append("peak:%d>%d" % (peak, budget["peak"]))
    if dt > budget["seconds"]:
        bad.append("slow:%.3f>%.3f" % (dt, budget["seconds"]))
    if bad:
        print("FAIL " + " ".join(bad[:8]))
        sys.exit(1)
    print("OK cases=%d vars=%d bad=%d peak=%dB %.3fs" % (len(cases.NAMES), nvar, len(cases.BAD), peak, dt))


if __name__ == "__main__":
    main()
