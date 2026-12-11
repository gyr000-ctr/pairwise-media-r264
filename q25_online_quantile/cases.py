# -*- coding: utf-8 -*-
"""种子语料：uint32 采样流。"""
import array
import math
import random
import sys

FRACTIONS = [0.25, 0.5, 0.9, 0.99]
BAD = {}
_SWAP = sys.byteorder != "little"


def _pack(vals):
    arr = array.array("I", vals)
    if _SWAP:
        arr.byteswap()
    return arr.tobytes()


def _uniform(seed, n):
    rnd = random.Random(seed)
    return [rnd.randrange(1, 1 << 32) for _ in range(n)]


def _heavy(seed, n):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        w = rnd.randrange(10)
        if w == 0:
            out.append(rnd.randrange(1, 50))
        elif w < 8:
            out.append(rnd.randrange(50, 200000))
        else:
            out.append(rnd.randrange(200000, 1 << 31))
    return out


def _narrow(seed, n):
    rnd = random.Random(seed)
    return [rnd.randrange(1, 300) for _ in range(n)]


_GEN = {"u": _uniform, "h": _heavy, "n": _narrow, "big": _heavy}
_SPEC = {
    "u": (707, 40000, 512),
    "h": (808, 40000, 1),
    "n": (909, 30000, 2048),
    "big": (1001, 300000, 65536),
}


def _vals(name):
    seed, n, _cut = _SPEC[name]
    return _GEN[name](seed, n)


def packed(name):
    return _pack(_vals(name))


def build(name):
    seed, _n, cut = _SPEC[name]
    buf = packed(name)
    return {"chunks": [buf[i:i + cut] for i in range(0, len(buf), cut)],
            "fractions": FRACTIONS}


def variants(name):
    buf = packed(name)
    out = []
    for k in (3, 7, 130, 1021):
        out.append({"chunks": [buf[i:i + k] for i in range(0, len(buf), k)],
                    "fractions": FRACTIONS})
    return out


def exact(name):
    vals = sorted(_vals(name))
    n = len(vals)
    out = []
    for f in FRACTIONS:
        r = int(math.ceil(float(f) * n))
        r = max(1, min(n, r))
        out.append(vals[r - 1])
    return out


def _bad_odd():
    return {"chunks": [b"\x01\x02\x03\x04\x05"], "fractions": FRACTIONS}


def _bad_empty():
    return {"chunks": [], "fractions": FRACTIONS}


def _bad_zero():
    return {"chunks": [b"\x01\x00\x00\x00"], "fractions": [0.0, 0.5]}


def _bad_one():
    return {"chunks": [b"\x01\x00\x00\x00"], "fractions": [0.5, 1.0]}


def _bad_order():
    return {"chunks": [b"\x01\x00\x00\x00"], "fractions": [0.9, 0.5]}


def _bad_none():
    return {"chunks": [b"\x01\x00\x00\x00"], "fractions": []}


BAD.update({
    "odd": _bad_odd,
    "empty": _bad_empty,
    "zero": _bad_zero,
    "one": _bad_one,
    "order": _bad_order,
    "none": _bad_none,
})

NAMES = ["u", "h", "n"]

BUDGET = {"case": "big", "peak": 65536, "seconds": 4.00}
