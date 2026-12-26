"""Count allocations while Jaxe workers retire PSO tasks.

Run from the root of a candidate checkout. Compile the actual Queue, pop lanes,
stage_keys and computes. Stand-ins construct synthetic Pending and Shader objects.
The measured regions enclose only Queue::done or an empty pop. Also compare
the complete pop sequence with the base for mixed traffic. No driver or timings.
"""

import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
MAKE = Path("crates/jaxe-gpu/src/pipeline/make.rs")

HEADER = r"""
#![allow(dead_code)]
use std::alloc::{GlobalAlloc, Layout, System};
use std::sync::atomic::{AtomicUsize, Ordering};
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

fn main() { make::run(); }

fn shader(stage: &'static str, _: &[u8]) -> std::sync::Arc<make::Shader> {
    std::sync::Arc::new(make::Shader { stage })
}

mod make {
use super::{ALLOCS, shader};
use std::collections::{VecDeque, HashSet};
use std::sync::{Arc, atomic::{AtomicU8, AtomicBool, Ordering}};
pub struct Shader { pub stage: &'static str }
struct Pending {
    id: usize,
    shaders: Vec<Arc<Shader>>,
    quad: bool,
    queue_state: AtomicU8,
    warmed: AtomicBool,
    lazy: AtomicBool,
}
impl Pending {
    fn new(shaders: Vec<Arc<Shader>>, _: Option<()>) -> Self {
        Self {
            id: 0, shaders, quad: false,
            queue_state: AtomicU8::new(NOT_QUEUED),
            warmed: AtomicBool::new(false),
            lazy: AtomicBool::new(false),
        }
    }
"""

PROBE = r"""
fn verify(q: &Queue) {
    assert_eq!(q.compiling.len(), q.compiling_keys.len());
    let keys: HashSet<_> = q.compiling.iter().map(|&(_, k)| k).collect();
    assert_eq!(q.compiling_keys, keys);
    assert!(keys.is_subset(&q.started));
    if keys.is_empty() { assert_eq!(q.compiling_keys.capacity(), 0); }
}

fn allocations(f: impl FnOnce()) -> usize {
    ALLOCS.store(0, Ordering::Relaxed);
    f();
    ALLOCS.load(Ordering::Relaxed)
}

fn count_calls() {
    let mut q = Queue::new();
    let empty = allocations(|| for _ in 0..1000 { assert!(q.pop(0).is_none()); });
    // Keep shader addresses distinct throughout the run.
    let jobs: Vec<_> = (0..1000).map(|_| Arc::new(Pending::new(
        vec![shader("vertex", &[]), shader("pixel", &[])], None
    ))).collect();
    let mut completion = 0;
    let mut retry = 0;
    for (round, batch) in jobs.chunks_exact(8).enumerate() {
        for (worker, p) in batch.iter().enumerate() {
            assert_eq!(q.push(p, QUEUED), Some(true));
            assert!(matches!(q.pop(worker), Some(Work::Pipeline(x)) if Arc::ptr_eq(&x, p)));
        }
        assert_eq!(q.compiling.len(), 16);
        if round == 0 {
            retry = allocations(|| for _ in 0..1000 { q.done(8); });
            verify(&q);
            assert_eq!(q.compiling.len(), 16);
        }
        for worker in 0..8 {
            completion += allocations(|| q.done(worker));
            verify(&q);
            assert_eq!(q.compiling.len(), (7 - worker) * 2);
        }
    }
    println!("Allocation calls per 1000 operations: empty {empty}, reserved retries {retry}, completions {completion}");
    let expected = if cfg!(candidate) { (0, 0, 0) } else { (0, 1000, 875) };
    assert_eq!((empty, retry, completion), expected);

    let wide = Pending::new((0..4096).map(|_| shader("pixel", &[])).collect(), None);
    q.starts(0, &wide);
    assert_eq!(q.compiling.len(), 4096);
    q.done(0);
    verify(&q);
    println!("Drained table capacity after 4096 distinct keys: {}", q.compiling_keys.capacity());
}

fn mixed(workers: usize) {
    let mut q = Queue::new();
    let pixels: Vec<_> = (0..151).map(|_| shader("pixel", &[])).collect();
    let vertices: Vec<_> = (0..83).map(|_| shader("vertex", &[])).collect();
    let mut jobs = Vec::new();
    for i in 0..3072 {
        let cs = i % 17 == 0;
        let stages = if cs {
            vec![shader("compute", &[])]
        } else {
            vec![vertices[(i / 5) % 83].clone(), pixels[(i / 3) % 151].clone()]
        };
        let mut p = Pending::new(stages, None);
        p.id = i;
        p.quad = !cs && i % 13 == 0;
        p.lazy.store(cs && i % 2 == 0, Ordering::Relaxed);
        let job = Arc::new(p);
        assert_eq!(q.push(&job, QUEUED), Some(true));
        if i % 113 == 0 { assert_eq!(q.push(&job, REQUESTED), Some(false)); }
        jobs.push(job);
    }
    q.pretranslate.push_back(pixels[0].clone());
    let mut seen = vec![false; jobs.len()];
    let mut translated = 0;
    for i in 0..=jobs.len() {
        if i % 9 == 0 { q.done(workers); }
        match q.pop(i % workers).unwrap() {
            Work::Pipeline(p) => {
                assert!(!std::mem::replace(&mut seen[p.id], true));
                assert!(Arc::ptr_eq(&jobs[p.id], &p));
                println!("ORDER {workers} {}", p.id);
            }
            Work::Shader(s) => {
                translated += 1;
                assert!(Arc::ptr_eq(&s, &pixels[0]));
                println!("ORDER {workers} shader");
            }
        }
        verify(&q);
    }
    assert!(seen.iter().all(|&x| x));
    assert_eq!(translated, 1);
    for w in 0..workers { assert!(q.pop(w).is_none()); }
    verify(&q);
}

fn scan_boundary() {
    for blocked in [GRAPHICS_SCAN - 1, GRAPHICS_SCAN] {
        let mut q = Queue::new();
        let same = shader("pixel", &[]);
        let owner = Pending::new(vec![same.clone()], None);
        q.starts(0, &owner);
        for id in 0..=blocked {
            let key = if id == blocked { shader("pixel", &[]) } else { same.clone() };
            let mut p = Pending::new(vec![key], None);
            p.id = id;
            assert_eq!(q.push(&Arc::new(p), QUEUED), Some(true));
        }
        let Some(Work::Pipeline(first)) = q.pop(1) else { panic!("no PSO") };
        assert_eq!(first.id, if blocked == GRAPHICS_SCAN { 0 } else { blocked });
        verify(&q);
        q.done(0);
        verify(&q);
    }
}

pub fn run() {
    count_calls();
    scan_boundary();
    mixed(8);
    mixed(32);
    #[cfg(candidate)]
    tests::run();
}
}
"""


