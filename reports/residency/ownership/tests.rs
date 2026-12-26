use crate::planner::{Queue::*, Request::*, *};
use std::collections::VecDeque;

fn capture(planner: &mut Planner, request: Request) -> Plan {
    let mut result = None;
    let status = planner.submit(request, |plan| {
        result = Some(plan.clone());
        Outcome::Accepted
    });
    assert_eq!(status, Ok(Outcome::Accepted));
    result.unwrap()
}

fn coverage(plan: &Plan, op: Op) -> Vec<usize> {
    plan.commands
        .iter()
        .filter(|c| c.op == op)
        .flat_map(|c| c.bytes.clone())
        .collect()
}

#[test]
fn bc1_trace_and_limits_are_stable() {
    let run = |bytes: &str| crate::trace(&["--bc1".into(), bytes.into()]);
    for n in ["262144", "262152", "2097152"] {
        let cases = [
            ("gpu", "decode sample"),
            ("fallback", "decode sample readback cpu_read"),
            ("overwrite", "decode cpu_write upload sample"),
            ("cache", "decode readback cache_store sample"),
            ("eager", "decode readback cpu_read upload sample"),
        ];
        let mut expected = String::new();
        for (case, ops) in cases {
            for op in ops.split_whitespace() {
                let generation = if case == "overwrite" && op != "decode" {
                    2
                } else {
                    1
                };
                expected.push_str(&format!("{case}\t{op}\t0\t{n}\t{generation}\n"));
            }
        }
        assert_eq!(run(n), Some(expected));
    }
    for bad in [
        "0",
        "262136",
        "262145",
        "2097160",
        "+262144",
        "-262144",
        "",
        "18446744073709551616",
    ] {
        assert!(run(bad).is_none());
    }
    assert!(crate::trace(&[]).is_none());
    assert!(crate::trace(&["--bad".into(), "262144".into()]).is_none());
}

#[test]
fn aliases_transfer_only_missing_generations() {
    let mut p = Planner::new(32).unwrap();
    let one = p.resolve(4..30, 2, 20).unwrap();
    let two = p.resolve(0..24, 9, 3).unwrap();
    capture(&mut p, Decode(one, Output::Resident));
    let overwrite = capture(&mut p, CpuWrite(two));
    assert_eq!(overwrite.signal, None);
    let sample = capture(&mut p, Sample(6..26, Graphics));
    assert_eq!(coverage(&sample, Op::Upload), [9, 10, 11]);
    assert_eq!(sample.waits, [1, 0, 0]);
    let read = capture(&mut p, CpuRead(3..14));
    assert_eq!(coverage(&read, Op::Readback), [6, 7, 8, 12, 13]);
    assert!(read.block_host);
    assert_eq!(capture(&mut p, CpuRead(3..14)).signal, None);
    assert!(coverage(&capture(&mut p, Sample(6..26, Compute)), Op::Upload).is_empty());
}

#[test]
fn cpu_overwrite_keeps_old_gpu_readers_and_disjoint_ranges_are_independent() {
    let mut p = Planner::new(16).unwrap();
    capture(&mut p, Sample(0..4, Graphics));
    capture(&mut p, Sample(0..4, Graphics));
    capture(&mut p, Sample(1..3, Compute));
    let separate = capture(&mut p, Decode(4..8, Output::Resident));
    assert_eq!(separate.waits, [0, 0, 0]);
    capture(&mut p, CpuWrite(0..8));
    let replaced = capture(
        &mut p,
        Move {
            src: 8..16,
            dst: 0..8,
        },
    );
    assert_eq!(replaced.waits, [2, 2, 0]);
    let next = capture(
        &mut p,
        Move {
            src: 0..8,
            dst: 1..9,
        },
    );
    assert_eq!(next.waits, [0, 0, 0]);
    assert_eq!(
        next.signal,
        Some(Fence {
            queue: Copy,
            value: 2
        })
    );
}

