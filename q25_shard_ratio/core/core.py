# -*- coding: utf-8 -*-
"""分片比率归约入口。

分片约定
--------
* shards 是 (offset, payload) 的序列，offset 是 payload 首字节在整段数据里的字节偏移。
* payload 由等长记录首尾相接组成，每条记录 6 字节、小端::

      key:u16 | num:u16 | den:u16

* offset 与 payload 长度都必须是 6 的倍数；payload 长度必须大于 0。
* offset + payload 长度不得超过 span，span 必须是 6 的倍数且大于 0。
* 各分片区间的并集必须恰好铺满 [0, span)，不留空隙、不越界。
* 除整段重传外不允许存在交叠：与已铺开区间重叠的分片，其区间必须与上一个分片
  完全相同、内容必须逐字节相同，且只计一次。
* 到达顺序任意，结果不得依赖到达顺序。

归约口径
--------
每条记录贡献一次 num 与 den；对每个 key 分别累加得到 (num, den)，
全局为所有记录 num 之和与 den 之和。比率是全局 num 除以全局 den。

约束
----
* 以上任一条被破坏（空隙、越界、长度非法、对齐非法、重叠内容冲突、整段重传
  之外的交叠），调用必须抛 ValueError，且不返回部分结果；调用方随后仍可继续使用。
* 全局 den 为 0 时必须抛 ValueError；某个 key 的 den 之和为 0 时该 key 不出现在输出中。
* 计数一律用精确整数，不得退化为浮点。

返回 dict
--------
span    : 整段字节数
records : 铺满一次后记录总条数
num     : 全局 num 之和
den     : 全局 den 之和
ratio   : 全局 num / den（按精确整数相除得到的浮点值）
keys    : 按 key 升序的列表，每项 [key, num, den]，只含 den 之和大于 0 的 key

实现说明
--------
不把分片重组为整段缓冲（那样峰值常驻随 span 线性增长），而是把分片排序后做
区间合并：额外常驻只与分片个数有关，与整段字节数无关。所有计数用精确整数，
排序保证结果不依赖到达顺序，浮点除法在全部累加完成后只做一次。
"""

_ALIGN = 6


def reduce_ratio(shards, span):
    """见模块说明。"""
    # ---- span 本身的合法性 ------------------------------------------------
    if not isinstance(span, int) or isinstance(span, bool) or span <= 0 \
            or span % _ALIGN != 0:
        raise ValueError("invalid span: %r" % (span,))

    # 物化成列表：不修改调用方的序列；排序在这个副本上原地进行。
    pieces = list(shards)

    # ---- 逐分片校验，任何畸形都不允许进入后续处理 --------------------------
    for item in pieces:
        try:
            off, payload = item
        except (TypeError, ValueError):
            raise ValueError("invalid shard entry: %r" % (item,))
        if not isinstance(off, int) or isinstance(off, bool) or off < 0 \
                or off % _ALIGN != 0:
            raise ValueError("invalid shard offset: %r" % (off,))
        length = len(payload)
        if length <= 0 or length % _ALIGN != 0:
            raise ValueError("invalid shard payload length: %d" % length)
        if off + length > span:
            raise ValueError(
                "shard exceeds span: off=%d len=%d span=%d" % (off, length, span))

    # 按 (offset, payload) 排序：同偏移的重传分片自然相邻，且整个归约结果
    # 与到达顺序无关。元组比较在 C 层完成，不额外建立 key 数组。
    pieces.sort()

    # ---- 区间合并 + 去重 + 累加 -------------------------------------------
    # per-key 累加表：key -> [num_sum, den_sum]
    per_key = {}
    total_num = 0
    total_den = 0
    covered = 0          # 已确认铺满（去重后）的字节数
    cursor = 0           # 下一个分片必须从该偏移开始才无缝
    prev_off = -1
    prev_end = -1
    prev_payload = None

    for off, payload in pieces:
        end = off + len(payload)
        if off == prev_off:
            # 同偏移只允许整段重传：区间与内容必须逐字节相同。
            if end != prev_end or payload != prev_payload:
                raise ValueError(
                    "conflicting shard at offset %d" % off)
            continue  # 重传分片只计一次
        if off < cursor:
            # 与已铺开区间发生了非完全重叠。
            raise ValueError("overlapping shards at offset %d" % off)
        if off > cursor:
            # 区间之间留有空隙，无法铺满 [0, span)。
            raise ValueError("gap before offset %d" % off)

        # 全新的无缝区间：逐条记录累加。纯整数运算，不做任何切片分配。
        bucket = None
        i = 0
        plen = len(payload)
        while i < plen:
            key = payload[i] | (payload[i + 1] << 8)
            num = payload[i + 2] | (payload[i + 3] << 8)
            den = payload[i + 4] | (payload[i + 5] << 8)
            total_num += num
            total_den += den
            bucket = per_key.get(key)
            if bucket is None:
                per_key[key] = [num, den]
            else:
                bucket[0] += num
                bucket[1] += den
            i += _ALIGN

        covered += plen
        cursor = end
        prev_off = off
        prev_end = end
        prev_payload = payload

    if cursor != span:
        # 空分片序列、或整体没铺满，都落到这里。
        raise ValueError("shards do not cover [0, span): %d != %d" % (cursor, span))

    if total_den == 0:
        raise ValueError("global denominator is zero")

    keys_out = [[k, v[0], v[1]] for k, v in sorted(per_key.items()) if v[1] > 0]

    return {
        "span": span,
        "records": covered // _ALIGN,
        "num": total_num,
        "den": total_den,
        "ratio": total_num / total_den,
        "keys": keys_out,
    }
