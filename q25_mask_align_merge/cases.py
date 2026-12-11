# -*- coding: utf-8 -*-
"""种子语料：按任意位偏移下发的掩码块。"""
import random

BAD = {}
_SIZES = (8, 13, 27, 61, 64, 100, 129, 255, 512)


def _rows(seed, k, lo, hi):
    rnd = random.Random(seed)
    return [rnd.randrange(lo, hi) for _ in range(k)]


def _block(rnd, extent, maxlen, sizes=_SIZES):
    nbits = rnd.choice(sizes)
    if nbits > maxlen:
        nbits = maxlen
    off = rnd.randrange(0, extent - nbits + 1)
    nb = (nbits + 7) // 8
    pay = bytearray(rnd.randbytes(nb))
    tail = nbits & 7
    if tail:
        pay[-1] &= (1 << tail) - 1
    if not any(pay):
        pay[0] |= 1
    return (off, bytes(pay), nbits)


def _blocks(seed, extent, k, maxlen=512, sizes=_SIZES):
    rnd = random.Random(seed)
    return [_block(rnd, extent, maxlen, sizes) for _ in range(k)]


_SPEC = {
    "m1": (1313, 16, 400),
    "m2": (1414, 24, 700),
    "m3": (1515, 12, 260),
    "big": (1616, 128, 900),
}


def _parts(name):
    seed, krows, kblocks = _SPEC[name]
    rows = _rows(seed, krows, 96, 1024)
    extent = sum(rows)
    return rows, extent, kblocks, seed


def build(name):
    rows, extent, kblocks, seed = _parts(name)
    return {"blocks": _blocks(seed + 5, extent, kblocks), "rows": rows}


def variants(name):
    rows, extent, kblocks, seed = _parts(name)
    blocks = _blocks(seed + 5, extent, kblocks)
    out = []
    for i, mode in enumerate((0, 1, 2, 3)):
        items = []
        for off, pay, nbits in blocks:
            if mode in (1, 3) and nbits >= 4:
                cut = 1 + ((off * 7 + nbits * 13 + i) % (nbits - 1))
                lo = int.from_bytes(pay, "little") & ((1 << cut) - 1)
                hi = int.from_bytes(pay, "little") >> cut
                hi_bits = nbits - cut
                hi_pay = hi.to_bytes((hi_bits + 7) // 8, "little")
                lo_pay = lo.to_bytes((cut + 7) // 8, "little")
                items.append((off, lo_pay, cut))
                items.append((off + cut, hi_pay, hi_bits))
            else:
                items.append((off, pay, nbits))
        if mode in (0, 2):
            random.Random(seed + 17 + i).shuffle(items)
        else:
            random.Random(seed + 29 + i).shuffle(items)
        out.append({"blocks": items, "rows": rows})
    return out


def _good(name="m1"):
    kwargs = build(name)
    return list(kwargs["blocks"]), kwargs["rows"]


def _bad_zero_bits():
    blocks, rows = _good()
    off, pay, nbits = blocks[0]
    blocks.append((off, b"", 0))
    return {"blocks": blocks, "rows": rows}


def _bad_plen():
    blocks, rows = _good()
    off, pay, nbits = blocks[0]
    blocks[0] = (off, pay + b"\x00", nbits)
    return {"blocks": blocks, "rows": rows}


def _bad_tail():
    blocks, rows = _good()
    for i, (off, pay, nbits) in enumerate(blocks):
        if nbits % 8:
            buf = bytearray(pay)
            buf[-1] |= 0x80
            blocks[i] = (off, bytes(buf), nbits)
            break
    return {"blocks": blocks, "rows": rows}


def _bad_neg():
    blocks, rows = _good()
    off, pay, nbits = blocks[0]
    blocks[0] = (-1, pay, nbits)
    return {"blocks": blocks, "rows": rows}


def _bad_range():
    blocks, rows = _good()
    off, pay, nbits = blocks[0]
    blocks[0] = (sum(rows) - 2, pay, nbits)
    return {"blocks": blocks, "rows": rows}


def _bad_rowzero():
    blocks, rows = _good()
    return {"blocks": blocks, "rows": list(rows) + [0]}


def _bad_rowempty():
    blocks, _rows = _good()
    return {"blocks": blocks, "rows": []}


BAD.update({
    "zero_bits": _bad_zero_bits,
    "plen": _bad_plen,
    "tail": _bad_tail,
    "neg": _bad_neg,
    "range": _bad_range,
    "rowzero": _bad_rowzero,
    "rowempty": _bad_rowempty,
})

NAMES = ["m1", "m2", "m3"]

BUDGET = {"case": "big", "peak": 65536, "seconds": 3.00}
