"""Reproduce the missing-budget mip cache case from a Jaxe candidate checkout.

Compile the original and candidate Store implementations against synthetic texture
metadata, frame numbers, completion counts and DXGI reports. Validate each arm's
known missing-budget behavior and compare all 512 ordinary-budget frames.
"""
import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
MIPS = Path("crates/jaxe-gpu/src/mips.rs")

HEADER = r"""
#![allow(dead_code)]
use std::collections::{BTreeMap, VecDeque};
use std::sync::{Arc, atomic::{AtomicBool, AtomicU64, Ordering::Relaxed}};

static GOOD: AtomicBool = AtomicBool::new(false);
static CONTROL: AtomicBool = AtomicBool::new(false);
mod host {
    pub type FastMap<K, V> = std::collections::HashMap<K, V>;
    pub fn started() -> u64 { crate::frame::current() }
    pub fn finished() -> u64 {
        let lag = if crate::CONTROL.load(crate::Relaxed) { 6 } else { 0 };
        started().saturating_sub(lag)
    }
}
mod frame {
    pub static N: super::AtomicU64 = super::AtomicU64::new(0);
    pub fn current() -> u64 { N.load(super::Relaxed) }
}
mod cardmem {
    pub const KEPT_DROPPED: usize = 0;
    pub const KEPT_DROPPED_BYTES: usize = 0;
    pub fn add(_: usize, _: u64) {}
    pub mod auto {
        pub fn level() -> u8 { (crate::frame::current() % 5) as u8 }
    }
    #[derive(Copy, Clone)]
    pub struct Figures { pub used: u64 }
    impl Figures {
        pub fn target(&self) -> u64 { 3 << 30 }
        pub fn reserve(&self) -> u64 { 0 }
    }
    pub fn figures() -> Option<Figures> {
        let pressure = crate::CONTROL.load(crate::Relaxed) && crate::frame::current() % 9 == 0;
        let used = if pressure { (3 << 30) + (64 << 20) } else { 0 };
        crate::GOOD.load(crate::Relaxed).then_some(Figures { used })
    }
}
mod texheap { pub fn bytes() -> Option<[u64; 2]> { Some([1024 << 20, 1018 << 20]) } }
mod frame_work { pub fn feedback() -> bool { false } }

struct Hosted { bound_at: AtomicU64 }
impl Hosted {
    fn bytes(&self) -> Option<u64> { Some(65536) }
    fn desc(&self) {}
    fn unmade(&self) -> bool { false }
}
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
struct Name { first: u32 }
type Hashes = ();
#[derive(Clone, Copy)]
struct View { enabled: bool, unseen_frames: u64 }
fn view_residency() -> View { View { enabled: false, unseen_frames: 0 } }
fn is_probe_or_volume(_: ()) -> bool { false }
fn kept_tier(_: u64, _: u32, _: bool, _: bool, _: View) -> u8 { 0 }
fn unseen_deadline(_: u64, _: u8, _: u8, _: View) -> Option<u64> { None }
fn smart_trim() -> bool { false }
fn smart_trim_goal(asked: u64, _: u64, _: bool) -> u64 { asked }
fn kept_cap() -> Option<u64> {
    if !CONTROL.load(Relaxed) { return Some(0); }
    match frame::current() % 7 { 0 => Some(0), 1 => Some(64 << 10), _ => None }
}
const MAX_VIEW_UNSEEN_FRAMES: u64 = 500;
const MAX_REUSE_DOUBLINGS: u8 = 2;
const TIER_FINE: u8 = 0;
fn premise(_: usize, _: impl FnOnce() -> String) {}
fn add(_: usize, _: u64) {}
"""

COUNTERS = """
NOT_FOUND KEPT_OTHER_DESC FROM_KEPT FROM_SHOWN NOT_INDEXED SUPERSEDED
KEPT_ENTERED KEPT_NO_BUDGET DROPPED DROPPED_BYTES VIEW_EVICTED VIEW_EVICTED_BYTES
"""

