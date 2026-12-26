"""Generate an isolated packed BC1 producer, prove row equivalence and optionally time it."""
import argparse
import hashlib
from pathlib import Path
import subprocess as sp
import tempfile

from run import HERE, prepare


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"source boundary changed: {old}")
    return text.replace(old, new)


def generate(original):
    lo = original.index("fn checkpoint(records:")
    hi = original.index("#[test]", original.index("pub fn bc1_gpu_records(", lo))
    body = original[lo:hi]
    for old, new in [
        ("fn checkpoint(records: &[[u32; 4]]", "fn compact_checkpoint(records: &[[u32; 3]]"),
        ("let parent = records[at];", "let parent = expand(records[at]);"),
        ("pub fn bc1_gpu_records(", "fn compact_records("),
        ("Result<(Vec<[u32; 4]>, usize)", "Result<(Vec<[u32; 3]>, usize)"),
        ("records.push([0; 4]);", "records.push([0; 3]);"),
        ("records.push(pack(b.ep, b.ix, 0));", "records.push(compact_row(pack(b.ep, b.ix, 0)));"),
        ("checkpoint(&records,", "compact_checkpoint(&records,"),
        ("records.push(row);", "records.push(compact_row(row));"),
    ]:
        body = replace_once(body, old, new)
    return body


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--time", action="store_true", help="time after verifying, pin process externally")
    cli.add_argument("--release-deps", action="store_true", help="use O3 release dependencies without LTO")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        src, lib = prepare(tmp, args.release_deps)
        module = src / "bcpack.rs"
        base = module.read_text()
        module.write_text(base + "\n" + (HERE / "producer.rs").read_text() + "\n" + generate(base))
        (src / "main.rs").write_text("mod bcpack; fn main() { bcpack::compare(); }")
        sp.run(["rustc", "--edition=2024", "-O", "-Adead_code", "src/main.rs", "-o", "producer",
                "--extern", f"fast_bcpack={lib}", "-L", f"dependency={lib.parent}"], cwd=tmp, check=True)
        print("SHA256", hashlib.sha256((tmp / "producer").read_bytes()).hexdigest(), flush=True)
        for blocks in ("1024", "32768", "32769", "262144"):
            sp.run(["./producer", blocks, "check"], cwd=tmp, check=True)
        if args.time:
            for order in ("ABBAABBA", "ACCAACCA"):
                for blocks in ("32768", "262144"):
                    for arm in order:
                        sp.run(["./producer", blocks, arm], cwd=tmp, check=True)
