//! Test data for a closed, single-slice BC1 consumer. No title assets.
mod bcpack;
mod texture;
use bcpack::{Tables, bc1_gpu_records};
use fast_bcpack::format::Mode;
use std::fs;
use texture::{Desc, Dimension, Layout, Swizzle};

fn layout(w: u32, h: u32, swizzle: u32) -> Option<Layout> {
    let count = w.checked_mul(h)?;
    if !(32768..=262144).contains(&count) || !matches!(swizzle, 0 | 1 | 2 | 5 | 6 | 9 | 10) {
        return None;
    }
    let surface = Layout::new(&Desc {
        dimension: Dimension::Tex2d,
        width: w.checked_mul(4)?,
        height: h.checked_mul(4)?,
        depth: 1,
        mips: 1,
        element_bytes: 8,
        block: 4,
        samples: 1,
        swizzle: Swizzle(swizzle),
    })
    .ok()?;
    // Invertible without losing padding or unseen mips.
    (surface.addressable()
        && surface.size == u64::from(count) * 8
        && surface.mips[0].pitch == w
        && surface.mips[0].rows == h)
        .then_some(surface)
}

fn main() {
    let t = Tables::builtin().unwrap();
    // Reject padded, unknown/XOR, size and arithmetic violations before dispatch.
    for (w, h, s) in [
        (255, 256, 9),
        (256, 128, 24),
        (256, 128, 999),
        (0, 256, 9),
        (256, 127, 9),
        (512, 513, 0),
        (u32::MAX, 2, 1),
    ] {
        assert!(layout(w, h, s).is_none());
    }
    let mut list = String::new();
    for (w, h, s) in [
        (256, 128, 0),
        (264, 132, 1), // Half a final 64-thread workgroup.
        (256, 128, 2),
        (384, 128, 5),
        (384, 128, 6),
        (384, 128, 9),
        (512, 512, 10),
    ] {
        let surface = layout(w, h, s).unwrap();
        let n = (w * h) as usize;
        let (src, _) = fast_bcpack::encode::synthetic(
            Mode::Bc1,
            2027 + 2 * s as u64,
            n,
            128,
            t.fast.as_ref().unwrap(),
        );
        let (records, checkpoints) = bc1_gpu_records(&src, n, &t, true).unwrap();
        assert_eq!(records.len(), n + 256);
        let mut raw = vec![0; n * 8];
        bcpack::decode(1, &src, &mut raw, &t).unwrap();
        let mut reference = vec![0; n * 8];
        bcpack::decode_reference(1, &src, &mut reference, &t).unwrap();
        assert_eq!(raw, reference);
        let mut linear = vec![0; n * 8];
        surface
            .detile(&raw, 0, 0, &mut linear, w as usize * 8, n * 8)
            .unwrap();
        let mut tiled = vec![0; n * 8];
        surface
            .tile(&mut tiled, 0, 0, &linear, w as usize * 8, n * 8)
            .unwrap();
        assert_eq!(raw, tiled);
        // Full CPU oracle for the inverse address transformation.
        let mut offsets = vec![0; n];
        for y in 0..h {
            for x in 0..w {
                let idx = (y * w + x) as usize;
                let at = surface.offset(0, x, y, 0).unwrap() as usize;
                assert_eq!(at % 8, 0);
                assert_eq!(linear[idx * 8..idx * 8 + 8], raw[at..at + 8]);
                offsets[idx] = (at / 8) as u32;
            }
        }
        let bytes: Vec<u8> = records
            .iter()
            .flatten()
            .flat_map(|x| x.to_le_bytes())
            .collect();
        let map: Vec<u8> = offsets.iter().flat_map(|x| x.to_le_bytes()).collect();
        fs::write(format!("{s}.records"), bytes).unwrap();
        fs::write(format!("{s}.map"), map).unwrap();
        fs::write(format!("{s}.raw"), raw).unwrap();
        fs::write(format!("{s}.linear"), linear).unwrap();
        println!("layout={s} shape={w}x{h} blocks={n} checkpoints={checkpoints}");
        list.push_str(&format!("{w} {h} {s}\n"));
    }
    fs::write("cases", list).unwrap();
}
