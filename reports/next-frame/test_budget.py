import json
from pathlib import Path
import unittest

from budget import schedule


class Timeline(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads(Path(__file__).with_name("example.json").read_text())

    def test_hidden_and_exposed(self):
        self.assertEqual(schedule(self.rows)[0], 10)
        self.assertEqual(schedule(self.rows, "upload")[0], 10)
        self.assertEqual(schedule(self.rows, "readback")[0], 9.5)
        self.assertEqual(schedule(self.rows, "lighting")[0], 5.5)

    def test_crossover(self):
        self.rows[2]["ms"] = 5
        self.assertEqual(schedule(self.rows)[0], 11.5)
        self.assertEqual(schedule(self.rows, "upload")[0], 10)
        self.assertIn("transfer", schedule(self.rows)[1])

    def test_tied_paths(self):
        self.rows[2]["ms"] = 3.5
        for kind in ("upload", "raster"):
            self.assertEqual(schedule(self.rows, kind)[0], 10)

    def test_serial_and_parallel(self):
        self.rows[2]["ms"] = 5
        self.rows[2]["lane"] = "graphics"
        self.assertEqual(schedule(self.rows)[0], 14)

    def test_malformed(self):
        first = self.rows[0]
        for rows in ([], [{}], [None], [first, first], [self.rows[2]], [{**first, "msec": 1}],
                     *[[dict(first, ms=x)] for x in (-1, float("nan"), float("inf"), True)]):
            with self.assertRaises(ValueError):
                schedule(rows)


if __name__ == "__main__":
    unittest.main()