def make_source(candidate):
    if candidate:
        source = MAKE.read_text(encoding="utf-8")
    else:
        source = sp.check_output(["git", "show", f"{BASE}:{MAKE.as_posix()}"], encoding="utf-8")

    def method(name):
        start = source.index(f"    fn {name}(")
        return source[start:source.index("\n    }", start) + 6] + "\n"

    rust = HEADER + method("stage_keys") + method("computes") + "}\n"
    rust += source[source.index("const NOT_QUEUED:"):source.index("static QUEUE:")]
    if candidate:
        name = "finishing_a_worker_unblocks_only_its_first_compiles"
        if f"fn {name}(" not in source:
            raise SystemExit("Check out the PSO queue candidate before running this probe.")
        rust += "mod tests { use super::*;\n" + method(name)
        rust += "pub fn run() { " + name + "(); } }\n"
    return rust + PROBE


def check(dest, label):
    print(label, flush=True)
    candidate = label == "candidate"
    src = dest / f"{label}.rs"
    src.write_text(make_source(candidate), encoding="utf-8")
    binary = dest / (label + (".exe" if os.name == "nt" else ""))
    flags = ["--cfg", "candidate"] if candidate else []
    sp.run(["rustc", "--edition=2024", "-O", *flags, src, "-o", binary], check=True)
    result = sp.run([binary], stdout=sp.PIPE, encoding="utf-8", timeout=60)
    order = []
    for line in result.stdout.splitlines():
        if line.startswith("ORDER "):
            order.append(line)
        else:
            print(line)
    result.check_returncode()
    if len(order) != 2 * 3073:
        raise SystemExit(f"Unexpected queue output length {len(order)}.")
    return order


def main():
    with TemporaryDirectory() as temp:
        dest = Path(temp)
        if check(dest, "baseline") != check(dest, "candidate"):
            raise SystemExit("Worker selection order changed.")
        print("All 6146 worker picks matched across the 8- and 32-worker cases.")


if __name__ == "__main__":
    main()
