// Feed the engine's exact mapping loop, using normal RAM for the test only.
mod compact;
use std::io::{Read, Write};
use std::mem::MaybeUninit;

fn main() {
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input).unwrap();
    assert!(input.len().is_multiple_of(16));
    let rows: Vec<[u32; 4]> = input
        .chunks_exact(16)
        .map(|row| {
            std::array::from_fn(|i| u32::from_le_bytes(row[4 * i..4 * i + 4].try_into().unwrap()))
        })
        .collect();
    let mut output = vec![MaybeUninit::uninit(); rows.len()];
    compact::write(&mut output, &rows);
    let mut bytes = Vec::with_capacity(rows.len() * 12);
    for row in output {
        // SAFETY: compact::write initialized every output row.
        for value in unsafe { row.assume_init() } {
            bytes.extend_from_slice(&value.to_le_bytes());
        }
    }
    std::io::stdout().write_all(&bytes).unwrap();
}
