"""Challenge #9 and #14 with deterministic allocation and capacity cases.

Run from a Jaxe clone with all four pinned revisions, including the exact
cloud-validation kit. No working tree files, game or device are required.
"""
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
PLANNER = "5ab34ebfe5bdf04b8f9d76de70d21f6757f7a551"
PSO = "e266d4102330dbba446627cb88451462d603e251"
TESTS = "dd44c6c01f118bd985fb0bfcb5d4a4f18abb86c4"

RANGES = r"""
thread_local! {
    static PEAK: Cell<usize> = const { Cell::new(0) };
    static INPUTS: Cell<usize> = const { Cell::new(0) };
}
fn sample(plan: fn(&[This]) -> Vec<usize>, lists: &[This])
    -> (Vec<usize>, [u64;22], u64, usize, usize) {
    PEAK.set(0);
    INPUTS.set(0);
    let (cuts, counts, joins) = observe(plan, lists);
    (cuts, counts, joins, INPUTS.get(), PEAK.get())
}
fn main() {
    for n in [8,16,64,88] {
        for width in [1,16,32,64,128,2048] {
            for parts in [2,3,8] {
                PARTS.set(parts);
                // Maps to short, repeated, fully overlapping refresh intervals.
                let s = Summary {
                    weight: 256,
                    reads: vec![(1, 0, 64, 0);width],
                    writes: vec![(1, 0, 64);width],
                    ..Summary::default()
                };
                let v = vec![s;n];
                let lists: Vec<_> = v.iter().map(|s| This(Some(s))).collect();
                let (before, ra, ja, sa, ca) = sample(old::planner::split_points, &lists);
                let (after, rb, jb, sb, cb) = sample(new::planner::split_points, &lists);
                assert_eq!((before,ra), (after,rb));
                assert!(jb <= ja && sb <= sa);
                if n==64 && parts==2 {
                    println!("64 lists × {width} reads + {width} writes: joins {ja}->{jb}, sort inputs {sa}->{sb}, peak slots per vector {ca}->{cb}");
                }
            }
        }
    }
}
"""

CHURN = r"""
pub fn run() {
    let jobs: Vec<_> = (0..12000).map(|_| Pending::new(
        vec![shader("vertex", &[]), shader("pixel", &[])], None
    )).collect();
    for workers in [1,8,24,32] {
        let mut q = Queue::new();
        q.compiling.reserve(2*workers);
        q.started.reserve(2*jobs.len());
        let mut peak = 0;
        let calls = allocations(|| {
            for (i, job) in jobs.iter().enumerate() {
                let w=i%workers;
                q.done(w);
                q.starts(w,job);
                // A reserved retry, no keys of its own.
                q.done(workers);
                assert_eq!(q.compiling_keys.len(), 2*(i+1).min(workers));
                assert_eq!(q.compiling_keys.len(),q.compiling.len());
                peak = peak.max(q.compiling_keys.capacity());
            }
        });
        for w in 0..workers-1 { q.done(w); }
        assert_eq!(q.compiling_keys.len(), 2);
        let tail = q.compiling_keys.capacity();
        q.done(workers-1);
        assert!(q.compiling_keys.is_empty());
        println!("{workers} workers: {calls} allocs, {peak} peak slots, {tail} with one owner, {} drained",
                 q.compiling_keys.capacity());
    }
}
}
"""


def read(rev, path):
    return subprocess.check_output(["git", "show", f"{rev}:{path}"], encoding="utf-8")


def kit(tmp, name):
    path = tmp / f"{name}.py"
    path.write_text(read(TESTS, f"reports/cloud-validation/probes/{name}.py"), encoding="utf-8")
    return runpy.run_path(str(path))


def execute(tmp, name, source):
    path, binary = tmp / f"{name}.rs", tmp / f"{name}.exe"
    path.write_text(source, encoding="utf-8")
    subprocess.run(["rustc", "--edition=2024", "-O", path, "-o", binary], check=True)
    print(name, flush=True)
    subprocess.run([binary], check=True, timeout=90)


def planner(tmp):
    p = kit(tmp, "planner")
    before, after = [read(r, p["PLANNER"].as_posix()) for r in (BASE, PLANNER)]
    source = p["COMMON"] + p["between"](before, "struct Summary {", "/// The summary of")
    for name, rev, plan in (("old", BASE, before), ("new", PLANNER, after)):
        source += p["module"](name, read(rev, p["HOST"].as_posix()), plan)
    marker = "ranges.sort_unstable();"
    assert source.count(marker) == 4
    source = source.replace(marker, """
        PEAK.set(PEAK.get().max(ranges.capacity()));
        INPUTS.set(INPUTS.get()+ranges.len());
        ranges.sort_unstable();
    """)
    execute(tmp, "planner", source + p["TESTS"].split("#[test]")[0] + RANGES)


def pso(tmp):
    p = kit(tmp, "pso")
    for rev in (BASE, PSO):
        src = read(rev, p["MAKE"].as_posix())
        body = p["HEADER"]
        for method in ("stage_keys", "computes"):
            i = src.index(f"    fn {method}(")
            body += src[i:src.index("\n    }", i)+6] + "\n"
        body += "}\n" + src[src.index("const NOT_QUEUED:"):src.index("static QUEUE:")]
        body += p["PROBE"].split("fn count_calls()")[0] + CHURN
        execute(tmp, "pso_" + rev[:7], body)


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        planner(Path(work))
        pso(Path(work))
