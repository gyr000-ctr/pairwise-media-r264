//! 资源验收：热路径不得分配堆内存（单独一个测试二进制，避免并发噪声）。
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering};

use q25_bit_union::BitUnion;

static ALLOCATED: AtomicUsize = AtomicUsize::new(0);

struct Counting;

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        ALLOCATED.fetch_add(layout.size(), Ordering::Relaxed);
        System.alloc(layout)
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout)
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        ALLOCATED.fetch_add(layout.size(), Ordering::Relaxed);
        System.alloc_zeroed(layout)
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        ALLOCATED.fetch_add(new_size, Ordering::Relaxed);
        System.realloc(ptr, layout, new_size)
    }
}

#[global_allocator]
static ALLOC: Counting = Counting;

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

#[test]
fn hot_path_allocates_nothing() {
    let extent = 1u64 << 18;
    let blocks = make_blocks(2000, extent, 5150);
    let mut acc = BitUnion::new(extent).unwrap();
    let before = ALLOCATED.load(Ordering::Relaxed);
    for (off, bits, nbits) in &blocks {
        acc.or_block(*off, bits, *nbits).unwrap();
    }
    let st = acc.stats();
    let delta = ALLOCATED.load(Ordering::Relaxed).saturating_sub(before);
    assert!(st.count > 0);
    assert_eq!(delta, 0, "hot path allocated {} bytes", delta);
}