#[test]
fn retire_requires_readback_and_completion_even_after_discard() {
    let mut p = Planner::new(8).unwrap();
    let decode = capture(&mut p, Decode(0..8, Output::Resident));
    let mut fence = decode.signal.unwrap();
    assert_eq!(p.evict_gpu(), Err(Error::InFlight));
    fence.value += 1;
    assert_eq!(p.completed(fence), Err(Error::Invalid));
    p.completed(decode.signal.unwrap()).unwrap();
    assert_eq!(p.evict_gpu(), Err(Error::HostStale));
    capture(&mut p, CpuRead(0..4));
    assert_eq!(p.evict_gpu(), Err(Error::HostStale));
    let read = capture(&mut p, Sample(0..8, Graphics));
    capture(&mut p, CpuWrite(4..8));
    assert_eq!(p.evict_gpu(), Err(Error::InFlight));
    p.completed(read.signal.unwrap()).unwrap();
    p.evict_gpu().unwrap();
    let next = capture(&mut p, Sample(0..8, Graphics));
    assert_eq!(coverage(&next, Op::Upload), (0..8).collect::<Vec<_>>());
    assert_eq!(next.waits, [0; 3]);
    assert_eq!(next.signal.unwrap().value, 2);
}

#[test]
fn reject_bad_views_requests_and_post_submission_failure() {
    let mut p = Planner::new(8).unwrap();
    let unchanged = p.clone();
    for result in [
        p.resolve(3..8, 1, 5),
        p.resolve(7..9, 0, 1),
        p.resolve(0..8, 1, 0),
        p.resolve(3..8, usize::MAX, 2),
        p.resolve(0..8, 1, usize::MAX),
    ] {
        assert_eq!(result, Err(Error::Invalid));
    }
    for request in [
        Move {
            src: 0..3,
            dst: 5..7,
        },
        Move {
            src: 0..3,
            dst: 6..9,
        },
        CpuWrite(0..0),
        CpuRead(1..9),
        Sample(0..8, Copy),
    ] {
        assert_eq!(p.submit(request, |_| unreachable!()), Err(Error::Invalid));
        assert_eq!(p, unchanged);
    }
    assert_eq!(
        p.submit(Decode(0..8, Output::Cache), |_| Outcome::Uncertain),
        Ok(Outcome::Uncertain)
    );
    assert_eq!(
        p.submit(CpuRead(0..8), |_| unreachable!()),
        Err(Error::Poisoned)
    );
    assert_eq!(p.evict_gpu(), Err(Error::Poisoned));
}

// Byte-sized addressability with tagged values, so equal payloads cannot hide a stale generation.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Tag {
    generation: u64,
    origin: (u64, usize),
}

fn fresh(generation: u64, position: usize) -> Tag {
    Tag {
        generation,
        origin: (generation, position),
    }
}

struct Job {
    plan: Plan,
    uploads: Vec<Tag>,
    source: Vec<Tag>,
    expected: Vec<Tag>,
}

// A separate, immediately coherent byte array defines the expected semantics.
// The interpreter has two physical arrays and executes only runnable FIFO heads.
// It never consults the planner's metadata to choose a queue or answer a read.
struct Machine {
    oracle: Vec<Tag>,
    generation: u64,
    host: Vec<Tag>,
    gpu: Vec<Tag>,
    pending: [VecDeque<Job>; 3],
    done: Timeline,
    first: usize,
}

impl Machine {
    fn new(n: usize) -> Self {
        let oracle: Vec<_> = (0..n).map(|i| fresh(0, i)).collect();
        Self {
            host: oracle.clone(),
            oracle,
            generation: 0,
            gpu: vec![fresh(u64::MAX, 0); n],
            pending: Default::default(),
            done: [0; 3],
            first: 1,
        }
    }

