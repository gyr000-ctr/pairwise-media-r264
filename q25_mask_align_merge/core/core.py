# -*- coding: utf-8 -*-
"""按位对齐的掩码合并入口。

块约定
------
* blocks 是 (bitoff, payload, nbits) 的序列。bitoff 是该块首个位在整条掩码里的位下标
  （0 起，不要求按字节对齐）；payload 是位序列按低位在前打包的字节；
  nbits 是该块的位数。
* payload 长度必须恰好是 (nbits + 7) // 8；最后一个字节里超出 nbits 的高位必须为 0。
* nbits 必须大于 0；bitoff + nbits 不得超过整条掩码的位数。
* 到达顺序任意，同一组块的不同到达顺序结果必须相同。

合并口径
--------
整条掩码按位取并：任一位只要在某个块里为 1，合并结果该位即为 1；
块的拆分粒度不影响结果（把一块在任意位处拆成相邻两块再送，结果必须相同）。

行约定
------
rows 是各行的位数（每项为正整数），按顺序铺满整条掩码，合计即整条掩码的位数。

约束
----
* 以上任一条被破坏（nbits 为 0、payload 长度不符、尾位非 0、越界、rows 为空或含非正项），
  调用必须抛 ValueError，且不返回部分结果；调用方随后仍可继续使用。

返回 dict
--------
extent : 整条掩码的位数
bits   : 长度 (extent + 7) // 8 的字节串，按低位在前打包的合并结果
count  : 置位个数
spans  : 最长连续置位段的数量（相邻两位都为 1 视为同一段）
rows   : 与入参 rows 一一对应的列表，每项是该行范围内的置位个数

实现
----
合并只维护一条 ``extent`` 位的字节缓冲（``(extent + 7) // 8`` 字节），每个块原地
按位或进去，逐块只触碰该块覆盖的字节；错位重打包与或运算都以固定大小（``_CHUNK``
字节）的切片大整数分段完成，因此额外常驻是输出缓冲本身加一份常数级临时量，不随
块大小或块数量增长。统计（置位个数、连续段数、逐行置位个数）在合并结束后同样按
``_CHUNK`` 分段单遍扫描得出。全程不使用模块级可变状态，任意到达顺序与任意拆分方式
都得到同一结果，多线程并发调用互不影响。
"""

__all__ = ["merge_masks"]

# 每字节的置位个数与“段起点”个数。段起点 = 该位为 1 且其低一位为 0；字节内部
# 第 0 位总被记为起点，跨字节与前一字节最高位相邻的情形在扫描时再修正。
_POPCOUNT = tuple(i.bit_count() for i in range(256))
_SPAN_STARTS = tuple((i & ~(i << 1) & 0xFF).bit_count() for i in range(256))


def _valid_rows(rows):
    """校验行宽并返回其和；任何不自洽都抛 ValueError。"""
    if isinstance(rows, (list, tuple)):
        seq = rows
    else:
        try:
            seq = list(rows)
        except TypeError:
            raise ValueError("rows must be a sequence of positive integers")
    if not seq:
        raise ValueError("rows must not be empty")
    extent = 0
    for width in seq:
        if not isinstance(width, int) or width <= 0:
            raise ValueError("row widths must be positive integers")
        extent += width
    return seq, extent


def _payload_view(payload):
    """取 payload 的单字节只读视图；非字节类输入抛 ValueError。"""
    if type(payload) is bytes:
        return payload
    try:
        view = memoryview(payload)
    except TypeError:
        raise ValueError("payload must be bytes-like")
    if view.ndim != 1 or view.format != "B" or view.itemsize != 1:
        try:
            view = view.cast("B")
        except (TypeError, ValueError):
            raise ValueError("payload must be a contiguous byte buffer")
    return view


_CHUNK = 256


