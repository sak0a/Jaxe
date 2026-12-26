"""Integration checks with the Jaxe logger and the optional flight companion."""
import argparse
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile

import emitter
import exposure
import triage


def check(ok, error):
    if not ok:
        raise ValueError(error)


def trace(work):
    log = work / "synthetic.log"
    emitter.generate(log)
    rows = triage.read_trace(log)
    summary = triage.summarize(rows, 16667, True)
    check(summary["ranked"] and summary["rows"] == 64 and summary["slow_rows"] == 16,
          "sample mismatch")
    check(summary["busy_estimate_rows"] == 63 and len(triage.read_trace(log, 1)) == 32, "optional data")
    check([(v["field"], round(v["mean_delta_ms"], 2)) for v in summary["signals"][:2]] ==
          [("gpu_wait", 5.9), ("stage.blocked", 3.0)], "signal mismatch")
    print("Sample::log emitted 64 generated rows, including 16 slow rows. Signals and marks matched.")


def check_schedules(script):
    print("case  arm  ticks-to-last  ticks-mean-after-first  ticks-max-input-age  top-10%-intervention")
    for case in ("steady", "stale", "mixed", "short", "pressure", "shared"):
        for arm in ("serial", "ahead", "adaptive"):
            data = sp.check_output([sys.executable, "-B", script, "--trace", case, "--arm", arm])
            rows = json.loads(data)
            r = exposure.report(rows)
            check(r["unit"] == "model ticks" and r["frames"] == 8, "window mismatch")
            check(r["presents"] == [x["end"] for x in rows if x["name"] == "present"], "wrong ends")
            print(case, arm, r["until_last_present"], round(r["mean_after_first"], 3),
                  r["max_input_age"], r["sensitivity"][0]["name"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--flight", type=Path, help="path to the flight companion's schedule.py")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        trace(Path(tmp))
    if args.flight:
        check_schedules(args.flight)
