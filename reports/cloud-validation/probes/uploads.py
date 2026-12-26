"""Count allocation requests from Jaxe's direct upload path using ordinary RAM.

Run from the root of the upload candidate checkout. This compiles written_direct,
CPU ownership and stripe handling. The guarded GPU mapping and telemetry are stubs.
The baseline must exhibit the old counts and both arms must preserve every byte.
"""
import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
GPU = Path("crates/jaxe-gpu/src")

HEADER = r"""
#![allow(dead_code)]
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
static ALLOCS: AtomicUsize = AtomicUsize::new(0);

struct Count;
unsafe impl GlobalAlloc for Count {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        ALLOCS.fetch_add(1, Ordering::Relaxed);
        unsafe { System.alloc(layout) }
    }
    unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
        unsafe { System.dealloc(p, layout) }
    }
}
#[global_allocator]
static COUNT: Count = Count;

mod descriptor {
    pub mod stage {
        #[repr(align(128))]
        pub struct Apart<T>(pub T);
        impl<T> std::ops::Deref for Apart<T> {
            type Target = T;
            fn deref(&self) -> &T { &self.0 }
        }
    }
}
mod readers;

const REFUSED: usize = 18;
fn count(_: usize, _: u64) {}
fn take(src: usize, dst: *mut u8, len: usize) {
    // The test owns disjoint source and destination vectors of the same size.
    unsafe { std::ptr::copy_nonoverlapping(src as *const u8, dst, len) }
}
"""

PROBE = r"""
fn main() {
    const PAGE: usize = 65536;
    const N: usize = 1000;
    let mut dst = vec![0u8; 3 * PAGE];
    let mut src = vec![0u8; dst.len()];
    let hs = src.as_ptr() as usize;
    let base = dst.as_mut_ptr() as usize;
    RANGE[0].store(hs as u64, Ordering::Release);
    RANGE[1].store((hs + src.len()) as u64, Ordering::Release);
    for (name, start, len, skips, old, new) in [
        ("record48", 128, 48, &[][..], 2*N, 0),
        ("record92", 1024, 92, &[(0,16),(8192,9000)][..], 2*N, 0),
        ("aligned-tail", PAGE-92, 92, &[][..], 2*N, 0),
        ("cross-stripe", PAGE-91, 92, &[][..], 2*N, N),
        ("partly-owned", 0, 1024, &[(20,40),(80,140)][..], 4*N, 0),
        ("all-owned", 0, 1024, &[(0,PAGE)][..], 0, 0),
        ("triple", 0, 3*PAGE, &[][..], 2*N, N),
    ] {
        src.fill(0xa6);
        dst.fill(0x5b);
        *CARDS_OWN.write() = skips.iter().map(|(a,b)| (hs+a, hs+b)).collect();
        let launch = || written_direct(hs+start, hs+start+len, Event::WriteBack, base);
        launch(); // Warm the thread-local reader slot before counting.
        dst.fill(0x5b);
        ALLOCS.store(0, Ordering::Relaxed);
        for _ in 0..N { std::hint::black_box(launch)(); }
        let count = ALLOCS.load(Ordering::Relaxed);
        for (i, &byte) in dst.iter().enumerate() {
            let wrote = (start..start+len).contains(&i)
                && !skips.iter().any(|&(a,b)| (a..b).contains(&i));
            assert_eq!(byte, if wrote { 0xa6 } else { 0x5b }, "{name} offset {i}");
        }
        println!("{name}: {count} allocation calls for {N} writes, bytes correct");
        assert_eq!(count, if cfg!(candidate) { new } else { old }, "{name}");
    }
}
"""


def read(name, candidate):
    path = GPU / name
    if candidate:
        return path.read_text(encoding="utf-8")
    return sp.check_output(["git", "show", f"{BASE}:{path.as_posix()}"], encoding="utf-8")


def make_source(candidate):
    source = read("heapfeed.rs", candidate)

    def section(start, end):
        first = source.index(start)
        return source[first:source.index(end, first + len(start))]

    rust = HEADER
    rust += section("#[derive(Clone, Copy, Debug, PartialEq, Eq)]\npub enum Event",
                    '#[cfg(feature = "diagnostics")]')
    rust += section("static RANGE:", "/// Whether copies are queued")
    rust += section("static CARDS_OWN:", ";\n\n") + ";\n"
    if candidate:
        if "mod ranges;" not in source:
            raise SystemExit("Check out the direct upload candidate before running this probe.")
        rust += "mod ranges;\nuse ranges::{outside, direct_write};\n"
    else:
        rust += "use std::sync::Mutex;\n"
        rust += section("fn outside(", "/// These bytes of title memory")
        rust += section("const STRIPE_COUNT:", "fn fill_direct(")
    return rust + section("fn written_direct(", "\n}") + "\n}\n" + PROBE


def main():
    with TemporaryDirectory() as temp:
        dest = Path(temp)
        for label in ("baseline", "candidate"):
            candidate = label == "candidate"
            print(label, flush=True)
            rust = make_source(candidate)
            (dest / "readers.rs").write_text(read("readers.rs", candidate), encoding="utf-8")
            if candidate:
                (dest / "ranges.rs").write_text(read("heapfeed/ranges.rs", True), encoding="utf-8")
            src = dest / f"{label}.rs"
            src.write_text(rust, encoding="utf-8")
            binary = dest / (label + (".exe" if os.name == "nt" else ""))
            flags = ["--cfg", "candidate"] if candidate else []
            sp.run(["rustc", "--edition=2024", "-O", *flags, src, "-o", binary], check=True)
            sp.run([binary], check=True, timeout=60)


if __name__ == "__main__":
    main()
