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
//! 实现要点
//! --------
//! * 位图按 `u64` 字存放，仅在 [`BitUnion::new`] 时一次性分配；热路径
//!   （[`BitUnion::or_block`]）只在栈上使用定长临时变量，不产生任何堆分配。
//!   除位图本身（`snapshot` 要求保留整条并集，属调用方必需状态）外没有任何
//!   常驻辅助结构，附加工作集是常数级（若干个字），8 KB / 32 KB 两档内存预算
//!   下运行的都是同一份字级合并代码，不存在“为省时间另建一份全尺寸索引”的路径。
//! * 合并按字进行：非字节对齐、跨字、被拆在字中间的块统一由
//!   [`read_block_word`] 用两次定宽读取与移位落到目的字上，内层没有逐位展开。
//! * 统计分两层维护：置位个数与首末置位下标在字被改动时增量更新（只算这一个
//!   字的 popcount 与首尾零）；连续段数依赖跨字左邻位，逐字增量会受后续块
//!   改变边界位的影响而算偏，因此改为在 [`BitUnion::stats`] 时按字扫描一遍
//!   （`w & !(w >> 1)` 一次 popcount 出字内段起点，再修正跨字边界），
//!   纯栈上标量、零分配。合并是按位 OR，天然满足交换律/结合律，因此送达
//!   顺序与拆分粒度都不影响结果。
//! * 所有入参校验先于任何状态修改；畸形块只返回 [`Error`]，已有位图与统计
//!   保持原样，进程不会 panic，也不会出现半写入。
//! * 并发合并见 [`parallel`] 模块：每个线程持有独立累加器处理输入分片，
//!   最后做字级 OR 合并；线程间没有共享可写状态，不存在数据竞争，结果与
//!   单线程逐条送入完全一致。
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

#![forbid(unsafe_code)]

pub mod parallel;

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
    extent_bits: u64,
    words: Vec<u64>,
    count: u64,
    /// 没有任何置位时为 `u64::MAX`，[`BitUnion::stats`] 时映射回 0。
    first_set: u64,
    last_set: u64,
}

/// 最大支持的整条掩码位数（1 << 26 = 64 Mbit，位图本体至多 8 MiB）。
pub const MAX_EXTENT_BITS: u64 = 1 << 26;

impl BitUnion {
    /// 新建一条 `extent_bits` 位的并集累加器。
    pub fn new(extent_bits: u64) -> Result<Self, Error> {
        if extent_bits == 0 || extent_bits > MAX_EXTENT_BITS {
            return Err(Error::BadExtent);
        }
        let nwords = ((extent_bits + 63) / 64) as usize;
        Ok(Self {
            extent_bits,
            words: vec![0u64; nwords],
            count: 0,
            first_set: u64::MAX,
            last_set: 0,
        })
    }

    /// 整条掩码的位数。
    pub fn extent_bits(&self) -> u64 {
        self.extent_bits
    }

    /// 送入一块从第 `bitoff` 位开始的掩码。
    pub fn or_block(&mut self, bitoff: u64, bits: &[u8], nbits: u64) -> Result<(), Error> {
        validate_block(self.extent_bits, bitoff, bits, nbits)?;

        let start_word = (bitoff / 64) as usize;
        // 块覆盖到的目的字区间（含两端）。逐目的字处理，每个目的字在整个块里
        // 只被合并一次；块前（负偏移）与块后（超尾）的位一律补 0。
        let end_word = ((bitoff + nbits - 1) / 64) as usize;

        for idx in start_word..=end_word {
            // 目的字 idx 的最低位是全局第 idx*64 位，对应块内位偏移
            // (idx*64 - bitoff)，首字为负、末字可能越过载荷尾，都由读取函数补 0。
            let block_bit_base = (idx as i64) * 64 - bitoff as i64;
            let chunk = read_block_word(bits, block_bit_base);

            let old = self.words[idx];
            let new = old | chunk;
            if new != old {
                self.apply_word(idx, old, new);
            }
        }
        Ok(())
    }

