"""Compile the isolated indexed-run probe and execute only with CPU Vulkan."""
import argparse
import copy
import hashlib
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "tools"))
from gpu_replay import recurring_sequences


def triplet(out):
    def row(draw, count, instances, first, base, start):
        sig = dict(programs=[["vertex", "observe"], ["pixel", "observe"]], vertex=[],
                   index=["fixture", 0], topology="TriangleList", vertex_offset=0,
                   first_index=first, base_vertex=base, first_instance=start)
        return dict(draw=draw, indices=count, instances=instances, indexed=True, signature=sig)
    a = dict(records=[row(1, 3, 2, 0, -3, 1), row(2, 6, 1, 3, -3, 0), row(3, 3, 2, 21, 0, 1)])
    b = copy.deepcopy(a)
    for record in b["records"]:
        record["draw"] += 13
    match, = recurring_sequences([a, b])
    if match["first_draws"] != [[1], [14]]:
        raise ValueError("unexpected triplet")
    b["records"][1]["signature"]["index"][1] += 4
    if recurring_sequences([a, b]):
        raise ValueError("changed binding matched")
    data = b"".join(struct.pack("<IIIiI", count, instances, sig["first_index"],
                                sig["base_vertex"], sig["first_instance"])
                    for sig, count, instances in match["commands"])
    (out / "triplet.bin").write_bytes(data)


def shaders(out):
    for stem, entry, stage in [("assemble", "main", "cs"), ("observe", "vertex", "vs"),
                               ("observe", "pixel", "ps")]:
        cmd = ["dxc", "-O3", "-T", stage + "_6_6", "-E", entry, "-HV", "2021",
               HERE / (stem + ".hlsl")]
        sp.run(cmd + ["-Fo", entry + ".dxil"], cwd=out, check=True)
        sp.run(["dxv", entry + ".dxil"], cwd=out, check=True)
        sp.run(cmd + ["-spirv", "-fspv-target-env=vulkan1.2", "-fvk-u-shift", "2", "0",
                      "-Fo", entry + ".spv"], cwd=out, check=True)
        sp.run(["spirv-val", "--target-env", "vulkan1.2", entry + ".spv"], cwd=out, check=True)


def icd(path, name, **options):
    driver = str((path / (name + "_icd.json")).resolve(strict=True))
    env = dict(os.environ, VK_DRIVER_FILES=driver, VK_ICD_FILENAMES=driver,
               MESA_SHADER_CACHE_DISABLE="true")
    for k in ("RADV_DEBUG", "RADV_FORCE_FAMILY", "VK_INSTANCE_LAYERS", "VK_ADD_DRIVER_FILES"):
        env.pop(k, None)
    return dict(env, **options)


def execute(out, path):
    env = icd(path, "lvp", VK_KHRONOS_VALIDATION_SYNCVAL_SHADER_ACCESSES_HEURISTIC="true")
    for mode in ("omit", "replay"):
        p = sp.run(["./probe", mode], cwd=out, env=env, text=True, capture_output=True)
        log = p.stdout + p.stderr
        (out / (mode + ".txt")).write_text(log)
        if p.returncode or "VUID-" in log:
            raise RuntimeError(f"{mode} exit {p.returncode} {log[:2000]}")
        if mode == "omit":
            if "SYNC-HAZARD-READ-AFTER-WRITE" not in log or "vkCmdDrawIndexedIndirectCount" not in log:
                raise RuntimeError(f"missing barrier escaped: {log[:2000]}")
            print("detected missing compute to indirect dependency (record only)")
        elif (p.stderr or "SYNC-HAZARD" in log or "Validation Error" in log or
              log.count("direct packed gpu") != 9 or log.count("detected ") != 7 or
              "passed indexed runs" not in log):
            raise RuntimeError(log[:2000])
        else:
            print(log, end="")


def run(out, args):
    triplet(out)
    shaders(out)
    sp.run(["g++", "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror",
            HERE / "probe.cpp", "-l:libvulkan.so.1", "-o", "probe"], cwd=out, check=True)
    print("probe SHA256", hashlib.sha256((out / "probe").read_bytes()).hexdigest())
    if not args.cpu_only:
        for family in ("navi21", "navi31", "gfx1201"):
            env = icd(args.icds, "radeon", RADV_FORCE_FAMILY=family, RADV_DEBUG="shaders,shaderstats")
            proc = sp.run(["./probe", "compile"], cwd=out, env=env, text=True,
                          capture_output=True, check=True)
            (out / (family + ".txt")).write_text(proc.stdout + proc.stderr)
            if family.upper() not in proc.stdout or proc.stderr.count("s_endpgm") < 3:
                raise RuntimeError("unexpected target or no ISA")
            print("compiled only", proc.stdout.strip())
    execute(out, args.icds)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, help="new directory for binaries and logs")
    cli.add_argument("--icds", type=Path, default=Path("/usr/share/vulkan/icd.d"))
    cli.add_argument("--cpu-only", action="store_true", help="skip RADV null compilation")
    args = cli.parse_args()
    if args.out:
        args.out.mkdir()
        run(args.out.resolve(), args)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), args)
