# -*- coding: utf-8 -*-
"""只打印指标：耗时与吞吐。"""
import time

import cases
import core

_ENTRY = getattr(core, "decode_frames")


def _size(kwargs):
    total = 0
    for v in kwargs.values():
        if isinstance(v, (bytes, bytearray)):
            total += len(v)
        elif isinstance(v, (list, tuple)):
            for item in v:
                if isinstance(item, (bytes, bytearray)):
                    total += len(item)
                elif isinstance(item, (list, tuple)):
                    for sub in item:
                        if isinstance(sub, (bytes, bytearray)):
                            total += len(sub)
    return total


def main():
    for name in cases.NAMES + [cases.BUDGET["case"]]:
        kwargs = cases.build(name)
        t0 = time.perf_counter()
        got = _ENTRY(**kwargs)
        dt = time.perf_counter() - t0
        n = _size(kwargs)
        rate = (n / 1048576.0) / dt if dt > 0 else 0.0
        print("%-5s in=%8d %.4fs %7.2f MB/s out=%s" % (name, n, dt, rate, str(got)[:72]))


if __name__ == "__main__":
    main()
