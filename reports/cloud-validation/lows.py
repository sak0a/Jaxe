"""Extend Jaxe's trusted scorer in memory with slow-frame means and sustained-load diagnostics.

Run from the root of the pinned Jaxe checkout. Only reads captures. Use the
unmodified comparison and merge scripts separately for project decisions.
"""
import argparse
import csv
import importlib.util
import json
from pathlib import Path
import sys

SCORER = Path(".agents/skills/jaxe-performance/scripts/compare.py")

def extra(samples):
    if not samples or min(samples) <= 0:
        raise ValueError("positive intervals required")
    total = sum(samples)
    ordered = sorted(samples, reverse=True)
    stats = {}
    for key, divisor in [("low_1pct", 100), ("low_0_1pct", 1000)]:
        n = (len(ordered) + divisor - 1) // divisor
        us = sum(ordered[:n])
        stats[key + "_frames"] = n
        stats[key + "_fps"] = n * 1_000_000 / us
        stats[key + "_time_pct"] = 100 * us / total
    # Compare as integers. 1/60 s is between 16,666 and 16,667 microseconds.
    runs = longest = streak = over = debt = slow_debt = 0
    for us in samples:
        excess = 60 * us - 1_000_000
        if excess <= 0:
            streak = 0
            continue
        over += 1
        runs += int(streak == 0)
        streak += 1
        longest = max(longest, streak)
        debt += excess
        if us >= 50_000:
            slow_debt += excess
    stats.update(
        over_60hz_intervals=over, over_60hz_pct=100 * over / len(samples),
        over_60hz_stretches=runs, longest_over_60hz_frames=longest,
        excess_ms_per_min=1000 * debt / total,
        excess_from_50ms_or_longer_pct=(100 * slow_debt / debt if debt else 0),
    )
    return stats


def compare(root, variable="engine"):
    spec = importlib.util.spec_from_file_location("jaxe_compare", SCORER)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    original = gate.metrics
    def measure(samples):
        base = original(samples)
        new = extra(samples)
        if base.keys() & new.keys():
            raise ValueError("metric collision with newer version of scorer")
        return {**base, **new}
    gate.metrics = measure
    report = gate.compare(root, variable)
    if "low_1pct_fps" not in report["summary"]:
        raise ValueError("incompatible scorer")
    report["scope"] = "Supplementary engine intervals. Project limits unchanged. Check panel cadence separately."
    return report


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root", type=Path)
    args.add_argument("--variable", default="engine")
    opts = args.parse_args()
    try:
        report = compare(opts.root, opts.variable)
    except (ValueError, OSError, csv.Error, OverflowError) as exc:
        report = {"status": "INVALID", "reason": str(exc)}
    print(json.dumps(report, indent=2, allow_nan=False))
    sys.exit({"TIMING_CLEAR": 0, "REGRESSION": 1, "INVALID": 2, "REVIEW": 3}[report["status"]])