    fn step(&mut self) {
        let q = (0..3)
            .map(|i| (self.first + i) % 3)
            .find(|&q| {
                self.pending[q]
                    .front()
                    .is_some_and(|j| (0..3).all(|i| j.plan.waits[i] <= self.done[i]))
            })
            .expect("unsatisfied dependencies");
        let job = self.pending[q].pop_front().unwrap();
        let mut scratch = VecDeque::new();
        for c in job.plan.commands {
            for i in c.bytes {
                match c.op {
                    Op::Upload => {
                        assert_ne!(self.gpu[i], job.uploads[i], "redundant upload");
                        self.gpu[i] = job.uploads[i];
                    }
                    Op::Decode => self.gpu[i] = fresh(c.generation, i),
                    Op::Sample => assert_eq!(self.gpu[i], job.expected[i], "stale sample"),
                    Op::Snapshot => {
                        assert_eq!(self.gpu[i], job.source[i], "stale move source");
                        scratch.push_back(self.gpu[i]);
                    }
                    Op::Restore => {
                        self.gpu[i] = Tag {
                            generation: c.generation,
                            ..scratch.pop_front().unwrap()
                        }
                    }
                    Op::Readback => {
                        assert_ne!(self.host[i], self.gpu[i], "redundant readback");
                        self.host[i] = self.gpu[i];
                    }
                    Op::CpuWrite | Op::CpuRead | Op::CacheStore => continue,
                }
                let expected = match c.op {
                    Op::Snapshot | Op::Upload => job.source[i],
                    _ => job.expected[i],
                };
                assert_eq!(self.gpu[i], expected, "wrong GPU value");
                assert_eq!(c.generation, expected.generation);
            }
        }
        assert!(scratch.is_empty());
        self.done[q] += 1;
        assert_eq!(job.plan.signal.unwrap().value, self.done[q]);
    }

    fn accept(&mut self, request: Request, plan: &Plan) -> Outcome {
        let source = self.oracle.clone();
        let covers =
            |op, bytes: &Bytes| assert_eq!(coverage(plan, op), bytes.clone().collect::<Vec<_>>());
        match &request {
            Decode(bytes, _) | CpuWrite(bytes) => {
                self.generation += 1;
                for i in bytes.clone() {
                    self.oracle[i] = fresh(self.generation, i);
                }
                if let Decode(_, output) = request {
                    covers(Op::Decode, bytes);
                    match output {
                        Output::Cache => covers(Op::CacheStore, bytes),
                        Output::Eager => covers(Op::CpuRead, bytes),
                        Output::Resident => assert!(coverage(plan, Op::Readback).is_empty()),
                    }
                } else {
                    covers(Op::CpuWrite, bytes);
                }
            }
            Move { src, dst } => {
                covers(Op::Snapshot, src);
                covers(Op::Restore, dst);
                self.generation += 1;
                for (s, d) in src.clone().zip(dst.clone()) {
                    self.oracle[d] = Tag {
                        generation: self.generation,
                        ..source[s]
                    };
                }
            }
            CpuRead(bytes) => covers(Op::CpuRead, bytes),
            Sample(bytes, _) => covers(Op::Sample, bytes),
        }
        assert_eq!(plan.block_host, !coverage(plan, Op::Readback).is_empty());
        if let Some(f) = plan.signal {
            let q = f.queue as usize;
            assert_eq!(plan.waits[q], 0);
            self.pending[q].push_back(Job {
                plan: plan.clone(),
                uploads: self.host.clone(),
                source,
                expected: self.oracle.clone(),
            });
            if plan.block_host {
                while self.done[q] < f.value {
                    self.step();
                }
            }
        }
        for c in &plan.commands {
            for i in c.bytes.clone() {
                match c.op {
                    Op::CpuWrite => self.host[i] = fresh(c.generation, i),
                    Op::CpuRead | Op::CacheStore => {
                        assert_eq!(self.host[i], self.oracle[i], "stale CPU value")
                    }
                    _ => continue,
                }
                assert_eq!(c.generation, self.oracle[i].generation);
            }
        }
        if let Decode(bytes, Output::Eager) = request {
            // The decoder's scratch buffer cannot serve the later image consumer.
            self.gpu[bytes].fill(fresh(u64::MAX, 0));
        }
        Outcome::Accepted
    }

    fn run(&mut self, planner: &mut Planner, r: Request) {
        assert_eq!(
            planner.submit(r.clone(), |p| self.accept(r, p)),
            Ok(Outcome::Accepted)
        );
    }

    fn finish(&mut self, planner: &mut Planner) {
        let all = 0..self.oracle.len();
        self.run(planner, Sample(all.clone(), Graphics));
        self.run(planner, CpuRead(all));
        while self.pending.iter().any(|q| !q.is_empty()) {
            self.step();
        }
        assert_eq!(self.gpu, self.oracle);
        assert_eq!(self.host, self.oracle);
    }
}

