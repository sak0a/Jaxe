"""Measure the two writer loops in warmed, ordinary RAM. Pin a CPU before starting."""
import hashlib
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

source = Path(sys.argv[1]) / "crates/jaxe-gpu/src/gpu_decode/compact.rs"
with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    shutil.copyfile(source, tmp / "compact.rs")
    shutil.copyfile(Path(__file__).with_suffix(".rs"), tmp / "cpu.rs")
    sp.run(["rustc", "-O", "--edition=2024", "cpu.rs"], cwd=tmp, check=True)
    print("SHA256", hashlib.sha256((tmp / "cpu").read_bytes()).hexdigest(), flush=True)
    for blocks in ("32768", "262144"):
        for arm in "ABBAABBA":
            sp.run(["./cpu", blocks, arm], cwd=tmp, check=True)
