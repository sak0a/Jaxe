from dataclasses import replace
import unittest

if __package__:
    from .phase_order import ASSUMED, CASES, Pair, schedule
else:
    from phase_order import ASSUMED, CASES, Pair, schedule


class PhaseOrder(unittest.TestCase):
    def test_idle_gpu_exposes_only_part_of_the_wait_saved(self):
        pair = CASES["exposed"]
        a, b = schedule(pair), schedule(pair, ASSUMED)
        self.assertEqual((a["head_wait"], a["join"], a["gpu_start"]), (5, 12, 12))
        self.assertEqual((b["head_wait"], b["join"], b["gpu_start"]), (2, 10, 10))
        self.assertEqual((b["neighbor_end"], b["head_end"]), (3, 9))

    def test_busy_gpu_hides_an_earlier_join(self):
        pair = CASES["hidden"]
        a, b = schedule(pair), schedule(pair, ASSUMED)
        self.assertEqual((a["join"], b["join"]), (12, 10))
        self.assertEqual((a["gpu_start"], b["gpu_start"]), (16, 16))

    def test_shorter_wait_can_delay_the_long_head(self):
        pair = CASES["worker_scarcity"]
        a, b = schedule(pair), schedule(pair, ASSUMED)
        self.assertEqual((a["head_wait"], b["head_wait"]), (1, 0))
        self.assertEqual((a["gpu_start"], b["gpu_start"]), (7, 9))

    def test_idle_second_worker_can_take_the_next_fifo_pop_immediately(self):
        pair = replace(CASES["exposed"], other_free=0)
        a, b = schedule(pair), schedule(pair, ASSUMED)
        self.assertEqual((a["first"], b["first"]), ("head", "neighbor"))
        for field in ("head_wait", "head_end", "neighbor_end", "join", "gpu_start"):
            self.assertEqual(a[field], b[field])

    def test_uncertain_or_ineligible_pair_stays_fifo(self):
        pair = CASES["exposed"]
        self.assertEqual(schedule(pair, ASSUMED)["first"], "neighbor")
        for field in vars(ASSUMED):
            with self.subTest(field=field):
                uncertain = replace(ASSUMED, **{field: None})
                self.assertEqual(schedule(pair, uncertain), schedule(pair))
        for change in (dict(head="ready"), dict(neighbor="blocked"), dict(same_batch=False),
                       dict(promotion_slot_free=False), dict(baseline_keeps_fifo=False)):
            self.assertEqual(schedule(pair, replace(ASSUMED, **change)), schedule(pair))
        self.assertEqual(schedule(replace(pair, signal=0), ASSUMED)["first"], "head")

    def test_bad_ticks_are_rejected(self):
        for bad in (-1, 0.1, True):
            with self.assertRaises(ValueError):
                Pair(bad, 4, 3, 10, 0)
        with self.assertRaises(ValueError):
            Pair(5, 4, 0, 10, 0)


if __name__ == "__main__":
    unittest.main()
