"""Run from the root of the RT scratch PR checkout with Git and Rust 2024.

This compares accepted build shapes only. The original loop records barrier
positions and hazard reasons in place of its D3D12 calls. Scratch sizes are
synthetic requested bytes. Actual allocation, mapping, list replay and driver
synchronization need separate GPU testing.
"""

import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

BASE = "ea616edb5ce8159b25ef49859bce68cf57e6114b"
RT = Path("crates/jaxe-gpu/src/rt.rs")


def extract(source, first, after):
    start = source.index(first)
    return source[start:source.index(after, start)]


def functions(source):
    return (
        extract(source, "fn batch_full(", "#[test]")
        + extract(source, "#[derive(Clone, Copy, Debug)]\nstruct Shape", "/// Barriers put between builds")
    )


def baseline(source):
    record = extract(source, "            if since < i {", "            desc.ScratchAccelerationStructureData")
    record = record.replace("l4.ResourceBarrier(&[uav_barrier()]);", "barrier = true;")
    record = record.replace("hazard_seen(h);", "why = Some(h as usize);")
    allocate = extract(source, "scratch_at.push(Err(scratch_len));", "                }")
    return "mod baseline {\n" + functions(source) + r"""
pub(super) fn run(ss: &[super::Shape], guard: bool, serial: bool) -> (Vec<(bool, Option<usize>)>, u64) {
    let shapes: Vec<_> = ss.iter().map(|s| Shape {
        top: s.top,
        dest: s.dest,
        scratch: s.scratch.map(|a| (a, s.need)),
    }).collect();
    let mut res = vec![];
    let mut since = 0;
    let mut scratch_len = 0u64;
    let mut scratch_at: Vec<Result<u64, u64>> = Vec::new();
    for i in 0..shapes.len() {
        let mut barrier = false;
        let mut why = None;
        if shapes[i].scratch.is_none() {
            let need = ss[i].need;
""" + allocate + "\n        }\n" + record + r"""
        res.push((barrier, why));
    }
    (res, scratch_len)
}
}
"""


TESTS = r"""
#[test]
fn private_scratch_bytes() {
    let builds: Vec<_> = (0..128).map(|i| Shape {
        top: false,
        dest: (i * 256, 256),
        scratch: None,
        need: 1 << 20,
    }).collect();
    for (guard, serial, width) in [(true, false, 4), (false, true, 1), (false, false, 128)] {
        let (barriers, old) = baseline::run(&builds, guard, serial);
        let (steps, peak) = build_scratch::plan(&builds, guard, serial).unwrap();
        assert_eq!(old, 128 << 20);
        assert_eq!(peak, width << 20);
        assert_eq!(steps.len(), barriers.len());
        for (step, saved) in steps.iter().zip(&barriers) {
            assert_eq!((step.barrier, step.hazard.map(|h| h as usize)), *saved);
        }
        let count = barriers.iter().filter(|x| x.0).count();
        println!("guard={guard} serial={serial} barriers={count} requested bytes {old} -> {peak}");
    }
}

#[test]
fn old_vs_new() {
    let mut seed = 0x7f6d89235baf1234u64;
    let mut random = || { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; seed };
    let mut count = 0;
    for run in 0..1024 {
        let mut shapes = vec![];
        for i in 0..1 + random() % 256 {
            if random() % 7 == 0 { continue; }
            let top = run % 5 == 1 && random() % 3 == 0;
            let at = if run % 5 == 2 { i * 512 } else { random() % 256 * 256 };
            let scratch = (run % 5 != 2 && random() % 5 < 2)
                .then(|| (random() % 128) * 256 + 0x100000);
            let need = (random() % 2048).max(1);
            shapes.push(Shape { top, dest: (at, 1 + random() % 512), scratch, need });
        }
        for (guard, serial) in [(true, true), (false, true), (true, false), (false, false)] {
            let (before, old) = baseline::run(&shapes, guard, serial);
            let (steps, peak) = build_scratch::plan(&shapes, guard, serial).unwrap();
            assert_eq!(before.len(), steps.len());
            assert!(peak <= old);
            let mut max = 0;
            let mut bytes = 0;
            for (i, (b, s)) in before.iter().zip(&steps).enumerate() {
                assert_eq!(*b, (s.barrier, s.hazard.map(|h| h as usize)));
                if b.0 { bytes = 0; }
                if let Some(at) = shapes[i].scratch {
                    assert_eq!(s.address(0x20000000), at);
                } else {
                    assert_eq!(s.address(0x20000000), 0x20000000 + bytes);
                    bytes += (shapes[i].need + 255) & !255u64;
                    max = max.max(bytes);
                }
                count += 1;
            }
            assert_eq!(peak, max);
        }
    }
    println!("compared {count} accepted shapes across 4096 lists");
}
"""


def main():
    old = sp.check_output(["git", "show", f"{BASE}:{RT.as_posix()}"], encoding="utf-8")
    new = RT.read_text(encoding="utf-8")
    planner = (RT.parent / "rt/build_scratch.rs").read_text(encoding="utf-8")
    # Include the portable hazard tests, excluding device setup.
    hazards = extract(new, "mod hazard_tests {", "    #[test]\n    fn rays_found") + "}\n"
    source = functions(new) + f"mod build_scratch {{\n{planner}\n}}\n"
    source += hazards + baseline(old) + TESTS
    with TemporaryDirectory() as output:
        path = Path(output) / "rt.rs"
        path.write_text(source, encoding="utf-8")
        binary = Path(output) / ("probe.exe" if os.name == "nt" else "probe")
        sp.run(["rustc", "--edition=2024", "--test", "-Adead_code", path, "-o", binary], check=True)
        sp.run([binary, "--nocapture", "--test-threads=1"], check=True)


if __name__ == "__main__":
    main()
