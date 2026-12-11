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


_GOLD = json.loads(base64.b64decode("eyJzMCI6eyJkIjpbWyJieXRlcyIseyJpIjowfV0sWyJjb3VudCIseyJpIjowfV0sWyJkaWdlc3QiLHsiaSI6MH1dLFsibGFzdF9sZW4iLHsiaSI6MH1dLFsidGFncyIseyJsIjpbeyJpIjowfSx7ImkiOjB9LHsiaSI6MH0seyJpIjowfV19XV19LCJzMSI6eyJkIjpbWyJieXRlcyIseyJpIjo5NDQ4fV0sWyJjb3VudCIseyJpIjo0MDB9XSxbImRpZ2VzdCIseyJpIjo4NjI3NzAzMzh9XSxbImxhc3RfbGVuIix7ImkiOjl9XSxbInRhZ3MiLHsibCI6W3siaSI6OTV9LHsiaSI6MTA5fSx7ImkiOjk5fSx7ImkiOjk3fV19XV19LCJzMiI6eyJkIjpbWyJieXRlcyIseyJpIjozMjEwOX1dLFsiY291bnQiLHsiaSI6MzAwfV0sWyJkaWdlc3QiLHsiaSI6MTEyNzU4MTkzOH1dLFsibGFzdF9sZW4iLHsiaSI6MTc1fV0sWyJ0YWdzIix7ImwiOlt7ImkiOjY5fSx7ImkiOjgzfSx7ImkiOjY3fSx7ImkiOjgxfV19XV19LCJzMyI6eyJkIjpbWyJieXRlcyIseyJpIjo0MDZ9XSxbImNvdW50Iix7ImkiOjIwMH1dLFsiZGlnZXN0Iix7ImkiOjI0Mjg2MzI2MTZ9XSxbImxhc3RfbGVuIix7ImkiOjN9XSxbInRhZ3MiLHsibCI6W3siaSI6NTd9LHsiaSI6NDd9LHsiaSI6NDl9LHsiaSI6NDd9XX1dXX19").decode("utf-8"))
_ENTRY = getattr(core, "decode_frames")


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
