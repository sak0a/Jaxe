"""Exercise pinned synchronous queue code and replay an isolated prototype.

The prototype patch applies only to a temporary copy. No changes to the
checkout, title software, Windows SDK, game data or GPU are required.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess as sp
import argparse
import ast

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
LOCK = "82f563b4bfc61d02e79357e61fe911abaa37d3f7"
ORDER = "0d01d640ad05b2182c3fe97a7d1815aaf1c44ddb"
KIT = "dd44c6c01f118bd985fb0bfcb5d4a4f18abb86c4"
ROOT = Path("crates/jaxe-gpu/src")
HERE = Path(__file__).resolve().parent
PROTOTYPE = {
    "queue.rs": "ad7741f690e700e871aebd823a3d5d66094d51cf",
    "queue/dispatch.rs": "42adc8c2a74a2f4eff2deaa5c066020f989fc182",
}


def read(revision, path):
    source = ROOT / path
    if isinstance(revision, Path):
        if path in PROTOTYPE:
            return (revision / source).read_text(encoding="utf-8")
        revision = BASE
    return sp.check_output(["git", "show", f"{revision}:{source.as_posix()}"], encoding="utf-8")


def prepare(directory):
    dest = directory / ROOT / "queue.rs"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(read(BASE, "queue.rs").encode("utf-8"))
    sp.run(["git", "apply", "--no-index", HERE / "dispatch.patch"], cwd=directory, check=True)
    for path, want in PROTOTYPE.items():
        got = sp.check_output(
            ["git", "hash-object", "--no-filters", directory / ROOT / path], text=True
        ).strip()
        if got != want:
            raise ValueError(f"Unexpected prototype blob for {path}: {got}")


def section(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


def function(source, name, indent=""):
    i = source.index("fn " + name + "(")
    j = source.index("\n" + indent + "}", i) + len(indent) + 2
    return source[source.rfind("\n", 0, i) + 1:j] + "\n"


def build(directory, tag, rev):
    code = Path(__file__).with_name("chain.rs").read_text(encoding="utf-8")
    q = read(rev, "queue.rs")
    if tag == "combined":
        cut = function(q, "submit_cut")
        assert cut == function(read(BASE, "queue.rs"), "submit_cut")
        q = q.replace(cut, function(read(ORDER, "queue.rs"), "submit_cut"))
    modules = []
    (directory / "queue").mkdir()
    for name in ("pending", "dispatch"):
        if f"mod {name};" in q:
            modules.append(f"mod {name};")
            (directory / "queue" / f"{name}.rs").write_text(read(rev, f"queue/{name}.rs"), encoding="utf-8")
    h = read(rev, "host.rs")
    f = read(rev, "fence.rs")
    sections = {
        "MODULE": "\n".join(modules),
        "SLOT": next(line for line in q.splitlines() if line.startswith("    pending: std::sync::")),
        "QUEUE": (section(q, "struct Pending {", "/// `JAXE_MERGE_SUBMISSIONS=0`")
                  + section(q, "enum FlushWhy {", "const _: () = assert!(std::mem::offset_of!(Queue, kind)")
                  + "".join(function(q, fn) for fn in ("submit_cut", "hold", "signal", "signal_now"))),
        "FENCE": function(f, "set") + function(f, "signal"),
        "HOST": "".join(function(h, fn) for fn in ("line", "join_ranges", "join_copy_ranges", "late_signal", "landable")),
        "SUBMITTED": next(line for line in h.splitlines() if "let mut submitted = self.submitted.lock()" in line),
        "EXECUTE": function(h, "execute_late", "    "),
        "GLOBAL": "assert!(PENDING_QUEUES.try_lock().is_ok());",
    }
    for name, body in sections.items():
        assert code.count("// " + name + "\n") == 1, name
        code = code.replace("// " + name + "\n", body + "\n")
    path = directory / (tag + ".rs")
    binary = directory / (tag + ".exe")
    path.write_text(code, encoding="utf-8")
    print(tag, "prototype" if isinstance(rev,Path) else rev, flush=True)
    sp.run(["rustc", "--edition=2024", "--cfg", tag, "--test", path, "-o", binary], check=True)
    sp.run([binary, "--nocapture", "--test-threads=1"], check=True, timeout=45)


def cut_fixture(directory, rev, integrated):
    """Reuse the 144-case #13 fixture, adapting only its pending-slot scaffold."""
    probe = sp.check_output(
        ["git", "show", f"{KIT}:reports/cloud-validation/probes/order.py"], encoding="utf-8"
    )
    code, = [ast.literal_eval(n.value) for n in ast.parse(probe).body if isinstance(n, ast.Assign)
             and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "HARNESS"]
    queue = read(rev, "queue.rs")
    if integrated:
        # Isolate the #13 change in the synchronous non-merging branch.
        base = read(BASE, "queue.rs")
        order = read(ORDER, "queue.rs")
        old = section(base, "} else if !crate::host::sendprep::execute(", "\n    } else if first > 0 {")
        new = section(order, "} else {\n            // With JAXE_MERGE_CUT_FIRST", "\n    } else if first > 0 {")
        assert queue.count(old) == 1
        queue = queue.replace(old, new)
    code = code.replace("pending: Mutex<Option<Pending>>", "pending: std::sync::OnceLock<dispatch::Slot<Pending>>")
    code = code.replace("pending: Mutex::new(None)", "pending: std::sync::OnceLock::new()")
    code = code.replace("lock(&Q.pending).is_none()", "Q.pending.get().is_none_or(|s|lock(s).is_none())")
    code = code.replace("PENDING_QUEUES: Mutex<Vec<usize>>", "PENDING_QUEUES: dispatch::Registry<Pending>")
    (directory / "dispatch.rs").write_text(read(rev, "queue/dispatch.rs"), encoding="utf-8")
    queue_code = ("mod dispatch;\n"
                  + section(queue, "struct Pending {", "/// `JAXE_MERGE_SUBMISSIONS=0`")
                  + section(queue, "enum FlushWhy {", "/// Flushes every queue")
                  + function(queue, "submit_cut"))
    send = read(BASE, "host/sendprep.rs")
    prep = (section(send, "const OFF:", "/// The switch")
            + section(send, "const CALLS:", "static TOTAL:")
            + section(send, "struct Call {", "/// `Host::submit`, on entry."))
    code = code.replace("// QUEUE", queue_code).replace("// SENDPREP", prep)
    path = directory / "cut.rs"
    binary = directory / "cut.exe"
    path.write_text(code, encoding="utf-8")
    print("prototype plus #13" if integrated else "prototype alone, expect #13 gap", flush=True)
    sp.run(["rustc", "--edition=2024", "--cfg", "candidate" if integrated else "baseline",
            "--test", path, "-o", binary], check=True)
    sp.run([binary, "--nocapture", "--test-threads=1"], check=True, timeout=45)


if __name__ == "__main__":
    options = {"base": BASE, "lockfix": LOCK, "orderfix": ORDER, "combined": LOCK,
               "ordered": None, "cuts": None}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=options, action="append")
    selected = parser.parse_args().only
    for name, revision in options.items():
        if selected and name not in selected:
            continue
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            if revision is None:
                prepare(directory)
                revision = directory
            if name == "cuts":
                for integrated in (False, True):
                    cut_fixture(directory, revision, integrated)
            else:
                build(directory, name, revision)
