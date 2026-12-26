"""Run from the root of a Jaxe checkout with the prepared-cut fix.

Exercise the complete submit_cut function, its actual pending flush and
sendprep::execute. Supply synthetic list handles, plans, wait release and a
recording host. Compare host send order across the synchronous late path.
This single-thread check does not cover races with present or signals.
"""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
QUEUE = Path("crates/jaxe-gpu/src/queue.rs")
PLANNER = QUEUE.parent / "host" / "sendprep.rs"

HARNESS = r"""#![allow(dead_code)]
use std::cell::{Cell, RefCell};
use std::sync::{
    Mutex, MutexGuard,
    atomic::{AtomicU64, AtomicUsize, Ordering, Ordering::Relaxed},
};
use std::time::Instant;

type This = *const ();
fn lock<T>(x: &Mutex<T>) -> MutexGuard<'_, T> {
    x.lock().unwrap()
}
struct Queue {
    kind: usize,
    pending: Mutex<Option<Pending>>,
    held: Mutex<Vec<Held>>,
}
static Q: Queue = Queue {
    kind: 0,
    pending: Mutex::new(None),
    held: Mutex::new(Vec::new()),
};
fn queue(_: This) -> &'static Queue {
    &Q
}
enum Held {
    Value(usize),
    Run(Vec<list::Detached>, Vec<usize>, [u64; 2]),
}
enum Releaser {
    Queue,
}
static PENDING_QUEUES: Mutex<Vec<usize>> = Mutex::new(Vec::new());
static SUBMIT_STATS: [AtomicU64; 9] = [const { AtomicU64::new(0) }; 9];
static MERGE_MERGED: AtomicU64 = AtomicU64::new(0);
static MERGE_EXPIRED: AtomicU64 = AtomicU64::new(0);
static MERGE_HELD: AtomicU64 = AtomicU64::new(0);
static MERGE_FLUSHED: AtomicU64 = AtomicU64::new(0);
fn submit_stats_on() -> bool {
    true
}
thread_local! {
    static ORDER:RefCell<Vec<usize>>=RefCell::new(Vec::new());
    static MERGE:Cell<bool>=Cell::new(true);
    static CUT:Cell<bool>=Cell::new(false);
    static MODE:Cell<u8>=Cell::new(2);
    static PROTECT:Cell<bool>=Cell::new(false);
}
fn merge_on() -> bool {
    MERGE.get()
}
fn merge_cut_first() -> bool {
    CUT.get()
}
fn merge_window() -> std::time::Duration {
    std::time::Duration::from_secs(10)
}

mod tracing {
    macro_rules! debug {
        ($($t:tt)*) => {};
    }
    pub(crate) use debug;
}
mod submitahead {
    pub fn on() -> bool {
        false
    }
}
struct Ahead;
impl Ahead {
    fn push(_: This, _: &[This], _: Instant) {
        unreachable!()
    }
}
mod queues {
    pub fn for_kind(kind: usize) -> usize {
        kind
    }
}
mod dlssfg {
    pub fn submitted(_: &[super::This]) {}
}
fn waiting_add(_: usize) {}

// The last list waits until the test explicitly releases it.
fn release_held(release: bool, _: Releaser) {
    if !release {
        return;
    }
    let mut held = lock(&Q.held);
    assert_eq!(held.len(), 2);
    for item in held.drain(..) {
        match item {
            Held::Value(wait) => assert_eq!(wait, 30),
            Held::Run(taken, order, after) => {
                flush_pending(1usize as This);
                host::host().unwrap().execute_late(taken, order, 0, after);
            }
        }
    }
}

mod list {
    use super::*;
    pub struct Detached(pub usize);
    impl Detached {
        pub fn host(&self) -> &Self {
            self
        }
        pub fn ends_at_write(&self) -> bool {
            false
        }
    }
    pub fn cut_list(l: This) -> bool {
        l as usize == 30
    }
    pub fn detach(lists: &[This]) -> (Vec<Detached>, Vec<usize>) {
        (
            lists.iter().map(|&x| Detached(x as usize)).collect(),
            (0..lists.len()).collect(),
        )
    }
    pub fn detach_parts(lists: &[This]) -> Vec<(Vec<usize>, Vec<Detached>, Vec<usize>)> {
        assert_eq!(lists, &[30usize as This]);
        let (taken, order) = detach(lists);
        vec![(vec![30], taken, order)]
    }
    pub fn host_lists_of(_: This) -> Vec<&'static Detached> {
        unreachable!()
    }
    pub fn tables_done(_: &[This]) {
        unreachable!()
    }
    pub fn recycle(_: Vec<Detached>, _: &[usize]) {
        unreachable!()
    }
}

mod host {
    use super::*;
    pub struct Host;
    pub type HostList = list::Detached;
    pub fn host() -> Option<&'static Host> {
        Some(&Host)
    }
    pub fn late() -> bool {
        true
    }
    impl Host {
        pub fn execute_late(
            &self,
            taken: Vec<list::Detached>,
            order: Vec<usize>,
            _: usize,
            _: [u64; 2],
        ) {
            ORDER.with_borrow_mut(|out| out.extend(order.iter().map(|&i| taken[i].0)))
        }
        pub fn execute(&self, _: &[&HostList]) {
            unreachable!()
        }
    }
    pub mod sendprep {
        use super::*;
        fn mode() -> u8 {
            MODE.get()
        }
        fn line_due() {}
        fn add(_: usize, _: u64) {}
        fn protect_readback(_: &[This]) -> bool {
            PROTECT.get()
        }
        struct Plan {
            bounds: Vec<usize>,
            hosts: Vec<usize>,
        }
        fn plan(lists: &[This]) -> Plan {
            // The one-list case needs no split. For two lists, exercise both
            // split execution and refusal by the live readback guard.
            if !cfg!(baseline) {
                assert!(lock(&Q.pending).is_none());
            }
            Plan {
                bounds: (0..=lists.len()).collect(),
                hosts: vec![1; lists.len()],
            }
        }
        // SENDPREP
    }
}
// QUEUE

#[test]
fn older_submission_precedes_both_parts_of_a_cut() {
    let mut inversions = 0;
    let mut cases = 0;
    for mode in [0, 1, 2] {
        for merge in [false, true] {
            for cut in [false, true] {
                for prior in [false, true] {
                    for first in 0..=2 {
                        for protect in [false, true] {
                            MODE.set(mode);
                            MERGE.set(merge);
                            CUT.set(cut);
                            PROTECT.set(protect);
                            let q = 1usize as This;
                            let mut want = Vec::new();
                            if prior {
                                submit_cut(q, &[10usize as This]);
                                want.push(10);
                            }
                            let mut lists = vec![];
                            for x in 20..20 + first {
                                lists.push(x as This);
                                want.push(x);
                            }
                            lists.push(30usize as This);
                            want.push(30);
                            submit_cut(q, &lists);
                            assert!(!ORDER.with_borrow(|out| out.contains(&30)));
                            release_held(true, Releaser::Queue);
                            let got = ORDER.replace(Vec::new());
                            let fallback = mode == 2 && first > 1 && protect;
                            if cfg!(baseline)
                                && prior
                                && mode != 0
                                && merge
                                && !cut
                                && first > 0
                                && !fallback
                            {
                                // The original implementation sends the prefix before list 10.
                                want[..=first].rotate_left(1);
                                inversions += 1;
                            }
                            assert_eq!(
                                got, want,
                                "mode {mode}, merge {merge}, merge_cut_first {cut}, prior {prior}, first {first}, protect {protect}"
                            );
                            assert!(lock(&Q.pending).is_none());
                            assert!(lock(&PENDING_QUEUES).is_empty());
                            cases += 1;
                        }
                    }
                }
            }
        }
    }
    assert_eq!(cases, 144);
    assert_eq!(inversions, if cfg!(baseline) { 7 } else { 0 });
    println!("{cases} synchronous cases, {inversions} expected order inversions");
}
"""


