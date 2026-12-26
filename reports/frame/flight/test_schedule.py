"""Adversarial completion order. This oracle never uses the planner's clock."""
from dataclasses import replace
from random import Random
import unittest

from schedule import CASES, Case, Plan, Pool


def verify(events, choose):
    """Complete any topologically ready command, checking ownership and observable data."""
    queue = dict(events)
    done, live, raw, ready, samples, scenes = set(), {}, {}, {}, {}, {}
    shown, history = [], None
    final = {}
    for e in events.values():
        if e.name in ("decode", "present"):
            final[e.serial] = e.id
    while queue:
        runnable = [e for e in queue.values() if all(dep in done for dep in e.deps)]
        if not runnable:
            raise ValueError("unresolved dependency")
        e = choose(runnable)
        del queue[e.id]
        f, slot, token = e.frame, e.slot, (e.serial, e.generation)
        expected = 17 * f + 5
        if e.name == "upload":
            if slot in live or f > len(shown) + 2 or e.sample:
                raise ValueError("unsafe upload")
            raw[slot] = live[slot] = token
        elif e.name == "decode":
            if raw.get(slot) != token or e.sample:
                raise ValueError("decode hazard")
            ready[slot] = token
        elif e.name == "latch":
            if f != len(shown) + 1 or samples:
                raise ValueError("latch ahead")
            samples[f] = e.sample
        elif e.name == "scene":
            if ready.get(slot) != token or e.generation != expected:
                raise ValueError("stale asset")
            if samples.get(f) != e.sample:
                raise ValueError("input hazard")
            scenes[slot] = [e.generation, history, e.sample]
        elif e.name == "hud":
            if slot not in scenes:
                raise ValueError("missing scene")
            scenes[slot].extend((f, e.sample))
        elif e.name == "present":
            # Independent serial visibility oracle.
            prev = None if f == 1 else expected - 17
            if (f != len(shown) + 1
                    or scenes.pop(slot, None) != [expected, prev, 103 * f + 41, f, 103 * f + 41]):
                raise ValueError("wrong output")
            shown.append(f)
            samples.pop(f)
            history = expected
        else:
            raise ValueError("unknown operation")
        if final.get(e.serial) == e.id:
            if live.pop(slot) != token:
                raise ValueError("wrong owner")
        done.add(e.id)
    if live or samples or scenes:
        raise ValueError("shutdown")
    return shown


class FlightTests(unittest.TestCase):
    def test_both_policies_match_serial_in_delayed_orders(self):
        rng = Random(6471)
        for _ in range(128):
            n = rng.randint(2, 12)
            case = Case(frames=n, costs=tuple(rng.randint(1, 21) for _ in range(6)),
                        stale=tuple(f for f in range(2, n + 1) if rng.random() < 0.3),
                        blockers=tuple(rng.choice(("", "", "", "unknown")) for _ in range(n)))
            for ahead in (True, False):
                plan = Plan(case, ahead).build()
                for pick in (rng.choice, lambda choices: choices[-1]):
                    self.assertEqual(verify(plan.by_id, pick), list(range(1, n + 1)))
                self.assertLessEqual(plan.pool.peak, 1 + ahead)
                self.assertFalse(any(plan.pool.slots))

    def test_dropped_decode_and_missing_latch_order_detected(self):
        p = Plan(CASES["steady"], True).build()
        for name, f, missing, reason in (("scene", 1, "decode", "stale asset"),
                                         ("latch", 2, "present", "latch ahead")):
            events = p.by_id.copy()
            e, = (e for e in events.values() if e.name == name and e.frame == f)
            events[e.id] = replace(e, deps=[i for i in e.deps if events[i].name != missing])
            with self.assertRaisesRegex(ValueError, reason):
                verify(events, lambda choices: choices[-1])

    def test_noncritical_asset_can_lose_even_with_overlap(self):
        for name, delta in (("steady", -36), ("stale", 14), ("short", 7), ("mixed", -12)):
            a, b = [Plan(CASES[name], ahead).build() for ahead in (False, True)]
            self.assertEqual(b.metrics()[0] - a.metrics()[0], delta)
            if name == "short":
                self.assertGreater(b.metrics()[1], a.metrics()[1])
            elif name == "stale":
                self.assertEqual((b.early, b.discards), (7, 7))

    def test_one_slot_and_shared_queue_fall_back_exactly(self):
        for name in ("shared", "pressure"):
            a, b = [Plan(CASES[name], ahead).build() for ahead in (False, True)]
            self.assertEqual(a.commands, b.commands)
            self.assertEqual(b.early, 0)
            self.assertEqual(b.full, 7 if name == "pressure" else 0)

    def test_only_eligible_assets_submit_before_observe(self):
        commands = Plan(CASES["mixed"], True).build().commands
        early, last = [], 0
        for op, e in commands:
            if op == "observe":
                last = e.frame
            elif op == "upload" and e.frame == last + 2:
                early.append(e.frame)
        self.assertEqual(early, [2, 5, 8])

    def test_delayed_reader_blocks_reuse_and_stale_release(self):
        pool = Pool(1)
        first = pool.reserve(1, 9)
        for q, n in enumerate((5, 7, 9)):
            pool.submit(first, q, n)
        for done in ((4, 7, 9), (5, 6, 9), (5, 7, 8)):
            self.assertFalse(pool.retire(first, done))
            self.assertIsNone(pool.reserve(2, 10))
        self.assertTrue(pool.retire(first, (5, 7, 9)))
        retry = pool.reserve(1, 9)
        with self.assertRaisesRegex(RuntimeError, "dead lease"):
            pool.retire(first, (5, 7, 9))
        self.assertTrue(pool.retire(retry, (0, 0, 0)))  # cancel before any submit

    def test_missing_dependency_cannot_retire_by_timestamp(self):
        plan = Plan(Case(), True)
        lease = plan.pool.reserve(1, 22)
        upload = plan.emit(lease, "upload")
        decode = plan.emit(lease, "decode")  # deliberately missing the upload edge
        self.assertLess(upload.end, decode.end)
        with self.assertRaisesRegex(RuntimeError, "retire before completion"):
            plan.retire("discard", lease, decode)

    def test_removed_device_sentinel_is_not_a_completion(self):
        pool = Pool(1)
        lease = pool.reserve(1, 22)
        pool.submit(lease, 0, 3)
        with self.assertRaisesRegex(RuntimeError, "unknown"):
            pool.retire(lease, (2**64 - 1, 0, 0))
        self.assertTrue(pool.poisoned)
        self.assertTrue(all(pool.slots))

    def test_unknown_submission_stops_both_slots(self):
        pool = Pool(2)
        first, second = pool.reserve(1, 9), pool.reserve(2, 12)
        pool.submit(first, 0, 1)
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            pool.submit(second, 1, None)
        with self.assertRaisesRegex(RuntimeError, "dead lease"):
            pool.retire(first, (99, 99, 99))
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            pool.reserve(3, 14)
        self.assertTrue(all(pool.slots))

    def test_overlap_is_possible_but_never_advances_input(self):
        p = Plan(CASES["steady"], True).build()
        timings = {(e.frame, e.name): e for e in p.by_id.values()}
        for f in range(1, 8):
            end = timings[f, "present"].end
            self.assertLess(timings[f + 1, "upload"].start, end)
            self.assertGreaterEqual(timings[f + 1, "latch"].start, end)
            self.assertLessEqual(timings[f, "hud"].end, end)


if __name__ == "__main__":
    unittest.main()
