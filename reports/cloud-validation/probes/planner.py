"""Run from the root of a Jaxe checkout with the planner patch applied.

Compile the original and candidate split_points, plan, prefix, dependency
checks, and host range helpers together. Supply synthetic list summaries and
controlled lag/readback responses. The probe counts joins, not elapsed time.
"""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
HOST = Path("crates/jaxe-gpu/src/host.rs")
PLANNER = HOST.parent / "host" / "sendprep.rs"

COMMON = r"""#![allow(dead_code)]
use std::cell::{Cell, RefCell};
thread_local! {
    static JOINS: Cell<u64> = const { Cell::new(0) };
    static COUNTS: RefCell<[u64; 22]> = const { RefCell::new([0; 22]) };
    static PARTS: Cell<usize> = const { Cell::new(3) };
    static BEHIND: Cell<bool> = const { Cell::new(false) };
    static PROTECT: Cell<bool> = const { Cell::new(false) };
}

fn card_behind() -> bool { BEHIND.get() }
type HostList = Summary;

// A nullable title-list handle with identity equality and a borrowed summary.
#[derive(Clone, Copy)]
struct This<'a>(Option<&'a Summary>);
impl This<'_> {
    fn is_null(self) -> bool { self.0.is_none() }
}
impl PartialEq for This<'_> {
    fn eq(&self, other: &Self) -> bool {
        self.0.map(std::ptr::from_ref) == other.0.map(std::ptr::from_ref)
    }
}
mod list {
    pub fn host_lists_of(l: super::This<'_>) -> Vec<&super::HostList> {
        l.0.into_iter().collect()
    }
}
#[derive(Default)]
struct Line {
    written: Vec<(usize, usize)>,
    by_copy: Vec<(usize, usize, usize)>,
}
fn line() -> Line { Line::default() }

#[derive(Clone, Default)]
"""

CONTROLS = r"""
const LIVE: u8 = 2;
fn mode() -> u8 { LIVE }
fn parts() -> usize { PARTS.get() }
fn add(i: usize, n: u64) { COUNTS.with_borrow_mut(|c| c[i] += n); }
fn protect_readback(_: &[This]) -> bool { PROTECT.get() }
fn summary(hosts: &[&HostList], _: Option<(&[(usize, usize)], &[(usize, usize, usize)])>) -> Summary {
    hosts.first().map_or_else(Default::default, |h| (**h).clone())
}
"""

