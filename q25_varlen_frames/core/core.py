# -*- coding: utf-8 -*-
"""变长记录帧流的解析与统计入口。

帧格式（全部小端）::

    frame := SOP:u8 | tag:u8 | varint(n) | payload[n] | chk:u16
    SOP   = 0x7E
    tag   : 0..3，四种帧类型
    varint: 7 位一组，低组在前，最高位为 1 表示还有后续字节；最多 3 个字节；
            多字节写法必须是规范形式（末组的 7 位不得为全 0）
    n     : payload 字节数，0 <= n <= 65535
    chk   : 对 tag 字节、varint 各字节、payload 各字节依次做 CRC-32（多项式与初值
            同 zlib.crc32，反射输入输出）后的低 16 位

约定
----
* chunks 是按块序号升序排列的字节块，块边界可以落在任意字节处，包括 SOP、
  tag、varint 中间、payload 内部与 chk 的两个字节之间。
* 整条流必须恰好结束在帧边界上：不得残留半个帧，也不得多出帧外字节。
* 空流（没有任何字节）是合法的。
* 以上任一条被破坏（SOP 不符、tag 越界、varint 非规范或超长、n 越界、chk 不符、
  残留半帧、帧外多余字节），调用必须抛 ValueError，且不返回部分结果；
  调用方随后仍可继续用它处理新数据。

返回 dict
--------
count    : 帧数
tags     : 长度为 4 的列表，四种 tag 各自的出现次数
bytes    : 全部 payload 的字节总数
last_len : 最后一帧的 n（无帧时为 0）
digest   : 全部 payload 字节按流的顺序拼接后做 CRC-32 的结果（初值 0，无 payload 时为 0）

实现要点
--------
* 只用一个只读游标顺序消费 chunks，不拼接整条流；游标只保留当前块的一个
  memoryview，被块边界切开的帧头逐字节读取，payload / chk 用零拷贝切片。
* CRC 用 ``zlib.crc32`` 分段增量计算：帧头一次，payload 每个块片段一次，
  因此 Python 层循环次数与字节数无关，同时常驻字节缓冲固定为帧头那几个字节。
* 全部状态都是局部变量，不触碰任何模块级可变对象，多线程各自调用互不影响。
"""

import zlib

_SOP = 0x7E
_MAX_N = 0xFFFF
_crc = zlib.crc32


_SMALL = 512        # 小于此值的块值得合并，摊薄每块 ~百纳秒的固定开销
_COALESCE = 1536    # 合并缓冲上限：与一个未合并的小块合计 < 2 KiB，仍在 4 KiB 预算内


class _Cursor(object):
    """按块顺序读取字节的只读游标。

    大块直接零拷贝引用；连续的小块临时合并进一个大小有界的缓冲，再作为一个
    块消费，避免逐块调用开销把吞吐拖到 8 MB/s 以下。合并缓冲上限使额外常驻
    远低于 4 KiB，且只在遇到小块时才分配。
    """

    __slots__ = ("_it", "_mv", "_pos", "_n", "_pending")

    def __init__(self, chunks):
        self._it = iter(chunks)
        self._mv = memoryview(b"")
        self._pos = 0
        self._n = 0
        self._pending = None

    def _use(self, data):
        mv = memoryview(data)
        self._mv = mv
        self._pos = 0
        self._n = len(mv)

    def _advance(self):
        """取下一个非空块；返回 False 表示流已结束。"""
        # 先释放上一块的视图，避免旧合并缓冲与新缓冲同时常驻。
        self._mv = memoryview(b"")
        pend = self._pending
        if pend is not None:
            self._pending = None
            self._use(pend)
            return True
        it = self._it
        while True:
            try:
                chunk = next(it)
            except StopIteration:
                self._it = ()
                return False
            if not len(chunk):
                continue
            if len(chunk) >= _SMALL:
                self._use(chunk)
                return True
            # 小块：把后续小块拼进有界缓冲，遇到大块则挂起下次再用。
            buf = bytearray(chunk)
            while len(buf) < _COALESCE:
                try:
                    c = next(it)
                except StopIteration:
                    break
                if not len(c):
                    continue
                if len(c) >= _SMALL:
                    self._pending = c
                    break
                buf += c
            self._use(buf)
            return True

    def byte(self):
        """读一个字节；流结束返回 -1。"""
        p = self._pos
        if p < self._n:
            self._pos = p + 1
            return self._mv[p]
        if not self._advance():
            return -1
        self._pos = 1
        return self._mv[0]

    def take(self, k):
        """取至多 k 个连续字节（零拷贝视图）；流结束返回 None。

        有数据时保证返回至少 1 字节。
        """
        p = self._pos
        if p >= self._n and not self._advance():
            return None
        p = self._pos
        e = p + k
        n = self._n
        if e > n:
            e = n
        self._pos = e
        return self._mv[p:e]


def decode_frames(chunks):
    """见模块说明。"""
    cur = _Cursor(chunks)
    byte = cur.byte
    take = cur.take

    count = 0
    tags = [0, 0, 0, 0]
    total = 0
    last_len = 0
    digest = 0
    head = bytearray(4)     # 复用帧头缓冲；只有 tag + 至多 3 个 varint 字节

    while True:
        sop = byte()
        if sop < 0:
            break
        if sop != _SOP:
            raise ValueError("bad SOP byte: 0x%02x" % sop)

        tag = byte()
        if tag < 0:
            raise ValueError("truncated frame header")
        if tag > 3:
            raise ValueError("bad tag: %d" % tag)

        # 帧头：tag + varint，最多 4 字节，放进固定小缓冲一起 CRC。
        head[0] = tag
        hlen = 1
        length = 0
        shift = 0
        nb = 0
        while True:
            v = byte()
            if v < 0:
                raise ValueError("truncated length varint")
            nb += 1
            if nb > 3:
                raise ValueError("length varint too long")
            head[hlen] = v
            hlen += 1
            length |= (v & 0x7F) << shift
            shift += 7
            if not (v & 0x80):
                if nb > 1 and (v & 0x7F) == 0:
                    raise ValueError("non-canonical length varint")
                break
        if length > _MAX_N:
            raise ValueError("payload length out of range: %d" % length)

        crc = _crc(head[:hlen], 0)

        # payload 逐块增量 CRC，同时累积总长度与总 digest。
        remaining = length
        while remaining > 0:
            seg = take(remaining)
            if seg is None:
                raise ValueError("truncated payload")
            remaining -= len(seg)
            crc = _crc(seg, crc)
            digest = _crc(seg, digest)
            seg = None      # 尽早释放视图，下一块合并时才不会与新缓冲同时常驻

        lo = byte()
        if lo < 0:
            raise ValueError("truncated checksum")
        hi = byte()
        if hi < 0:
            raise ValueError("truncated checksum")

        if (crc & 0xFFFF) != (lo | (hi << 8)):
            raise ValueError("checksum mismatch")

        count += 1
        tags[tag] += 1
        total += length
        last_len = length

    return {
        "count": count,
        "tags": tags,
        "bytes": total,
        "last_len": last_len,
        "digest": digest,
    }