def _merge_block(buf, bitoff, payload, nbits):
    """把一块按任意位偏移原地或进 buf。位下标 0 在首字节最低位。

    错位与或合成都以切片大整数完成，并每 _CHUNK 字节推进一段：任意时刻临时对象
    都与 _CHUNK 同阶，不随块大小增长，峰值常驻只有输出缓冲本身加固定开销。
    """
    pos = bitoff >> 3
    shift = bitoff & 7
    # 末字节之外的高位在调用方已校验为 0；覆盖到的字节数由 nbits 推出。
    nb = (nbits + shift + 7) >> 3
    total = len(buf)
    i = 0
    while i < nb and pos + i < total:
        j = min(i + _CHUNK, nb, total - pos)
        if shift:
            # 取载荷区间 [i-1, j) 共 j-i+1 字节，左移 shift 位后从字节 i 起取出
            # 连续的 j-i 字节——整块错位即逐段错位，段与段在字节边界无缝相接。
            lo = i - 1 if i else 0
            word = int.from_bytes(payload[lo:j], "little") << shift
            if i == 0:
                src = word                            # 首段没有前序字节
            else:
                src = (word >> ((i - lo) << 3))
            src = src & ((1 << ((j - i) << 3)) - 1)
        else:
            src = int.from_bytes(payload[i:j], "little")
        buf[pos + i:pos + j] = (
            int.from_bytes(buf[pos + i:pos + j], "little") | src
        ).to_bytes(j - i, "little")
        i = j


def _count_and_spans(buf):
    """单遍扫描字节缓冲，返回置位个数与连续置位段数。"""
    count = 0
    spans = 0
    prev = 0
    for byte in buf:
        count += _POPCOUNT[byte]
        spans += _SPAN_STARTS[byte]
        if prev & 0x80 and byte & 1:
            spans -= 1            # 前一字节最高位与本字节最低位同属一段
        prev = byte
    return count, spans


def _row_counts(buf, rows):
    """按行宽逐行统计置位个数。

    逐 _CHUNK 字节累加，行进/出边界那一段用位掩码裁掉行外部分：任何时刻只用
    _CHUNK 量级的大整数，即使单行宽达数百万位也不会一次构造整行。
    """
    out = []
    view = memoryview(buf)
    pos = 0
    total = len(buf)
    for width in rows:
        end = pos + width
        b0 = pos >> 3
        b1 = (end + 7) >> 3
        acc = 0
        cur = b0
        while cur < b1:
            ov = min(cur + _CHUNK, b1, total)
            lo = (pos & 7) if cur == b0 else 0
            keep = min(end - (cur << 3), (ov - cur) << 3) - lo
            word = int.from_bytes(view[cur:ov], "little") >> lo
            if keep < ((ov - cur) << 3) - lo:
                word &= (1 << keep) - 1
            acc += word.bit_count()
            cur = ov
        out.append(acc)
        pos = end
    return out


def merge_masks(blocks, rows):
    """见模块说明。"""
    widths, extent = _valid_rows(rows)
    buf = bytearray((extent + 7) >> 3)
    try:
        stream = iter(blocks)
    except TypeError:
        raise ValueError("blocks must be an iterable of blocks")

    for item in stream:
        try:
            bitoff, payload, nbits = item
        except (TypeError, ValueError):
            raise ValueError("block must be a (bitoff, payload, nbits) triple")
        if not isinstance(bitoff, int) or not isinstance(nbits, int):
            raise ValueError("bitoff and nbits must be integers")
        if nbits <= 0:
            raise ValueError("nbits must be positive")
        if bitoff < 0:
            raise ValueError("bitoff must be non-negative")
        if bitoff + nbits > extent:
            raise ValueError("block exceeds the mask extent")
        view = _payload_view(payload)
        if len(view) != (nbits + 7) >> 3:
            raise ValueError("payload length does not match nbits")
        tail = nbits & 7
        if tail and view[-1] & (0xFF << tail) & 0xFF:
            raise ValueError("payload has nonzero bits past nbits")
        _merge_block(buf, bitoff, view, nbits)

    count, spans = _count_and_spans(buf)
    return {
        "extent": extent,
        "bits": bytes(buf),
        "count": count,
        "spans": spans,
        "rows": _row_counts(buf, widths),
    }
