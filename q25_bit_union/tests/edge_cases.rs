//! 边界与畸形输入验收。
//!
//! 覆盖五类正确形态：单块、多块任意重叠、跨字非对齐块、全零位图、满位图；
//! 以及四类畸形块：位长与载荷字节数不符、尾位非零、位偏移越界、块拆在字中间
//! （后者本身合法，需保证按任意字边界拆分结果一致；真正的非法拆分由
//! `nbits==0` / 长度不符 / 越界三条兜住）。畸形块一律只返回 Err，
//! 进程不退出、已有统计不被改坏。
use q25_bit_union::{BitUnion, Error};

fn snapshot(acc: &BitUnion, extent: u64) -> Vec<u8> {
    let mut buf = vec![0u8; ((extent + 7) / 8) as usize];
    acc.snapshot(&mut buf).unwrap();
    buf
}

#[test]
fn single_block_basic() {
    let extent = 128u64;
    let mut acc = BitUnion::new(extent).unwrap();
    // 位 3..3+8 = 0b10110101 -> 置位 3,5,7,8,10
    acc.or_block(3, &[0b1011_0101], 8).unwrap();
    let st = acc.stats();
    assert_eq!(st.count, 5);
    assert_eq!(st.first_set, 3);
    assert_eq!(st.last_set, 10);
    // 段：[3], [5], [7..8], [10] => 4 段
    assert_eq!(st.spans, 4);
}

#[test]
fn overlapping_blocks_are_idempotent() {
    let extent = 256u64;
    let mut a = BitUnion::new(extent).unwrap();
    let mut b = BitUnion::new(extent).unwrap();
    // 12 位载荷：低 12 位全 1，尾字节高 4 位为 0。
    let block = (10u64, vec![0xffu8, 0x0f], 12u64);
    debug_assert_eq!(block.1[1] >> 4, 0);

    // 同一块重复送多次，结果不变。
    for _ in 0..10 {
        a.or_block(block.0, &block.1, block.2).unwrap();
    }
    b.or_block(block.0, &block.1, block.2).unwrap();
    assert_eq!(a.stats(), b.stats());
    assert_eq!(snapshot(&a, extent), snapshot(&b, extent));

    // 多个随机重叠块：顺序打乱后一致。
    let blocks: Vec<(u64, Vec<u8>, u64)> = vec![
        (0, vec![0b1111_0000], 8),
        (3, vec![0b0000_1111], 8),
        (5, vec![0xff], 8),
        // 15 位载荷：第二字节只用低 7 位，0x80 的高位必须清零。
        (64, vec![0x01, 0x7f], 15),
        (70, vec![0b1010_1010], 8),
    ];
    let mut p = BitUnion::new(extent).unwrap();
    for (off, bits, n) in &blocks {
        p.or_block(*off, bits, *n).unwrap();
    }
    let mut q = BitUnion::new(extent).unwrap();
    let mut rev = blocks.clone();
    rev.reverse();
    for (off, bits, n) in &rev {
        q.or_block(*off, bits, *n).unwrap();
    }
    assert_eq!(p.stats(), q.stats());
    assert_eq!(snapshot(&p, extent), snapshot(&q, extent));
}

#[test]
fn cross_word_unaligned_blocks() {
    let extent = 192u64;
    // 从位 61 起 10 位，横跨两个 u64，且字节/字都不对齐。
    // 低 8 位 6 个 1；高 2 位放在第二字节的最低 2 位（0b11），尾位合法。
    let payload = [0b1110_0111u8, 0b0000_0011];
    let mut acc = BitUnion::new(extent).unwrap();
    acc.or_block(61, &payload, 10).unwrap();
    let st = acc.stats();
    // 低 8 位里 6 个 1，高 2 位里 2 个 1，共 8 个 1。
    assert_eq!(st.count, 8);
    assert_eq!(st.first_set, 61);
    assert_eq!(st.last_set, 70);

    // 同一段位区间拆成两个块（在字中间拆），结果必须与整块一致。
    let mut split = BitUnion::new(extent).unwrap();
    split.or_block(61, &[0b1110_0111], 8).unwrap();
    split.or_block(69, &[0b11], 2).unwrap();
    assert_eq!(split.stats(), st);
    assert_eq!(snapshot(&split, extent), snapshot(&acc, extent));

    // 再在 63/64 边界两侧各补一位，验证跨边界段被正确并为一段。
    let mut cross = BitUnion::new(extent).unwrap();
    cross.or_block(63, &[0b1], 1).unwrap();
    cross.or_block(64, &[0b1], 1).unwrap();
    assert_eq!(cross.stats().spans, 1);
    assert_eq!(cross.stats().count, 2);
}