#[test]
fn moves_snapshot_every_overlap_direction_and_identity() {
    let n = 9;
    for len in 1..=n {
        for src in 0..=n - len {
            for dst in 0..=n - len {
                let mut planner = Planner::new(n).unwrap();
                let mut m = Machine::new(n);
                m.run(&mut planner, Decode(1..n - 1, Output::Resident));
                m.run(&mut planner, CpuWrite(3..6));
                m.run(
                    &mut planner,
                    Move {
                        src: src..src + len,
                        dst: dst..dst + len,
                    },
                );
                m.finish(&mut planner);
            }
        }
    }
}

#[test]
fn overlapping_aliases_and_deferred_queues_match_eager_oracle() {
    let mut seed = 0x5f31_b3cd_2848_3a97u64;
    let mut random = |n: usize| {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        seed as usize % n
    };
    for _ in 0..128 {
        let n = 31;
        let mut planner = Planner::new(n).unwrap();
        let mut m = Machine::new(n);
        for _ in 0..128 {
            m.first = random(3);
            let start = random(n);
            let len = random(n - start) + 1;
            let alias = random(start + 1);
            let bytes = planner.resolve(alias..n, start - alias, len).unwrap();
            assert_eq!(bytes, start..start + len);
            let request = match random(10) {
                0 | 1 => Decode(bytes, Output::Resident),
                2 => Decode(bytes, Output::Cache),
                3 => Decode(bytes, Output::Eager),
                4 => Sample(bytes, Graphics),
                5 => Sample(bytes, Compute),
                6 => CpuRead(bytes),
                7 => CpuWrite(bytes),
                _ => {
                    let dst = random(n - len + 1);
                    Move {
                        src: bytes,
                        dst: dst..dst + len,
                    }
                }
            };
            match random(12) {
                status @ (0 | 1) => {
                    let previous = planner.clone();
                    let outcome = planner.submit(request, |_| {
                        if status == 0 {
                            Outcome::Cancelled
                        } else {
                            Outcome::Rejected
                        }
                    });
                    assert!(matches!(
                        outcome,
                        Ok(Outcome::Cancelled | Outcome::Rejected)
                    ));
                    assert_eq!(planner, previous);
                }
                _ => m.run(&mut planner, request),
            }
            if random(4) == 0 && m.pending.iter().any(|q| !q.is_empty()) {
                m.step();
            }
        }
        m.finish(&mut planner);
    }
}

#[test]
#[should_panic(expected = "stale sample")]
fn oracle_detects_deliberately_removed_compute_wait() {
    let mut planner = Planner::new(8).unwrap();
    let mut m = Machine::new(8);
    m.run(&mut planner, Decode(0..8, Output::Resident));
    m.run(&mut planner, Sample(0..8, Graphics));
    m.pending[Graphics as usize][0].plan.waits = [0; 3];
    m.step();
}

#[test]
fn device_removal_is_never_a_completion() {
    let mut p = Planner::new(8).unwrap();
    let job = capture(&mut p, Decode(0..8, Output::Resident));
    let fence = Fence {
        queue: Compute,
        value: u64::MAX,
    };
    assert_eq!(p.completed(fence), Err(Error::Poisoned));
    assert_eq!(p.completed(job.signal.unwrap()), Err(Error::Poisoned));
    assert_eq!(p.evict_gpu(), Err(Error::Poisoned));
}

#[test]
fn pressure_rejection_keeps_the_old_data_and_allows_host_fallback() {
    let mut p = Planner::bounded(16, 3).unwrap();
    let mut m = Machine::new(16);
    m.run(&mut p, Decode(0..16, Output::Resident));
    m.run(&mut p, CpuWrite(0..1));
    m.run(&mut p, CpuWrite(1..2));
    assert_eq!(
        p.submit(CpuWrite(2..3), |_| unreachable!()),
        Err(Error::Fragmented)
    );
    m.run(&mut p, CpuRead(0..16));
    assert_eq!(m.host, m.oracle);
    p.completed(Fence {
        queue: Compute,
        value: m.done[Compute as usize],
    })
    .unwrap();
    p.evict_gpu().unwrap();
}