TEST = r"""
fn release(store: &mut Store, index: &mut u32) {
    *index += 1;
    let h = Arc::new(Hosted { bound_at: AtomicU64::new(0) });
    let name = Name { first: *index };
    assert!(store.enter(name, [0; 14], &h, None));
    store.release(name, &h);
}

#[test]
fn check_missing_and_recovery() {
    let mut store = Store::default();
    let mut index = 0;
    release(&mut store, &mut index);
    let at_zero = store.kept.len();
    for frame in 1..=1000 {
        frame::N.store(frame, Relaxed);
        for _ in 0..32 { release(&mut store, &mut index); }
    }
    let missing = store.kept.len();
    let records = store.going.len();
    let bytes = records * std::mem::size_of::<(u64, u64, u64)>();
    println!("Missing reports: frame zero kept {at_zero}, after 1000 frames {missing} kept, \
              {records} retirement records, {bytes} bytes of occupied tuples");
    frame::N.store(1001, Relaxed);
    GOOD.store(true, Relaxed);
    for _ in 0..2049 { release(&mut store, &mut index); }
    let recovered = store.kept.len();
    println!("Unlimited cap on recovery: {recovered} kept");
    frame::N.store(1002, Relaxed);
    GOOD.store(false, Relaxed);
    release(&mut store, &mut index);
    release(&mut store, &mut index);
    let second_loss = store.kept.len();
    println!("Two releases after the next missing report: {second_loss} kept");
    let expected = if cfg!(candidate) { (0, 0, 96, 2049, 0) } else { (1, 31, 31970, 2080, 1) };
    assert_eq!((at_zero, missing, records, recovered, second_loss), expected);

    // Independent control with varying caps, submission lag, and periodic pressure.
    CONTROL.store(true, Relaxed);
    GOOD.store(true, Relaxed);
    let mut store = Store::default();
    for frame in 1..=512 {
        frame::N.store(frame, Relaxed);
        for _ in 0..(1 + (frame * 37) % 140) { release(&mut store, &mut index); }
        let pending_bytes: u64 = store.going.iter().map(|g| g.2).sum();
        println!("CONTROL {} {} {} {} {} {}", frame, store.kept_bytes, store.kept.len(),
                 store.by_name.len(), store.going.len(), pending_bytes);
    }
}
"""


def make_source(candidate):
    if candidate:
        source = MIPS.read_text(encoding="utf-8")
    else:
        source = sp.check_output(["git", "show", f"{BASE}:{MIPS.as_posix()}"], encoding="utf-8")

    def section(start, end):
        first = source.index(start)
        return source[first:source.index(end, first + len(start))]

    rust = HEADER + "".join(f"const {name}: usize = 0;\n" for name in COUNTERS.split())
    rust += section("const GOING_FRAMES:", "/// The bytes of the kept textures (")
    rust += section("fn kept_limit(", "/// `JAXE_KEPT_MIPS_MB=<n>`")
    if candidate:
        if "fn missing_budget_" not in source:
            raise SystemExit("Check out the mip budget candidate before running this probe.")
        rust += "mod tests {\n    #[test]\n"
        rust += section("    fn missing_budget_", "    #[test]\n    fn the_kept_ceiling_scales")
        rust += "}\n"
    return rust + TEST


def main():
    with TemporaryDirectory() as temp:
        dest = Path(temp)
        controls = []
        for label in ("baseline", "candidate"):
            candidate = label == "candidate"
            print(label, flush=True)
            src = dest / f"{label}.rs"
            src.write_text(make_source(candidate), encoding="utf-8")
            binary = dest / (label + (".exe" if os.name == "nt" else ""))
            flags = ["--cfg", "candidate"] if candidate else []
            sp.run(["rustc", "--edition=2024", "--test", *flags, src, "-o", binary], check=True)
            result = sp.run([binary, "--nocapture", "--test-threads=1"], stdout=sp.PIPE,
                            encoding="utf-8", timeout=60)
            rows = []
            for line in result.stdout.splitlines():
                if line.startswith("CONTROL "):
                    rows.append(line)
                else:
                    print(line)
            result.check_returncode()
            if len(rows) != 512:
                raise SystemExit(f"Expected 512 control frames, got {len(rows)}")
            controls.append(rows)
        if controls[0] != controls[1]:
            raise SystemExit("The valid-budget controls differ.")
        print("All 512 valid-budget frames matched.")


if __name__ == "__main__":
    main()
