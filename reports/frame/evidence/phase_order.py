#!/usr/bin/env python3
"""Synthetic recording-queue experiment in arbitrary ticks. Run with python -B phase_order.py.

apps/jaxe/src/phase_order.rs at ea616ed prioritizes ready phases with a
moving average >= 3000 us. Consider only the stable final pair of a batch, with both baseline pops FIFO.
What if the next short, independent task ran before a blocked head?

This models one pop and the compulsory FIFO pop that follows a promotion.
It assumes a worker stays occupied until its task returns, a fixed external
signal and unchanged submission order. Real waits, dependencies, contention
and dispatch overhead require a separate trace. No conversion to FPS or ms.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Evidence:
    # ready() returning None also covers missing or out-of-range phase identities.
    # Require positive evidence for each condition, including independence.
    head: str = "unknown"
    neighbor: str = "unknown"
    independent: bool = False
    same_batch: bool = False
    verified_sites_and_ring: bool = False
    promotion_slot_free: bool = False  # no active promotion or next_fifo debt
    stable_final_pair: bool = False
    baseline_keeps_fifo: bool = False  # both pops

    def permits_swap(self):
        return (self.head == "blocked" and self.neighbor == "ready"
                and all(flag is True for flag in (
                    self.independent, self.same_batch, self.verified_sites_and_ring,
                    self.promotion_slot_free, self.stable_final_pair, self.baseline_keeps_fifo)))


@dataclass(frozen=True)
class Pair:
    signal: int       # head can start work at this tick
    head_cost: int
    neighbor_cost: int
    other_free: int   # remaining recording work on the other worker
    gpu_free: int     # end of previously submitted work

    def __post_init__(self):
        if any(type(t) is not int or t < 0 for t in vars(self).values()):
            raise ValueError("expected nonnegative integer ticks")
        if min(self.head_cost, self.neighbor_cost) == 0:
            raise ValueError("tasks must do work")


def schedule(pair, evidence=Evidence()):
    swap = evidence.permits_swap() and pair.signal > 0
    order = ("neighbor", "head") if swap else ("head", "neighbor")
    free = [0, pair.other_free]
    result = {"first": order[0]}
    for task in order:
        worker = 0 if free[0] <= free[1] else 1
        pop = free[worker]
        if task == "head":
            result["head_wait"] = max(0, pair.signal - pop)
            free[worker] = pop + result["head_wait"] + pair.head_cost
        else:
            free[worker] = pop + pair.neighbor_cost
        result[task + "_end"] = free[worker]
    result["join"] = max(free)
    # Earliest start of dependent GPU work, before any fixed downstream cost.
    result["gpu_start"] = max(result["join"], pair.gpu_free)
    return result


ASSUMED = Evidence("blocked", "ready", independent=True, same_batch=True,
                   verified_sites_and_ring=True, promotion_slot_free=True,
                   stable_final_pair=True, baseline_keeps_fifo=True)
CASES = {
    "exposed": Pair(5, 4, 3, 10, 0),
    "hidden": Pair(5, 4, 3, 10, 16),
    # A short wait would leave the first worker ready to do the long head.
    # Giving it the neighbor instead delays the head until a worker frees up.
    "worker_scarcity": Pair(1, 6, 3, 4, 0),
}


if __name__ == "__main__":
    print("Synthetic ticks only. Columns show FIFO -> adjacent.")
    print("case              head_wait    join     gpu_start")
    for name, pair in CASES.items():
        a, b = schedule(pair), schedule(pair, ASSUMED)
        columns = ("head_wait", "join", "gpu_start")
        print(f"{name:17}", "    ".join(f"{a[k]:2}->{b[k]:2}" for k in columns))
