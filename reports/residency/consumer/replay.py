"""Run from the Jaxe root with Python 3.10+, Git and rustc (Rust 2024). No Cargo or GPU."""
import os
import subprocess
import tempfile
from pathlib import Path

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
HERE = Path(__file__).resolve().parent
SRC = Path("crates/jaxe-gpu/src")


def between(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at)]


def function(text, name, indent=""):
    at = text.index("fn " + name + "(")
    start = text.rindex("\n", 0, at) + 1
    stop = "\n" + indent + "}"
    return text[start:text.index(stop, at) + len(stop)] + "\n"


def extract(baseline):
    def get(name):
        path = SRC / (name + ".rs")
        if baseline:
            return subprocess.check_output(
                ["git", "show", f"{BASE}:{path.as_posix()}"], text=True
            )
        return path.read_text(encoding="utf-8")

    h, s, d, w = map(get, ["host", "shadow", "draw", "watch"])
    tables = [
        between(h, "enum Step {", "/// Host copies whose card buffer"),
        between(h, "type Closed = (", "/// Adds ranges not already present"),
        between(h, "struct CardCopy {", "#[cfg(test)]\n#[test]\nfn submission_writes"),
        between(h, "struct PlanItem {", "/// Diagnostics: a title buffer copy"),
        between(h, "fn touches(ranges:", "/// Whether anything is in the air."),
        between(h, "fn blocked_by_steps<", "/// [`late_blocked`] against"),
        function(d, "refresh_root_srv"),
    ]
    methods = [
        function(s, name, "    ")
        for name in (
            "offset_in", "left", "span", "only_held", "refresh_exact", "writes_stay",
            "closing", "writes_pending", "stale_why", "take_exact", "busy", "cut", "carded"
        )
    ]
    if not baseline:
        methods.extend(function(s, n, "    ") for n in ("clean_card", "can_forward_exact"))
    # Keep only the card branch of writing. The rest takes snapshots
    # for CPU-side resources that the positive test never declares as writers.
    writing = function(s, "writing", "    ")
    methods.append(writing[:writing.index("        }", writing.index("self.has_pending.store"))]
                   + "        }\n        unreachable!()\n    }")
    release = function(s, "copy_back_done", "    ")
    methods.append(release)
    helpers = [
        between(s, "#[derive(Default)]\nstruct Pending", "/// The merge of what the card wrote"),
        function(s, "holding_span"), function(s, "joined"), function(s, "outside"),
        function(s, "merge_piece"), function(s, "visit_runs_scalar"),
    ]
    run = h[h.index("    fn run_deferred("):]
    asking = h[h.index("        ASK_SCRATCH.with(|ask_cell|"):]
    chunks = {
        "HOST": "\n".join(tables),
        "SHADOW": "\n".join(helpers),
        "METHODS": "\n".join(methods),
        "DEFER": function(h, "defer_exact", "    "),
        "MEMO": function(d, "refresh_exact", "    "),
        "BATCH": between(h, "    fn entry(&mut self, shadow:", "    /// Whether a refresh of `shadow`"),
        "RUN": between(run, "                Step::Refresh(shadow, address, len, ask)",
                       "                Step::Run(work) | Step::Host(work)"),
        "ASK": between(asking, "        ASK_SCRATCH.with(|ask_cell|", "            // Steps planned for the card") + "    });",
        "WATCH": function(w, "asked"),
    }
    code = (HERE / "fixture.rs").read_text(encoding="utf-8")
    for key, value in chunks.items():
        marker = "// INSERT " + key + "\n"
        if code.count(marker) != 1:
            raise ValueError(key)
        code = code.replace(marker, value + "\n")
    return code


def main():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "test.rs"
        exe = Path(tmp) / ("fixture.exe" if os.name == "nt" else "fixture")
        for baseline in (True, False):
            src.write_text(extract(baseline), encoding="utf-8")
            subprocess.run(["rustc", "--edition=2024", "--test", src, "-o", exe], check=True)
            for enabled in ([False] if baseline else [False, True]):
                env = os.environ.copy()
                env.pop("JAXE_FORWARD_EXACT", None)
                if enabled:
                    env["JAXE_FORWARD_EXACT"] = "1"
                print(BASE[:7] if baseline else "candidate", "enabled" if enabled else "default", flush=True)
                subprocess.run([exe, "--test-threads=1", "--nocapture"], check=True, env=env)


if __name__ == "__main__":
    main()
