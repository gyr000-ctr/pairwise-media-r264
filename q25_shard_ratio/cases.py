# -*- coding: utf-8 -*-
"""种子语料：乱序到达、含整段重传的分片。"""
import random

_ALIGN = 6
BAD = {}


def _records(seed, n, keys=8, num_max=5000, den_max=5000):
    rnd = random.Random(seed)
    out = bytearray()
    for _ in range(n):
        out += rnd.randrange(keys).to_bytes(2, "little")
        out += rnd.randrange(num_max).to_bytes(2, "little")
        out += rnd.randrange(den_max).to_bytes(2, "little")
    return bytes(out)


def _shards(buf, pieces, seed, dupes=0):
    step = max(1, (len(buf) // _ALIGN) // pieces) * _ALIGN
    frags = []
    off = 0
    while off < len(buf):
        take = step if step < len(buf) - off else len(buf) - off
        frags.append((off, buf[off:off + take]))
        off += take
    rnd = random.Random(seed)
    for _ in range(dupes):
        frags.append(frags[rnd.randrange(len(frags))])
    rnd.shuffle(frags)
    return frags


_SPEC = {
    "a": (101, 4096, 6, 3),
    "b": (202, 2048, 11, 0),
    "c": (303, 1024, 3, 5),
    "big": (404, 43200, 240, 24),
}


def _buf(name):
    seed, n, _pieces, _dupes = _SPEC[name]
    return _records(seed, n)


def build(name):
    seed, _n, pieces, dupes = _SPEC[name]
    buf = _buf(name)
    return {"shards": _shards(buf, pieces, seed + 9, dupes), "span": len(buf)}


def variants(name):
    seed, _n, _pieces, _dupes = _SPEC[name]
    buf = _buf(name)
    out = []
    for i, k in enumerate((2, 5, 17, 40)):
        out.append({"shards": _shards(buf, k, seed + 31 + i, i), "span": len(buf)})
    return out


def _pieces():
    kwargs = build("c")
    return list(kwargs["shards"]), kwargs["span"]


def _bad_gap():
    seed, _n, pieces, _dupes = _SPEC["c"]
    buf = _buf("c")
    frags = _shards(buf, pieces, seed + 9, 0)
    frags.sort(key=lambda x: x[0])
    del frags[len(frags) // 2]
    return {"shards": frags, "span": len(buf)}


def _bad_align():
    frags, span = _pieces()
    off, pay = frags[0]
    frags[0] = (off + 2, pay)
    return {"shards": frags, "span": span}


def _bad_empty():
    frags, span = _pieces()
    off, _pay = frags[0]
    frags.append((off, b""))
    return {"shards": frags, "span": span}


def _bad_oddlen():
    frags, span = _pieces()
    off, pay = frags[0]
    frags[0] = (off, pay[:-2])
    return {"shards": frags, "span": span}


def _bad_conflict():
    frags, span = _pieces()
    dup = frags[-1]
    pay = bytearray(dup[1])
    pay[len(pay) // 2] ^= 0x5A
    frags.append((dup[0], bytes(pay)))
    return {"shards": frags, "span": span}


def _bad_span():
    kwargs = build("c")
    return {"shards": list(kwargs["shards"]), "span": kwargs["span"] + _ALIGN}


def _bad_overrun():
    frags, span = _pieces()
    frags.sort(key=lambda x: x[0])
    off, pay = frags[-1]
    frags[-1] = (off, pay + b"\x00" * _ALIGN)
    return {"shards": frags, "span": span}


def _bad_zeroden():
    buf = bytearray()
    rnd = random.Random(515)
    for _ in range(64):
        buf += rnd.randrange(8).to_bytes(2, "little")
        buf += rnd.randrange(100).to_bytes(2, "little")
        buf += (0).to_bytes(2, "little")
    return {"shards": [(0, bytes(buf))], "span": len(buf)}


BAD.update({
    "gap": _bad_gap,
    "align": _bad_align,
    "empty": _bad_empty,
    "oddlen": _bad_oddlen,
    "conflict": _bad_conflict,
    "span": _bad_span,
    "overrun": _bad_overrun,
    "zeroden": _bad_zeroden,
})

NAMES = ["a", "b", "c"]

BUDGET = {"case": "big", "peak": 8192, "seconds": 2.50}
