// Inserted into a temporary copy of bcpack.rs, alongside the production implementation.
// A record here carries exactly the bits read by the two shader loops.
fn compact_row([a, b, indices, links]: [u32; 4]) -> [u32; 3] {
    fn endpoint(v: u32) -> u32 {
        ((v & 31) << 11) | (((v >> 8) & 63) << 5) | ((v >> 16) & 31)
    }
    [endpoint(a) | (endpoint(b) << 16), links, indices]
}

// Only the checkpoint slow path needs to recover byte-spaced components.
fn expand([pair, links, indices]: [u32; 3]) -> [u32; 4] {
    fn endpoint(c: u32) -> u32 {
        ((c >> 11) & 31) | (((c >> 5) & 63) << 8) | ((c & 31) << 16)
    }
    [endpoint(pair), endpoint(pair >> 16), indices, links]
}

pub fn compare() {
    use std::{hint::black_box, time::Instant};
    assert!(
        fast_enabled(),
        "remove JAXE_BCPACK overrides for this comparison"
    );
    let args: Vec<_> = std::env::args().collect();
    let t = Tables::parse_with(BUILTIN, false).unwrap();
    let blocks: usize = args[1].parse().unwrap();
    let arm = args[2].as_str();
    assert!(matches!(arm, "A" | "B" | "C" | "check"));
    let seeds = if arm == "check" { 6 } else { 1 };
    for seed in 0..seeds {
        let (source, _) = fast_bcpack::encode::synthetic(
            Mode::Bc1,
            1217 + blocks as u64 + 2 * seed,
            blocks,
            128,
            t.fast.as_ref().unwrap(),
        );
        let (a, checkpoint_count) = bc1_gpu_records(&source, blocks, &t, true).unwrap();
        let (b, folded) = compact_records(&source, blocks, &t, true).unwrap();
        assert_eq!(a.len(), blocks + 256);
        assert_eq!((b.len(), folded), (a.len(), checkpoint_count));
        for (i, (&row, &packed)) in a.iter().zip(&b).enumerate() {
            let [pair, links, indices] = packed;
            assert_eq!((indices, links), (row[2], row[3]));
            for j in 0..6 {
                let shift = 16 * (j / 3) + [11, 5, 0][j % 3];
                let mask = [31, 63, 31][j % 3];
                assert_eq!((pair >> shift) & mask, (row[j / 3] >> (8 * (j % 3))) & mask);
            }
            assert_eq!(compact_row(row), packed, "row {i}");
            assert_eq!(compact_row(expand(packed)), packed);
        }
        let plain = bc1_gpu_records(&source, blocks, &t, false);
        let packed = compact_records(&source, blocks, &t, false);
        assert_eq!(plain.as_ref().err(), packed.as_ref().err());
        if checkpoint_count > 0 {
            assert_eq!(packed.as_ref().unwrap_err(), &Bc1Fallback::LongChain);
        }
        let mut reference = vec![0; blocks * 8];
        let mut dst_c = vec![0; blocks * 8];
        decode_reference(1, &source, &mut reference, &t).unwrap();
        let fast = try_fast(Mode::Bc1, &source, &mut dst_c, &t);
        if fast {
            assert_eq!(reference, dst_c);
        }
        dst_c.fill(0x5a);
        decode(1, &source, &mut dst_c, &t).unwrap();
        assert_eq!(reference, dst_c);
        if arm == "check" {
            let mut trailer = source.clone();
            trailer.push(0xff);
            let half = &source[..source.len() / 2];
            for (bytes, count) in [
                (half, blocks),
                (trailer.as_slice(), blocks),
                (&source[..], 0),
                (&source[..], 262145),
            ] {
                assert_eq!(
                    bc1_gpu_records(bytes, count, &t, true).unwrap_err(),
                    Bc1Fallback::Invalid
                );
                assert_eq!(
                    compact_records(bytes, count, &t, true).unwrap_err(),
                    Bc1Fallback::Invalid
                );
            }
            println!(
                "blocks={blocks} seed={seed} fast={fast} checkpoints={folded} rows={}",
                a.len()
            );
            continue;
        }
        assert!(matches!(blocks, 32768 | 262144));
        drop((a, b, plain, packed));
        let times = 32 * 1024 * 1024 / (blocks * 8);
        let mut dst_a = vec![[0u32; 4]; blocks + 256];
        let mut dst_b = vec![[0u32; 3]; blocks + 256];
        let mut run = || {
            if arm == "A" {
                let (data, c) = bc1_gpu_records(black_box(&source), blocks, &t, true).unwrap();
                dst_a.copy_from_slice(&data);
                black_box((&dst_a, c));
            } else if arm == "C" {
                decode(1, black_box(&source), &mut dst_c, &t).unwrap();
                black_box(&dst_c);
            } else {
                let (data, c) = compact_records(black_box(&source), blocks, &t, true).unwrap();
                dst_b.copy_from_slice(&data);
                black_box((&dst_b, c));
            }
        };
        for _ in 0..4 {
            run();
        }
        let start = Instant::now();
        for _ in 0..times {
            run();
        }
        println!("{blocks} {arm} {times} {}", start.elapsed().as_nanos());
    }
}