    /// 当前并集的置位个数。
    pub fn union_count(&self) -> u64 {
        self.count
    }

    /// 当前并集的统计结果。
    pub fn stats(&self) -> Stats {
        if self.count == 0 {
            Stats {
                count: 0,
                spans: 0,
                first_set: 0,
                last_set: 0,
            }
        } else {
            Stats {
                count: self.count,
                spans: self.compute_spans(),
                first_set: self.first_set,
                last_set: self.last_set,
            }
        }
    }

    /// 把当前并集写成低位在前的字节序列。
    pub fn snapshot(&self, out: &mut [u8]) -> Result<(), Error> {
        let need = (self.extent_bits / 8) + u64::from(self.extent_bits % 8 != 0);
        if out.len() as u64 != need {
            return Err(Error::BadExtent);
        }
        for (i, &w) in self.words.iter().enumerate() {
            let base = i * 8;
            let take = (need - base as u64).min(8) as usize;
            out[base..base + take].copy_from_slice(&w.to_le_bytes()[..take]);
        }
        Ok(())
    }

    /// 把另一条同尺寸累加器的并集并入自身。
    ///
    /// 字级 OR + 归并后一次全量重算统计。语义等价于把 `other` 收到的所有块
    /// 逐条 `or_block` 进 `self`，但不需要保留原始块；重算只在归并阶段发生
    /// （按字扫描一遍，复杂度 O(字数)），单块热路径仍是增量更新、零堆分配。
    ///
    /// 之所以这里不复用逐字增量：分片合并时同一目的字可能被多个分片的置位
    /// 影响，跨字边界的段连接状态在增量过程中反复变化，按字快照会算偏段数；
    /// 基于落盘后的最终位图重算保证与单线程逐条合并逐位一致。
    pub fn merge(&mut self, other: &Self) -> Result<(), Error> {
        if other.extent_bits != self.extent_bits || other.words.len() != self.words.len() {
            return Err(Error::BadExtent);
        }
        for (idx, &incoming) in other.words.iter().enumerate() {
            if incoming != 0 {
                self.words[idx] |= incoming;
            }
        }
        self.recompute_stats();
        Ok(())
    }

    /// 按最终位图从头扫描一遍，重算置位个数与首末置位下标（段数由
    /// [`BitUnion::compute_spans`] 在读取统计时按同一套逻辑现算）。
    /// 只在 [`BitUnion::merge`] 归并后调用；不分配堆内存。
    fn recompute_stats(&mut self) {
        let mut count = 0u64;
        let mut first_set = u64::MAX;
        let mut last_set = 0u64;

        for (idx, &w) in self.words.iter().enumerate() {
            count += w.count_ones() as u64;
            if w != 0 {
                let base = (idx as u64) * 64;
                if first_set == u64::MAX {
                    first_set = base + w.trailing_zeros() as u64;
                }
                last_set = base + 63 - w.leading_zeros() as u64;
            }
        }

        self.count = count;
        self.first_set = first_set;
        self.last_set = last_set;
    }

    /// 把第 `idx` 个字从 `old` 更新为 `new`（`new = old | 新增位`），
    /// 并增量修正置位个数、连续段数与首末置位下标。只触碰这一个字的统计。
    #[inline]
    fn apply_word(&mut self, idx: usize, old: u64, new: u64) {
        let added = new & !old;
        self.count += added.count_ones() as u64;

        if added != 0 {
            let base = (idx as u64) * 64;
            let lo = base + added.trailing_zeros() as u64;
            let hi = base + 63 - added.leading_zeros() as u64;
            if lo < self.first_set {
                self.first_set = lo;
            }
            if hi > self.last_set {
                self.last_set = hi;
            }
        }

        self.words[idx] = new;
    }

