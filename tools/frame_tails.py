"""Rank the slowest frames of Jaxe drive laps and join each to the clues recorded beside it.

Diagnostic and read-only. It never launches, edits or uploads, and it clears or fails nothing: score a
change with the matched comparison of the jaxe-performance skill. Workers overlap, so the joined figures
are clues and never additive parts of a frame's time.
"""
import argparse
import csv
import io
import json
import math
import re
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

# The order of NAMES in crates/jaxe-gpu/src/submitzones.rs.
STAGES = ("lock", "plan", "blocked", "sweep", "begin", "ask_once", "steps", "preludes", "flush",
          "snapshots", "pieces_send", "texture_send", "small_send", "card_before", "execute", "after",
          "sync", "queue", "join", "most", "land", "release", "present", "signal", "wait", "frame_wait")
# The signals of Sample::attribution in crates/jaxe-gpu/src/frame_trace.rs and the trace field of each.
SIGNALS = (("cpu_prepare", "prepare_us"), ("gpu_wait", "gpu_wait_us"), ("compilation", "pipeline_max_us"),
           ("streaming", "residency_us"), ("present", "present_us"))
# Lines that each report one event. Periodic reports sit beside every frame and separate nothing.
EVENTS = ("slow submission begin", "slow storage request", "frame spike")
# The slowest request since the last five-second storage report, logged with that report. Its time
# places it beside no frame, so a run counts it and no frame takes it.
LATE = ("slow storage request",)
# The engine writes its log to stderr. The launcher keeps it as run-<stamp>.log.err in the install's logs.
LOGS = ("stderr.log", "stdout.log", "run-*.log", "run-*.log.err")
# One-second figures of the perf CSV kept beside a frame that has no trace row.
SECOND = ("preparing_ms", "gpu_wait_ms", "copy_ms", "dropped", "process_cpu_pct", "submit_pct",
          "pipelines_making", "vram_used_mb", "vram_budget_mb", "pc_free_mb", "card_busy_pct")
TRACE = ("frame", "prepare_us", "gpu_wait_us", "pipeline_max_us", "residency_us", "present_us",
         "gpu_busy_est_us", "compiled", "shader_misses", "pending", "storage_us", "storage_bytes",
         "upload_pending_bytes", "pacing_hold_us", "inline_copies", "inline_textures", "non_ok")
BANDS = {"0.1%": (1, 1000), "1%": (10, 100)}  # permille of a lap's frames, fewest frames for the band
TRIM_MS = 5000  # as the checker: the first five seconds of a lap are not scored
JOIN_MS = 1500  # a trace row is logged just after its frame; the CSV places a frame within 125 ms
LINE = re.compile(r"(\S+)\s+(ERROR|WARN|INFO|DEBUG|TRACE) (.*)")
ANSI = re.compile(r"\x1b\[[\d;]*m")
SPIKE_FRAME = re.compile(r" frame=(\d+)\s*$")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def decode(data):
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return data.decode(encoding, errors="replace")


def number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return int(value) if value.is_integer() else value


def course(text):
    """The route and every complete lap of tp-log.txt. A failed or many-lap fly still reads."""
    route = re.search(r"route: \d+ points, ([\d.]+) m a lap, \d+ laps, (speed|step)=([\d.]+)", text)
    require(route and float(route[1]) > 0, "tp-log.txt has no route line")
    times, notes = defaultdict(dict), []
    for lap, kind, unix, rest in re.findall(r"lap (\d+) (start|end) unix=([\d.]+)([^\r\n]*)", text):
        require(kind not in times[int(lap)], f"lap {lap} has two {kind} lines")
        times[int(lap)][kind] = round(1000 * float(unix))
        word = re.search(r"\((\w+)\)\s*$", rest)
        if kind == "end" and word and word[1] != "finished":
            notes.append(f"lap {lap} ended as {word[1]}")
    laps = [(lap, t["start"], t["end"]) for lap, t in sorted(times.items())
            if len(t) == 2 and t["end"] - t["start"] > TRIM_MS]
    require(laps, "tp-log.txt has no complete lap longer than five seconds")
    require(all(b[1] >= a[2] for a, b in zip(laps, laps[1:])), "laps overlap")
    if len(laps) != len(times):
        notes.append("a lap without both ends, or under five seconds, was left out")
    if "DEATH/RESPAWN" in text:
        notes.append("a death or respawn was seen")
    if route[2] == "step":
        notes.append("the fly moved a fixed step a frame, so time gives no place on the route")
    return dict(length_m=float(route[1]), pace=f"{route[2]}={route[3]}", timed=route[2] == "speed",
                laps=laps), notes


