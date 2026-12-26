"""Compare Jaxe's DXR scratch pool and planner on synthetic workloads.

Use python3 -B rt_pressure.py from the pinned #10 checkout. This compiles the
real CPU pool, cutoff, shape predicates, baseline allocator and candidate plan.
A fresh resource is an integer handle. No GPU, rendering, or timing is involved.
"""
import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
RT = Path("crates/jaxe-gpu/src/rt.rs")


def section(text, marker, end):
    start = text.index(marker)
    return text[start:text.index(end, start + len(marker))]


HEADER = r"""
#![allow(dead_code, non_upper_case_globals)]
mod frame_work {
    pub const Scratch: () = ();
    pub fn enabled() -> bool { true }
    pub fn note(_: ()) {}
}
#[derive(Clone, Copy)]
struct Job {
    top: bool,
    dest: (u64, u64),
    title: Option<u64>,
    need: u64,
}
type Step = (bool, Option<usize>, u64);
const MIB: u64 = 1 << 20;
"""

POOL = r"""
use super::*;
type ID3D12Resource = usize;
const D3D12_RESOURCE_STATE_UNORDERED_ACCESS: () = ();
fn buffer(_: u64, _: (), _: &'static str) -> Option<usize> {
    use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
    static NEXT: AtomicUsize = AtomicUsize::new(1);
    Some(NEXT.fetch_add(1, Relaxed))
}
pub(super) fn idle() -> u64 {
    IDLE_SCRATCH.lock().unwrap().iter().map(|(n,_)| n).sum()
}
pub(super) fn sequence(sizes: &[u64], cap: u64) -> (u64, u64, usize) {
    IDLE_SCRATCH.lock().unwrap().clear();
    let mut peak = 0;
    let mut failed = 0;
    for &size in sizes {
        let item = scratch_buffer(size).unwrap();
        let held = idle() + size;
        peak = peak.max(held);
        // A model of a fixed live-byte budget. The driver is never called.
        if held > cap { failed += 1; continue; }
        if crate::frame_work::enabled() && size <= 32 << 20 {
            return_scratch(&mut vec![(size, item)]);
        }
    }
    (peak, idle(), failed)
}
"""


def module(text, candidate):
    label = "after" if candidate else "before"
    s = f"mod {label} {{\n" + POOL
    # Abort extraction if the production retention policy changes.
    if "if crate::frame_work::enabled() && scratch_len <= 32 << 20 {" not in text:
        raise ValueError("Review the list's scratch eligibility before using this probe")
    s += section(text, "type Scratch = (u64, ID3D12Resource);", "fn record_jobs(")
    s += section(text, "fn batch_full(", "#[test]")
    s += section(text, "#[derive(Clone, Copy, Debug)]\nstruct Shape", "/// Barriers put between builds")
    if candidate:
        impl = (RT.parent / "rt/build_scratch.rs").read_text(encoding="utf8")
        s += f"mod build_scratch {{\n{impl}\n}}\n"
        s += r"""
pub(super) fn plan(jobs: &[Job], guard: bool, serial: bool) -> (Vec<Step>, u64) {
    let shapes: Vec<_> = jobs.iter().map(|j| Shape {
        top:j.top, dest:j.dest, scratch:j.title, need:j.need.max(1)
    }).collect();
    let (steps, n) = build_scratch::plan(&shapes, guard, serial).unwrap();
    (steps.iter().map(|s| (s.barrier, s.hazard.map(|h|h as usize), s.address(0))).collect(), n)
}
"""
    else:
        s += r"""
pub(super) fn plan(jobs: &[Job], guard: bool, serial: bool) -> (Vec<Step>, u64) {
    let shapes: Vec<_> = jobs.iter().map(|j| Shape {
        top:j.top, dest:j.dest, scratch:j.title.map(|a|(a,j.need.max(1)))
    }).collect();
    let mut scratch_at: Vec<Result<u64,u64>> = vec![];
    let mut scratch_len = 0;
    let mut out = vec![];
    let mut since = 0;
    for (i, j) in jobs.iter().enumerate() {
        let need = j.need;
        let at = j.title.unwrap_or(scratch_len);
        if j.title.is_none() {
"""
        s += section(text, "scratch_at.push(Err(scratch_len));", "                }")
        s += "\n        }\n        let (mut split,mut reason)=(false,None);\n"
        loop = section(text, "            if since < i {", "            desc.ScratchAccelerationStructureData")
        s += loop.replace("l4.ResourceBarrier(&[uav_barrier()]);", "split = true;").replace(
            "hazard_seen(h);", "reason = Some(h as usize);")
        s += "\n        out.push((split,reason,at));\n    }\n    (out,scratch_len)\n}\n"
    return s + "}\n"


