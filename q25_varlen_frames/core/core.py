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
"""


def decode_frames(chunks):
    """见模块说明。"""
    raise NotImplementedError
