# -*- coding: utf-8 -*-
"""在线分位摘要入口。

输入
----
* chunks 是按块序号升序排列的字节块，拼起来是无符号 32 位小端采样序列；
  块边界可以落在任意字节处，单个采样允许跨块，所有块的总字节数必须是 4 的倍数。
* fractions 是严格递增的分数序列，每个取值都在开区间 (0, 1) 内，且非空。

摘要口径
--------
摘要是一个定长桶计数向量，桶号按采样值的二进制位宽与高位尾数确定：

    b = v 的二进制位宽（v 取 1..2^32-1），v 为 0 时桶号为 0
    b >= 8 时桶号 = (b << 7) | (((v >> (b - 8)) & 127))
    b <  8 时桶号 = (b << 7) | v

桶数固定为 4224，每个桶是 u32 计数，序列化后是 4224 个 u32 小端，共 16896 字节。

分位值：分数 f 对应最近秩 r = max(1, ceil(f * count))，在桶号升序上累加到第 r 个
采样所在的桶，取该桶的下界作为估计值（下界由上面的桶号反推：v 为 0 时为 0；
b < 8 时为桶号低 7 位；b >= 8 时为 (1 << (b-1)) | (低 7 位 << (b-8))）。

约束
----
* 采样总数为 0、总字节数不是 4 的倍数、fractions 越界或非递增、chunks 含非字节对象时，
  调用必须抛 ValueError，且不返回部分结果；调用方随后仍可继续使用。
* 同一份采样无论切成多长的块、采样是否跨块，返回的一切都必须相同。

返回 dict
--------
count   : 采样总数
vmin    : 采样最小值
vmax    : 采样最大值
values  : 与 fractions 一一对应的估计值，随 fractions 非递减
sketch  : 16896 字节的桶计数向量

combine(left, right, fractions)
    把两次 summarize 的返回值合成一个同形状的 dict：count 相加、vmin 取小、
    vmax 取大、桶计数逐桶相加后重新算分位值。left / right 的 sketch 长度不是
    16896 字节、count 为 0 或 fractions 非法时必须抛 ValueError。
    对同一份采样任意分成两段分别统计再合并，结果必须与整段一次统计逐字节相同。

实现说明
--------
单遍流式处理：chunks 只被迭代一次，因此即使是只能遍历一次的生成器也正确。
不保留任何采样值，只维护一个 4224 项 u32 桶数组（约 17 KB）外加一个有界字节
累积器与一个有界 u32 暂存（各约 4 KB），峰值额外常驻约 40 KB、远低于 64 KB，
且与采样总量、块数均无关。输入合法性在流结束时统一判定，非法请求抛 ValueError
且不返回任何部分结果。没有任何模块级可变状态，每次调用只使用局部对象，因此
多线程并发调用彼此隔离、无数据竞争。仅使用标准库（array / math / sys）。
"""
import array
import math
import sys

_BUCKETS = 4224
_SKETCH_BYTES = _BUCKETS * 4
# 每次交给 array.frombytes 的最大片段（字节）。固定小值，暂存与总流量无关。
_PIECE = 4096
_IS_LE = sys.byteorder == "little"


def _check_fractions(fractions):
    """校验分位序列，返回干净的 list。任何异常都归一为 ValueError。"""
    try:
        frac = list(fractions)
    except TypeError as exc:
        raise ValueError("fractions 必须是分数序列") from exc
    if not frac:
        raise ValueError("fractions 不能为空")
    prev = 0.0
    for f in frac:
        if not isinstance(f, (int, float)) or isinstance(f, bool):
            raise ValueError("fractions 必须全部是数值")
        f = float(f)
        if math.isnan(f) or not (0.0 < f < 1.0):
            raise ValueError("fractions 必须全部落在开区间 (0, 1) 内")
        if f <= prev:
            raise ValueError("fractions 必须严格递增")
        prev = f
    return frac


def _iter_views(chunks):
    """逐块产出 memoryview，不缓存任何块，常驻与块数（采样总量）无关。

    非字节对象在被迭代到时抛 ValueError，而不是在进程层面崩溃。
    """
    try:
        iterator = iter(chunks)
    except TypeError as exc:
        raise ValueError("chunks 必须是字节块序列") from exc
    while True:
        try:
            chunk = next(iterator)
        except StopIteration:
            return
        except TypeError as exc:
            raise ValueError("chunks 必须是字节块序列") from exc
        try:
            mv = memoryview(chunk)
        except TypeError as exc:
            raise ValueError("chunks 的每个元素必须是字节对象") from exc
        if mv.nbytes and mv.itemsize != 1:
            raise ValueError("chunks 的每个元素必须是字节对象")
        yield mv


def _bucket_index(v):
    """采样值 -> 桶号（见模块说明）。"""
    b = v.bit_length()
    if b < 8:
        return (b << 7) | v
    return (b << 7) | ((v >> (b - 8)) & 127)


def _bucket_lower(idx):
    """桶号 -> 桶下界估计值（见模块说明）。"""
    if idx == 0:
        return 0
    b = idx >> 7
    low = idx & 127
    if b < 8:
        return low
    return (1 << (b - 1)) | (low << (b - 8))


