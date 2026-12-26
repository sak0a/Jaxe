"""Experimental RT decode sizing model. Run at a Jaxe checkout with Git and Rust 2024.

This is a proposal outside the RT scratch patch. It extracts the base index size
function and models the two dispatch loops of rt.rs using synthetic stream keys.
No D3D12 calls, textures or game assets. Printed bytes are allocation requests,
not measurements of physical memory or speed. The 64 KiB offset cap is a
deliberate test parameter, not a proposed driver requirement.
"""

import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
MODEL = r"""
use std::collections::{BTreeSet, HashMap};

#[derive(Clone, Copy, PartialEq, Eq, Hash, Debug)]
enum Key {
    // GPU address, byte bias, triangle count, corner swap
    Index(u64, u64, u32, bool),
    // GPU header address, byte bias, vertex count, stride
    Position(u64, u64, u32, u32),
}
use Key::*;

impl Key {
    fn bytes(self) -> u64 {
        match self {
            Index(_, _, triangles, _) => decoded_indices(triangles),
            Position(_, _, vertices, _) => (u64::from(vertices) * 12).next_multiple_of(256),
        }
    }
}

// Input order matches the point after place_transforms: all index streams
// in job order, then all position streams in job order. No cross-call reuse.
type Stream = (usize, Key);

// A compact plan owns only one offset per occurrence. Its temporary map
// replaces the maps that Jaxe currently uses while recording dispatches.
fn compact(input: &[Stream], rehydrate: bool, cap: usize) -> Option<(u64, Vec<u64>)> {
    if !rehydrate || input.len() > cap / size_of::<u64>() {
        return None;
    }
    let mut offsets = Vec::new();
    offsets.try_reserve_exact(input.len()).ok()?;
    let mut seen = HashMap::new();
    let mut next = 0u64;
    for &(_, key) in input {
        let n = key.bytes();
        // Keep all original sizing and dispatch behavior for a zero stream.
        // A terminal zero-count address may otherwise become one-past-end.
        if n == 0 { return None; }
        seen.try_reserve(1).ok()?;
        let pos = *seen.entry(key).or_insert(next);
        if pos == next {
            next = next.checked_add(n)?;
        }
        offsets.push(pos);
    }
    Some((next, offsets))
}

#[derive(Debug, PartialEq, Eq)]
enum Commands {
    // No buffer and no decode passes.
    Empty,
    // Jobs removed by the allocation failure branch. Jobs without streams
    // are never included. No GPU addresses are published.
    Refused(BTreeSet<usize>),
    // Per occurrence, output offset and whether to dispatch.
    Recorded(Vec<(u64, bool)>),
}

fn commands(input: &[Stream], rehydrate: bool, bytes: u64,
            offsets: Option<&[u64]>, available: u64) -> Commands {
    if bytes == 0 { return Commands::Empty; }
    if bytes > available {
        return Commands::Refused(input.iter().map(|&(job, _)| job).collect());
    }
    let mut indices = HashMap::new();
    let mut positions = HashMap::new();
    let mut at = 0;
    let mut recorded = vec![];
    for (i, &(_, key)) in input.iter().enumerate() {
        let address = if let Some(plan) = offsets {
            plan[i]
        } else if !rehydrate {
            at
        } else {
            // Existing two-map lookup, relative to a fixed base address.
            match key {
                Index(source, bias, n, swap) =>
                    *indices.entry((source, bias, n, swap)).or_insert(at),
                Position(source, bias, n, stride) =>
                    *positions.entry((source, bias, n, stride)).or_insert(at),
            }
        };
        let dispatch = address == at;
        assert_eq!(address % 256, 0);
        assert!(address + key.bytes() <= bytes);
        if offsets.is_some() { assert!(address < bytes); }
        if dispatch { at += key.bytes(); }
        recorded.push((address, dispatch));
    }
    if offsets.is_some() { assert_eq!(at, bytes); }
    Commands::Recorded(recorded)
}

const CAP: usize = 64 * 1024;
fn compare(input: &[Stream], rehydrate: bool, cap: usize) -> (u64, u64, usize) {
    let before: u64 = input.iter().map(|&(_, key)| key.bytes()).sum();
    let plan = compact(input, rehydrate, cap);
    let after = plan.as_ref().map_or(before, |(n, _)| *n);
    let offsets = plan.as_ref().map(|(_, v)| v.as_slice());
    assert!(after <= before);
    for available in [0, u64::MAX] {
        assert_eq!(commands(input, rehydrate, before, None, available),
                   commands(input, rehydrate, after, offsets, available));
    }
    if after < before {
        assert!(matches!(commands(input, rehydrate, before, None, after), Commands::Refused(_)));
        assert_eq!(commands(input, rehydrate, after, offsets, after),
                   commands(input, rehydrate, before, None, before));
    }
    (before, after, offsets.map_or(0, size_of_val))
}

fn pairs(count: usize, unique: usize) -> Vec<Stream> {
    let source = |i: usize| (1 + (i % unique) as u64) << 16;
    (0..count).map(|i| (i, Index(source(i), 4, 1025, true)))
        .chain((0..count).map(|i| (i, Position(source(i) + 32768, 0, 2048, 8))))
        .collect()
}

#[test]
fn report() {
    // Distinct destinations with repeated source pairs. These are counts
    // reaching record_jobs, after any whole-job reuse or rejection.
    for (label, unique, rehydrate) in [
        ("all distinct", 4096, true), ("2x reuse", 2048, true),
        ("4x reuse", 1024, true), ("16x reuse", 256, true),
        ("ordinary build", 1024, false),
    ] {
        let (old, new, temp) = compare(&pairs(4096, unique), rehydrate, CAP);
        assert_eq!(old, 4096 * (6400 + 24576));
        assert_eq!(new, if rehydrate { old * unique as u64 / 4096 } else { old });
        println!("{label}: {old} -> {new} requested bytes, {temp} offset bytes excluding maps");
    }
}

#[test]
fn identities_alignment_boundaries_and_fallbacks() {
    let keys = [
        Index(16, 0, 42, false), Index(16, 4, 42, false),
        Index(32, 0, 42, false), Index(16, 0, 42, true), Index(16, 0, 43, false),
        Position(16, 0, 42, 8), Position(16, 0, 42, 12),
        Position(16, 0, 43, 8), Position(16, 4, 42, 8), Position(32, 0, 42, 8),
    ];
    let input: Vec<_> = keys.into_iter().enumerate().collect();
    let (a, b, _) = compare(&input, true, CAP);
    assert_eq!(a, b);
    assert_eq!(decoded_indices(42), 256);
    assert_eq!(decoded_indices(43), 512);
    assert_eq!(Position(16, 0, 21, 8).bytes(), 256);
    assert_eq!(Position(16, 0, 22, 8).bytes(), 512);
    assert_eq!(compare(&[], true, CAP), (0, 0, 0));
    let zero = (2, Index(32, 0, 0, false));
    assert_eq!(compare(&[zero], true, CAP), (0, 0, 0));
    let one = (0, Index(16, 0, 1, false));
    let mixed = [one, one, zero];
    assert_eq!(compare(&mixed, true, CAP), (512, 512, 0));
    assert_eq!(compare(&[one, one], true, 0), (512, 512, 0));
    assert_eq!(compare(&[one, one], true, CAP), (512, 256, 16));
    assert_eq!(compare(&[one], true, CAP), (256, 256, 8));
    assert_eq!(commands(&mixed, true, 512, None, 0), Commands::Refused(BTreeSet::from([0, 2])));
    // Sizing arithmetic only. These counts exceed practical dispatch limits.
    compare(&[(0, Index(16, 0, u32::MAX, false)), (1, Position(16, 0, u32::MAX, 8))], true, CAP);
}

#[test]
fn mixed_calls() {
    let mut seed = 0x7f6d89235baf1234u64;
    let mut rand = || { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; seed };
    for _ in 0..1024 {
        let mut input = Vec::new();
        let mut vertices = Vec::new();
        for job in 0..rand() as usize % 128 {
            let at = (1 + rand() % 3) * 4096;
            let bias = (rand() % 2) * 4;
            if rand() % 4 != 0 {
                input.push((job, Index(at, bias, 41 + (rand() % 4) as u32, rand() % 2 == 0)));
            }
            if rand() % 4 != 0 {
                vertices.push((job, Position(at, bias, 20 + (rand() % 4) as u32, 8 + (rand() % 2) as u32 * 4)));
            }
        }
        input.extend(vertices);
        compare(&input, true, CAP);
        compare(&input, false, CAP);
    }
}
"""


def main():
    source = sp.check_output(
        ["git", "show", f"{BASE}:crates/jaxe-gpu/src/rt.rs"], encoding="utf-8"
    )
    start = source.index("fn decoded_indices(")
    actual = source[start:source.index("\n}", start) + 2]
    with TemporaryDirectory() as output:
        path = Path(output) / "decoded.rs"
        path.write_text(actual + "\n" + MODEL, encoding="utf-8")
        binary = Path(output) / ("probe.exe" if os.name == "nt" else "probe")
        sp.run(["rustc", "--edition=2024", "--test", path, "-o", binary], check=True)
        sp.run([binary, "--nocapture", "--test-threads=1"], check=True)


if __name__ == "__main__":
    main()
