//! 行为验收：与逐位展开的参照一致、顺序无关、非法输入被拒、吞吐下限。
use std::hint::black_box;
use std::time::{Duration, Instant};

use q25_bit_union::{BitUnion, Error};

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

/// 逐位展开的只读参照。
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

fn spans_of(extent: u64, buf: &[u8]) -> u64 {
    let mut spans = 0u64;
    let mut prev = 0u8;
    for i in 0..extent {
        let bit = (buf[(i >> 3) as usize] >> (i & 7)) & 1;
        if bit == 1 && prev == 0 {
            spans += 1;
        }
        prev = bit;
    }
    spans
}

fn build(extent: u64, blocks: &[(u64, Vec<u8>, u64)]) -> BitUnion {
    let mut acc = BitUnion::new(extent).unwrap();
    for (off, bits, nbits) in blocks {
        acc.or_block(*off, bits, *nbits).unwrap();
    }
    acc
}

#[test]
fn fixed_batch_matches_reference() {
    let extent = 4096u64;
    let blocks = make_blocks(12, extent, 12345);
    let want = expand(extent, &blocks);
    let acc = build(extent, &blocks);
    let st = acc.stats();
    assert_eq!(st.count, 392);
    assert_eq!(st.spans, 193);
    assert_eq!(st.first_set, 4);
    assert_eq!(st.last_set, 3672);
    assert_eq!(acc.union_count(), st.count);
    assert_eq!(acc.extent_bits(), extent);
    let mut buf = vec![0u8; want.len()];
    acc.snapshot(&mut buf).unwrap();
    assert_eq!(buf, want);
}

#[test]
fn many_blocks_match_expansion() {
    let extent = 1u64 << 16;
    let blocks = make_blocks(400, extent, 777);
    let want = expand(extent, &blocks);
    let acc = build(extent, &blocks);
    let st = acc.stats();
    assert_eq!(st.count, 14080);
    assert_eq!(st.spans, 5998);
    assert_eq!(
        st.count,
        want.iter().map(|b| b.count_ones() as u64).sum::<u64>()
    );
    assert_eq!(st.spans, spans_of(extent, &want));
    let mut buf = vec![0u8; want.len()];
    acc.snapshot(&mut buf).unwrap();
    assert_eq!(buf, want);
}

#[test]
fn shuffled_order_is_same() {
    let extent = 1u64 << 15;
    let blocks = make_blocks(300, extent, 4242);
    let plain = build(extent, &blocks);
    let mut rev = blocks.clone();
    rev.reverse();
    let other = build(extent, &rev);
    assert_eq!(plain.stats(), other.stats());
    let mut a = vec![0u8; ((extent + 7) / 8) as usize];
    let mut b = vec![0u8; a.len()];
    plain.snapshot(&mut a).unwrap();
    other.snapshot(&mut b).unwrap();
    assert_eq!(a, b);
}

#[test]
fn rejects_bad_input_and_stays_usable() {
    assert_eq!(BitUnion::new(0).unwrap_err(), Error::BadExtent);
    let extent = 4096u64;
    let blocks = make_blocks(6, extent, 31);
    let mut acc = BitUnion::new(extent).unwrap();
    let (off, bits, nbits) = blocks[0].clone();
    assert_eq!(acc.or_block(off, &bits, 0).unwrap_err(), Error::BadBlock);
    assert_eq!(
        acc.or_block(off, &bits[..bits.len() - 1], nbits)
            .unwrap_err(),
        Error::BadBlock
    );
    let mut bad_tail = bits.clone();
    let last_idx = bad_tail.len() - 1;
    bad_tail[last_idx] |= 0x80;
    if nbits & 7 != 0 {
        assert_eq!(
            acc.or_block(off, &bad_tail, nbits).unwrap_err(),
            Error::BadTail
        );
    }
    assert_eq!(
        acc.or_block(extent - 2, &bits, nbits).unwrap_err(),
        Error::OutOfRange
    );
    assert_eq!(acc.union_count(), 0);
    let st = acc.stats();
    assert_eq!(st.count, 0);
    assert_eq!(st.spans, 0);
    assert_eq!(st.first_set, 0);
    assert_eq!(st.last_set, 0);
    let mut short = vec![0u8; 16];
    assert_eq!(acc.snapshot(&mut short).unwrap_err(), Error::BadExtent);
    for (off, bits, nbits) in &blocks {
        acc.or_block(*off, bits, *nbits).unwrap();
    }
    let want = expand(extent, &blocks);
    assert_eq!(
        acc.stats().count,
        want.iter().map(|b| b.count_ones() as u64).sum::<u64>()
    );
}

#[test]
fn empty_union_is_zero() {
    let acc = BitUnion::new(64).unwrap();
    let st = acc.stats();
    assert_eq!(
        st,
        q25_bit_union::Stats {
            count: 0,
            spans: 0,
            first_set: 0,
            last_set: 0
        }
    );
    let mut buf = vec![0u8; 8];
    acc.snapshot(&mut buf).unwrap();
    assert_eq!(buf, vec![0u8; 8]);
}

#[test]
fn throughput_beats_per_bit_expansion() {
    let extent = 1u64 << 16;
    let blocks = make_blocks(4000, extent, 99);

    let t0 = Instant::now();
    let acc = build(extent, &blocks);
    let st = black_box(acc.stats());
    let dt_impl = t0.elapsed();

    let t0 = Instant::now();
    let buf = black_box(expand(extent, &blocks));
    let checksum = buf.iter().fold(0u64, |a, &b| a ^ (b as u64));
    black_box(checksum);
    let dt_naive = t0.elapsed();

    assert_eq!(
        st.count,
        buf.iter().map(|b| b.count_ones() as u64).sum::<u64>()
    );
    assert!(dt_impl.as_millis() < 400, "too slow: {:?}", dt_impl);
    assert!(
        dt_impl * 4 <= dt_naive + Duration::from_millis(1),
        "impl {:?} naive {:?}",
        dt_impl,
        dt_naive
    );
}
