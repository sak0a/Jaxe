//! Alternate layout for validated, checkpointed BC1 reconstruction records.
//! One pass into write-combined memory. Never read or modify the destination.
use std::mem::MaybeUninit;

pub(super) type Row = [u32; 3];

fn residue(v: u32) -> u32 {
    ((v & 31) << 11) | (((v >> 8) & 63) << 5) | ((v >> 16) & 31)
}

pub(super) fn write(dst: &mut [MaybeUninit<Row>], rows: &[[u32; 4]]) {
    assert_eq!(dst.len(), rows.len());
    for (out, &[a, b, indices, links]) in dst.iter_mut().zip(rows) {
        // Each endpoint channel is summed independently, then masked to
        // 5/6/5 bits. Reducing the inputs first gives the same residues.
        // Leave the two links and all index bits intact.
        out.write([residue(a) | (residue(b) << 16), links, indices]);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compact_records_preserve_links_indices_and_modular_sums() {
        let mut rows = vec![[0; 4]; 256];
        for (i, row) in rows.iter_mut().enumerate() {
            let v = i as u32;
            *row = [
                v * 0x010101,
                (255 - v) * 0x010101,
                v.wrapping_mul(0x71928ef3),
                (v << 8) | (255 - v),
            ];
        }
        let mut output = [MaybeUninit::uninit(); 256];
        write(&mut output, &rows);
        let mut sums = [0; 6];
        let mut expected = [0; 6];
        for (i, (out, row)) in output.iter().zip(&rows).enumerate() {
            // SAFETY: write initialized every row of the equal-length slice.
            let [pair, links, indices] = unsafe { out.assume_init() };
            assert_eq!((links, indices), (row[3], row[2]));
            for j in 0..6 {
                let shift = (j / 3) * 16 + [11, 5, 0][j % 3];
                let mask = [31, 63, 31][j % 3];
                sums[j] += (pair >> shift) & mask;
                expected[j] += (row[j / 3] >> (8 * (j % 3))) & 255;
                assert_eq!(sums[j] & mask, expected[j] & mask);
            }
            if i % 64 == 63 {
                sums.fill(0);
                expected.fill(0);
            }
        }
        assert_eq!(size_of::<Row>(), 12);
    }
}