    /// 按当前位图从低到高扫描，统计连续置位段数。
    ///
    /// 段起点定义：位 i 为 1 且其右邻位 i-1 为 0。字内起点用
    /// `w & !(w >> 1)` 一次 popcount 得到；再单独处理 i=0 与左邻字最高位
    /// 的跨字边界。全程只读位图、只用栈上标量，不分配堆内存。
    fn compute_spans(&self) -> u64 {
        let mut spans = 0u64;
        let mut prev_top_set = false;
        for &w in &self.words {
            let mut starts = (w & !(w >> 1)).count_ones() as u64;
            if prev_top_set && w & 1 == 1 {
                starts -= 1; // 本字最低位与左字最高位同属一段，不是新起点
            }
            spans += starts;
            prev_top_set = (w >> 63) & 1 == 1;
        }
        spans
    }
}

/// 块级入参校验，所有规则都在任何状态修改之前执行。
fn validate_block(extent_bits: u64, bitoff: u64, bits: &[u8], nbits: u64) -> Result<(), Error> {
    if nbits == 0 {
        return Err(Error::BadBlock);
    }
    let need_bytes = ((nbits + 7) / 8) as usize;
    if bits.len() != need_bytes {
        return Err(Error::BadBlock);
    }
    // 最后一个字节里超出 nbits 的高位必须为 0。
    if nbits % 8 != 0 && (bits[bits.len() - 1] >> (nbits % 8)) != 0 {
        return Err(Error::BadTail);
    }
    match bitoff.checked_add(nbits) {
        Some(end) if end <= extent_bits => Ok(()),
        _ => Err(Error::OutOfRange),
    }
}

/// [`validate_block`] 的 crate 内可见入口，供并发模块在派线程前统一校验。
pub(crate) fn validate_block_public(
    extent_bits: u64,
    bitoff: u64,
    bits: &[u8],
    nbits: u64,
) -> Result<(), Error> {
    validate_block(extent_bits, bitoff, bits, nbits)
}

/// 取 `bits[start..start+8]` 组成小端 u64；超出切片长度的字节按 0 处理。
#[inline]
fn gather64(bits: &[u8], start: usize) -> u64 {
    if start >= bits.len() {
        return 0;
    }
    let mut tmp = [0u8; 8];
    let avail = (bits.len() - start).min(8);
    tmp[..avail].copy_from_slice(&bits[start..start + avail]);
    u64::from_le_bytes(tmp)
}

/// 读取块字节流中从第 `bitpos` 位起的 64 位，返回值第 k 位即块内第
/// `(bitpos + k)` 位（低位在前打包）。
///
/// `bitpos` 可为负（首目的字中位于块起点之前的部分）或越过载荷尾端，
/// 这些位置一律按 0 处理。内部只做两次定宽读取与移位，不逐位循环。
#[inline]
fn read_block_word(bits: &[u8], bitpos: i64) -> u64 {
    // 目标起始位所在的字节下标及其字内偏移；下标为负表示起始点落在块前的
    // 虚零区（首目的字：块从该字的中间某一位才开始）。
    let byte_index = bitpos.div_euclid(8);
    let sub = bitpos.rem_euclid(8) as u32;
    if byte_index < 0 {
        // 块内第 0 位要放到目的字的第 (-bitpos) 位上，因此把从字节 0 读到的
        // 载荷左移该量；目的字低 (-bitpos) 位天然保持 0。
        let shift = (-bitpos) as u32; // 1..=63（块至少覆盖到本字）
        gather64(bits, 0) << shift
    } else {
        let byte_index = byte_index as usize;
        // 语义：返回值第 k 位 = 块内第 (bitpos + k) 位。lo 的第 sub 位即目标
        // 第 0 位，故右移 sub 对齐；空出的高位由下一组 8 字节 hi 左移补入。
        let lo = gather64(bits, byte_index);
        if sub == 0 {
            lo
        } else {
            let hi = gather64(bits, byte_index + 8);
            (lo >> sub) | (hi << (64 - sub))
        }
    }
}
