"""Model one dependency window with unlimited overlap across independent queues."""
import argparse
import json
from math import isfinite
from pathlib import Path


def schedule(rows, remove=None):
    """Use a topological list. A lane is one serial CPU thread, queue or shared engine."""
    ends = {}
    parent = {}
    latest = {}
    for row in rows:
        if not isinstance(row, dict) or not {"name", "lane", "kind", "ms"} <= row.keys():
            raise ValueError("each task needs a name, lane, kind and duration in ms")
        name, lane, kind, ms = (row[k] for k in ("name", "lane", "kind", "ms"))
        if set(row) - {"name", "lane", "kind", "ms", "after"}:
            raise ValueError(f"unknown field in {name}")
        if not all(type(v) is str and v.strip() for v in (name, lane, kind)) or name in ends:
            raise ValueError("use unique task names, a lane and a category")
        if type(ms) not in (int, float) or not isfinite(ms) or ms < 0:
            raise ValueError(f"invalid duration for {name}")
        deps = row.get("after", [])
        if type(deps) is not list or any(type(d) is not str or d not in ends for d in deps):
            raise ValueError(f"{name} has a missing or forward dependency")
        if lane in latest:
            deps = deps + [latest[lane]]
        p = max(deps, key=ends.get, default=None)
        parent[name] = p
        latest[lane] = name
        ends[name] = ends.get(p, 0) + (0 if kind == remove else ms)
        if not isfinite(ends[name]):
            raise ValueError("duration overflow")
    if not ends:
        raise ValueError("empty window")
    last = max(ends, key=ends.get)
    path, cursor = [], last
    while cursor is not None:
        path.append(cursor)
        cursor = parent[cursor]
    return ends[last], list(reversed(path))


def report(rows):
    end, path = schedule(rows)
    print(f"Modeled window {end:.4f} ms. One longest path is {' > '.join(path)}.")
    for fps in (60, 120):
        budget = 1000 / fps
        print(f"{fps} Hz budget {budget:.4f} ms, excess {max(0, end - budget):.4f} ms")
    print("Ideal reduction from zeroing each group separately with dependencies retained")
    for kind in sorted({r["kind"] for r in rows}):
        ideal, _ = schedule(rows, kind)
        print(f"  {kind:18} {end - ideal:.4f} ms saved, {ideal:.4f} ms remain")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("window", type=Path, help="ordered JSON list, see example.json")
    report(json.loads(parser.parse_args().window.read_text()))
