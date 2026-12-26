"""Closed-loop admission controls. No future measurements enter the decision."""
from dataclasses import replace
import unittest

from schedule import ARMS, CASES, Admission, Plan
from test_schedule import verify


def run(case, arm):
    return Plan.for_arm(case, arm).build()


def summary():
    for name in ("steady", "stale"):
        case = CASES[name]
        for arm in ARMS:
            results = []
            for bits in range(128):
                bad = tuple(f for f in range(2, 9) if bits & (1 << (f-2)))
                plan = run(replace(case, stale=bad), arm)
                if verify(plan.by_id, lambda xs: xs[-1]) != list(range(1, 9)):
                    raise ValueError("wrong order")
                results.append(plan.metrics()[0])
            ref = run(case, "serial").metrics()[0]
            print(name, arm, "range", min(results), max(results), "wins", sum(x < ref for x in results),
                  "ties", results.count(ref), "losses", sum(x > ref for x in results))


class Feedback(unittest.TestCase):
    def test_skip_hidden_work_and_reduce_waste(self):
        for name in ("steady", "pressure", "shared"):
            self.assertEqual(run(CASES[name], "adaptive").metrics(), run(CASES[name], "ahead").metrics())
        self.assertEqual(run(CASES["short"], "adaptive").metrics()[0], 96)
        stale = run(CASES["stale"], "adaptive")
        self.assertEqual(stale.discards, 2)
        self.assertGreater(stale.metrics()[0], 128)
        self.assertLess(stale.metrics()[0], 142)

    def test_decisions_do_not_consult_the_next_outcome(self):
        for frame in range(2, 9):
            def attempted(bad):
                plan = run(replace(CASES["steady"], stale=bad), "adaptive")
                first = next(e for e in plan.by_id.values() if e.name == "upload" and e.frame == frame)
                prior = next(e for e in plan.by_id.values() if e.name == "present" and e.frame == frame - 1)
                return first.start < prior.end
            self.assertTrue(attempted(()))
            self.assertEqual(attempted(()), attempted((frame,)))

    def test_wrong_profile_can_regress(self):
        case = replace(CASES["short"], estimates=CASES["steady"].costs)
        self.assertGreater(run(case, "adaptive").metrics()[0], run(case, "serial").metrics()[0])

    def test_backoff_cap_and_recovery(self):
        a = Admission(CASES["steady"])
        for f, delay in [(2, 2), (5, 4), (10, 8), (19, 8)]:
            a.observe(f, True)
            self.assertFalse(a.allow(f + delay - 1))
            self.assertTrue(a.allow(f + delay))
        a.observe(28, False)
        self.assertEqual((a.retry_at, a.misses), (0, 0))

    def test_unrecognized_arm(self):
        with self.assertRaises(ValueError):
            Plan.for_arm(CASES["steady"], "fast")


if __name__ == "__main__":
    summary()
