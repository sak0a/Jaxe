"""Compile the engine's exact Sample::log call in an isolated Linux test crate."""
import argparse
from pathlib import Path
import re
import subprocess as sp
import tempfile

from triage import PHASES

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "crates/jaxe-gpu/src"


def generate(target):
    zones = (SRC / "submitzones.rs").read_text()
    start = zones.index("pub(crate) const NAMES:")
    names = zones[start:zones.index("];", start) + 2]
    if re.findall(r'"([a-z_]+)"', names) != PHASES:
        raise ValueError("submitzones order changed")
    source = (SRC / "frame_trace.rs").read_text()
    sample = source[source.index("#[derive(Default)]\nstruct Sample {"):
                    source.index("// Keep ordinary frames")]
    if "fn log(&self)" not in sample:
        raise ValueError("missing Sample::log")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # Reuse the repository's locked dependencies and the default fmt subscriber.
        source = "mod submitzones { " + names + " }\n" + sample + r'''
fn main() {
    tracing_subscriber::fmt().with_ansi(true).init();
    for frame in 1..=64 {
        let slow = frame % 4 == 0;
        let mut sample = Sample {
            frame, mark: if frame > 32 { 1 } else { 0 },
            interval: if slow { 22_000 } else { 12_000 },
            preparing: if slow { 1_800 } else { 1_200 },
            gpu: if slow { 6_000 } else { 100 },
            gpu_busy_est_us: (frame != 1).then_some(10_000),
            upload_pending: slow.then_some(524_288),
            spike: slow, ..Default::default()
        };
        sample.delta[0] = 4_000;
        sample.delta[3] = 1;
        sample.delta[6] = 80_000;
        sample.stages[2] = if slow { 3_120 } else { 120 };
        sample.log();
    }
}
'''
        cargo = (ROOT / "Cargo.lock").read_text()
        (work / "Cargo.lock").write_text(cargo)
        versions = [re.search('name = "' + name + '"\nversion = "([^"]+)"', cargo)[1]
                    for name in ("tracing", "tracing-subscriber")]
        (work / "Cargo.toml").write_text(f'''[package]
name = "jaxe-sample-fixture"
version = "0.1.0"
edition = "2024"
[dependencies]
tracing = "={versions[0]}"
tracing-subscriber = "={versions[1]}"
''')
        (work / "src").mkdir()
        (work / "src/main.rs").write_text(source)
        data = sp.check_output(["cargo", "run", "--quiet"], cwd=work)
        with target.open("xb") as f:
            f.write(data)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("new_log", type=Path)
    generate(ap.parse_args().new_log)