def read(path, base):
    if base:
        return subprocess.check_output(
            ["git", "show", f"{BASE}:{path.as_posix()}"], encoding="utf-8"
        )
    return path.read_text(encoding="utf-8")


def section(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start)]


def check(directory, base):
    code = read(QUEUE, base)
    sendprep = read(PLANNER, base)
    pieces = [
        section(code, "struct Pending {", "/// `JAXE_MERGE_SUBMISSIONS=0`"),
        section(code, "enum FlushWhy {", "/// Flushes every queue"),
        section(code, "fn submit_cut(", "/// Adds `what()`"),
    ]
    if "mod pending;" in code:
        # Support a checkout with the separate registry fix applied too.
        (directory / "pending.rs").write_text(
            read(QUEUE.parent / "queue" / "pending.rs", base), encoding="utf-8"
        )
        pieces.append("mod pending;")
    execute = "".join([
        section(sendprep, "const OFF:", "/// The switch"),
        section(sendprep, "const CALLS:", "static TOTAL:"),
        section(sendprep, "struct Call {", "/// `Host::submit`, on entry."),
    ])
    stage = "baseline" if base else "candidate"
    path = directory / f"{stage}.rs"
    binary = directory / f"{stage}.exe"
    source = HARNESS.replace("// SENDPREP", execute).replace("// QUEUE", "\n".join(pieces))
    path.write_text(source, encoding="utf-8")
    print(stage, flush=True)
    subprocess.run(
        ["rustc", "--edition=2024", "--test", "--cfg", stage, path, "-o", binary],
        check=True,
    )
    subprocess.run([binary, "--nocapture"], check=True, timeout=30)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        check(Path(tmp), True)
        check(Path(tmp), False)