TESTS = r"""
fn observe(plan: fn(&[This]) -> Vec<usize>, lists: &[This]) -> (Vec<usize>, [u64; 22], u64) {
    JOINS.set(0);
    COUNTS.set([0; 22]);
    (plan(lists), COUNTS.replace([0; 22]), JOINS.get())
}

#[test]
fn joins() {
    PARTS.set(3);
    BEHIND.set(false);
    PROTECT.set(false);
    let summaries = vec![Summary {
        weight: 64,
        reads: vec![(0, 40, 120, 1)],
        writes: vec![(1, 128, 150)],
        ..Summary::default()
    }; 88];
    let lists: Vec<_> = summaries.iter().map(|s| This(Some(s))).collect();
    let (a, b, c) = observe(old::planner::split_points, &lists);
    let (d, e, f) = observe(new::planner::split_points, &lists);
    assert_eq!(a, [0, 22, 44, 88]);
    assert_eq!(a, d);
    assert_eq!(b, e);
    println!("88 lists: {c} joins -> {f}");
    assert!(4 * f <= c);
}

#[test]
fn differential() {
    let mut seed = 0x9c895daaa99u64;
    let mut random = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        (seed >> 36) as usize
    };
    let mut accepted = 0;
    let mut reasons = [0u64; 22];
    let (mut original, mut candidate) = (0, 0);
    for case in 0..10000 {
        let n = random() % 89;
        PARTS.set(2 + random() % 7);
        BEHIND.set(case % 47 == 0);
        PROTECT.set(case % 37 == 0);
        let mut summaries = vec![];
        for j in 0..n {
            let weight = if case % 17 == 0 { 1 } else { random() % 800 };
            let mut s = Summary {
                weight: weight as u64,
                run: case % 13 == 0 && j == n - 1,
                ..Summary::default()
            };
            for _ in 0..random() % 5 {
                let a = random() % 1000;
                let b = a + random() % 9;
                s.reads.push((1 + random() % 4, a, b, (random() % 4) as u8));
                if case % 3 != 0 {
                    let y = random() % 1000;
                    s.writes.push((random() % 5, y, y + random() % 7));
                }
                if case % 9 == 0 {
                    let y = random() % 1000;
                    s.title_writes.push((y, y + random() % 7));
                }
            }
            summaries.push(s);
        }
        let mut lists: Vec<_> = summaries.iter().map(|s| This(Some(s))).collect();
        if case % 11 == 0 && n > 3 { lists[2] = lists[1]; }
        if case % 23 == 0 && n > 3 { lists[1] = This(None); lists[2] = This(None); }
        let (a, b, c) = observe(old::planner::split_points, &lists);
        let (d, e, f) = observe(new::planner::split_points, &lists);
        assert_eq!(a, d, "boundaries case {case}");
        assert_eq!(b, e, "reasons case {case}");
        assert!(f <= c, "more joins in case {case}");
        if a.len() > 2 { accepted += 1; }
        for i in 0..22 { reasons[i] += b[i]; }
        original += c;
        candidate += f;
    }
    assert!(reasons[9..=16].iter().all(|n| *n > 0), "unexercised rejection reason");
    println!("10,000 fixtures: {accepted} split, {original} joins -> {candidate}. Reason counters {reasons:?}");
}
"""


def read(path, base):
    if base:
        return subprocess.check_output(
            ["git", "show", f"{BASE}:{path.as_posix()}"], encoding="utf-8"
        )
    return path.read_text(encoding="utf-8")


def function(text, name):
    start = text.index(f"fn {name}(")
    return text[start:text.index("\n}", start) + 2] + "\n"


def between(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def module(name, host, planner):
    parts = [f"mod {name} {{\nuse super::*;\n"]
    for helper in ("touches", "touches_other", "join_ranges", "join_copy_ranges"):
        code = function(host, helper)
        if helper.startswith("join_"):
            opening = code.index("{") + 1
            code = code[:opening] + "\n    JOINS.set(JOINS.get() + 1);" + code[opening:]
        parts.append(code)
    parts.extend([
        "pub(crate) mod planner {\nuse super::*;\n",
        between(planner, "const MIN_WEIGHT:", "/// The switch"),
        between(planner, "const CALLS:", "static TOTAL:"),
        between(planner, "const K_REFRESH:", "/// What a title list"),
        CONTROLS,
        between(planner, "/// The prefix's writes", "/// The call this thread is sending"),
        "pub(crate) " + function(planner, "split_points"),
        "}\n}\n",
    ])
    return "".join(parts)


def main():
    before, after = read(PLANNER, True), read(PLANNER, False)
    summary = between(before, "struct Summary {", "/// The summary of")
    if summary != between(after, "struct Summary {", "/// The summary of"):
        raise SystemExit("The list summary has changed. Check the synthetic fixtures.")
    source = "".join([
        COMMON, summary,
        module("old", read(HOST, True), before),
        module("new", read(HOST, False), after),
        TESTS,
    ])
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "planner.rs"
        binary = Path(tmp) / "planner.exe"
        path.write_text(source, encoding="utf-8")
        subprocess.run(["rustc", "--edition=2024", "-O", "--test", path, "-o", binary], check=True)
        subprocess.run([binary, "--nocapture", "--test-threads=1"], check=True, timeout=120)


if __name__ == "__main__":
    main()