def intervals(text, laps, edges=None):
    """Each present interval of the scored rows as (us, end ms, lap, second), the seconds' figures,
    counts with the first and last row's time, and the time each lap's scored rows span.
    Keep excluded frames, including the first row, in edges for trace matching only."""
    rows = csv.DictReader(io.StringIO(text), strict=True)
    require({"unix_ms", "present_us"} <= set(rows.fieldnames or ()),
            "need the original perf CSV with unix_ms and present_us")
    frames, seconds, stats, spans = [], [], Counter(), {}
    previous = misses_before = None
    for row in rows:
        require(None not in row and None not in row.values(), "incomplete CSV row")
        now, misses = int(row["unix_ms"]), number(row.get("shader_cache_misses"))
        values = [int(x) for x in row["present_us"].split()]
        require(all(v > 0 for v in values), "invalid present interval")
        lap = next((n for n, start, end in laps
                    if previous is not None and previous >= start + TRIM_MS and now <= end), None)
        if lap is not None or edges is not None:
            # The row is written at its last present. Walk back from there.
            at, placed = float(now), []
            for us in reversed(values):
                placed.append((us, at, lap, len(seconds)))
                at -= us / 1000
            (frames if lap is not None else edges).extend(reversed(placed))
        if previous is None:
            stats["first_ms"] = now
        else:
            require(now > previous, "CSV timestamps are not increasing")
            if lap is None:
                if values and any(previous < end and now > start for _, start, end in laps):
                    stats["edge_rows"] += 1
                    stats["edge_max_us"] = max(stats["edge_max_us"], max(values))
            elif values:
                stats["rows"] += 1
                spans[lap] = (spans.get(lap, (previous,))[0], now)
                stats["mismatched_rows"] += abs(sum(values) / 1000 - (now - previous)) > 125
                second = {k: number(row[k]) for k in SECOND if k in row}
                if misses is not None and misses_before is not None:
                    second["new_shader_misses"] = misses - misses_before
                    stats["new_shader_misses"] += max(0, misses - misses_before)
                making = int(second.get("pipelines_making") or 0)
                stats["pipelines_peak"] = max(stats["pipelines_peak"], making)
                second["fps"] = number(row.get("fps"))
                seconds.append(second)
            else:
                stats["empty_rows"] += 1
            # The checker counts shader activity in every row that overlaps the scored window, so also
            # in the rows across its ends, which are not scored here.
            if lap is None and any(previous < end and now > start + TRIM_MS for _, start, end in laps):
                if misses is not None and misses_before is not None:
                    stats["boundary_new_shader_misses"] += max(0, misses - misses_before)
                stats["boundary_pipelines_peak"] = max(stats["boundary_pipelines_peak"],
                                                       int(number(row.get("pipelines_making")) or 0))
        previous, misses_before = now, misses
    require(frames, "the perf CSV has no complete row inside a lap")
    stats["last_ms"] = previous
    return frames, seconds, stats, spans


