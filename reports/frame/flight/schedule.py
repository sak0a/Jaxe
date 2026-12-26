"""One private BC1 generation ahead. Times are synthetic integer ticks only."""
import argparse
from dataclasses import asdict, dataclass
import json


@dataclass(frozen=True)
class Case:
    frames: int = 8
    costs: tuple = (3, 5, 2, 8, 1, 1)  # upload, decode, input, scene, HUD, present
    overhead: int = 1  # book next request, charged to this frame's CPU
    blockers: tuple = ()  # per-frame loss of a precondition
    stale: tuple = ()  # version superseded on arrival
    slots: int = 2
    shared: bool = False
    # Prior estimates for this asset class. Default experiments assume
    # known stationary costs. Tests deliberately supply incorrect profiles.
    estimates: tuple = ()


CASES = {
    "steady": Case(),
    "stale": Case(costs=(4, 7, 2, 3, 1, 1), stale=tuple(range(2, 9))),
    "short": Case(costs=(1, 1, 4, 6, 1, 1)),
    "pressure": Case(slots=1),
    "shared": Case(shared=True),
    "mixed": Case(blockers=("", "", "host", "alias", "", "held", "capture", ""), stale=(5,)),
}
OPS = ("upload", "decode", "latch", "scene", "hud", "present")
LANES = ("copy", "compute", "cpu", "graphics", "graphics", "graphics")
DEVICE = ("copy", "compute", "graphics")


def current(frame):
    return 17 * frame + 5


def input_id(frame):
    return 103 * frame + 41


@dataclass(frozen=True)
class Lease:
    frame: int
    generation: int
    slot: int
    serial: int


class Pool:
    """Single submitter. No actual title allocations or global admission tokens."""
    def __init__(self, capacity):
        if capacity not in (1, 2):
            raise ValueError("capacity")
        self.slots = [None] * capacity
        self.serial = self.peak = 0
        self.poisoned = False

    def reserve(self, frame, gen):
        if self.poisoned:
            raise RuntimeError("uncertain submission")
        if None not in self.slots:
            return None
        slot = self.slots.index(None)
        self.serial += 1
        lease = Lease(frame, gen, slot, self.serial)
        self.slots[slot] = (lease, (0, 0, 0))
        self.peak = max(self.peak, sum(s is not None for s in self.slots))
        return lease

    def refs(self, lease):
        entry = self.slots[lease.slot]
        if self.poisoned or entry is None or entry[0] != lease:
            raise RuntimeError("dead lease")
        return entry[1]

    def submit(self, lease, lane, signal):
        refs = list(self.refs(lease))
        if signal in (None, 2**64 - 1):
            self.poisoned = True
            raise RuntimeError("uncertain submission")
        if signal <= refs[lane]:
            raise RuntimeError("non-increasing signal")
        refs[lane] = signal
        self.slots[lease.slot] = (lease, tuple(refs))

    def retire(self, lease, completed):
        refs = self.refs(lease)
        if any(done is None or done >= 2**64 - 1 for done in completed):
            self.poisoned = True
            raise RuntimeError("completion unknown")
        if any(done < held for done, held in zip(completed, refs, strict=True)):
            return False
        self.slots[lease.slot] = None
        return True


@dataclass(frozen=True)
class Event:
    id: str
    frame: int
    name: str
    lane: str
    start: int
    end: int
    deps: list
    generation: int
    slot: int
    serial: int
    signal: int
    sample: int


class Admission:
    """One predictor per asset class, with feedback only after generation checks."""

    def __init__(self, case):
        u, d, latch, scene, hud, present = case.estimates or case.costs
        self.worthwhile = min(u + d - latch, scene + hud + present) > case.overhead
        self.retry_at = self.misses = 0

    def observe(self, frame, stale):
        if stale:
            self.misses = min(self.misses + 1, 3)
            self.retry_at = frame + (1 << self.misses)
        else:
            self.retry_at = self.misses = 0

    def allow(self, frame):
        return self.worthwhile and frame >= self.retry_at


ARMS = ("serial", "ahead", "adaptive")


