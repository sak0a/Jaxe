"""Run from the root of a Jaxe checkout with the queue lock patch applied.

Exercise the real present loop. Use try_lock at slot lookup so a reversed
lock order fails deterministically without creating a deadlocked process.
The queue, release guard and host send are stand-ins. This checks registry
ownership and release protection, without asserting GPU submission order.
"""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
QUEUE = Path("crates/jaxe-gpu/src/queue.rs")
PENDING = QUEUE.parent / "queue" / "pending.rs"
EXPECTED_FAILURE = "registry held while accessing slot"

HARNESS = r"""
use std::sync::{Mutex, MutexGuard, atomic::{AtomicUsize, Ordering}};

type This = *const ();
type Pending = usize;
struct Queue { pending: Mutex<Option<Pending>> }
enum Releaser { Present }
enum FlushWhy { Present }
static RELEASE: Mutex<()> = Mutex::new(());
static QUEUE: Queue = Queue { pending: Mutex::new(Some(10)) };
static PENDING_QUEUES: Mutex<Vec<usize>> = Mutex::new(Vec::new());
static FLUSHED: AtomicUsize = AtomicUsize::new(0);

fn merge_on() -> bool { true }
fn lock<T>(x: &Mutex<T>) -> MutexGuard<'_, T> { x.lock().unwrap() }
fn releasing(_: Releaser) -> MutexGuard<'static, ()> { lock(&RELEASE) }

fn flush_taken(p: Pending, _: FlushWhy) {
    assert!(RELEASE.try_lock().is_ok(), "release lock over host send");
    FLUSHED.fetch_add(p, Ordering::SeqCst);
}

fn queue(this: This) -> &'static Queue {
    assert_eq!(this as usize, 7);
    assert!(RELEASE.try_lock().is_err(), "lookup without release protection");
    assert!(PENDING_QUEUES.try_lock().is_ok(), "registry held while accessing slot");
    &QUEUE
}

#[test]
fn present_slot_lookup_is_protected_but_registry_is_available() {
    lock(&PENDING_QUEUES).push(7);
    flush_all_pending();
    flush_all_pending();
    assert!(lock(&PENDING_QUEUES).is_empty());
    assert_eq!(FLUSHED.load(Ordering::SeqCst), 10);
    assert!(lock(&QUEUE.pending).is_none());
}
"""


def present_loop(text):
    start = text.index("fn flush_all_pending(")
    return text[start:text.index("\n}", start) + 2]


def check(directory, name, text, module):
    source = directory / f"{name}.rs"
    binary = directory / f"{name}.exe"
    source.write_text(HARNESS + module + present_loop(text), encoding="utf-8")
    subprocess.run(
        ["rustc", "--edition=2024", "--test", source, "-o", binary], check=True
    )
    result = subprocess.run(
        [binary], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30
    )
    if name == "baseline":
        if result.returncode == 0 or EXPECTED_FAILURE not in result.stdout:
            raise SystemExit(f"Expected the base revision to reproduce the lock inversion.\n{result.stdout}")
        print(f"Base {BASE[:7]} reproduced the expected failure ({EXPECTED_FAILURE}).")
    else:
        print(result.stdout)
        result.check_returncode()


def main():
    base = subprocess.check_output(
        ["git", "show", f"{BASE}:{QUEUE.as_posix()}"], encoding="utf-8"
    )
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        check(directory, "baseline", base, "")
        (directory / "pending.rs").write_bytes(PENDING.read_bytes())
        check(directory, "candidate", QUEUE.read_text(encoding="utf-8"), "mod pending;\n")


if __name__ == "__main__":
    main()
