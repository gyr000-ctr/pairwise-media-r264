//! 并发验收：多线程合并与单线程逐条结果完全一致，且无数据竞争。
//!
//! 用 `--test-threads` 不影响本测试内部的线程数；建议以 release 模式运行。
use q25_bit_union::parallel::{build, Block};
use q25_bit_union::BitUnion;

fn lcg(state: &mut u64) -> u64 {
    *state = state
        .wrapping_mul(6364136223846793005)
        .wrapping_add(1442695040888963407);
    *state >> 33
}

fn make_blocks(n: usize, extent: u64, seed: u64) -> Vec<(u64, Vec<u8>, u64)> {
    let mut s = seed;
    let mut out = Vec::with_capacity(n);
    for _ in 0..n {
        let nbits = 32 + lcg(&mut s) % 96;
        let off = lcg(&mut s) % (extent - nbits + 1);
        let nb = ((nbits + 7) / 8) as usize;
        let mut bits = vec![0u8; nb];
        for b in bits.iter_mut() {
            *b = (lcg(&mut s) & 0xff) as u8;
        }
        let tail = (nbits & 7) as u32;
        if tail != 0 {
            let last = bits.len() - 1;
            bits[last] &= (1u8 << tail) - 1;
        }
        if bits.iter().all(|&x| x == 0) {
            bits[0] |= 1;
        }
        out.push((off, bits, nbits));
    }
    out
}

fn reference(extent: u64, blocks: &[(u64, Vec<u8>, u64)]) -> (q25_bit_union::Stats, Vec<u8>) {
    let mut acc = BitUnion::new(extent).unwrap();
    for (off, bits, nbits) in blocks {
        acc.or_block(*off, bits, *nbits).unwrap();
    }
    let mut buf = vec![0u8; (extent / 8) as usize];
    acc.snapshot(&mut buf).unwrap();
    (acc.stats(), buf)
}

#[test]
fn eight_threads_match_single_thread() {
    let extent = 1u64 << 20;
    let blocks = make_blocks(5000, extent, 9001);
    let (want_stats, want_buf) = reference(extent, &blocks);

    for threads in [1usize, 2, 3, 8] {
        let view: Vec<Block<'_>> = blocks
            .iter()
            .map(|(off, bits, nbits)| Block::new(*off, bits, *nbits))
            .collect();
        let acc = build(extent, &view, threads).unwrap();
        assert_eq!(acc.stats(), want_stats, "threads={threads} stats differ");
        let mut buf = vec![0u8; want_buf.len()];
        acc.snapshot(&mut buf).unwrap();
        assert_eq!(buf, want_buf, "threads={threads} snapshot differ");
    }
}

#[test]
fn sharded_chunks_and_irregular_offsets_agree() {
    // 块数不能被 8 整除，制造不均分片；同时覆盖极端偏移。
    let extent = 4096u64;
    let raw = make_blocks(13, extent, 55);
    let (want_stats, want_buf) = reference(extent, &raw);

    let view: Vec<Block<'_>> = raw
        .iter()
        .map(|(off, bits, nbits)| Block::new(*off, bits, *nbits))
        .collect();
    let acc = build(extent, &view, 8).unwrap();
    assert_eq!(acc.stats(), want_stats);
    let mut buf = vec![0u8; want_buf.len()];
    acc.snapshot(&mut buf).unwrap();
    assert_eq!(buf, want_buf);
}

#[test]
fn parallel_rejects_bad_input_before_spawning() {
    let extent = 64u64;
    let good = [1u8];
    let bad = Block::new(60, &good, 8); // 60 + 8 > 64
    let err = build(extent, &[bad], 8).unwrap_err();
    assert_eq!(err, q25_bit_union::Error::OutOfRange);

    let empty = build(extent, &[], 8).unwrap();
    assert_eq!(empty.stats().count, 0);
}

#[test]
fn repeated_parallel_runs_are_stable() {
    // 连跑多轮，暴露潜在的数据竞争/非确定性（release 下也可配合 stress 观察）。
    let extent = 1u64 << 16;
    let blocks = make_blocks(1000, extent, 4242);
    let view: Vec<Block<'_>> = blocks
        .iter()
        .map(|(off, bits, nbits)| Block::new(*off, bits, *nbits))
        .collect();
    let first = build(extent, &view, 8).unwrap().stats();
    for _ in 0..10 {
        assert_eq!(build(extent, &view, 8).unwrap().stats(), first);
    }
}

#[test]
fn heavily_overlapping_blocks_agree_with_bit_scan() {
    // 大量块挤在同一小区间、跨 64 位字边界，强制各分片在相同目的字上落位，
    // 检验归并后的段数与独立逐位扫描严格一致，而不仅是多次运行自洽。
    let extent = 512u64;
    let mut raw = Vec::new();
    let mut s = 123u64;
    for _ in 0..2000 {
        let nbits = 1 + lcg(&mut s) % 40;
        let off = lcg(&mut s) % (96 - nbits + 1); // 集中在 0..96 位，反复跨字
        let nb = ((nbits + 7) / 8) as usize;
        let mut bits = vec![0u8; nb];
        for b in bits.iter_mut() {
            *b = (lcg(&mut s) & 0xff) as u8;
        }
        if nbits % 8 != 0 {
            let last = bits.len() - 1;
            bits[last] &= (1u8 << (nbits % 8)) - 1;
        }
        raw.push((off, bits, nbits));
    }

    let view: Vec<Block<'_>> = raw
        .iter()
        .map(|(off, bits, nbits)| Block::new(*off, bits, *nbits))
        .collect();

    // 独立逐位参照。
    let mut flat = vec![0u8; (extent / 8) as usize];
    for (off, bits, nbits) in &raw {
        for i in 0..*nbits {
            if (bits[(i >> 3) as usize] >> (i & 7)) & 1 == 1 {
                let p = off + i;
                flat[(p >> 3) as usize] |= 1u8 << (p & 7);
            }
        }
    }
    let want_count: u64 = flat.iter().map(|b| b.count_ones() as u64).sum();
    let mut want_spans = 0u64;
    let mut prev = 0u8;
    for i in 0..extent {
        let bit = (flat[(i >> 3) as usize] >> (i & 7)) & 1;
        if bit == 1 && prev == 0 {
            want_spans += 1;
        }
        prev = bit;
    }

    for threads in [1usize, 2, 4, 8] {
        let acc = build(extent, &view, threads).unwrap();
        let st = acc.stats();
        assert_eq!(st.count, want_count, "threads={threads} count");
        assert_eq!(st.spans, want_spans, "threads={threads} spans");
        let mut buf = vec![0u8; flat.len()];
        acc.snapshot(&mut buf).unwrap();
        assert_eq!(buf, flat, "threads={threads} snapshot");
    }
}