class Plan:
    @classmethod
    def for_arm(cls, case, name):
        if name not in ARMS:
            raise ValueError("policy")
        return cls(case, name != "serial", adaptive=name == "adaptive")

    def __init__(self, case, ahead, *, adaptive=False):
        self.admission = Admission(case) if adaptive else None
        self.case = case
        self.ahead = ahead and not case.shared
        self.pool = Pool(case.slots if self.ahead else 1)
        self.by_id = {}
        self.covered = {}
        self.last = {}
        self.commands = []  # includes the release observations used by the adapter
        self.free = {}
        self.discards = self.early = self.full = 0

    def emit(self, lease, name, *after, overhead=0):
        i = OPS.index(name)
        lane = LANES[i]
        if self.case.shared and lane != "cpu":
            lane = "graphics"
        prev = self.last.get(lane)
        deps = list(dict.fromkeys(x.id for x in (*after, prev) if x))
        start = max((self.by_id[k].end for k in deps), default=0)
        signal = (prev.signal + 1 if prev else 1) if lane in DEVICE else 0
        sample = input_id(lease.frame) if i >= 2 else 0
        event = Event(f"e{len(self.by_id)}", lease.frame, name, lane, start,
                      start + self.case.costs[i] + overhead, deps, lease.generation,
                      lease.slot, lease.serial, signal, sample)
        # Propagate completion guarantees through waits and FIFO, never timestamp guesses.
        covered = [max((self.covered[k][q] for k in deps), default=0) for q in range(3)]
        if signal:
            queue = DEVICE.index(lane)
            self.pool.submit(lease, queue, signal)
            covered[queue] = signal
        self.covered[event.id] = tuple(covered)
        self.by_id[event.id] = self.last[lane] = event
        self.commands.append((name, event))
        return event

    def prepare(self, lease, *after):
        upload = self.emit(lease, "upload", *after, self.free.get(lease.slot))
        return self.emit(lease, "decode", upload)

    def retire(self, action, lease, terminal):
        # Host waits for this terminal value on the replay path.
        if not self.pool.retire(lease, self.covered[terminal.id]):
            raise RuntimeError("retire before completion")
        self.free[lease.slot] = terminal
        self.commands.append((action, terminal))

    def build(self):
        prev = pending = None
        for frame in range(1, self.case.frames + 1):
            discard = None
            gen = current(frame)
            if pending:
                lease, decoded = pending
                stale = (lease.frame, lease.generation) != (frame, gen)
                if self.admission:
                    self.admission.observe(frame, stale)
                if stale:
                    self.retire("discard", lease, decoded)
                    discard = decoded
                    pending = None
                    self.discards += 1
            if not pending:
                lease = self.pool.reserve(frame, gen)
                if lease is None:
                    raise RuntimeError("missing foreground slot")
                decoded = self.prepare(lease, prev, discard)

            pending = None
            future = None
            if (self.ahead and frame < self.case.frames
                    and (not self.admission or self.admission.allow(frame))
                    and not (self.case.blockers and self.case.blockers[frame])):
                predicted = current(frame + 1) - int(frame + 1 in self.case.stale)
                future = self.pool.reserve(frame + 1, predicted)
                self.full += int(future is None)
            latch = self.emit(lease, "latch", prev, discard, overhead=self.case.overhead if future else 0)
            scene = self.emit(lease, "scene", latch, decoded)
            hud = self.emit(lease, "hud", scene)
            prev = self.emit(lease, "present", hud)
            # Submit current graphics first. Private work cannot hold that packet up.
            if future:
                pending = future, self.prepare(future, latch)
                self.early += 1
            self.retire("observe", lease, prev)
        if any(self.pool.slots):
            raise RuntimeError("leaked lease")
        return self

    def metrics(self):
        shown = [e.end for e in self.by_id.values() if e.name == "present"]
        sampled = [e.start for e in self.by_id.values() if e.name == "latch"]
        ages = [end - start for end, start in zip(shown, sampled, strict=True)]
        return (shown[-1], max(ages), self.early, self.discards, self.full, self.pool.peak)

    def replay(self):
        for name, ev in self.commands:
            waits = [0, 0, 0]
            for k in ev.deps:
                src = self.by_id[k]
                if src.signal:
                    q = DEVICE.index(src.lane)
                    waits[q] = max(waits[q], src.signal)
            fields = (name, ev.frame, ev.generation, ev.slot, ev.serial, ev.sample,
                      DEVICE.index(ev.lane) if ev.signal else 3, ev.signal, *waits)
            yield " ".join(map(str, fields))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--trace", choices=CASES)
    cli.add_argument("--arm", choices=ARMS, default="ahead")
    args = cli.parse_args()
    if args.trace:
        plan = Plan.for_arm(CASES[args.trace], args.arm).build()
        print(json.dumps([asdict(e) for e in plan.by_id.values()], indent=2))
    else:
        print("case arm total_ticks max_input_age_ticks early discarded full peak_slots")
        for key, case in CASES.items():
            for arm in ARMS:
                print(key, arm, *Plan.for_arm(case, arm).build().metrics())