PROBE = r"""
fn request(count: u64, mib: u64) -> [u64; 2] {
    let jobs: Vec<_> = (0..count).map(|i| Job {
        top:false, dest:(i * 256,256), title:None, need:mib * MIB
    }).collect();
    [before::plan(&jobs,true,false).1, after::plan(&jobs,true,false).1]
}

fn main() {
    let first = request(8,8);
    let second = request(1,64);
    assert_eq!(first, [64*MIB,32*MIB]);
    assert_eq!(second, [64*MIB;2]);
    for (cap, expected_skips) in [(u64::MAX,0), (80*MIB,1)] {
        let a = before::sequence(&[first[0],second[0]],cap);
        let b = after::sequence(&[first[1],second[1]],cap);
        assert_eq!(a, (64*MIB,0,0));
        assert_eq!(b, (96*MIB,32*MIB,expected_skips));
        println!("cap {cap} bytes, peak request + idle / idle at end / modeled cap misses: base {a:?}, candidate {b:?}");
    }
    let equal = request(1,32);
    for a in [before::sequence(&[equal[0];20],u64::MAX),
              after::sequence(&[equal[1];20],u64::MAX)] {
        assert_eq!(a, (32*MIB,32*MIB,0));
    }
    // Re-run at the exact cutoff, just above it, and below. Simulate
    // complete retirement before each next call. Check equal-size reuse.
    let mut higher = 0;
    let mut cases = 0;
    for n in 1..=16 {
        for m in 1..=16 {
            for follow in [1,8,16,31,32,33,48,64,128] {
                let first = request(n,m);
                let last = request(1,follow);
                let a = before::sequence(&[first[0],last[0]],u64::MAX);
                let b = after::sequence(&[first[1],last[1]],u64::MAX);
                if b.0 > a.0 { higher += 1; }
                cases += 1;
            }
        }
    }
    println!("{higher}/{cases} enumerated two-call sequences had higher modeled peak request plus idle");
    assert!(higher > 0 && higher < cases);
    // Cross the 256-byte boundary and the 32 MiB cutoff on both sides.
    // Title addresses occupy a region distinct from destinations/private scratch.
    let sizes = [0,1,255,256,257,511,512,513,32*MIB-1,32*MIB,32*MIB+1];
    let mut checked = 0;
    for &n in &sizes {
        for &m in &sizes {
            for mask in 0..256 {
                let jobs: Vec<_> = (0..8).map(|i| {
                    let title = (mask & (1 << i) != 0).then_some((1u64<<42) + (i % 4)*256);
                    Job { top:i == 7, dest:((i%6)*256, 256), title, need:if i%2==0 {n} else {m} }
                }).collect();
                for (guard,serial) in [(false,false),(true,false),(false,true),(true,true)] {
                    let (a, old) = before::plan(&jobs,guard,serial);
                    let (b, peak) = after::plan(&jobs,guard,serial);
                    assert!(peak <= old);
                    let mut live = vec![];
                    for (i, j) in jobs.iter().enumerate() {
                        assert_eq!((a[i].0,a[i].1),(b[i].0,b[i].1));
                        if b[i].0 { live.clear(); }
                        let start = b[i].2;
                        assert_eq!(start%256,0);
                        let end = start + j.need.max(1);
                        if let Some(title) = j.title { assert_eq!(start,title); }
                        else { assert!(end <= peak); }
                        assert!(live.iter().all(|&(lo,hi)| end <= lo || hi <= start));
                        live.push((start,end));
                        checked += 1;
                    }
                }
            }
        }
    }
    println!("{checked} steps matched barrier positions and reasons with no within-group scratch overlap");
}
"""


def main():
    original = sp.check_output(["git", "show", f"{BASE}:{RT.as_posix()}"], encoding="utf-8")
    head = RT.read_text(encoding="utf-8")
    source = HEADER + module(original, False) + module(head, True) + PROBE
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "pressure.rs"
        exe = Path(tmp) / ("pressure.exe" if os.name == "nt" else "pressure")
        path.write_text(source, encoding="utf8")
        sp.run(["rustc", "--edition=2024", "-O", path, "-o", exe], check=True)
        sp.run([exe], check=True, timeout=90)


if __name__ == "__main__":
    main()
