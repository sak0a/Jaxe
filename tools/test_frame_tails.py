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
