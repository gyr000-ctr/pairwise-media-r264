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
"""


def reduce_ratio(shards, span):
    """见模块说明。"""
    raise NotImplementedError
