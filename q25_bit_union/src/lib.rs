//! 定长位图上的并集统计累加器。
//!
//! 数据形状
//! --------
//! 整条掩码是 `extent_bits` 个位，位下标 0 起；位 i 落在第 `i / 8` 个字节的
//! 第 `i % 8` 位上（低位在前）。
//!
//! 每个块以 `(bitoff, bits, nbits)` 送入：`bitoff` 是该块首位在整条掩码里的位下标，
//! 不要求按字节对齐；`bits` 是按低位在前打包的字节；`nbits` 是该块的位数。
//!
//! 约束
//! ----
//! * `new`：`extent_bits` 必须大于 0 且不超过 1 << 26，否则返回 `Err`。
//! * `or_block`：`nbits` 必须大于 0；`bits.len()` 必须恰好等于 `(nbits + 7) / 8`；
//!   最后一个字节里超出 `nbits` 的高位必须为 0；`bitoff + nbits` 不得超过
//!   `extent_bits`。任一不满足返回 `Err`，且累加器状态与统计值都不得变化。
//! * 合并按位取并：任一位只要在某个块里为 1，结果该位即为 1。块的送达顺序与
//!   拆分粒度都不得影响结果。
//! * `stats` 返回累计的置位个数、连续置位段数（相邻两位都为 1 属同一段）以及
//!   首个与末个置位的下标；一个位都没置上时 `count`、`spans`、`first_set`、
//!   `last_set` 全为 0。
//! * `snapshot`：`out.len()` 必须恰好等于 `(extent_bits + 7) / 8`，否则返回 `Err`；
//!   写出按低位在前打包的当前并集。
//! * 热路径（`or_block`）不得分配堆内存。

/// 并集统计结果。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Stats {
    pub count: u64,
    pub spans: u64,
    pub first_set: u64,
    pub last_set: u64,
}

/// 参数或块内容不自洽。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    BadExtent,
    BadBlock,
    BadTail,
    OutOfRange,
}

/// 定长位图上的并集累加器。
#[derive(Debug, Clone)]
pub struct BitUnion {
    _unit: (),
}

impl BitUnion {
    /// 新建一条 `extent_bits` 位的并集累加器。
    pub fn new(extent_bits: u64) -> Result<Self, Error> {
        todo!()
    }

    /// 整条掩码的位数。
    pub fn extent_bits(&self) -> u64 {
        todo!()
    }

    /// 送入一块从第 `bitoff` 位开始的掩码。
    pub fn or_block(&mut self, bitoff: u64, bits: &[u8], nbits: u64) -> Result<(), Error> {
        todo!()
    }

    /// 当前并集的置位个数。
    pub fn union_count(&self) -> u64 {
        todo!()
    }

    /// 当前并集的统计结果。
    pub fn stats(&self) -> Stats {
        todo!()
    }

    /// 把当前并集写成低位在前的字节序列。
    pub fn snapshot(&self, out: &mut [u8]) -> Result<(), Error> {
        todo!()
    }
}
