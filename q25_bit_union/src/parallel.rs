//! 多线程并发合并。
//!
//! 分片策略：把输入块按序号均分给若干个工作线程，每个线程在自己私有的
//! [`BitUnion`] 上处理分片（线程间没有共享可写状态，因此不存在数据竞争）；
//! 所有分片完成后，在当前线程上按固定顺序做字级 OR 归并。
//!
//! OR 满足交换律与结合律，且统计只取决于最终位图、与送达顺序无关，所以无论
//! 线程数取多少（含 1），结果都与单线程逐条 [`BitUnion::or_block`] 完全一致。
//!
//! 仅使用标准库（[`std::thread::scope`]），不引入任何第三方依赖。

use std::thread;

use crate::{validate_block_public, BitUnion, Error};

/// 一块待合并的位图输入，字段含义同 [`BitUnion::or_block`]。
#[derive(Debug, Clone, Copy)]
pub struct Block<'a> {
    pub bitoff: u64,
    pub bits: &'a [u8],
    pub nbits: u64,
}

impl<'a> Block<'a> {
    pub fn new(bitoff: u64, bits: &'a [u8], nbits: u64) -> Self {
        Self {
            bitoff,
            bits,
            nbits,
        }
    }
}

/// 用 `threads` 个工作线程并发合并 `blocks`，返回填好的累加器。
///
/// * 所有块先在当前线程统一校验：任一非法都原样返回对应的 [`Error`]，
///   且不启动任何工作线程，错误类型与线程数无关。
/// * `threads == 1`、块数为 0 或线程数多于块数时，自动收敛为不建多余线程。
/// * 归并顺序固定（分片 0、1、…），结果确定且与单线程逐条合并一致。
pub fn build(extent_bits: u64, blocks: &[Block<'_>], threads: usize) -> Result<BitUnion, Error> {
    // 先建一次以校验 extent（非法时返回 BadExtent）。
    let mut root = BitUnion::new(extent_bits)?;

    // 全部输入先校验，保证错误确定、且不会有线程拿到半合法输入。
    for b in blocks {
        validate_block_public(extent_bits, b.bitoff, b.bits, b.nbits)?;
    }

    if blocks.is_empty() || threads <= 1 {
        for b in blocks {
            root.or_block(b.bitoff, b.bits, b.nbits)?;
        }
        return Ok(root);
    }

    let workers = threads.min(blocks.len());
    let chunk = (blocks.len() + workers - 1) / workers;

    let partials: Vec<BitUnion> = thread::scope(|scope| {
        let handles: Vec<_> = blocks
            .chunks(chunk)
            .map(|part| {
                scope.spawn(move || {
                    let mut acc = BitUnion::new(extent_bits).expect("extent already validated");
                    for b in part {
                        // 块已统一校验，这里不可能失败。
                        acc.or_block(b.bitoff, b.bits, b.nbits)
                            .expect("block already validated");
                    }
                    acc
                })
            })
            .collect();
        handles
            .into_iter()
            .map(|h| h.join().expect("worker thread panicked"))
            .collect()
    });

    for acc in &partials {
        root.merge(acc)?;
    }
    Ok(root)
}
