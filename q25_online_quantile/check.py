# -*- coding: utf-8 -*-
"""行为验收：分位与精确最近秩对齐、摘要可合并、非法输入被拒、资源与耗时。"""
import base64
import json
import sys
import time
import tracemalloc

import cases
import core

_GOLD = json.loads(base64.b64decode("eyJoIjp7ImNvdW50Ijo0MDAwMCwidmFsdWVzIjpbNDI0OTYsMTEzMTUyLDEwMzU5OTMwODgsMjAzODQzMTc0NF0sInZtYXgiOjIxNDcxNTI3OTEsInZtaW4iOjF9LCJuIjp7ImNvdW50IjozMDAwMCwidmFsdWVzIjpbNzQsMTQ4LDI2OCwyOTZdLCJ2bWF4IjoyOTksInZtaW4iOjF9LCJ1Ijp7ImNvdW50Ijo0MDAwMCwidmFsdWVzIjpbMTA5MDUxOTA0MCwyMTM5MDk1MDQwLDM4NDE5ODI0NjQsNDI0NDYzNTY0OF0sInZtYXgiOjQyOTQ5MzYzODUsInZtaW4iOjE0MzE3OH19").decode("utf-8"))
_ENTRY = core.summarize
_MERGE = core.combine
_FR = cases.FRACTIONS
_SKETCH = 16896


def _vals(d):
    return [int(v) for v in d.get("values", [])]


def _sketch(d):
    return bytes(d.get("sketch", b""))


def _check(name, want, bad):
    got = _ENTRY(**cases.build(name))
    if int(got.get("count", -1)) != want["count"]:
        bad.append("count:" + name)
    if int(got.get("vmin", -1)) != want["vmin"] or int(got.get("vmax", -1)) != want["vmax"]:
        bad.append("range:" + name)
    vals = _vals(got)
    if len(vals) != len(want["values"]):
        bad.append("len:" + name)
        return
    if vals != want["values"]:
        bad.append("values:" + name)
    exact = cases.exact(name)
    for i, ex in enumerate(exact):
        if abs(vals[i] - ex) > (ex * 2) // 100 + 1:
            bad.append("rel:%s:%d" % (name, i))
    sk = _sketch(got)
    if len(sk) != _SKETCH:
        bad.append("sketchlen:" + name)
        return
    for i, var in enumerate(cases.variants(name)):
        other = _ENTRY(**var)
        if _vals(other) != vals or _sketch(other) != sk or int(other.get("count", -1)) != int(got.get("count", -2)):
            bad.append("var:%s:%d" % (name, i))
    buf = cases.packed(name)
    k = (len(buf) // 8) * 4
    left = _ENTRY(chunks=[buf[:k]], fractions=_FR)
    right = _ENTRY(chunks=[buf[k:]], fractions=_FR)
    joined = _MERGE(left, right, _FR)
    if _sketch(joined) != sk:
        bad.append("merge:" + name)
    if _vals(joined) != vals:
        bad.append("mergevalues:" + name)
    if int(joined.get("count", -1)) != int(got.get("count", -2)):
        bad.append("mergecount:" + name)


def main():
    bad = []
    for name in cases.NAMES:
        _check(name, _GOLD[name], bad)
    for name in sorted(cases.BAD):
        try:
            _ENTRY(**cases.BAD[name]())
        except ValueError:
            pass
        except Exception as exc:            # noqa: BLE001
            bad.append("raised:%s:%s" % (name, type(exc).__name__))
        else:
            bad.append("accepted:" + name)
    try:
        left = _ENTRY(chunks=[b"\x01\x00\x00\x00"], fractions=_FR)
        _MERGE(left, dict(left, sketch=b"\x00"), _FR)
    except ValueError:
        pass
    except Exception as exc:                # noqa: BLE001
        bad.append("merge-raised:%s" % type(exc).__name__)
    else:
        bad.append("merge-accepted")
    _check(cases.NAMES[0], _GOLD[cases.NAMES[0]], bad)
    budget = cases.BUDGET
    kwargs = cases.build(budget["case"])
    tracemalloc.start()
    _ENTRY(**kwargs)
    tracemalloc.stop()
    tracemalloc.start()
    tracemalloc.reset_peak()
    t0 = time.perf_counter()
    _ENTRY(**kwargs)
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
    print("OK cases=%d bad=%d peak=%dB %.3fs" % (len(cases.NAMES), len(cases.BAD), peak, dt))


if __name__ == "__main__":
    main()
