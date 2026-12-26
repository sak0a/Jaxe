"""Run from a Jaxe checkout with the queue lock candidate applied.

Both arms must reproduce a pre-existing window between detaching work and the
host send. A passing test reproduces this window. It does not establish an
actual GPU ordering error. The host send, queue and release guard are stubs.
The candidate also checks that each of 20,000 submissions is taken once.
"""

import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
QUEUE = Path("crates/jaxe-gpu/src/queue.rs")
PENDING = QUEUE.parent / "queue" / "pending.rs"

HARNESS = r"""
use std::sync::{Mutex, MutexGuard, Barrier, atomic::{AtomicUsize, Ordering}};

type This = *const ();
type Pending = usize;
struct Queue { pending: Mutex<Option<Pending>> }
static RELEASE: Mutex<()> = Mutex::new(());
enum Releaser { Present }
fn releasing(_: Releaser) -> MutexGuard<'static, ()> { lock(&RELEASE) }
enum FlushWhy { Present, Signal }
fn merge_on() -> bool { true }
fn lock<T>(x: &Mutex<T>) -> MutexGuard<'_, T> { x.lock().unwrap() }

static FLUSHED: AtomicUsize = AtomicUsize::new(0);
static TAKEN: Barrier = Barrier::new(2);
static CONTINUE: Barrier = Barrier::new(2);
fn flush_taken(p: Pending, _: FlushWhy) {
    // Pause before the mock host receives the detached submission.
    TAKEN.wait();
    CONTINUE.wait();
    FLUSHED.fetch_add(p, Ordering::SeqCst);
}

static QUEUE: Queue = Queue { pending: Mutex::new(Some(10)) };
fn queue(this: This) -> &'static Queue {
    assert_eq!(this as usize, 7);
    &QUEUE
}
static PENDING_QUEUES: Mutex<Vec<usize>> = Mutex::new(Vec::new());

#[test]
fn signal_flush_can_return_before_present_sends_detached_work() {
    lock(&PENDING_QUEUES).push(7);
    std::thread::scope(|s| {
        s.spawn(flush_all_pending);
        TAKEN.wait();
        flush_pending_why(7 as This, FlushWhy::Signal);
        let empty = lock(&QUEUE.pending).is_none();
        let sent = FLUSHED.load(Ordering::SeqCst);
        CONTINUE.wait();
        assert!(empty);
        assert_eq!(sent, 0);
    });
    assert!(lock(&PENDING_QUEUES).is_empty());
    assert_eq!(FLUSHED.load(Ordering::SeqCst), 10);
}
"""

CONSERVATION = r"""
mod pending;

#[test]
fn replacements_signals_and_presents_conserve_all_20000_ids() {
    let queue = Mutex::new(None);
    let list = Mutex::new(vec![2usize]); // Preserve a second queue's entry.
    let n = 20_000usize;
    let seen: Vec<_> = (0..=n).map(|_| AtomicUsize::new(0)).collect();
    let record = |value: Option<usize>| {
        if let Some(id) = value {
            seen[id].fetch_add(1, Ordering::Relaxed);
        }
    };
    let start = Barrier::new(3);
    std::thread::scope(|s| {
        s.spawn(|| {
            start.wait();
            for id in 1..=n {
                // Model submit_cut's replacement while holding the slot.
                let mut slot = lock(&queue);
                if let Some(old) = slot.take() {
                    lock(&list).retain(|&q| q != 1);
                    record(Some(old));
                }
                *slot = Some(id);
                lock(&list).push(1);
            }
        });
        s.spawn(|| {
            start.wait();
            for _ in 1..=n {
                record(pending::take_listed(&list, 1, || &queue));
            }
        });
        s.spawn(|| {
            start.wait();
            for _ in 1..=n {
                record(pending::take(&list, 1, &queue));
            }
        });
    });
    record(pending::take_listed(&list, 1, || &queue));
    assert!(lock(&queue).is_none());
    assert_eq!(*lock(&list), [2]);
    assert_eq!(seen[0].load(Ordering::Relaxed), 0);
    for id in 1..=n {
        assert_eq!(seen[id].load(Ordering::Relaxed), 1, "submission {id}");
    }
}
"""


def make_source(candidate):
    if candidate:
        source = QUEUE.read_text(encoding="utf-8")
    else:
        source = sp.check_output(["git", "show", f"{BASE}:{QUEUE.as_posix()}"], encoding="utf-8")

    def function(name):
        start = source.index(f"fn {name}(")
        return source[start:source.index("\n}", start) + 2] + "\n"

    rust = HARNESS + function("flush_all_pending") + function("flush_pending_why")
    return rust + (CONSERVATION if candidate else "")


def main():
    if not PENDING.is_file():
        raise SystemExit("Check out the queue lock candidate before running this probe.")
    with TemporaryDirectory() as temp:
        dest = Path(temp)
        for label in ("baseline", "candidate"):
            candidate = label == "candidate"
            print(label, flush=True)
            if candidate:
                (dest / "pending.rs").write_bytes(PENDING.read_bytes())
            src = dest / f"{label}.rs"
            src.write_text(make_source(candidate), encoding="utf-8")
            binary = dest / (label + (".exe" if os.name == "nt" else ""))
            sp.run(["rustc", "--edition=2024", "--test", src, "-o", binary], check=True)
            sp.run([binary, "--test-threads=1"], check=True, timeout=60)
        print("Both revisions reproduced the detached-work window in the stub host.")


if __name__ == "__main__":
    main()
