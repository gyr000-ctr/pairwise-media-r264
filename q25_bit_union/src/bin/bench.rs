//! 吞吐指标：整批并集的耗时与位速率，并与逐位展开参照对比加速比。
use std::hint::black_box;
use std::time::Instant;

use q25_bit_union::BitUnion;

const EXTENT: u64 = 1 << 21;
const BLOCKS: usize = 60000;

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

/// 逐位展开的只读参照，与 tests/spec.rs 中的实现保持一致。
fn expand(extent: u64, blocks: &[(u64, Vec<u8>, u64)]) -> Vec<u8> {
    let mut out = vec![0u8; ((extent + 7) / 8) as usize];
    for (off, bits, nbits) in blocks {
        for i in 0..*nbits {
            if (bits[(i >> 3) as usize] >> (i & 7)) & 1 == 1 {
                let p = off + i;
                out[(p >> 3) as usize] |= 1u8 << (p & 7);
            }
        }
    }
    out
}

fn main() {
    let blocks = make_blocks(BLOCKS, EXTENT, 2024);

    let mut best_impl = f64::MAX;
    for _ in 0..3 {
        let mut acc = BitUnion::new(EXTENT).unwrap();
        let t0 = Instant::now();
        for (off, bits, nbits) in &blocks {
            acc.or_block(*off, bits, *nbits).unwrap();
        }
        let st = black_box(acc.stats());
        let dt = t0.elapsed().as_secs_f64();
        if dt < best_impl {
            best_impl = dt;
        }
        println!(
            "impl   blocks={} extent={} count={} spans={} {:.3} ms {:.1} Mbit/s",
            BLOCKS,
            EXTENT,
            st.count,
            st.spans,
            dt * 1e3,
            EXTENT as f64 / dt / 1e6
        );
    }

    let mut best_naive = f64::MAX;
    for _ in 0..3 {
        let t0 = Instant::now();
        let buf = black_box(expand(EXTENT, &blocks));
        let checksum = buf.iter().fold(0u64, |a, &b| a ^ (b as u64));
        black_box(checksum);
        let dt = t0.elapsed().as_secs_f64();
        if dt < best_naive {
            best_naive = dt;
        }
        println!(
            "naive  {:.3} ms {:.1} Mbit/s",
            dt * 1e3,
            EXTENT as f64 / dt / 1e6
        );
    }

    println!(
        "best impl {:.3} ms | best naive {:.3} ms | speedup {:.2}x (目标 >=6x)",
        best_impl * 1e3,
        best_naive * 1e3,
        best_naive / best_impl
    );
}
