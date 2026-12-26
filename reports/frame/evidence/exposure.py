"""Recompute presentation times in an explicit queue DAG, changing one cost at a time."""
import argparse
import json
from pathlib import Path
import statistics

NEEDED = {"id", "frame", "lane", "name", "deps", "start", "end"}


def validate(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected an ordered list of work")
    last, seen, latch, present = {}, {}, {}, {}
    for r in rows:
        if not isinstance(r, dict) or not NEEDED <= r.keys():
            raise ValueError("missing event fields")
        key, frame, lane, name, deps, a, b = [r[k] for k in
            ("id", "frame", "lane", "name", "deps", "start", "end")]
        if not all(type(v) is str and v.strip() for v in (key, lane, name)) or key in seen:
            raise ValueError("bad or repeated id, lane or operation")
        if not all(type(n) is int and 0 <= n < 2**53 for n in (frame, a, b)) or a > b or not frame:
            raise ValueError("expected positive frame number and ordered integer times")
        if (type(deps) is not list or any(type(d) is not str or d not in seen for d in deps)
                or len(set(deps)) != len(deps)):
            raise ValueError("invalid or forward dependency")
        if lane in last and last[lane] not in deps:
            raise ValueError("explicit FIFO predecessor required")
        if a != max((seen[d]["end"] for d in deps), default=0):
            raise ValueError("unexplained stall or impossible start, add explicit dependencies")
        if name == "latch":
            if frame in latch:
                raise ValueError("duplicate latch")
            latch[frame] = key
        if name == "present":
            if frame != len(present) + 1 or frame not in latch:
                raise ValueError("non-consecutive present or missing latch")
            present[frame] = key
        last[lane] = key
        seen[key] = r
    if not present or present.keys() != latch.keys() or set(present) != {r["frame"] for r in rows}:
        raise ValueError("every frame needs one latch and one ordered present")
    # Require each present to descend from the current input and previous present.
    for i, key in present.items():
        required = {latch[i]}
        if i > 1:
            required.add(present[i-1])
        stack, visited = [key], set()
        while stack and required:
            step = stack.pop()
            if step not in visited:
                visited.add(step)
                required.discard(step)
                stack.extend(seen[step]["deps"])
        if required:
            raise ValueError("present missing dependency on input or previous present")
    return len(present)


def replay(rows, changed=None, percent=0):
    # Fixed topology. No resource changes or implicit parallelism on a single lane.
    # Percent arithmetic uses integer hundredths of the input unit.
    ends, begins = {}, {}
    presents, ages = [], []
    for r in rows:
        start = max((ends[d] for d in r["deps"]), default=0)
        cost = (r["end"] - r["start"]) * (100 - percent if r["name"] == changed else 100)
        end = ends[r["id"]] = start + cost
        if r["name"] == "latch":
            begins[r["frame"]] = start
        if r["name"] == "present":
            presents.append(end)
            ages.append(end - begins[r["frame"]])
    return presents, ages


def summarize(rows, unit="ticks"):
    count = validate(rows)
    scale = {"us": 100000, "ticks": 100}[unit]
    shown, ages = replay(rows)
    outside = max(r["end"] for r in rows) * 100 - shown[-1]
    gaps = [b-a for a,b in zip(shown, shown[1:])]
    sensitivity = []
    for name in sorted({r["name"] for r in rows}):
        work = sum((r["end"] - r["start"]) * 100 for r in rows if r["name"] == name)
        row = dict(name=name, charged_per_frame=work / (count * scale))
        for pct, label in ((10, "ten_percent"), (100, "zero_cost")):
            after, changed_ages = replay(rows, name, pct)
            row[label + "_max_input_age"] = max(changed_ages) / scale
            row[label + "_max_gap"] = (max(b-a for a, b in zip(after, after[1:])) / scale
                                       if gaps else None)
            row[label + "_per_frame"] = (shown[-1] - after[-1]) / (count * scale)
            row[label + "_post_first"] = (((shown[-1] - shown[0]) - (after[-1] - after[0]))
                                            / (scale * len(gaps)) if gaps else None)
        sensitivity.append(row)
    sensitivity.sort(key=lambda r: (-r["ten_percent_per_frame"], -r["zero_cost_per_frame"]))
    return {"unit": "ms" if unit == "us" else "model ticks",
            "scope": "ranked by finite-window saving to last present, fixed dependencies, no hardware prediction",
            "frames": count, "until_last_present": shown[-1] / scale,
            "mean_from_start": shown[-1] / (count * scale),
            "mean_after_first": statistics.mean(gaps) / scale if gaps else None,
            "max_after_first": max(gaps) / scale if gaps else None,
            "presents": [v / scale for v in shown], "max_input_age": max(ages) / scale,
            "post_present_tail": outside / scale, "sensitivity": sensitivity}


def report(source):
    if isinstance(source, list):
        # The flight companion exports lists with no calibrated times.
        return summarize(source)
    if not isinstance(source, dict) or source.keys() != {"unit", "events"} or source["unit"] != "us":
        raise ValueError("use a tick list or an explicit microsecond envelope")
    if not isinstance(source["events"], list):
        raise ValueError("expected an event list")
    if any("signal" in r and "serial" in r for r in source["events"] if isinstance(r, dict)):
        raise ValueError("do not relabel fixture ticks as microseconds")
    return summarize(source["events"], "us")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trace", type=Path)
    args = cli.parse_args()
    try:
        result = report(json.loads(args.trace.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError, TypeError) as exc:
        cli.error(str(exc))
    print(json.dumps(result, indent=2))
