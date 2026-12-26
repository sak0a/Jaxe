import runpy
import subprocess
import json
import sys
import tempfile
import unittest
from pathlib import Path
from lows import compare, extra

source = runpy.run_path(".agents/tests/test_performance.py")
fixture = source["fixture"]
original = source["gate"]

class Tests(unittest.TestCase):
    def test_exact_budget(self):
        row = extra([16666,16667,16667,16666,16667])
        self.assertEqual(row["over_60hz_intervals"],3)
        self.assertEqual(row["over_60hz_stretches"],2)
        self.assertEqual(row["longest_over_60hz_frames"],2)

    def test_rounding_and_means(self):
        row = extra([10000]*999 + [50000,100000])
        self.assertEqual(row["low_1pct_frames"],11)
        self.assertEqual(row["low_0_1pct_frames"],2)
        self.assertAlmostEqual(row["low_0_1pct_fps"],2e6/150000)
        self.assertAlmostEqual(row["low_1pct_fps"],11e6/240000)
        self.assertEqual(row["excess_from_50ms_or_longer_pct"],100)

    def test_small_persistent_misses(self):
        row = extra([20000]*3000)
        self.assertAlmostEqual(row["excess_ms_per_min"],10000)
        self.assertEqual(row["excess_from_50ms_or_longer_pct"],0)
        self.assertEqual(row["low_1pct_fps"],50)
        self.assertEqual(extra([10000])["excess_ms_per_min"],0)

    def test_invalid(self):
        for samples in ([], [0], [-4]):
            with self.assertRaises(ValueError):
                extra(samples)

    def test_project_arms_and_verdict_unchanged(self):
        for mode, cli in (("flat",False),("freeze",True),("tail",True)):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as d:
                fixture(Path(d),mode,cli=cli)
                a = original.compare(Path(d),"engine")
                b = compare(Path(d))
                for key in ["status","failures","review","engines"]:
                    self.assertEqual(a[key],b[key])
                for key in a["summary"]:
                    self.assertEqual(a["summary"][key],b["summary"][key])
                self.assertEqual(b["summary"]["low_1pct_fps"]["A"]["median"],50)
                if mode == "freeze":
                    self.assertEqual(b["status"],"REGRESSION")
                    self.assertLess(b["runs"]["B2"]["metrics"]["low_0_1pct_fps"],50)

    def test_cli_status_matches_project(self):
        for runs,mode in [(0,"flat"),(4,"flat"),(8,"flat"),(8,"freeze")]:
            with tempfile.TemporaryDirectory() as d:
                if runs:
                    fixture(Path(d),mode,runs=runs)
                results = []
                for script in [source["SCRIPT"], Path(__file__).with_name("lows.py")]:
                    call = subprocess.run([sys.executable,"-B",script,d], text=True, capture_output=True)
                    results.append((call.returncode, json.loads(call.stdout)["status"]))
                self.assertEqual(results[0],results[1])

    def test_unequal_settings_stop_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            fixture(Path(d),cli=True,switch=True)
            with self.assertRaises(ValueError):
                compare(Path(d))
            result = compare(Path(d),"JAXE_COPY_SLAB_REUSE")
            self.assertEqual(result["summary"]["low_0_1pct_fps"]["block_deltas"],[0,0])

if __name__ == "__main__":
    unittest.main()
