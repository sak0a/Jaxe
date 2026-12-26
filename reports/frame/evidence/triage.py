"""Summarize private Jaxe frame trace counters without adding overlapping costs."""
import argparse
import json
from pathlib import Path
import re
import statistics

# Order checked against submitzones::NAMES by the fixture.
PHASES = ("lock plan blocked sweep begin ask_once steps preludes flush snapshots "
          "pieces_send texture_send small_send card_before execute after sync queue "
          "join most land release present signal wait frame_wait").split()
COUNTERS = ("prepare_us gpu_wait_us pipeline_max_us residency_us present_us pacing_hold_us "
            "storage_us").split()
REQUIRED = set(COUNTERS + "frame mark interval_us skipped base_presents non_ok draws compiled "
               "shader_misses stages_us".split())
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
FIELD = re.compile(r"([a-z][a-z0-9_]*)=(\[[^\]]*\]|[0-9]+)(?=\s|$)")
U64 = 2 ** 64 - 1


def parse_line(line):
    line = ANSI.sub("", line).strip()
    match = re.search(r"\bframe trace\s+(?=[a-z0-9_]+=)", line)
    if not match:
        if re.search(r"\bframe trace(?:$|\s+frame\b)", line):
            raise ValueError("truncated trace header")
        return None
    data = {}
    rest = line[match.end():]
    while rest:
        item = FIELD.match(rest)
        if not item:
            raise ValueError("unrecognized or truncated trace field")
        key, value = item.groups()
        if key in data:
            raise ValueError("duplicate " + key)
        if key == "stages_us":
            if not re.fullmatch(r"\[[0-9]+(, *[0-9]+){25}\]", value):
                raise ValueError("expected 26 stages")
            numbers = [int(x) for x in value[1:-1].split(",")]
            if max(numbers) > U64:
                raise ValueError("stage out of range")
            data[key] = numbers
        elif not value.isascii() or not value.isdigit() or int(value) > U64:
            raise ValueError("bad number")
        else:
            data[key] = int(value)
        rest = rest[item.end():].lstrip()
    missing = REQUIRED - data.keys()
    if missing:
        raise ValueError("missing " + ", ".join(sorted(missing)))
    if data["mark"] >= 2 ** 32:
        raise ValueError("mark out of range")
    if not 0 < data["interval_us"] < 2 ** 32 or data.get("gpu_busy_est_us", 0) > data["interval_us"]:
        raise ValueError("invalid interval or GPU busy estimate")
    # Present calls and result counters can straddle rows. Keep mismatches visible.
    return data


def read_trace(path, mark=None):
    rows = []
    previous = None
    with path.open("rb") as file:
        prefix = file.read(4)
    encoding = "utf-16" if prefix.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    with path.open(encoding=encoding) as file:
        for index, line in enumerate(file, 1):
            try:
                row = parse_line(line)
            except ValueError as exc:
                raise ValueError(f"line {index}: {exc}") from exc
            if row is None:
                continue
            if previous and (row["frame"] < previous["frame"] or row["mark"] < previous["mark"]):
                raise ValueError(f"line {index}: decreasing frame token or mark, use a single run")
            previous = row
            if mark is None or row["mark"] == mark:
                rows.append(row)
    if not rows:
        raise ValueError("no matching frame trace rows at info level")
    return rows


def percentile(nums, p):
    return sorted(nums)[(len(nums) * p + 99) // 100 - 1]


def signal_values(row):
    # These are signals on potentially different threads, not mutually exclusive phases.
    values = {k[:-3]: row[k] for k in COUNTERS}
    values.update({"stage." + name: v for name, v in zip(PHASES, row["stages_us"], strict=True)})
    return values


def summarize(rows, threshold_us, continuous=False):
    if not rows or type(threshold_us) is not int or threshold_us <= 0:
        raise ValueError("need trace rows and a positive threshold in microseconds")
    deltas = [b["frame"] - a["frame"] for a, b in zip(rows, rows[1:])]
    issues = {
        "skipped_records": sum(row["skipped"] for row in rows),
        "nonconsecutive_frame_tokens": sum(d != 1 for d in deltas),
        "rows_without_one_base_present": sum(row["base_presents"] != 1 for row in rows),
        "non_ok_present_results": sum(row["non_ok"] for row in rows),
    }
    durations = [row["interval_us"] for row in rows]
    slow = [signal_values(row) for row in rows if row["interval_us"] >= threshold_us]
    normal = [signal_values(row) for row in rows if row["interval_us"] < threshold_us]
    busy = [row["gpu_busy_est_us"] / row["interval_us"] for row in rows if "gpu_busy_est_us" in row]
    warnings = []
    if not continuous:
        warnings.append("automatic windows are selected around events")
    if any(issues.values()):
        warnings.append("gaps, frame tokens or presentation counters need inspection")
    if min(len(slow), len(normal)) < 10:
        warnings.append("fewer than ten records in at least one group")
    signals = []
    for key in signal_values(rows[0]):
        entry = {"field": key}
        for label, group in (("slow", slow), ("other", normal)):
            v = [r[key] for r in group]
            entry[label + "_mean_ms"] = statistics.mean(v) / 1000 if v else None
            entry[label + "_p95_ms"] = percentile(v, 95) / 1000 if v else None
        entry["mean_delta_ms"] = (entry["slow_mean_ms"] - entry["other_mean_ms"]
                                  if slow and normal else None)
        signals.append(entry)
    # Only give a ranking when the caller confirms continuous collection with a clean window.
    if not warnings:
        signals.sort(key=lambda e: -e["mean_delta_ms"])
    return {
        "kind": "diagnostic signals only; no causal or recoverable time estimate",
        "warnings": warnings, "ranked": not warnings, "checks": issues,
        "rows": len(rows), "threshold_us": threshold_us, "slow_rows": len(slow),
        "busy_estimate_rows": len(busy),
        "median_estimated_busy_fraction": statistics.median(busy) if busy else None,
        "observed_interval_ms": {"p50": percentile(durations, 50) / 1000,
                                 "p95": percentile(durations, 95) / 1000,
                                 "max": max(durations) / 1000},
        "signals": signals,
        "worst_records": [{k: row[k] for k in ("frame", "mark", "interval_us", "draws",
                                                "compiled", "shader_misses", "base_presents")}
                          for row in sorted(rows, key=lambda r: -r["interval_us"])[:10]],
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    cli.add_argument("--mark", type=int, help="limit to one Ctrl+F1 mark counter")
    cli.add_argument("--threshold-us", type=int, default=16667)
    cli.add_argument("--continuous", action="store_true", help="confirm JAXE_FRAME_TRACE=1, single run")
    args = cli.parse_args()
    try:
        report = summarize(read_trace(args.log, args.mark), args.threshold_us, args.continuous)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
