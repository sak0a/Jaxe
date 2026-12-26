"""Compile the Jaxe BC1 kernel and submit all three arms to CPU Vulkan with sync validation."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess as sp
import tempfile

from schedule import ARMS, CASES, Plan

HERE = Path(__file__).resolve().parent
KERNEL = HERE.parents[2] / "crates/jaxe-gpu/src/gpu_decode.rs"
PIN = "d287054b42e5a7397d3017cb721ab5cef6a9765ca4b024060e546c90a27837d2"


def compile_probe(out):
    source = KERNEL.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(source).hexdigest() != PIN:
        raise ValueError("review changed BC1 source before replay")
    shader = source.split(b'const SHADER: &str = r#"', 1)[1].split(b'"#;', 1)[0]
    (out / "decode.hlsl").write_bytes(shader)
    sp.run(["dxc", "-O3", "-T", "cs_6_6", "-E", "main", "-HV", "2021", "decode.hlsl",
            "-spirv", "-fspv-target-env=vulkan1.2", "-fvk-t-shift", "1", "0",
            "-fvk-u-shift", "2", "0", "-Fo", "decode.spv"], cwd=out, check=True)
    sp.run(["spirv-val", "--target-env", "vulkan1.2", "decode.spv"], cwd=out, check=True)
    sp.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O1",
            HERE / "flight.cpp", "-l:libvulkan.so.1", "-o", "flight"], cwd=out, check=True)
    for name in ("flight", "decode.spv"):
        print(name, hashlib.sha256((out / name).read_bytes()).hexdigest())


def check(out, driver):
    env = dict(os.environ, VK_DRIVER_FILES=driver, VK_ICD_FILENAMES=driver,
               VK_KHRONOS_VALIDATION_SYNCVAL_SHADER_ACCESSES_HEURISTIC="true",
               MESA_SHADER_CACHE_DISABLE="true")
    for key in ("VK_INSTANCE_LAYERS", "VK_ADD_DRIVER_FILES", "VK_LOADER_LAYERS_DISABLE"):
        env.pop(key, None)

    def invoke(rows, fault="none", expect=None):
        proc = sp.run(["./flight", fault], cwd=out, env=env, input="\n".join(rows) + "\n",
                      capture_output=True, text=True, timeout=60)
        if expect:
            if proc.returncode != 2 or proc.stderr.strip() != f"stopped: {expect}" or proc.stdout:
                raise RuntimeError(f"control {fault}: {proc}")
            print("detected", expect)
        elif proc.returncode or proc.stderr or len(proc.stdout.splitlines()) != 1:
            raise RuntimeError(f"replay failure: {proc}")
        return proc.stdout.strip()

    for name, case in CASES.items():
        for arm in ARMS:
            plan = Plan.for_arm(case, arm).build()
            text = invoke(plan.replay())
            expected = 5 * case.frames + 2 * plan.discards
            if (not text.startswith(f"frames={case.frames} submitted={expected} discarded={plan.discards} ")
                    or not text.endswith(" queues_used=1")):
                raise RuntimeError(text)
            print(name, arm, text)

    plan = Plan(CASES["steady"], True).build()
    for fault, expected in (("asset", "BC1 mismatch"), ("history", "history mismatch"),
                            ("hud", "HUD mismatch")):
        invoke(plan.replay(), fault, expected)
    # Reject the invalid operation before submitting it.
    rows = list(plan.replay())
    scene = rows[3].split()
    if scene[0] != "scene" or scene[-2] != "1":
        raise RuntimeError("fixture changed")
    scene[-2] = "0"
    rows[3] = " ".join(scene)
    invoke(rows, expect="producer dependency")
    rows = list(plan.replay())
    rows[8], rows[9] = rows[9], rows[8]  # latch input 2 before observing frame 1
    invoke(rows, expect="wrong latch")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--icd", type=Path, default=Path("/usr/share/vulkan/icd.d/lvp_icd.json"))
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        compile_probe(Path(tmp))
        check(Path(tmp), str(args.icd.resolve(strict=True)))