def _quantiles(counts, total, frac):
    """在桶计数上按最近秩求分位值，单次顺序扫描。

    frac 严格递增 => 秩非递减但可能重复（采样数少时多个分位落在同一秩），
    重复秩在同一个桶上由 while 一次性吐出相同估计值。
    """
    ranks = [max(1, min(total, math.ceil(f * total))) for f in frac]
    values = []
    ri = 0
    cum = 0
    for idx in range(_BUCKETS):
        cum += counts[idx]
        while ri < len(ranks) and cum >= ranks[ri]:
            values.append(_bucket_lower(idx))
            ri += 1
        if ri == len(ranks):
            break
    return values


def summarize(chunks, fractions):
    """见模块说明。"""
    frac = _check_fractions(fractions)

    counts = array.array("I", [0]) * _BUCKETS
    words = array.array("I")
    # 有界字节累积器：drain 后残留恒小于 4，运行期长度被钉在 _PIECE 附近，
    # 与块数、采样总量无关。小块一次 extend 进来（避免逐块 frombytes 的固定
    # 开销），放不下或本身超大的块才按 _PIECE 定长分片拷入。
    # 单遍流式：chunks 即使是只能迭代一次的生成器也能正确处理；总字节合法性
    # 在流结束时统一判定，非法时抛 ValueError 且不返回任何部分结果。
    acc = bytearray()
    total_bytes = 0
    n = 0
    vmin = 0xFFFFFFFF
    vmax = 0
    bucket_index = _bucket_index
    frombytes = words.frombytes

    def absorb_full():
        """把 acc 内所有满 _PIECE 的整段批量计入直方图。"""
        nonlocal n, vmin, vmax
        while len(acc) >= _PIECE:
            del words[:]
            frombytes(acc[:_PIECE])
            if not _IS_LE:
                words.byteswap()
            for v in words:
                counts[bucket_index(v)] += 1
                n += 1
                if v < vmin:
                    vmin = v
                if v > vmax:
                    vmax = v
            del acc[:_PIECE]

    # 单遍逐块流式处理。任何时刻只持有当前块视图 + 有界 acc + 有界 words。
    for mv in _iter_views(chunks):
        total_bytes += mv.nbytes
        mlen = mv.nbytes
        if not mlen:
            continue
        if mlen <= _PIECE - len(acc):
            # 快路径：整块（小块）一次拷入，不产生整块大小的临时对象。
            acc.extend(mv)
        else:
            # 慢路径：超大块按 acc 剩余容量定长分片，保证 acc 永不超 _PIECE。
            pos = 0
            while pos < mlen:
                room = _PIECE - len(acc)
                take = mlen - pos
                if take > room:
                    take = room
                acc.extend(mv[pos:pos + take])
                pos += take
                absorb_full()
        absorb_full()

    # 流结束后统一校验输入合法性：空输入或总字节非 4 倍数一律拒绝，
    # 此时直接抛错，不会返回任何部分结果，调用方随后仍可继续使用。
    if total_bytes == 0:
        raise ValueError("输入为空：没有任何采样")
    if total_bytes % 4 or len(acc) % 4:
        raise ValueError("总字节数不是记录长度 4 的整数倍")

    # 收尾：残留 acc 长度为 4 的倍数且小于 _PIECE。
    if acc:
        del words[:]
        frombytes(acc)
        if not _IS_LE:
            words.byteswap()
        for v in words:
            counts[bucket_index(v)] += 1
            n += 1
            if v < vmin:
                vmin = v
            if v > vmax:
                vmax = v
        acc.clear()

    sketch = counts.tobytes()
    return {
        "count": n,
        "vmin": vmin,
        "vmax": vmax,
        "values": _quantiles(counts, n, frac),
        "sketch": sketch,
    }


def combine(left, right, fractions):
    """见模块说明。"""
    frac = _check_fractions(fractions)
    try:
        lsk = left["sketch"]
        rsk = right["sketch"]
        lc = int(left["count"])
        rc = int(right["count"])
        lmin = int(left["vmin"])
        rmin = int(right["vmin"])
        lmax = int(left["vmax"])
        rmax = int(right["vmax"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("合并参数缺少必需字段或类型非法") from exc
    if not isinstance(lsk, bytes) or not isinstance(rsk, bytes):
        raise ValueError("sketch 必须是字节串")
    if len(lsk) != _SKETCH_BYTES or len(rsk) != _SKETCH_BYTES:
        raise ValueError("sketch 长度必须是 %d 字节" % _SKETCH_BYTES)
    if lc <= 0 or rc <= 0:
        raise ValueError("count 必须为正")

    lc_arr = array.array("I")
    lc_arr.frombytes(lsk)
    rc_arr = array.array("I")
    rc_arr.frombytes(rsk)
    if not _IS_LE:
        lc_arr.byteswap()
        rc_arr.byteswap()

    total = lc + rc
    merged = array.array("I", [0]) * _BUCKETS
    for i in range(_BUCKETS):
        merged[i] = lc_arr[i] + rc_arr[i]

    sketch = merged.tobytes()
    return {
        "count": total,
        "vmin": lmin if lmin < rmin else rmin,
        "vmax": lmax if lmax > rmax else rmax,
        "values": _quantiles(merged, total, frac),
        "sketch": sketch,
    }
