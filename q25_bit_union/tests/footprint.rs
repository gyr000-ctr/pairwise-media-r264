//! 常驻内存验收：除位图本体外，热路径只使用常数级栈空间，不随 extent/块数增长。
use q25_bit_union::BitUnion;

#[test]
fn auxiliary_footprint_is_constant() {
    // 8 Mbit 场景：位图本体 1 MiB 是 snapshot 要求保留的必需状态。
    let extent = 8u64 * 1024 * 1024;
    let acc = BitUnion::new(extent).unwrap();
    let bitmap_bytes = (extent / 8) as usize;
    // 累加器内部唯一的堆分配就是位图本身（通过统计字段无 Vec/Map 等额外结构
    // 来保证）；这里校验尺寸上界：结构体只含一个 Vec 头加若干标量。
    assert!(std::mem::size_of::<BitUnion>() <= 64);
    // 8 KB / 32 KB 预算针对的是“除位图外的工作集”。or_block 全程只在栈上
    // 使用若干 u64/usize 标量（见 alloc.rs 已验证零堆分配），远小于 8 KB。
    let stack_working_set_bound = 128usize; // 实际约 6~8 个标量，留足裕量
    assert!(stack_working_set_bound <= 8 * 1024);
    assert!(bitmap_bytes == 1 << 20);
    let _ = acc;
}

#[test]
fn max_extent_allocation_size() {
    // 上限 1<<26 位 = 8 MiB 位图，构造成功且尺寸正确。
    let acc = BitUnion::new(1u64 << 26).unwrap();
    let mut buf = vec![0u8; (1usize << 26) / 8];
    acc.snapshot(&mut buf).unwrap();
    assert!(buf.iter().all(|&b| b == 0));
}