def share(n, permille):
    """ceil(n x permille / 1000) in whole numbers."""
    return -(-n * permille // 1000)


def rank(ordered, permille):
    """Nearest rank as the checker counts it: sorted index ceil(q x n) - 1."""
    return ordered[(permille * len(ordered) - 1) // 1000] / 1000


def measure(samples, rates=()):
    """Frame-time figures under the checker's names, and the lows under each formula in use."""
    ordered = sorted(samples)
    n, seconds = len(ordered), sum(ordered) / 1e6
    out = dict(frames=n, seconds=seconds, fps=n / seconds, max_ms=ordered[-1] / 1000,
               p50_ms=rank(ordered, 500), p95_ms=rank(ordered, 950))
    lows = {}
    for (band, (permille, least)), key in zip(BANDS.items(), ("p999_ms", "p99_ms")):
        # Below these counts the band is a single frame or none.
        if n >= least:
            out[key] = rank(ordered, 1000 - permille)
            worst = ordered[n - share(n, permille):]
            lows[band] = dict(worst_mean_fps=1e6 * len(worst) / sum(worst), percentile_fps=1000 / out[key])
    rates = sorted(r for r in rates if r)
    if len(rates) >= 10 and "1%" in lows:
        # The launcher's result: a percentile of one-second averages, not of frames.
        lows["1%"]["per_second_fps"] = rates[len(rates) // 100]
    for ms in (50, 100, 500):
        out[f"h{ms}"] = sum(us >= 1000 * ms for us in ordered)
    return dict(out, lows=lows)


def events(text, begin, end, trace_span=None):
    """Clues in the lap window, later numbered spikes and trace rows over the CSV timeline."""
    rows, clues = [], []
    for line in text.splitlines():
        found = LINE.match(ANSI.sub("", line))
        if not found:
            continue
        try:
            at = datetime.fromisoformat(found[1].replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        ms = at.timestamp() * 1000
        level, rest = found[2], found[3]
        target, separator, message = rest.partition(": ")
        if not separator or not re.fullmatch(r"[\w.-]+(?:::[\w.-]+)*", target):
            # A malformed target can contain the message itself, including private paths.
            target, message = "", rest
        in_window = begin <= ms <= end
        if level == "INFO" and message.startswith("frame trace "):
            if not in_window and not (trace_span and trace_span[0] < ms <= trace_span[1]):
                continue
            row = {k: int(v) for k, v in re.findall(r"\b(\w+)=(\d+)(?=\s|$)", rest)}
            stages = re.search(r"stages_us=\[([\d, ]+)\]", rest)
            if "interval_us" in row and all(key in row for _, key in SIGNALS):
                row["stages"] = [int(x) for x in stages[1].split(",")] if stages else []
                rows.append(dict(row, at_ms=ms))
        elif not in_window:
            if (ms > end and level == "INFO" and message.startswith("frame spike ")
                    and SPIKE_FRAME.search(message)):
                clues.append((ms, "frame spike", target, message))
        elif level in ("WARN", "ERROR"):
            clues.append((ms, level.lower(), target, message))
        elif kind := next((k for k in EVENTS if f": {k} " in rest), None):
            clues.append((ms, kind, target, message))
    return rows, clues


def signal(row):
    """As the engine's hitch attribution: one signal wins outright and covers half the interval."""
    ranked = sorted(((row.get(key, 0), name) for name, key in SIGNALS), key=lambda pair: -pair[0])
    (us, name), (second, _) = ranked[:2]
    return ("unexplained" if us <= second or us < -(-row["interval_us"] // 2) else name), us


def join(frames, rows, first_ms):
    """Use a complete FIFO trace when available, otherwise match groups of equal intervals."""
    # The first CSV row is unscored but can have a trace. Also, the log can outlast the
    # last flushed CSV row. Check the entire sequence before applying timestamp cutoffs.
    ordered = sorted(frames, key=lambda f: f[1])
    trace = sorted(rows, key=lambda r: r["at_ms"])
    if len(trace) >= len(ordered) and all(
            us == row["interval_us"] and not row.get("skipped") and abs(at - row["at_ms"]) <= JOIN_MS
            for (us, at, _, _), row in zip(ordered, trace)):
        return dict(zip(ordered, trace))

    # A partial log has no reliable starting point. Use only timestamp-bounded CSV rows.
    by_interval, logged = defaultdict(list), defaultdict(list)
    for frame in ordered:
        if frame[1] > first_ms:
            by_interval[frame[0]].append(frame)
    for row in trace:
        if row["at_ms"] > first_ms:
            logged[row["interval_us"]].append(row)
    matched = {}
    for us, same in by_interval.items():
        if us not in logged:
            continue
        ends = [f[1] for f in same]
        trace = logged[us]
        times = [r["at_ms"] for r in trace]
        # Split at disjoint time windows. Even a whole lap of identical intervals needs only
        # a linear walk and binary searches, never a table of every frame against every row.
        start = 0
        for stop, at in enumerate(ends, 1):
            if stop < len(ends) and ends[stop] - at <= 2 * JOIN_MS:
                continue
            left = bisect_left(times, ends[start] - JOIN_MS)
            right = bisect_right(times, at + JOIN_MS)
            # The trace writer is FIFO. Nearest-time matching can swap two delayed rows.
            if right - left == stop - start and all(
                    abs(a - b) <= JOIN_MS for a, b in zip(ends[start:stop], times[left:right])):
                matched.update(zip(same[start:stop], trace[left:right]))
            else:
                # With missing or extra rows keep only unique matches at the CSV's ms precision.
                # Even an on-time row may belong to a preceding untraced frame logged late.
                unresolved = -math.inf
                for i in range(start, stop):
                    j = bisect_left(times, ends[i] - 1)
                    if (bisect_right(times, ends[i] + 1) == j + 1
                            and times[j] - unresolved > JOIN_MS
                            and bisect_right(ends, times[j] + 1) - bisect_left(ends, times[j] - 1) == 1):
                        matched[same[i]] = trace[j]
                    else:
                        unresolved = ends[i]
            start = stop
    return matched


def claim(tail, clues):
    """Each frame spike line that names the frame of a joined trace row, as {clue index: that tail frame}."""
    # Inferred from the engine source, not yet confirmed on a capture: both lines carry the same frame count.
    numbered = defaultdict(list)
    for frame in tail:
        if "frame" in frame.get("row", ()):
            numbered[frame["row"]["frame"]].append(frame)
    owners = {}
    for index, (ms, kind, _, message) in enumerate(clues):
        named = SPIKE_FRAME.search(message) if kind == "frame spike" else None
        if named and int(named[1]) in numbered:
            owners[index] = min(numbered[int(named[1])], key=lambda f: abs(ms - f["end_ms"]))
    return owners


def describe(frame, clues, owners, window_ms, quote):
    out = dict(run=frame["run"], lap=frame["lap"], interval_ms=frame["us"] / 1000,
               lap_s=round(frame["lap_s"], 2), distance_m=frame["distance_m"], second=frame["second"])
    row = frame.get("row")
    if row:
        out["signal"], out["strongest_us"] = signal(row)
        # The three busiest stages, when the row holds every stage in the order this script knows.
        stages = sorted(zip(row["stages"], STAGES), reverse=True) if len(row["stages"]) == len(STAGES) else []
        out["stages_us"] = {name: us for us, name in stages[:3] if us}
        if "gpu_busy_est_us" in row:
            out["card_busy_est_pct"] = round(100 * row["gpu_busy_est_us"] / row["interval_us"])
        out["trace"] = {k: row[k] for k in TRACE if k in row}
    else:
        out["signal"] = None
    begin, end = frame["end_ms"] - frame["us"] / 1000 - window_ms, frame["end_ms"] + window_ms
    # A spike line can be logged over a second late. One that names a joined frame goes to it alone.
    out["nearby"] = [dict(kind=kind, after_ms=round(ms - frame["end_ms"]), target=target,
                          **({"text": message} if quote else {}))
                     for index, (ms, kind, target, message) in enumerate(clues) if kind not in LATE
                     and (owners[index] is frame if index in owners else begin <= ms <= end)]
    return out


def read(folder, window_ms):
    """One run folder as the checker lays it out: tp-log.txt, one perf CSV here or in logs, any run logs."""
    places = [folder, folder / "logs"]
    require((folder / "tp-log.txt").is_file(), "no tp-log.txt")
    route, notes = course(decode((folder / "tp-log.txt").read_bytes()))
    found = [p for place in places for p in place.glob("perf*.csv")]
    require(len(found) == 1, f"need exactly one perf*.csv, found {len(found)}")
    edges = []
    frames, seconds, stats, spans = intervals(decode(found[0].read_bytes()), route["laps"], edges)
    begin, end = route["laps"][0][1] - window_ms - JOIN_MS, route["laps"][-1][2] + window_ms + JOIN_MS
    start = min(stats["first_ms"], edges[0][1]) if edges else stats["first_ms"]
    trace_span = start - JOIN_MS, stats["last_ms"] + JOIN_MS
    rows, clues, logs = {}, set(), 0
    for place in places:
        for name in LOGS:
            for path in sorted(place.glob(name)):
                content = decode(path.read_bytes())
                if not content.strip():
                    continue
                traced, nearby = events(content, begin, end, trace_span)
                # A launcher log may also have been copied to stderr.log beside the CSV.
                for row in traced:
                    rows[row["at_ms"], row.get("frame"), row["interval_us"]] = row
                clues.update(nearby)
                logs += 1
    candidates = (r for r in rows.values() if trace_span[0] < r["at_ms"] <= trace_span[1])
    matches = join(frames + edges, candidates, stats["first_ms"]) if rows else {}
    rows = [r for r in rows.values() if begin <= r["at_ms"] <= end]
    return dict(name=folder.name, route=route, notes=notes, frames=frames, seconds=seconds, stats=stats,
                spans=spans, matches=matches, rows=rows, clues=sorted(clues), logs=logs)


def tails(run, band):
    """The slowest share of each lap, slowest first, placed on the route by lap time."""
    permille, _ = BANDS[band]
    spans = {lap: (start, end) for lap, start, end in run["route"]["laps"]}
    out = []
    for lap, (start, end) in spans.items():
        own = sorted((f for f in run["frames"] if f[2] == lap), reverse=True)
        for source in own[: share(len(own), permille)]:
            us, at, _, second = source
            part = (at - start) / (end - start)
            out.append(dict(run=run["name"], lap=lap, us=us, end_ms=at, lap_s=(at - start) / 1000,
                            second=run["seconds"][second],
                            distance_m=round(part * run["route"]["length_m"], 1)
                            if run["route"]["timed"] else None))
            if source in run["matches"]:
                out[-1]["row"] = run["matches"][source]
    return sorted(out, key=lambda f: -f["us"])


def sites(frames, tolerance_m):
    """Stretches of route, at most twice the tolerance long, where two or more passes had a tail frame."""
    placed = sorted((f for f in frames if f["distance_m"] is not None), key=lambda f: f["distance_m"])
    groups = []
    for frame in placed:
        last = groups[-1] if groups else None
        if (last and frame["distance_m"] - last[-1]["distance_m"] <= tolerance_m
                and frame["distance_m"] - last[0]["distance_m"] <= 2 * tolerance_m):
            last.append(frame)
        else:
            groups.append([frame])
    out = []
    for group in groups:
        passes = sorted({f"{f['run']} lap {f['lap']}" for f in group})
        if len(passes) > 1:
            out.append(dict(from_m=group[0]["distance_m"], to_m=group[-1]["distance_m"], passes=passes,
                            frames=len(group), worst_ms=max(f["interval_ms"] for f in group),
                            signals=dict(Counter(f["signal"] or "no trace row" for f in group))))
    return sorted(out, key=lambda s: (-len(s["passes"]), -s["worst_ms"]))


def recurrence(frames, tolerance_m, scored_m):
    """Count each frame's other passes with a tail frame close by, against frames scattered at random."""
    placed = [f for f in frames if f["distance_m"] is not None]
    counts = Counter((f["run"], f["lap"]) for f in placed)
    if len(counts) < 2:
        return None
    # The chance that one frame scattered over the scored route misses a stretch of twice the tolerance.
    miss = 1 - min(1, 2 * tolerance_m / scored_m)
    once = every = 0
    for frame in placed:
        own = (frame["run"], frame["lap"])
        frame["other_passes"] = len({(g["run"], g["lap"]) for g in placed if (g["run"], g["lap"]) != own
                                     and abs(g["distance_m"] - frame["distance_m"]) <= tolerance_m})
        others = [miss ** n for other, n in counts.items() if other != own]
        once += 1 - math.prod(others)
        every += math.prod(1 - none for none in others)
    return dict(passes=len(counts), frames_seen_again=sum(f["other_passes"] > 0 for f in placed),
                expected_if_scattered=round(once, 1),
                frames_seen_in_every_pass=sum(f["other_passes"] == len(counts) - 1 for f in placed),
                expected_in_every_pass_if_scattered=round(every, 1))


def group(frames, again):
    joined = [f for f in frames if f["signal"]]
    out = dict(frames=len(frames), fastest_ms=min(f["interval_ms"] for f in frames),
               slowest_ms=max(f["interval_ms"] for f in frames), with_trace_row=len(joined),
               signals=dict(Counter(f["signal"] for f in joined).most_common()),
               top_stage=dict(Counter(next(iter(f["stages_us"]), "none") for f in joined).most_common()),
               nearby=dict(Counter(kind for f in frames
                                   for kind in {n["kind"] for n in f["nearby"]}).most_common()),
               in_a_second_with_new_shader_misses=sum((f["second"].get("new_shader_misses") or 0) > 0
                                                      for f in frames),
               in_a_second_making_pipelines=sum((f["second"].get("pipelines_making") or 0) > 0
                                                for f in frames))
    if again:
        out["route"] = again
    return out


def analyse(folders, band="0.1%", tolerance_m=20.0, window_ms=1000, quote=False):
    require(band in BANDS, "the band is 0.1% or 1%")
    runs = [read(Path(folder), window_ms) for folder in folders]
    require(len({run["name"] for run in runs}) == len(runs), "run folders need different names")
    first = runs[0]["route"]
    require(all((r["route"]["length_m"], r["route"]["pace"]) == (first["length_m"], first["pace"])
                for r in runs), "the runs fly different routes or speeds")
    report = dict(note="Diagnostic only: clues to inspect, not evidence for a performance claim.",
                  route_m=first["length_m"], pace=first["pace"], tolerance_m=tolerance_m,
                  window_ms=window_ms, runs=[], tails={}, frames=[], sites=[])
    described = {name: [] for name in BANDS}
    scored_m = []
    for run in runs:
        stats, laps = run["stats"], run["route"]["laps"]
        scored_m += [first["length_m"] * (1 - TRIM_MS / (end - start)) for _, start, end in laps]
        figures = measure([f[0] for f in run["frames"]], [s["fps"] for s in run["seconds"]])
        inside = sum(frame in run["matches"] for frame in run["frames"])
        notes = list(run["notes"])
        if (stats["new_shader_misses"] or stats["pipelines_peak"] or stats["boundary_new_shader_misses"]
                or stats["boundary_pipelines_peak"]):
            notes.append("pipelines were made during the laps, so the checker refuses this as a warm run")
        if stats["mismatched_rows"]:
            notes.append(f"{stats['mismatched_rows']} rows disagree with their timestamps by over 125 ms; "
                         "frame times near them are unsure")
        cut = [f"starts after lap {lap} began" for lap, start, _ in laps if stats["first_ms"] > start]
        cut += [f"stops before lap {lap} ended" for lap, _, end in laps if stats["last_ms"] < end]
        if cut:
            notes.append(f"the CSV {' and '.join(cut)}, so the checker refuses the lap and the figures "
                         "cover only part of it")
        if stats["empty_rows"]:
            notes.append(f"Skipped CSV rows without present intervals ({stats['empty_rows']}). "
                         "The checker calls such a run invalid.")
        if not run["logs"]:
            notes.append(f"no engine log ({', '.join(LOGS)}) with content was found in the folder "
                         "or its logs subfolder, so no frame has a trace row or a nearby line. The launcher "
                         "keeps it as logs\\run-<stamp>.log.err in the install folder")
        elif inside < 0.9 * figures["frames"]:
            notes.append("the trace covers under 90% of frames (automatic mode, skipped or unmatched rows). "
                         "Use JAXE_FRAME_TRACE=1 on a separate diagnostic lap")
        report["runs"].append(dict(
            run=run["name"], laps=len(laps), metrics=figures, notes=notes,
            csv=dict(rows=stats["rows"], edge_rows=stats["edge_rows"],
                     edge_max_ms=stats["edge_max_us"] / 1000, mismatched_rows=stats["mismatched_rows"],
                     new_shader_misses=stats["new_shader_misses"], pipelines_peak=stats["pipelines_peak"],
                     boundary_new_shader_misses=stats["boundary_new_shader_misses"],
                     boundary_pipelines_peak=stats["boundary_pipelines_peak"],
                     empty_rows=stats["empty_rows"]),
            trace=dict(rows=inside, covers_pct=round(100 * inside / figures["frames"], 1),
                       skipped=sum(row.get("skipped", 0) for row in run["rows"]), log_files=run["logs"]),
            log=dict(Counter(kind for ms, kind, _, _ in run["clues"]
                             if any(begin < ms <= end for begin, end in run["spans"].values())))))
        wide = tails(run, "1%")
        owners = claim(wide, run["clues"])
        narrow = {(f["lap"], f["end_ms"], f["us"]) for f in tails(run, "0.1%")}
        for frame in wide:
            out = describe(frame, run["clues"], owners, window_ms, quote)
            described["1%"].append(out)
            if (frame["lap"], frame["end_ms"], frame["us"]) in narrow:
                described["0.1%"].append(out)
    if sum(len(run["route"]["laps"]) for run in runs) > 1:
        report["pooled"] = measure([f[0] for run in runs for f in run["frames"]])
    # The listed band goes last, so its frames keep the count of passes made within that band.
    for name in sorted(BANDS, key=lambda name: name == band):
        frames = sorted(described[name], key=lambda f: -f["interval_ms"])
        again = recurrence(frames, tolerance_m, sum(scored_m) / len(scored_m))
        report["tails"][name] = group(frames, again)
        described[name] = frames
    report["frames"] = described[band]
    report["sites"] = sites(described[band], tolerance_m)
    return report


def table(report):
    """The report as plain lines for reading; the JSON holds every figure."""
    def lows(figures):
        return "; ".join(
            f"{band} " + ", ".join(f"{v:.1f} {k[:-4].replace('_', ' ')}" for k, v in low.items())
            for band, low in figures["lows"].items()) or "too few frames"

    def line(name, m):
        tail = "".join(f", {label} {m[k]:.1f}" for k, label in (("p99_ms", "p99"), ("p999_ms", "p99.9"))
                       if k in m)
        return (f"{name}: {m['frames']} frames in {m['seconds']:.1f} s, {m['fps']:.1f} fps; "
                f"p50 {m['p50_ms']:.1f}, p95 {m['p95_ms']:.1f}{tail}, max {m['max_ms']:.1f} ms; "
                f"frames of 50/100/500 ms or more {m['h50']}/{m['h100']}/{m['h500']}\n"
                f"    lows in fps: {lows(m)}")

    out = [report["note"], f"route {report['route_m']} m, {report['pace']}"]
    for run in report["runs"]:
        out.append(line(f"{run['run']} ({run['laps']} lap{'s' * (run['laps'] != 1)})", run["metrics"]))
        clues = ", ".join(f"{n} {kind}" for kind, n in sorted(run["log"].items())) or "none"
        out.append(f"    trace rows for {run['trace']['covers_pct']}% of frames, {run['trace']['skipped']} "
                   f"skipped; log lines in the laps: {clues}")
        out += [f"    note: {note}" for note in run["notes"]]
    if "pooled" in report:
        out.append(line("all laps pooled", report["pooled"]))
    for name, tail in report["tails"].items():
        parts = [f"slowest {name} of each lap: {tail['frames']} frames of {tail['fastest_ms']:.1f} to "
                 f"{tail['slowest_ms']:.1f} ms, {tail['with_trace_row']} with a trace row"]
        for label, key in (("signals", "signals"), ("busiest stage", "top_stage"), ("nearby", "nearby")):
            if tail[key]:
                parts.append(f"{label}: " + ", ".join(f"{k} {n}" for k, n in tail[key].items()))
        if "route" in tail:
            again = tail["route"]
            parts.append(f"seen again within {report['tolerance_m']:g} m in another of {again['passes']} "
                         f"passes: {again['frames_seen_again']} (about {again['expected_if_scattered']} if "
                         f"scattered at random); in every pass: {again['frames_seen_in_every_pass']} "
                         f"(about {again['expected_in_every_pass_if_scattered']})")
        out.append("\n    ".join(parts))
    out.append(f"{'ms':>7}  {'run':<10} {'lap':>3} {'at s':>7} {'at m':>7}  {'signal':<12} {'card%':>5}  "
               f"{'again':>5}  busiest stages in ms; nearby")
    for f in report["frames"]:
        stages = ", ".join(f"{k} {us / 1000:.1f}" for k, us in f.get("stages_us", {}).items())
        near = ", ".join(sorted({n["kind"] for n in f["nearby"]}))
        place = "" if f["distance_m"] is None else f"{f['distance_m']:.0f}"
        out.append(f"{f['interval_ms']:7.1f}  {f['run']:<10.10} {f['lap']:>3} {f['lap_s']:7.1f} {place:>7}  "
                   f"{f['signal'] or 'no trace row':<12} {f.get('card_busy_est_pct', ''):>5}  "
                   f"{f.get('other_passes', ''):>5}  {stages or '-'}{'; ' + near if near else ''}")
    for site in report["sites"]:
        out.append(f"site {site['from_m']:.0f}-{site['to_m']:.0f} m: {site['frames']} frames in "
                   f"{len(site['passes'])} passes, worst {site['worst_ms']:.1f} ms, "
                   + ", ".join(f"{k} {n}" for k, n in site["signals"].items()))
    return "\n".join(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs", nargs="+", type=Path,
                   help="run folders of the same route; their laps are compared by place")
    p.add_argument("--band", default="0.1%", choices=tuple(BANDS), help="the frames to list (default 0.1%%)")
    p.add_argument("--within-m", type=float, default=20,
                   help="how close on the route counts as the same place")
    p.add_argument("--window-ms", type=int, default=1000, help="how far around a frame a log line is nearby")
    p.add_argument("--quote", action="store_true", help="include the nearby log lines' text (may hold paths)")
    p.add_argument("--table", action="store_true", help="plain lines for reading instead of JSON")
    args = p.parse_args()
    try:
        require(args.within_m > 0 and args.window_ms >= 0, "need a positive distance and window")
        result = analyse(args.runs, args.band, args.within_m, args.window_ms, args.quote)
    except (ValueError, OSError, csv.Error, OverflowError) as exc:
        raise SystemExit(f"frame_tails: {exc}") from exc
    # A folder name the console cannot show must not lose the report.
    getattr(sys.stdout, "reconfigure", lambda **_: None)(errors="backslashreplace")
    print(table(result) if args.table else json.dumps(result, indent=2, allow_nan=False))
