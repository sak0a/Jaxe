import copy
from pathlib import Path
import tempfile
import unittest

import exposure
import triage


def fixture(frame=1, slow=False):
    stages = [0] * 26
    stages[2] = 9000 if slow else 0
    return (f"INFO frame trace frame={frame} mark=1 interval_us={22000 if slow else 12000} "
            f"prepare_us=1200 gpu_wait_us={6000 if slow else 100} pipeline_max_us=0 "
            "residency_us=0 present_us=50 storage_us=80000 pacing_hold_us=0 "
            f"draws=500 compiled=2 shader_misses=0 base_presents=1 non_ok=0 skipped=0 stages_us={stages}")


class Trace(unittest.TestCase):
    def test_select_and_rank(self):
        rows = [triage.parse_line(fixture(i, i % 2 == 0)) for i in range(24)]
        self.assertFalse(triage.summarize(rows, 16667)["ranked"])
        result = triage.summarize(rows, 16667, True)
        self.assertTrue(result["ranked"])
        self.assertEqual(["stage.blocked", "gpu_wait"], [v["field"] for v in result["signals"][:2]])
        self.assertEqual(result["signals"][0]["mean_delta_ms"], 9)
        self.assertIsNone(result["median_estimated_busy_fraction"])
        self.assertEqual(result["slow_rows"], 12)
        self.assertEqual(result["observed_interval_ms"]["p95"], 22)
        for key in ["skipped", "non_ok", "frame", "base_presents"]:
            copied = copy.deepcopy(rows)
            copied[1][key] += 1
            self.assertFalse(triage.summarize(copied, 16667, True)["ranked"])

    def test_malformed(self):
        row = fixture()
        for bad in ("INFO frame trace", "frame trace frame", row.replace("mark=1", "mark=4294967296"),
                    row[:-2], row + " skipped=5", row.replace("skipped=0", ""),
                    row.replace("draws=500", "draws=-2"), row + " gpu_busy_est_us=12001",
                    row.replace("interval_us=12000", "interval_us=0")):
            with self.assertRaises(ValueError):
                triage.parse_line(bad)
        self.assertIsNone(triage.parse_line("frame trace: worker unavailable"))

    def test_no_comparator_and_no_rows(self):
        self.assertFalse(triage.summarize([triage.parse_line(fixture())], 1, True)["ranked"])
        with self.assertRaises(ValueError):
            triage.summarize([], 1)
        with self.assertRaises(ValueError):
            triage.summarize([triage.parse_line(fixture())], 0)

    def test_session_and_mark(self):
        with tempfile.TemporaryDirectory() as work:
            f = Path(work) / "trace.log"
            for enc in ("utf-16", "utf-8-sig"):
                f.write_text("unrelated line\n" + fixture(2) + "\n" + fixture(1), encoding=enc)
                with self.assertRaises(ValueError):
                    triage.read_trace(f)
                f.write_text(fixture(1) + "\n" + fixture(2).replace("mark=1", "mark=2"), encoding=enc)
                self.assertEqual(triage.read_trace(f, 2)[0]["frame"], 2)
                with self.assertRaises(ValueError):
                    triage.read_trace(f, 3)
                f.write_text("\n".join([fixture(1), fixture(2).replace("mark=1", "mark=0"),
                                         fixture(3)]), encoding=enc)
                with self.assertRaises(ValueError):
                    triage.read_trace(f, 1)


def tiny():
    return [dict(id=i, frame=frame, name=name, lane=lane, start=a, end=b, deps=deps)
            for i, frame, name, lane, a, b, deps in [
                ("a", 1, "latch", "cpu", 0, 1000, []),
                ("b", 1, "upload", "copy", 0, 3000, []),
                ("c", 1, "present", "graphics", 3000, 5000, ["a", "b"]),
                ("d", 2, "latch", "cpu", 1000, 4000, ["a"]),
                ("e", 2, "present", "graphics", 5000, 7000, ["c", "d"]),
                ("f", 2, "release", "copy", 7000, 9000, ["b", "e"])]]


class Exposure(unittest.TestCase):
    def test_tail_and_bottleneck_shift(self):
        r = exposure.report(dict(unit="us", events=tiny()))
        self.assertEqual(r["unit"], "ms")
        self.assertEqual(r["post_present_tail"], 2)
        self.assertEqual(r["max_input_age"], 6)
        self.assertEqual(r["presents"], [5, 7])
        self.assertEqual(r["mean_after_first"], 2)
        by_kind = {item["name"]: item for item in r["sensitivity"]}
        self.assertEqual(by_kind["release"]["zero_cost_per_frame"], 0)
        self.assertEqual(by_kind["latch"]["zero_cost_per_frame"], 0)
        self.assertEqual(by_kind["upload"]["zero_cost_per_frame"], 0.5)
        self.assertEqual(by_kind["upload"]["ten_percent_per_frame"], 0.15)
        self.assertEqual(by_kind["upload"]["zero_cost_post_first"], -1)
        self.assertEqual(exposure.report(tiny())["unit"], "model ticks")

    def test_earlier_latch_can_raise_age(self):
        rows = tiny()
        rows[3].update(start=5000, end=6100, deps=["a", "c"])
        rows[4].update(start=8000, end=9100, deps=["c", "d", "timer"])
        rows.insert(4, dict(id="timer", frame=2, lane="clock", name="release",
                            start=0, end=8000, deps=[]))
        rows[-1].update(start=9100, end=9300)
        data = exposure.report(dict(unit="us", events=rows))
        upload = next(r for r in data["sensitivity"] if r["name"] == "upload")
        self.assertEqual(upload["ten_percent_per_frame"], 0)
        self.assertGreater(upload["ten_percent_max_gap"], data["max_after_first"])
        self.assertGreater(upload["zero_cost_max_input_age"], data["max_input_age"])

    def test_incomplete_windows(self):
        for i, k, v in [(0, "id", ""), (0, "start", False), (1, "end", -1),
                        (1, "id", "a"), (2, "deps", ["b"]), (2, "start", 4000),
                        (3, "deps", []), (4, "deps", ["d"]), (4, "frame", 3),
                        (5, "deps", ["f"]), (5, "deps", ["b", "b"])]:
            data = tiny()
            data[i][k] = v
            with self.assertRaises(ValueError):
                exposure.report(data)
        with self.assertRaises(ValueError):
            exposure.report([])
        with self.assertRaises(ValueError):
            exposure.report(dict(unit="us", events=[dict(x, serial=1, signal=1) for x in tiny()]))


if __name__ == "__main__":
    unittest.main()
