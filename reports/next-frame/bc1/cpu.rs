//! Auxiliary benchmark for the exact writer on ordinary RAM only.
mod compact;
use std::{hint::black_box, mem::MaybeUninit, time::Instant};

fn main() {
    let args: Vec<_> = std::env::args().collect();
    let blocks: usize = args[1].parse().unwrap();
    assert!(matches!(blocks, 32768 | 262144));
    assert!(matches!(args[2].as_str(), "A" | "B"));
    let n = blocks + 256;
    let input: Vec<_> = (0..n as u32)
        .map(|i| {
            let v = i.wrapping_mul(0x71928ef3);
            [v & 0xffffff, (!v) & 0xffffff, v, v & 65535]
        })
        .collect();
    let calls = (1usize << 30).div_ceil(n * 16);
    let elapsed = if args[2] == "A" {
        let mut dst = vec![MaybeUninit::<[u32; 4]>::uninit(); n];
        measure(calls, || {
            // SAFETY: both arrays have n elements, their allocations are disjoint.
            unsafe {
                std::ptr::copy_nonoverlapping(
                    black_box(input.as_ptr()),
                    dst.as_mut_ptr().cast(),
                    n,
                );
            }
            black_box(&dst);
        })
    } else {
        let mut dst = vec![MaybeUninit::<compact::Row>::uninit(); n];
        measure(calls, || {
            compact::write(&mut dst, black_box(&input));
            black_box(&dst);
        })
    };
    println!("{blocks} {} {calls} {elapsed}", args[2]);
}

fn measure(calls: usize, mut write: impl FnMut()) -> u128 {
    for _ in 0..16 {
        write();
    }
    let start = Instant::now();
    for _ in 0..calls {
        write();
    }
    start.elapsed().as_nanos()
}
