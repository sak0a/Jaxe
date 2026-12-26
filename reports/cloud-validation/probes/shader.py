"""Run from the root of the shader PR checkout with Git and Rust 2024.

First run cargo build --locked -p jaxe-shader --lib with the same toolchain.
Both commands honor CARGO_TARGET_DIR (defaults to target). The comparison
reuses that native debug library for both revisions. Only the unused D3D12
binding plan is stubbed. Results are decoder and allocator requests on synthetic
inputs, not timing, live memory use, or a full shader translation benchmark.
"""

import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
PIPELINE = Path("crates/jaxe-gpu/src/pipeline.rs")


def extract(source, first, after):
    start = source.index(first)
    return source[start:source.index(after, start)]


def module(source, name, classifiers):
    translated = extract(source, "pub(crate) struct Translated {", "impl Shader {")
    native = extract(source, "pub(super) fn native_half(", "/// The console's ray-tracing structure builder")
    return f"mod {name} {{\nuse super::*;\n{translated}\n{native}\n{classifiers}\n}}\n"


def main():
    debug = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "debug"
    library = debug / "libjaxe_shader.rlib"
    if not library.is_file():
        raise SystemExit(f"Missing {library}. Run cargo build --locked -p jaxe-shader --lib first.")
    old = sp.check_output(["git", "show", f"{BASE}:{PIPELINE.as_posix()}"], encoding="utf-8")
    new = PIPELINE.read_text(encoding="utf-8")
    stores = (PIPELINE.parent / "pipeline/stores.rs").read_text(encoding="utf-8")
    source = Path(__file__).with_name("harness.rs").read_text(encoding="utf-8")
    source += module(old, "base", extract(old, "fn stores(program:", "#[repr(C)]\nstruct Pipeline"))
    source += module(new, "head", f"mod stores {{\n{stores}\n}}")
    with TemporaryDirectory() as output:
        path = Path(output) / "shader.rs"
        path.write_text(source, encoding="utf-8")
        cmd = [
            "rustc", "--edition=2024", "-O", "-Adead_code",
            f"-Ldependency={debug / 'deps'}", "--extern", f"real_shader={library}", str(path),
        ]
        for name, options in [("units", ["--test"]), ("compare", [])]:
            binary = Path(output) / (name + (".exe" if os.name == "nt" else ""))
            sp.run([*cmd, *options, "-o", binary], check=True)
            sp.run([binary], check=True)


if __name__ == "__main__":
    main()
