"""Measure host recording only on Linux. No submit in any timed iteration."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess as sp
from run import HERE, icd, shaders, triplet


def check(out, path):
    env = icd(path, "lvp", VK_KHRONOS_VALIDATION_SYNCVAL_SHADER_ACCESSES_HEURISTIC="true")
    p = sp.run(["./timing", "check", "1"], cwd=out, env=env, capture_output=True, text=True)
    log = p.stdout + p.stderr
    if (p.returncode or p.stderr or p.stdout.count("twice with 11 declines") != 4
            or re.search(r"VUID-|SYNC-HAZARD|Validation Error", log)):
        raise ValueError(f"cache replay failed: {log[:1000]}")
    print(log, end="")


def build(out, path):
    out.mkdir()
    triplet(out)
    shaders(out)
    sp.run(["g++", "-std=c++20", "-O3", "-Wall", "-Wextra", "-Werror",
            HERE / "timing.cpp", "-l:libvulkan.so.1", "-o", "timing"], cwd=out, check=True)
    check(out, path)


def one(out, path, cpu, arm, n):
    p = sp.run(["taskset", "--cpu-list", str(cpu), "./timing", arm, str(n)],
               cwd=out, env=icd(path, "lvp"), capture_output=True, text=True)
    lines = p.stdout.splitlines()
    if (p.returncode or p.stderr or len(lines) != 10 or "llvmpipe" not in lines[0]
            or not all(re.fullmatch(r"ns [1-9][0-9]* runs 10000", line) for line in lines[1:])):
        raise RuntimeError(f"timing failed: {p.stdout[:800]} {p.stderr[:800]}")
    samples = [int(x.split()[1]) for x in lines[1:]]
    return dict(driver=lines[0], arm=arm, n=n, elapsed_ns=samples, calls=10000,
                median_us=median(samples) / 10000 / 1000)


def summary(rows):
    if len(rows) != 8 or [r["arm"] for r in rows] != ["direct", rows[1]["arm"], rows[1]["arm"], "direct"] * 2:
        raise ValueError("expected two complete ABBA blocks")
    def score(block):
        a = [r["median_us"] for r in block if r["arm"] == "direct"]
        b = [r["median_us"] for r in block if r["arm"] != "direct"]
        delta = median(b) - median(a)
        return dict(a_us=median(a), b_us=median(b), delta_us=delta, pct=100 * delta / median(a),
                    spread_us=max(a) - min(a), a_range=[min(a), max(a)], b_range=[min(b), max(b)])
    results = [score(g) for g in (rows[:4], rows[4:], rows)]
    consistent = all(r["pct"] < -5 for r in results) or all(r["pct"] > 5 for r in results)
    both = results[-1]
    clear = consistent and abs(both["delta_us"]) > max(both["spread_us"],
                                                    both["b_range"][1] - both["b_range"][0])
    direction = "faster" if both["delta_us"] < 0 else "slower"
    return dict(blocks_and_pool=results, verdict=direction if clear else "inconclusive")


def measure(out, path, cpu):
    if cpu not in os.sched_getaffinity(0):
        raise ValueError("choose a CPU in the current affinity mask")
    check(out, path)
    digest = hashlib.sha256((out / "timing").read_bytes()).hexdigest()
    report = {"cpu": cpu, "sha256": digest, "comparisons": []}
    with (out / "attempts.jsonl").open("x") as attempts:
        for n in (1, 64, "dense"):
            extra = ("skip", "miss") if n == 64 else ()
            for choice in ("packed", "gpu", "retained", *extra):
                runs = []
                for i, arm in enumerate(("direct", choice, choice, "direct") * 2):
                    try:
                        row = one(out, path, cpu, arm, n)
                    except Exception as exc:
                        print(json.dumps(dict(comparison=choice, launch=i + 1, arm=arm,
                                              n=n, failure=str(exc))), file=attempts, flush=True)
                        raise
                    print(json.dumps(dict(row, comparison=choice, launch=i + 1)), file=attempts, flush=True)
                    runs.append(row)
                result = summary(runs)
                report["comparisons"].append(dict(route=choice, n=n, **result))
                print(n, choice, result["blocks_and_pool"][-1], result["verdict"], flush=True)
    if digest != hashlib.sha256((out / "timing").read_bytes()).hexdigest():
        raise ValueError("binary changed during series")
    with (out / "results.json").open("x") as file:
        json.dump(report, file, indent=2)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--icds", type=Path, default=Path("/usr/share/vulkan/icd.d"))
    cli.add_argument("--build-only", action="store_true", help="build and check only")
    cli.add_argument("--cpu", type=int, default=1)
    args = cli.parse_args()
    out = args.out.resolve()
    if args.build_only:
        build(out, args.icds)
    else:
        measure(out, args.icds, args.cpu)
