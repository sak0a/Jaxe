"""Synthetic drive captures for the tail analyzer. No game, installation, network or GPU required."""
import importlib.util
import json
import random
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import frame_tails
from frame_tails import SECOND, SIGNALS, STAGES, TRACE, analyse, measure, signal

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/frame_tails.py"
T0 = 1_800_000_000_000  # the first lap's start, unix ms


def checker():
    path = ROOT / ".agents/skills/jaxe-performance/scripts/compare.py"
    spec = importlib.util.spec_from_file_location("jaxe_compare", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def perf_columns():
    """The perf CSV's columns as crates/jaxe-gpu/src/perflog.rs writes its header."""
    source = (ROOT / "crates/jaxe-gpu/src/perflog.rs").read_text(encoding="utf-8")
    return re.sub(r"\\\n\s*", "", re.search(r'const HEADER: &str = "(.*?)";', source, re.S)[1]).split(",")


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="microseconds")[:-6] + "Z"


def trace_line(ms, frame, us, **fields):
    row = dict(prepare_us=4000, gpu_wait_us=6000, pipeline_max_us=0, gpu_busy_est_us=us * 3 // 4, draws=4000,
               compiled=0, shader_misses=0, pending=0, base_presents=1, non_ok=0, present_us=300,
               storage_us=0, storage_bytes=0, residency_us=0, skipped=0)
    stages = fields.pop("stages", {"frame_wait": us // 2, "execute": 900})
    row.update(fields)
    listed = ", ".join(str(stages.get(name, 0)) for name in STAGES)
    return (f"{stamp(ms)}  INFO jaxe_gpu::frame_trace: frame trace frame={frame} mark=0 interval_us={us} "
            + " ".join(f"{k}={v}" for k, v in row.items()) + f" stages_us=[{listed}]")


# Written by tracing-subscriber 0.3.23 with the layer of crates/jaxe-core/src/logging.rs for the event of
# crates/jaxe-gpu/src/frame_trace.rs. An Option field that is None is left out.
REAL = ("2026-12-25T16:55:38.755247Z  INFO jaxe_gpu::frame_trace: frame trace frame=7 mark=0 "
        "interval_us=50500 prepare_us=4000 gpu_wait_us=6000 pipeline_max_us=40000 draws=4000 compiled=3 "
        "shader_misses=0 pending=0 base_presents=1 non_ok=0 present_us=300 storage_us=0 storage_bytes=0 "
        "residency_us=0 inline_copies=0 inline_copy_bytes=0 enhanced_barriers=0 upload_refunded_bytes=0 "
        "drain_read_bytes=0 upload_pending_bytes=1048576 pacing_hold_us=0 window_waits=0 inline_textures=0 "
        "skipped=2 stages_us=[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, "
        "22, 23, 24, 31000]")


def coloured(line):
    """The same line as the formatter writes it when colour is on."""
    at, level, target, rest = re.fullmatch(r"(\S+)  (\w+) ([\w:]+): (.*)", line).groups()
    rest = re.sub(r"(\w+)=", "\x1b[3m\\1\x1b[0m\x1b[2m=\x1b[0m", rest)
    return f"\x1b[2m{at}\x1b[0m \x1b[32m {level}\x1b[0m \x1b[2m{target}\x1b[0m\x1b[2m:\x1b[0m {rest}"


def spike_line(ms, frame=None):
    """The line of crates/jaxe-gpu/src/overlay/threads.rs. Its frame number is the one field, at the end."""
    return (f"{stamp(ms)}  INFO jaxe_gpu::overlay::threads: frame spike 131.2 ms (recent median 20.0 ms), "
            "GPU waits 6.0 ms, longest pipeline wait 120.0 ms. Nearby sample CPU 42%"
            + ("" if frame is None else f" frame={frame}"))


STORAGE = ("slow storage request source=file source_bytes=1048576 lane_backlog=3 failed=false "
           "total_ms=140.00 queue_ms=2.00 read_ms=120.00 decode_ms=10.00 cache_ms=1.00 other_ms=7.00")
CSV = "logs/perf-20261225-100000.csv"
# Windows bench build 484367d. Times, thread ID and private text have been replaced.
CAPTURE_LOG = "\n".join((
    '2030-01-02T03:05:01.111112Z  INFO jaxe_gpu::frame_trace: frame trace frame=29917 mark=0 '
    'interval_us=8131 prepare_us=1027 gpu_wait_us=0 pipeline_max_us=0 draws=1710 compiled=0 '
    'shader_misses=0 pending=0 base_presents=1 non_ok=0 present_us=123 storage_us=0 storage_bytes=0 '
    'residency_us=0 inline_copies=22 inline_copy_bytes=91822 enhanced_barriers=1815 '
    'upload_refunded_bytes=0 drain_read_bytes=0 upload_pending_bytes=0 pacing_hold_us=0 window_waits=9 '
    'inline_textures=5 skipped=0 stages_us=[0, 2, 0, 198, 302, 17, 103, 186, 0, 0, 258, 234, 106, 250, '
    '191, 19, 0, 256, 2, 0, 710, 767, 183, 0, 0, 1]',
    '2030-01-02T03:02:23.384421Z  WARN jaxe_hle::modules::kernel: host DLL: outside the host policy, '
    'refused dll="NAME.dll"',
    '2030-01-02T03:02:48.271779Z  INFO jaxe_gpu::host: slow submission begin submission=71526 queue=0 '
    'total_us=24126 descriptors_us=0 slots_us=24125 ordering_us=0 objects_us=0 shadow_us=0 scratch_us=0',
    '2030-01-02T03:02:34.170408Z  INFO jaxe_hle::modules::dstorage::stats::slow: slow storage request '
    'source="cache" source_bytes=10811 lane_backlog=1 failed=false total_ms=147.14 queue_ms=147.10 '
    'read_ms=0.00 decode_ms=0.00 cache_ms=0.04 other_ms=0.01',
    '2030-01-02T03:02:25.777378Z  INFO jaxe_gpu::overlay::threads: frame spike 141.0 ms (recent median '
    '1.2 ms), GPU waits 0.0 ms, longest pipeline wait 0.0 ms. Nearby sample CPU 33% busiest "thread '
    '10000" 64% CPU 5.22 GHz GPU 1.70 GHz GPU 40 C available RAM 12554 MiB VRAM 1006/15419 MiB system '
    'disk reads 378.2 MB/s 0.1 ms/read frame=581'))
# tp-log.txt has CRLF line ends and a clock time before each line.
CAPTURE_LAP = "\r\n".join((
    "03:02:55 route: 6 points, 4698.6 m a lap, 1 laps, speed=20, up 6 m",
    "03:04:05 lap 1 start unix=1893553445.900 utc=2030-01-02T03:04:05.900Z",
    "03:08:01 lap 1 end unix=1893553681.061 utc=2030-01-02T03:08:01.061Z (finished)",
    "03:08:01 fly: finished: 1 lap(s), 4698.6 m in 19560 frames unix=1893553681.061 frame 27270", ""))
# A CSV row with no CPU sample and no card clock. Its time and intervals are filled in by the test.
CAPTURE_ROW = ("{},0.0,0,483.7,2.07,1.00,1.59,16.90,124.82,0.07,0.00,0.00,0.00,0.00,0.00,1,0.0,0.0,,,,,,,,,"
               "3352,6889,12548,851,15419,327,40840,1651,0,NaN,NaN,NaN,NaN,0.00,NaN,NaN,NaN,{}")
WARM = "refuses this as a warm run"


def drive(root, name, slow=None, *, seed=1, laps=1, lap_s=240, pace="speed=20", trace="all", lines=(),
          misses=None, encoding="utf-8", word="finished", decoys=(), late_ms=0.3):
    """A run folder. `slow` maps seconds after the first lap's start to (interval us, trace fields).
    A trace row is logged `late_ms` after its frame.

    Returns the CSV text and the planted frames' end times in ms.
    """
    folder = root / name
    (folder / "logs").mkdir(parents=True)
    rng, pending = random.Random(seed), sorted((slow or {}).items())
    at, frames, planted = -3_000_000, [], {}
    while at < laps * lap_s * 1_000_000 + 2_500_000:
        if pending and at >= pending[0][0] * 1_000_000:
            second, (us, fields) = pending.pop(0)
            planted[second] = T0 + (at + us) / 1000
        else:
            us, fields = rng.randint(17_000, 23_000), None
        at += us
        frames.append((us, at, fields))
    log = [f"{stamp(T0 + s * 1000)}  {level} {target}: {text}" for s, level, target, text in lines]
    log += [trace_line(T0 + s * 1000, 1, us, **fields) for s, us, fields in decoys]
    out = ["unix_ms,fps,present_max_ms,preparing_ms,gpu_wait_ms,dropped,pipelines_making,"
           "shader_cache_misses,vram_used_mb,vram_budget_mb,present_us"]
    row, began = [], -3_000_000
    for number, (us, end, fields) in enumerate(frames):
        row.append(us)
        if trace == "all" or trace == "slow" and fields is not None:
            log.append(trace_line(T0 + end / 1000 + late_ms, number, us, **(fields or {})))
        if end - began >= 1_000_000:
            second = end / 1_000_000
            missed = 4 + sum(n for s, n in (misses or {}).items() if s <= second)
            out.append(f"{T0 + round(end / 1000)},{len(row) * 1e6 / (end - began):.1f},{max(row) / 1000:.2f},"
                       f"4.00,6.00,0.0,0,{missed},7000,11000," + " ".join(map(str, row)))
            row, began = [], end
    text = "\n".join(out) + "\n"
    (folder / "logs/perf-20261225-100000.csv").write_text(text)
    (folder / "stderr.log").write_text("\n".join(log) + "\n")
    speed = float(pace.split("=")[1])
    marks = [f"route: 6 points, {speed * lap_s:.1f} m a lap, {laps} laps, {pace}, up 6 m"]
    for lap in range(1, laps + 1):
        unix = T0 / 1000 + (lap - 1) * lap_s
        if lap > 1:
            marks.append(f"lap {lap - 1} end unix={unix:.3f} utc=test")
        marks.append(f"lap {lap} start unix={unix:.3f} utc=test")
    marks.append(f"lap {laps} end unix={T0 / 1000 + laps * lap_s:.3f} utc=test ({word})")
    marks.append("fly deaths/respawns seen 0 (must be 0; clean)")
    (folder / "tp-log.txt").write_text("\n".join(marks) + "\n", encoding=encoding)
    return text, planted


class FrameTails(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_frame_figures_equal_the_checker_on_the_same_lap(self):
        text, _ = drive(self.root, "T1", {40: (61_234, {}), 120.5: (130_000, {}), 200: (48_111, {})})
        expected = checker().score(text, T0, T0 + 240_000)
        got = analyse([self.root / "T1"])["runs"][0]["metrics"]
        keys = ("frames", "seconds", "fps", "max_ms", "p50_ms", "p95_ms", "p99_ms", "p999_ms",
                "h50", "h100", "h500")
        self.assertEqual({k: got[k] for k in keys}, {k: expected[k] for k in keys})
        self.assertEqual((got["max_ms"], got["h50"], got["h100"], got["h500"]), (130.0, 2, 1, 0))

    def test_lows_differ_by_formula_and_need_enough_frames(self):
        samples = [10_000] * 990 + [20_000] * 9 + [100_000]
        figures = measure(samples, [60.0] * 97 + [30.0, 40.0, 50.0])
        self.assertEqual((figures["p99_ms"], figures["p999_ms"]), (10.0, 20.0))
        # The slowest ten frames average 28 ms; the slowest one is 100 ms.
        self.assertAlmostEqual(figures["lows"]["1%"]["worst_mean_fps"], 1000 / 28)
        self.assertEqual(figures["lows"]["1%"]["percentile_fps"], 100.0)
        self.assertEqual(figures["lows"]["1%"]["per_second_fps"], 40.0)
        self.assertEqual(figures["lows"]["0.1%"], dict(worst_mean_fps=10.0, percentile_fps=50.0))
        short = measure(samples[1:])
        self.assertNotIn("p999_ms", short)
        self.assertEqual(list(short["lows"]), ["1%"])
        self.assertEqual(measure(samples[:99])["lows"], {})
        # 1% of 1050 frames is 10.5: the slowest eleven count, 290 ms in all.
        uneven = measure([10_000] * 50 + samples)
        self.assertAlmostEqual(uneven["lows"]["1%"]["worst_mean_fps"], 11_000 / 290)

    def test_stage_order_trace_fields_and_signal_rule_follow_the_engine_source(self):
        zones = (ROOT / "crates/jaxe-gpu/src/submitzones.rs").read_text(encoding="utf-8")
        names = re.search(r"const NAMES: \[&str; 26\] = \[(.*?)\];", zones, re.S)[1]
        self.assertEqual(tuple(re.findall(r'"(\w+)"', names)), STAGES)
        source = (ROOT / "crates/jaxe-gpu/src/frame_trace.rs").read_text(encoding="utf-8")
        ranked = re.search(r"let mut ranked = \[(.*?)\];", source, re.S)[1]
        self.assertEqual(re.findall(r'\("(\w+)"', ranked), [name for name, _ in SIGNALS])
        logged = source.rsplit('"frame trace"', 1)[0].rsplit("tracing::info!(", 1)[1]
        fields = set(re.findall(r"^\s*(\w+)(?: = [^,]+)?,$", logged, re.M))
        read = {key for _, key in SIGNALS} | set(TRACE) | {"interval_us", "skipped", "stages_us"}
        self.assertLessEqual(read, fields)
        self.assertLessEqual(set(SECOND) | {"unix_ms", "fps", "shader_cache_misses", "present_us"},
                             set(perf_columns()))
        # The cases of the engine's own attribution test.
        row = dict(interval_us=100_000, storage_us=900_000, gpu_wait_us=49_999)
        for change, expected in ((dict(), "unexplained"), (dict(gpu_wait_us=52_000), "gpu_wait"),
                                 (dict(pipeline_max_us=52_000), "unexplained"),
                                 (dict(pipeline_max_us=62_000), "compilation"),
                                 (dict(residency_us=73_000), "streaming"),
                                 (dict(present_us=90_000), "present")):
            row.update(change)
            self.assertEqual(signal(row)[0], expected, row)

    def test_formatter_lines_parse_plain_and_coloured_and_a_warning_about_the_trace_is_no_row(self):
        warning = REAL.split(" frame=")[0].replace(" INFO ", " WARN ") + ": worker unavailable error=gone"
        for text in (REAL + "\n" + warning, coloured(REAL) + "\n" + coloured(warning)):
            rows, clues = frame_tails.events(text, 0, 1e15)
            self.assertEqual([(kind, target) for _, kind, target, _ in clues],
                             [("warn", "jaxe_gpu::frame_trace")])
            row, = rows
            self.assertEqual((row["interval_us"], row["upload_pending_bytes"], row["skipped"]),
                             (50_500, 1_048_576, 2))
            self.assertNotIn("gpu_busy_est_us", row)
            self.assertEqual((len(row["stages"]), row["stages"][25], signal(row)),
                             (26, 31_000, ("compilation", 40_000)))
            self.assertEqual(row["at_ms"], 1_798_217_738_755.247)
        self.assertIn("\x1b[3minterval_us\x1b[0m\x1b[2m=\x1b[0m50500", coloured(REAL))

    def test_tail_frame_takes_its_own_trace_row_and_nearby_lines_without_quoting_them(self):
        compiled = dict(pipeline_max_us=40_000, compiled=3, gpu_busy_est_us=30_617,
                        stages={"frame_wait": 31_000, "execute": 9_100, "begin": 5_200, "lock": 40})
        lines = [(100.3, "WARN", "jaxe_gpu::pipeline", r"slow pipeline C:\Private\cache"),
                 (99.9, "INFO", "jaxe_gpu::host", "slow submission begin submission=7 total_us=5200"),
                 (99.0, "INFO", "jaxe_hle::storage", "storage waits max_us=900"),
                 (130.0, "WARN", "jaxe_gpu::stall", "far from every slow frame")]
        # Rows of the same intervals half a minute away belong to other frames and must not be taken.
        decoys = [(70.0, 61_234, dict(prepare_us=60_000)), (120.0, 52_000, dict(prepare_us=51_000))]
        _, planted = drive(self.root, "T1", {100: (61_234, compiled), 150: (52_000, None), 180: (50_500, {})},
                           trace="slow", lines=lines, decoys=decoys)
        report = analyse([self.root / "T1"])
        first, unrecorded, second = report["frames"][:3]
        self.assertEqual((unrecorded["interval_ms"], unrecorded["signal"]), (52.0, None))
        self.assertNotIn("trace", unrecorded)
        self.assertEqual((first["interval_ms"], first["signal"], first["strongest_us"]),
                         (61.234, "compilation", 40_000))
        self.assertEqual(first["stages_us"], dict(frame_wait=31_000, execute=9_100, begin=5_200))
        self.assertEqual((first["card_busy_est_pct"], first["trace"]["compiled"]), (50, 3))
        self.assertAlmostEqual(first["lap_s"], (planted[100] - T0) / 1000, places=1)
        self.assertAlmostEqual(first["distance_m"], 20 * (planted[100] - T0) / 1000, delta=3)
        self.assertEqual([(n["kind"], n["target"]) for n in first["nearby"]],
                         [("slow submission begin", "jaxe_gpu::host"), ("warn", "jaxe_gpu::pipeline")])
        self.assertNotIn("Private", json.dumps(report))
        self.assertEqual((second["interval_ms"], second["signal"], second["nearby"]),
                         (50.5, "unexplained", []))
        # An ordinary frame of the band has no trace row in this capture and says so.
        self.assertIsNone(report["frames"][3]["signal"])
        self.assertEqual(report["tails"]["0.1%"]["signals"], dict(compilation=1, unexplained=1))
        self.assertEqual(report["runs"][0]["log"], {"warn": 2, "slow submission begin": 1})
        self.assertTrue(any("under 90% of frames" in note for note in report["runs"][0]["notes"]))
        quoted = analyse([self.root / "T1"], quote=True)["frames"][0]["nearby"][1]["text"]
        self.assertIn("Private", quoted)

    def test_first_five_seconds_and_rows_across_a_lap_edge_are_left_out_as_the_checker_does(self):
        text, _ = drive(self.root, "T1", {2: (700_000, {}), 239.9: (600_000, {}), 150: (90_000, {})})
        report = analyse([self.root / "T1"])
        run = report["runs"][0]
        self.assertEqual((run["metrics"]["max_ms"], run["metrics"]["h500"]), (90.0, 0))
        self.assertEqual((report["frames"][0]["interval_ms"], run["csv"]["edge_max_ms"]), (90.0, 700.0))
        self.assertGreaterEqual(run["csv"]["edge_rows"], 2)
        expected = checker().score(text, T0, T0 + 240_000)
        self.assertEqual((run["metrics"]["frames"], run["csv"]["rows"]),
                         (expected["frames"], expected["rows"]))

    def test_place_slow_in_every_lap_is_a_site_and_a_single_slow_frame_is_not(self):
        folders = []
        for i, alone in enumerate((40, 80, 200)):
            drive(self.root, f"T{i}", {120 + i / 4: (55_000, dict(prepare_us=30_000)), alone: (58_000, {})},
                  seed=10 + i)
            folders.append(self.root / f"T{i}")
        report = analyse(folders)
        site = report["sites"][0]
        self.assertEqual((site["passes"], site["worst_ms"], site["signals"]["cpu_prepare"]),
                         (["T0 lap 1", "T1 lap 1", "T2 lap 1"], 55.0, 3))
        self.assertTrue(2380 <= site["from_m"] <= site["to_m"] <= 2440, site)
        self.assertEqual([len(s["passes"]) for s in report["sites"][1:] if len(s["passes"]) > 2], [])
        again = {f["interval_ms"]: f["other_passes"] for f in report["frames"][:6]}
        self.assertEqual(again, {58.0: 0, 55.0: 2})
        route = report["tails"]["0.1%"]["route"]
        # 12 frames a pass and 40 m of 4700 scored m: of 36 frames, 1 - (1 - 40/4700)^24 meet another
        # pass by chance and (1 - (1 - 40/4700)^12)^2 meet both.
        self.assertEqual((route["passes"], route["expected_if_scattered"]), (3, 6.7))
        self.assertEqual(route["expected_in_every_pass_if_scattered"], 0.3)
        self.assertGreaterEqual(route["frames_seen_in_every_pass"], 3)
        self.assertGreaterEqual(route["frames_seen_again"], route["frames_seen_in_every_pass"])
        self.assertEqual(report["pooled"]["frames"], sum(r["metrics"]["frames"] for r in report["runs"]))
        self.assertNotIn("other_passes", analyse(folders[:1])["frames"][0])

    def test_many_laps_in_one_folder_a_failed_end_and_a_utf16_log_still_read(self):
        drive(self.root, "soak", {30: (70_000, {}), 150: (71_000, {})}, laps=2, lap_s=120,
              encoding="utf-16", word="failed")
        report = analyse([self.root / "soak"])
        self.assertEqual((report["runs"][0]["laps"], report["route_m"]), (2, 2400.0))
        self.assertEqual([(f["lap"], f["interval_ms"]) for f in report["frames"][:2]],
                         [(2, 71.0), (1, 70.0)])
        self.assertEqual(report["sites"][0]["passes"], ["soak lap 1", "soak lap 2"])
        self.assertIn("lap 2 ended as failed", report["runs"][0]["notes"])

    def test_short_or_stepped_lap_reports_only_what_it_can_support(self):
        drive(self.root, "short", {10: (80_000, {})}, lap_s=24, pace="speed=50")
        drive(self.root, "step", {100: (80_000, {})}, pace="step=0.4")
        short = analyse([self.root / "short"])
        self.assertNotIn("p999_ms", short["runs"][0]["metrics"])
        self.assertEqual(list(short["runs"][0]["metrics"]["lows"]), ["1%"])
        self.assertEqual(short["frames"][0]["interval_ms"], 80.0)
        step = analyse([self.root / "step"])
        self.assertIsNone(step["frames"][0]["distance_m"])
        self.assertEqual(step["sites"], [])
        self.assertTrue(any("fixed step" in note for note in step["runs"][0]["notes"]))

    def test_shader_misses_in_the_lap_are_noted_and_rows_logged_late_still_meet_their_frames(self):
        # Two frames pass before each row is logged, so only the exact interval finds a frame's own row.
        drive(self.root, "cold", {100: (250_000, dict(pipeline_max_us=240_000))}, misses={100: 3}, late_ms=45)
        report = analyse([self.root / "cold"])
        self.assertEqual((report["frames"][0]["signal"], report["frames"][0]["strongest_us"]),
                         ("compilation", 240_000))
        self.assertEqual({f["trace"]["frame"] for f in report["frames"]} & {0, 1}, set())
        self.assertEqual(report["tails"]["1%"]["frames"], report["tails"]["1%"]["with_trace_row"])
        self.assertEqual(report["frames"][0]["second"]["new_shader_misses"], 3)
        self.assertEqual(report["runs"][0]["csv"]["new_shader_misses"], 3)
        self.assertEqual(report["tails"]["0.1%"]["in_a_second_with_new_shader_misses"], 1)
        self.assertTrue(any("refuses this as a warm run" in note for note in report["runs"][0]["notes"]))
        self.assertEqual(report["runs"][0]["trace"]["covers_pct"], 100.0)

    def test_equal_intervals_keep_their_order_and_a_missing_row_stays_missing(self):
        for name, delay, expected in (("fast", 0.3, ("cpu_prepare", "gpu_wait")),
                                      ("late", 50, ("cpu_prepare", "gpu_wait")),
                                      ("missing", 0.3, ("cpu_prepare", None)),
                                      ("ambiguous", 30, (None, None)),
                                      ("one_frame_late", 60.3, (None, None))):
            with self.subTest(name=name):
                slow = {10: (60_000, dict(prepare_us=50_000)),
                        10.06: (60_000, dict(gpu_wait_us=50_000) if expected[1] else None)}
                drive(self.root, name, slow, lap_s=20, trace="slow", late_ms=delay)
                report = analyse([self.root / name], band="1%")
                first, later = sorted(report["frames"][:2], key=lambda f: f["lap_s"])
                self.assertEqual((first["signal"], later["signal"]), expected)
                self.assertEqual(report["runs"][0]["trace"]["rows"], sum(map(bool, expected)))
                # Only the later frame makes the narrow band. It cannot borrow the other's row.
                self.assertEqual(report["tails"]["0.1%"]["with_trace_row"], int(bool(expected[1])))

    def test_unscored_trace_and_truncated_signal_do_not_cover_scored_frames(self):
        folder = self.root / "edge"
        drive(self.root, "edge", lap_s=10, trace="off")
        (folder / CSV).write_text(f"unix_ms,present_us\n{T0},\n{T0 + 5000},4900000 100000\n"
                                  f"{T0 + 6000},100000 900000\n{T0 + 10000},4000000\n")
        log = folder / "stderr.log"
        first = trace_line(T0 + 5000, 1, 100_000)
        next_line = trace_line(T0 + 5100, 2, 100_000)
        log.write_text(first + "\n" + next_line.split(" prepare_us")[0])
        self.assertEqual(analyse([folder])["runs"][0]["trace"]["rows"], 0)
        log.write_text(first + "\n" + next_line)
        self.assertEqual(analyse([folder])["runs"][0]["trace"]["rows"], 1)

    def test_capped_frames_outside_the_band_can_compete_for_a_delayed_row(self):
        folder = self.root / "cap"
        drive(self.root, "cap", lap_s=10, trace="off")
        rows = [f"{T0 + i * 1000}," + " ".join(["20000"] * 50) for i in range(13)]
        (folder / CSV).write_text("unix_ms,present_us\n" + "\n".join(rows))
        log = folder / "stderr.log"
        # A full trace extends two seconds beyond the lap. Even a delay of a whole frame
        # must preserve the frame numbers when we cut back to the scored window.
        for delay in (0.3, 2, 20.3):
            with self.subTest(delay=delay):
                lines = [trace_line(T0, 0, 20_000)]
                lines += [trace_line(T0 + i * 20 + delay, i, 20_000, skipped=3 if i == 600 else 0)
                          for i in range(1, 601)]
                lines.append(f"{stamp(T0 + 12_000)}  WARN jaxe_gpu::host: outside the lap")
                log.write_text("\n".join(lines))
                full = analyse([folder], band="1%", window_ms=0)
                self.assertEqual(full["runs"][0]["trace"]["rows"], 250)
                self.assertEqual([f["trace"]["frame"] for f in full["frames"]], [500, 499, 498])
                self.assertEqual(full["runs"][0]["trace"]["skipped"], 0)
                self.assertEqual(full["runs"][0]["log"], {})
        # A trace at each odd frame could come from the preceding even frame.
        log.write_text("\n".join(trace_line(T0 + i * 20 + 0.3, i, 20_000) for i in range(1, 601, 2)))
        partial = analyse([folder], band="1%")
        self.assertEqual(partial["tails"]["1%"]["with_trace_row"], 0)
        self.assertEqual(partial["runs"][0]["metrics"], full["runs"][0]["metrics"])

    def test_first_csv_row_and_unflushed_final_traces_do_not_shift_the_cap(self):
        drive(self.root, "steady", lap_s=10, trace="off")
        folder = self.root / "steady"
        rows = [f"{T0 + i * 1000}," + " ".join(["20000"] * 50) for i in range(13)]
        (folder / CSV).write_text("unix_ms,present_us\n" + "\n".join(rows))
        for delay in (2, 20.3, 80):
            for extra in (0, 13):
                with self.subTest(delay=delay, extra=extra):
                    lines = [trace_line(T0 + i * 20 + delay, i + 50, 20_000)
                             for i in range(-49, 601 + extra)]
                    (folder / "stderr.log").write_text("\n".join(lines))
                    full = analyse([folder], band="1%")
                    self.assertEqual(full["runs"][0]["trace"]["rows"], 250)
                    self.assertEqual([f["trace"]["frame"] for f in full["frames"]], [550, 549, 548])

    def test_unstructured_warnings_remain_private_unless_quoted(self):
        drive(self.root, "privacy", {10: (120_000, {})}, lap_s=20, trace="slow")
        folder = self.root / "privacy"
        warnings = ["WARN Private text", r"ERROR C:\Private\store: fault",
                    "WARN jaxe_gpu::host: frame trace Private text"]
        with (folder / "stderr.log").open("a") as log:
            for i, line in enumerate(warnings):
                print(stamp(T0 + 10_000 + i * 30), line, file=log)
        result = analyse([folder], band="1%")
        self.assertNotIn("Private", json.dumps(result))
        nearby = result["frames"][0]["nearby"]
        self.assertEqual([line["target"] for line in nearby], ["", "", "jaxe_gpu::host"])
        quoted = analyse([folder], band="1%", quote=True)["frames"][0]["nearby"]
        self.assertTrue(all("Private" in line["text"] for line in quoted))

    def test_duplicate_logs_do_not_inflate_partial_coverage_or_skipped_counts(self):
        folder = self.root / "copies"
        drive(self.root, "copies", lap_s=6, trace="off")
        (folder / CSV).write_text(f"unix_ms,present_us\n{T0},\n{T0 + 5000},\n{T0 + 6000},360000 640000\n")
        log = folder / "stderr.log"
        log.write_text(trace_line(T0 + 5360, 1, 360_000, skipped=2))
        (folder / "logs/run-copy.log.err").write_text(log.read_text())
        run = analyse([folder])["runs"][0]
        self.assertEqual(run["trace"], dict(rows=1, covers_pct=50.0, log_files=2, skipped=2))
        self.assertTrue(any("under 90%" in note for note in run["notes"]))

    def test_named_spike_after_lap_end_survives_a_zero_window(self):
        _, planted = drive(self.root, "clip", {18: (131_234, {})}, lap_s=20, trace="slow")
        folder = self.root / "clip"
        log = folder / "stderr.log"
        number = int(re.search(r"frame=(\d+)", log.read_text())[1])
        log.write_text(log.read_text() + spike_line(T0 + 24_000, number) + "\n"
                       + spike_line(T0 + 24_000, number + 1))
        report = analyse([folder], window_ms=0)
        line, = report["frames"][0]["nearby"]
        self.assertEqual(line["kind"], "frame spike")
        self.assertAlmostEqual(line["after_ms"], T0 + 24_000 - planted[18], delta=1)
        self.assertEqual(report["runs"][0]["log"], {})

    def test_engine_csv_with_unmeasured_clock_and_empty_thread_columns_still_reads(self):
        header = perf_columns()
        self.assertEqual((len(header), header[0], header[-1]), (44, "unix_ms", "present_us"))
        text, _ = drive(self.root, "full", {100: (61_234, {})})
        ours = text.splitlines()
        rows = [",".join(header)]
        for line in ours[1:]:
            cells = dict(zip(ours[0].split(","), line.split(",")))
            filler = dict(thread1="jaxe-submit; 2", thread2="", card_busy_pct="NaN", card_idle_title_ms="NaN")
            rows.append(",".join(cells.get(name, filler.get(name, "1.0")) for name in header))
        (self.root / "full/logs/perf-20261225-100000.csv").write_text("\n".join(rows) + "\n")
        report = analyse([self.root / "full"])
        self.assertEqual(report["frames"][0]["interval_ms"], 61.234)
        second = report["frames"][0]["second"]
        self.assertIsNone(second["card_busy_pct"])
        self.assertEqual((second["preparing_ms"], second["vram_budget_mb"], second["submit_pct"]),
                         (4, 11000, 1))
        json.dumps(report, allow_nan=False)

    def test_lines_of_a_recorded_capture_read_as_the_generated_ones_do(self):
        rows, clues = frame_tails.events(CAPTURE_LOG, 0, 1e15)
        row, = rows
        self.assertEqual((row["frame"], row["interval_us"], row["upload_pending_bytes"], len(row["stages"]),
                          row["stages"][21], signal(row)), (29917, 8131, 0, 26, 767, ("unexplained", 1027)))
        self.assertEqual([(kind, target.rsplit("::", 1)[-1]) for _, kind, target, _ in clues],
                         [("warn", "kernel"), ("slow submission begin", "host"),
                          ("slow storage request", "slow"), ("frame spike", "threads")])
        # The spike line names its frame after a quoted thread name and a dozen figures.
        frame = dict(row=dict(frame=581), end_ms=clues[3][0] - 1200)
        self.assertEqual(frame_tails.claim([frame], clues), {3: frame})
        route, notes = frame_tails.course(CAPTURE_LAP)
        start, end = 1_893_553_445_900, 1_893_553_681_061
        self.assertEqual((route["length_m"], route["pace"], route["laps"], notes),
                         (4698.6, "speed=20", [(1, start, end)], []))
        header = perf_columns()
        self.assertEqual(len(CAPTURE_ROW.split(",")), len(header))
        text = "\n".join([",".join(header)] + [CAPTURE_ROW.format(start + 5000 + 1000 * i, "250000 " * 4)
                                               for i in range(4)])
        frames, seconds, stats, _ = frame_tails.intervals(text, route["laps"])
        self.assertEqual((len(frames), stats["rows"], stats["pipelines_peak"]), (12, 3, 40840))
        self.assertEqual([seconds[0][k] for k in ("process_cpu_pct", "submit_pct", "card_busy_pct",
                                                  "vram_budget_mb")], [None, None, None, 15419])

    def test_place_slow_in_two_laps_without_trace_rows_is_a_site_that_says_so(self):
        for i in range(2):
            drive(self.root, f"T{i}", {120: (55_000, None)}, seed=20 + i, trace="slow")
        report = analyse([self.root / "T0", self.root / "T1"])
        self.assertEqual(report["sites"][0]["signals"], {"no trace row": 2})
        self.assertIn(", no trace row 2", frame_tails.table(report))

    def test_unusable_captures_are_refused_with_the_reason(self):
        def broken(name, change, reason):
            text, _ = drive(self.root, name, {100: (60_000, {})})
            change(self.root / name, text)
            with self.assertRaisesRegex(ValueError, reason):
                analyse([self.root / name])

        csv = "logs/perf-20261225-100000.csv"
        broken("a", lambda f, _: (f / "tp-log.txt").unlink(), "no tp-log.txt")
        broken("b", lambda f, _: (f / "tp-log.txt").write_text("lap 1 start unix=1800000000.000"),
               "route line")
        broken("c", lambda f, _: (f / "tp-log.txt").write_text(
            "route: 6 points, 4800.0 m a lap, 1 laps, speed=20, up 6 m\nlap 1 start unix=1800000000.000\n"),
            "no complete lap")
        broken("d", lambda f, t: (f / csv).write_text(t.replace("present_us", "presents")),
               "original perf CSV")
        broken("e", lambda f, t: (f / "perf-copy.csv").write_text(t), "exactly one perf")
        broken("f", lambda f, t: (f / csv).write_text(t + t.splitlines()[5] + "\n"), "not increasing")
        broken("g", lambda f, t: (f / csv).write_text("\n".join(t.splitlines()[:3]) + "\n"),
               "no complete row")
        broken("h", lambda f, t: (f / csv).write_text(t.replace(" 60000 ", " 0 ")),
               "invalid present interval")
        broken("i", lambda f, t: (f / csv).write_text(t.replace(",7000,", ",7000,1,", 1)),
               "incomplete CSV row")
        drive(self.root, "fast", pace="speed=50")
        drive(self.root, "slow")
        with self.assertRaisesRegex(ValueError, "different routes"):
            analyse([self.root / "fast", self.root / "slow"])
        with self.assertRaisesRegex(ValueError, "different names"):
            analyse([self.root / "slow", self.root / "slow"])

    def spiked(self, name, late_ms, frame="own"):
        """A run with frames of 131.234 and 90 ms and a spike line logged `late_ms` after the first ends.

        Returns the 1% band's frames that have a spike line nearby as {place in the band: ms after the
        frame}, the line's time after the second frame, and the report. The CSV places a frame within 1 ms.
        """
        fields = dict(pipeline_max_us=120_000, compiled=3)
        _, planted = drive(self.root, name, {100: (131_234, fields), 101.6: (90_000, {})})
        log = self.root / name / "stderr.log"
        text = log.read_text()
        if frame == "own":
            frame = int(re.search(r"frame=(\d+) mark=0 interval_us=131234 ", text)[1])
        log.write_text(text + coloured(spike_line(planted[100] + late_ms, frame)) + "\n")
        report = analyse([self.root / name], band="1%")
        self.assertEqual([f["interval_ms"] for f in report["frames"][:2]], [131.234, 90.0])
        self.assertEqual(report["runs"][0]["log"], {"frame spike": 1})
        spikes = {place: n["after_ms"] for place, f in enumerate(report["frames"]) for n in f["nearby"]
                  if n["kind"] == "frame spike"}
        self.assertEqual(sum(n["kind"] == "frame spike" for f in report["frames"] for n in f["nearby"]),
                         len(spikes))
        return spikes, planted[100] + late_ms - planted[101.6], report

    def test_frame_spike_logged_late_joins_the_frame_it_names_and_no_frame_near_its_time(self):
        # 1.7 s late is outside the first frame's window and inside that of the frame 1.5 s after it.
        spikes, after_second_ms, report = self.spiked("late", 1700)
        self.assertLess(abs(after_second_ms), 1000)
        self.assertEqual(list(spikes), [0])
        self.assertAlmostEqual(spikes[0], 1700, delta=1)
        self.assertEqual(report["frames"][0]["signal"], "compilation")
        self.assertEqual(report["tails"]["1%"]["nearby"], {"frame spike": 1})
        # Within the window of both frames it still goes to the one it names alone.
        spikes, after_second_ms, _ = self.spiked("soon", 900)
        self.assertLess(abs(after_second_ms), 1000)
        self.assertEqual(list(spikes), [0])
        self.assertAlmostEqual(spikes[0], 900, delta=1)

    def test_frame_spike_naming_no_frame_or_no_joined_row_goes_to_the_frames_within_the_window(self):
        for name, late_ms, frame in (("bare", 1700, None), ("unknown", 1700, 987_654_321),
                                     ("both", 900, None)):
            spikes, after_second_ms, _ = self.spiked(name, late_ms, frame)
            self.assertEqual(0 in spikes, late_ms <= 1000, name)
            self.assertAlmostEqual(spikes.get(0, late_ms), late_ms, delta=1, msg=name)
            self.assertAlmostEqual(spikes[1], after_second_ms, delta=1, msg=name)

    def test_slow_storage_request_is_counted_for_the_run_and_sits_beside_no_frame(self):
        lines = [(100.05, "INFO", "jaxe_hle::modules::dstorage::stats::slow", STORAGE),
                 (100.06, "INFO", "jaxe_gpu::host", "slow submission begin submission=7 total_us=5200")]
        drive(self.root, "T1", {100: (131_234, dict(storage_us=90_000))}, lines=lines)
        report = analyse([self.root / "T1"], band="1%")
        self.assertEqual(report["runs"][0]["log"], {"slow storage request": 1, "slow submission begin": 1})
        self.assertEqual([n["kind"] for n in report["frames"][0]["nearby"]], ["slow submission begin"])
        self.assertEqual({n["kind"] for f in report["frames"] for n in f["nearby"]},
                         {"slow submission begin"})
        self.assertNotIn("slow storage request", report["tails"]["1%"]["nearby"])
        self.assertEqual(report["frames"][0]["trace"]["storage_us"], 90_000)

    def test_folder_without_an_engine_log_says_so_and_does_not_blame_the_trace(self):
        drive(self.root, "T1", {100: (61_234, {})})
        log = self.root / "T1/stderr.log"
        kept = log.read_text()
        log.unlink()

        def notes():
            run = analyse([self.root / "T1"])["runs"][0]
            return (run["trace"]["log_files"], run["trace"]["covers_pct"],
                    [word for word in ("no engine log", "under 90% of frames")
                     if any(word in note for note in run["notes"])])

        self.assertEqual(notes(), (0, 0.0, ["no engine log"]))
        run = analyse([self.root / "T1"])["runs"][0]
        self.assertIn("no engine log (stderr.log, stdout.log, run-*.log, run-*.log.err) with content was "
                      "found in the "
                      "folder or its logs subfolder", " ".join(run["notes"]))
        shown = subprocess.run([sys.executable, "-B", str(TOOL), str(self.root / "T1"), "--table"],
                               capture_output=True, text=True, check=True).stdout
        self.assertIn("    note: no engine log (", shown)
        log.write_text("")
        self.assertEqual(notes(), (0, 0.0, ["no engine log"]))
        # A log without trace rows is a different fault and keeps its own note.
        log.write_text(stamp(T0 + 100_000) + "  INFO jaxe_gpu::session: boot stage=title elapsed_ms=9\n")
        self.assertEqual(notes(), (1, 0.0, ["under 90% of frames"]))
        log.unlink()
        # The launcher's name for the log, copied beside the lap files or into logs.
        for place in ("run-20261225-100000.log.err", "logs/run-20261225-100000.log.err"):
            (self.root / "T1" / place).write_text(kept)
            self.assertEqual(notes(), (1, 100.0, []))
            (self.root / "T1" / place).unlink()

    def rewritten(self, name, change, **plan):
        """A clean run whose CSV lines pass through `change`. Returns the new text and the run's report."""
        text, _ = drive(self.root, name, {100: (61_234, {})}, **plan)
        lines = text.splitlines()
        text = "\n".join(change(lines, [int(line.split(",")[0]) for line in lines[1:]])) + "\n"
        (self.root / name / CSV).write_text(text)
        return text, analyse([self.root / name])["runs"][0]

    def test_csv_that_starts_inside_the_lap_or_stops_before_its_end_is_noted(self):
        score = checker().score
        text, run = self.rewritten("whole", lambda lines, at: lines)
        self.assertEqual(run["notes"], [])
        whole = run["metrics"]["frames"]
        self.assertEqual(whole, score(text, T0, T0 + 240_000)["frames"])

        text, run = self.rewritten(
            "stopped", lambda lines, at: [lines[0]] + [x for x, t in zip(lines[1:], at) if t < T0 + 230_000])
        self.assertEqual(run["notes"], ["the CSV stops before lap 1 ended, so the checker refuses the lap "
                                        "and the figures cover only part of it"])
        self.assertLess(run["metrics"]["frames"], whole)
        with self.assertRaisesRegex(ValueError, "CSV does not cover lap end"):
            score(text, T0, T0 + 240_000)

        def begun(lines, at):
            first = next(i for i, t in enumerate(at) if t > T0) + 30
            return [lines[0]] + lines[1 + first:]

        text, run = self.rewritten("begun", begun)
        self.assertEqual(run["notes"], ["the CSV starts after lap 1 began, so the checker refuses the lap "
                                        "and the figures cover only part of it"])
        self.assertLess(run["metrics"]["frames"], whole)
        with self.assertRaisesRegex(ValueError, "CSV starts after lap"):
            score(text, T0, T0 + 240_000)

    def test_csv_whose_first_and_last_rows_are_exactly_at_the_lap_ends_is_not_noted(self):
        text, _ = drive(self.root, "exact", {100: (61_234, {})})
        rows = text.splitlines()[1:]
        start, end = int(rows[0].split(",")[0]), int(rows[-1].split(",")[0])
        marks = (self.root / "exact/tp-log.txt").read_text()
        marks = re.sub(r"(lap 1 start unix=)[\d.]+", rf"\g<1>{start / 1000:.3f}", marks)
        marks = re.sub(r"(lap 1 end unix=)[\d.]+", rf"\g<1>{end / 1000:.3f}", marks)
        (self.root / "exact/tp-log.txt").write_text(marks)
        run = analyse([self.root / "exact"])["runs"][0]
        self.assertEqual(run["notes"], [])
        self.assertEqual(run["metrics"]["frames"], checker().score(text, start, end)["frames"])

    def test_scored_row_without_present_intervals_is_counted_and_noted(self):
        def blank(lines, at):
            row = next(i for i, t in enumerate(at) if t > T0 + 50_000) + 1
            lines[row] = lines[row].rsplit(",", 1)[0] + ","
            return lines

        text, run = self.rewritten("blank", blank)
        self.assertEqual(run["csv"]["empty_rows"], 1)
        self.assertEqual(run["notes"], ["Skipped CSV rows without present intervals (1). "
                                        "The checker calls such a run invalid."])
        with self.assertRaisesRegex(ValueError, "invalid interval"):
            checker().score(text, T0, T0 + 240_000)
        _, clean = self.rewritten("clean", lambda lines, at: lines)
        self.assertEqual((clean["csv"]["empty_rows"], clean["csv"]["rows"]), (0, run["csv"]["rows"] + 1))

    def test_shader_activity_in_a_row_across_an_end_of_the_scored_window_is_noted_as_a_cold_run(self):
        def edit(lines, at, edge, column, value, rows):
            first = next(i for i, t in enumerate(at) if t > edge) + 1
            for row in range(first, first + rows if rows else len(lines)):
                cells = lines[row].split(",")
                cells[column] = value
                lines[row] = ",".join(cells)
            return lines

        def result(name, edge, column, value, rows=0):
            text, run = self.rewritten(name, lambda lines, at: edit(lines, at, edge, column, value, rows))
            expected = checker().score(text, T0, T0 + 240_000)
            shown = run["csv"]
            self.assertEqual((shown["new_shader_misses"], shown["pipelines_peak"]), (0, 0))
            self.assertEqual((shown["boundary_new_shader_misses"], shown["boundary_pipelines_peak"]),
                             (expected["shader_misses"], expected["pipelines_peak"]))
            self.assertEqual(run["metrics"]["frames"], expected["frames"])
            return (shown["boundary_new_shader_misses"], shown["boundary_pipelines_peak"],
                    [WARM in note for note in run["notes"]])

        making, misses = 6, 7  # the columns of the helper's CSV
        # The row that straddles lap start + 5 s, then the row that straddles the lap's end.
        self.assertEqual(result("missed", T0 + 5000, misses, "6"), (2, 0, [True]))
        self.assertEqual(result("making", T0 + 5000, making, "2", rows=1), (0, 2, [True]))
        self.assertEqual(result("ending", T0 + 240_000, making, "3", rows=1), (0, 3, [True]))
        # Rows that end in the first five seconds or begin after the lap are outside the checker's count.
        self.assertEqual(result("early", T0 + 2000, making, "2", rows=1), (0, 0, []))
        self.assertEqual(result("after", T0 + 241_500, making, "2", rows=1), (0, 0, []))

    def test_command_prints_a_table_for_a_capture_and_fails_on_a_folder_without_one(self):
        drive(self.root, "T1", {100: (61_234, dict(prepare_us=45_000))})
        command = [sys.executable, "-B", str(TOOL)]
        good = subprocess.run(command + [str(self.root / "T1"), "--table"], capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn("Diagnostic only", good.stdout)
        self.assertRegex(good.stdout, r"\n +61\.2 +T1 +1 +\d+\.\d +\d+ +cpu_prepare +75 ")
        listed = json.loads(subprocess.run(command + [str(self.root / "T1"), "--band", "1%"],
                                           capture_output=True, text=True, check=True).stdout)
        self.assertEqual(len(listed["frames"]), listed["tails"]["1%"]["frames"])
        self.assertGreater(len(listed["frames"]), 100)
        bad = subprocess.run(command + [str(self.root)], capture_output=True, text=True)
        self.assertEqual((bad.returncode, bad.stdout), (1, ""))
        self.assertIn("frame_tails: no tp-log.txt", bad.stderr)


if __name__ == "__main__":
    unittest.main()