#[test]
fn empty_bitmap_is_all_zero() {
    let acc = BitUnion::new(8 * 64).unwrap();
    let st = acc.stats();
    assert_eq!(st.count, 0);
    assert_eq!(st.spans, 0);
    assert_eq!(st.first_set, 0);
    assert_eq!(st.last_set, 0);
    assert_eq!(snapshot(&acc, 8 * 64), vec![0u8; 64]);
}

#[test]
fn full_bitmap_counts_one_span() {
    // 非 8/64 整除的长度，保证尾字节/尾字的填充位不被算进去。
    let extent = 200u64;
    let nbytes = ((extent + 7) / 8) as usize; // 25
    let mut acc = BitUnion::new(extent).unwrap();
    // 200 = 25*8，恰好整字节，全部置满。
    let chunk = vec![0xffu8; nbytes];
    acc.or_block(0, &chunk, extent).unwrap();
    let st = acc.stats();
    assert_eq!(st.count, 200);
    assert_eq!(st.spans, 1);
    assert_eq!(st.first_set, 0);
    assert_eq!(st.last_set, 199);

    // 非整字节长度：193 位，末字节只有低 1 位有效。
    let extent2 = 193u64;
    let mut acc2 = BitUnion::new(extent2).unwrap();
    let mut full = vec![0xffu8; 24];
    full.push(0x01);
    acc2.or_block(0, &full, 193).unwrap();
    let st2 = acc2.stats();
    assert_eq!(st2.count, 193);
    assert_eq!(st2.spans, 1);
    assert_eq!(st2.last_set, 192);
}

#[test]
fn malformed_blocks_never_corrupt_state() {
    let extent = 128u64;
    let mut acc = BitUnion::new(extent).unwrap();
    acc.or_block(0, &[0xaa], 8).unwrap();
    let before = acc.stats();
    let before_buf = snapshot(&acc, extent);

    // 1) nbits == 0
    assert_eq!(acc.or_block(0, &[], 0).unwrap_err(), Error::BadBlock);
    // 2) 位长与载荷字节数不符：nbits=9 需要 2 字节，只给 1 字节
    assert_eq!(acc.or_block(0, &[0u8; 1], 9).unwrap_err(), Error::BadBlock);
    // 反向：给多了也算不符
    assert_eq!(acc.or_block(0, &[0u8; 2], 8).unwrap_err(), Error::BadBlock);
    // 3) 尾位非零：nbits=5，最后字节的高 3 位必须为 0。
    //    0x20 置了第 5 位（下标 5），落在高 3 位，非法。
    assert_eq!(
        acc.or_block(16, &[0b0010_0000u8], 5).unwrap_err(),
        Error::BadTail
    );
    //    再来一个：0x61 高 3 位 = 0b011 非零，同样非法。
    assert_eq!(
        acc.or_block(24, &[0b0110_0001u8], 5).unwrap_err(),
        Error::BadTail
    );
    // 4) 位偏移越界（checked_add 防溢出）
    assert_eq!(
        acc.or_block(121, &[0xff], 8).unwrap_err(),
        Error::OutOfRange
    );
    assert_eq!(
        acc.or_block(u64::MAX - 2, &[1], 1).unwrap_err(),
        Error::OutOfRange
    );
    // 拆在字中间但 nbits 为 0 的空块同样被拒
    assert_eq!(acc.or_block(63, &[], 0).unwrap_err(), Error::BadBlock);

    // 一连串拒绝后，状态与统计完全不变，进程未退出。
    assert_eq!(acc.stats(), before);
    assert_eq!(snapshot(&acc, extent), before_buf);

    // 拒绝后累加器仍可正常使用：合法尾位块（低 5 位）贡献 1 位。
    acc.or_block(16, &[0b0001_0000u8], 5).unwrap();
    assert_eq!(acc.union_count(), before.count + 1);
    // 恰好贴边（120 + 8 == 128）的合法块贡献 8 位。
    acc.or_block(120, &[0xff], 8).unwrap();
    assert_eq!(acc.union_count(), before.count + 9);
}

#[test]
fn new_and_snapshot_validate_extent() {
    assert_eq!(BitUnion::new(0).unwrap_err(), Error::BadExtent);
    assert_eq!(
        BitUnion::new((1u64 << 26) + 1).unwrap_err(),
        Error::BadExtent
    );
    let acc = BitUnion::new(1u64 << 26).unwrap();
    assert_eq!(acc.extent_bits(), 1u64 << 26);

    let mut bad_len = vec![0u8; 1];
    assert_eq!(acc.snapshot(&mut bad_len).unwrap_err(), Error::BadExtent);
}
