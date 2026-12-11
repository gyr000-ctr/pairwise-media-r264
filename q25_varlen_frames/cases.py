# -*- coding: utf-8 -*-
"""种子语料：确定性构造变长记录帧流。"""
import random
import zlib

SOP = 0x7E
BAD = {}


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _frame(tag, payload, vint=None):
    body = bytes([tag]) + (vint if vint is not None else _varint(len(payload))) + payload
    chk = zlib.crc32(body) & 0xFFFF
    return bytes([SOP]) + body + chk.to_bytes(2, "little")


def _stream(seed, frames, maxp):
    rnd = random.Random(seed)
    out = []
    for _ in range(frames):
        n = rnd.randrange(maxp + 1)
        out.append(_frame(rnd.randrange(4), rnd.randbytes(n)))
    return b"".join(out)


def _cut(buf, grain, seed):
    if grain == 0:
        return [buf]
    if grain == 1:
        return [buf[i:i + 1] for i in range(len(buf))]
    rnd = random.Random(seed)
    out = []
    i = 0
    while i < len(buf):
        k = rnd.randrange(1, grain)
        out.append(buf[i:i + k])
        i += k
    return out


_SPEC = {
    "s0": (0, 0, 0, 0),
    "s1": (11, 400, 48, 7),
    "s2": (23, 300, 220, 64),
    "s3": (37, 200, 4, 1),
    "big": (9001, 2600, 300, 4096),
}


def build(name):
    if name == "s0":
        return {"chunks": []}
    seed, frames, maxp, grain = _SPEC[name]
    buf = _stream(seed, frames, maxp)
    if grain == 1:
        return {"chunks": [buf[i:i + 1] for i in range(len(buf))]}
    return {"chunks": _cut(buf, grain, seed + 3)}


def variants(name):
    if name == "s0":
        return [{"chunks": [b""]}, {"chunks": [b"", b""]}]
    seed, frames, maxp, _ = _SPEC[name]
    buf = _stream(seed, frames, maxp)
    return [{"chunks": _cut(buf, g, seed + 11 + g)} for g in (1, 2, 5, 129)]


def _good(seed=77, frames=20, maxp=24):
    return _stream(seed, frames, maxp)


def _bad_trunc():
    return {"chunks": [_good()[:-2]]}


def _bad_chk():
    f = _frame(1, b"abcdefgh")
    return {"chunks": [f[:-1] + bytes([f[-1] ^ 0x40])]}


def _bad_sop():
    f = _frame(0, b"hi")
    return {"chunks": [bytes([0x7F]) + f[1:]]}


def _bad_tag():
    return {"chunks": [_frame(4, b"xy")]}


def _bad_canon():
    return {"chunks": [_frame(0, b"abc", vint=b"\x83\x00")]}


def _bad_vlong():
    return {"chunks": [_frame(0, b"abc", vint=b"\x83\x80\x80\x00")]}


def _bad_huge():
    return {"chunks": [_frame(0, b"", vint=_varint(70000))]}


def _bad_tail():
    return {"chunks": [_good() + b"\x00\x01"]}


BAD.update({
    "trunc": _bad_trunc,
    "chk": _bad_chk,
    "sop": _bad_sop,
    "tag": _bad_tag,
    "canon": _bad_canon,
    "vlong": _bad_vlong,
    "huge": _bad_huge,
    "tail": _bad_tail,
})

NAMES = ["s0", "s1", "s2", "s3"]

BUDGET = {"case": "big", "peak": 4096, "seconds": 3.00}
