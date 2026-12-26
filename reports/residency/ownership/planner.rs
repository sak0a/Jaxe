//! Trace model for a single allocation with separate host and device backings.
//! Commands operate on canonical byte ranges. The adapter owns all physical storage.
use std::ops::Range;

pub type Bytes = Range<usize>;
pub type Timeline = [u64; 3];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Queue {
    Compute,
    Graphics,
    Copy,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Fence {
    pub queue: Queue,
    pub value: u64,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Output {
    /// Every access is mediated, and the device layout is reversible.
    Resident,
    /// As above, with a mandatory snapshot of the decoded bytes before returning.
    Cache,
    /// Conventional decode to host. The consumer uses a different GPU layout.
    Eager,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Request {
    Decode(Bytes, Output),
    Sample(Bytes, Queue),
    CpuRead(Bytes),
    CpuWrite(Bytes),
    Move { src: Bytes, dst: Bytes },
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Op {
    Decode,
    Upload,
    Sample,
    Readback,
    Snapshot,
    Restore,
    CpuWrite,
    CpuRead,
    CacheStore,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Command {
    pub op: Op,
    pub bytes: Bytes,
    pub generation: u64,
}

/// GPU commands are ordered with visibility barriers, including within one queue.
/// Upload sources are snapshotted before acceptance. Host commands follow GPU
/// completion when block_host is set. Snapshot appends to private scratch and
/// Restore consumes it in order, giving an overlapping move memmove semantics.
#[derive(Clone, Default, Debug, Eq, PartialEq)]
pub struct Plan {
    pub waits: Timeline,
    pub signal: Option<Fence>,
    pub block_host: bool,
    pub commands: Vec<Command>,
}

#[derive(Debug, Eq, PartialEq)]
pub enum Outcome {
    Accepted,
    Cancelled, // before side effects
    Rejected,  // before side effects
    Uncertain, // e.g. signal failure after execution
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Invalid,
    Fragmented,
    Exhausted,
    Poisoned,
    InFlight,
    HostStale,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Location {
    Cpu,
    Gpu,
    Both,
}

#[derive(Clone, Debug, Eq, PartialEq)]
struct Piece {
    bytes: Bytes,
    generation: u64,
    location: Location,
    writer: Option<Fence>,
    readers: Timeline,
}

impl Plan {
    fn emit(&mut self, op: Op, piece: &Piece) {
        self.commands.push(Command {
            op,
            bytes: piece.bytes.clone(),
            generation: piece.generation,
        });
    }

    fn gpu(
        &mut self,
        op: Op,
        piece: &mut Piece,
        queue: Queue,
        sent: Timeline,
    ) -> Result<(), Error> {
        let fence = *self.signal.get_or_insert(Fence {
            queue,
            value: sent[queue as usize]
                .checked_add(1)
                .filter(|&v| v != u64::MAX)
                .ok_or(Error::Exhausted)?,
        });
        assert_eq!(fence.queue, queue);
        if let Some(w) = piece.writer.filter(|w| w.queue != queue) {
            let wait = &mut self.waits[w.queue as usize];
            *wait = (*wait).max(w.value);
        }
        match op {
            Op::Upload | Op::Decode | Op::Restore => {
                for (i, value) in piece.readers.iter().enumerate() {
                    if i != queue as usize {
                        self.waits[i] = self.waits[i].max(*value);
                    }
                }
                piece.writer = Some(fence);
                piece.readers = [0; 3];
            }
            Op::Readback | Op::Sample | Op::Snapshot => {
                piece.readers[queue as usize] = fence.value;
            }
            _ => unreachable!(),
        }
        self.block_host |= op == Op::Readback;
        self.emit(op, piece);
        Ok(())
    }
}

#[derive(Debug, Eq, PartialEq)]
#[cfg_attr(test, derive(Clone))]
pub struct Planner {
    size: usize,
    max_pieces: usize,
    pieces: Vec<Piece>,
    generation: u64,
    sent: Timeline,
    done: Timeline,
    poisoned: bool,
}

impl Planner {
    /// Generation zero covers initialized, readable host bytes.
    pub fn new(size: usize) -> Result<Self, Error> {
        Self::bounded(size, size)
    }

    /// Cap committed interval count. A failed proposal leaves the full allocation
    /// readable through CpuRead, so an adapter can fall back without losing data.
    pub fn bounded(size: usize, max_pieces: usize) -> Result<Self, Error> {
        if size == 0 || max_pieces == 0 {
            return Err(Error::Invalid);
        }
        Ok(Self {
            size,
            max_pieces,
            pieces: vec![Piece {
                bytes: 0..size,
                generation: 0,
                location: Location::Cpu,
                writer: None,
                readers: [0; 3],
            }],
            generation: 0,
            sent: [0; 3],
            done: [0; 3],
            poisoned: false,
        })
    }

    /// Views are aliases of this same allocation, never independent copies.
    pub fn resolve(&self, view: Bytes, offset: usize, len: usize) -> Result<Bytes, Error> {
        let start = view.start.checked_add(offset).ok_or(Error::Invalid)?;
        let end = start.checked_add(len).ok_or(Error::Invalid)?;
        if len == 0 || end > view.end || view.end > self.size {
            return Err(Error::Invalid);
        }
        Ok(start..end)
    }

    /// Only caller-confirmed completions on the exact queue timeline.
    pub fn completed(&mut self, fence: Fence) -> Result<(), Error> {
        if fence.value == u64::MAX {
            // D3D12 GetCompletedValue reports this on device removal.
            self.poisoned = true;
        }
        if self.poisoned {
            return Err(Error::Poisoned);
        }
        let i = fence.queue as usize;
        if fence.value > self.sent[i] || fence.value < self.done[i] {
            return Err(Error::Invalid);
        }
        self.done[i] = fence.value;
        Ok(())
    }

    /// Whole-backing pressure escape. Materialize missing bytes first and keep
    /// the old resources alive until all queues retire, even after CPU overwrite.
    pub fn evict_gpu(&mut self) -> Result<(), Error> {
        if self.poisoned {
            return Err(Error::Poisoned);
        }
        if self.sent != self.done {
            return Err(Error::InFlight);
        }
        if self.pieces.iter().any(|p| p.location == Location::Gpu) {
            return Err(Error::HostStale);
        }
        for piece in &mut self.pieces {
            piece.location = Location::Cpu;
            piece.writer = None;
            piece.readers = [0; 3];
        }
        self.coalesce();
        Ok(())
    }

    /// Serialize proposal and acceptance. A failed callback after any possible
    /// side effect must return Uncertain. Never roll back an accepted GPU write.
    pub fn submit(
        &mut self,
        request: Request,
        execute: impl FnOnce(&Plan) -> Outcome,
    ) -> Result<Outcome, Error> {
        if self.poisoned {
            return Err(Error::Poisoned);
        }
        let mut next = Self {
            pieces: self.pieces.clone(),
            ..*self
        };
        let plan = next.prepare(request)?;
        if next.pieces.len() > self.max_pieces {
            return Err(Error::Fragmented);
        }
        self.poisoned = true; // also fail closed on callback unwind
        let outcome = execute(&plan);
        match outcome {
            Outcome::Accepted => *self = next,
            Outcome::Cancelled | Outcome::Rejected => self.poisoned = false,
            Outcome::Uncertain => {}
        }
        Ok(outcome)
    }

    fn covered(&mut self, bytes: Bytes) -> Result<&mut [Piece], Error> {
        if bytes.is_empty() || bytes.end > self.size {
            return Err(Error::Invalid);
        }
        for cut in [bytes.start, bytes.end] {
            let i = self.pieces.partition_point(|p| p.bytes.end <= cut);
            if i < self.pieces.len() && self.pieces[i].bytes.start < cut {
                let mut right = self.pieces[i].clone();
                right.bytes.start = cut;
                self.pieces[i].bytes.end = cut;
                self.pieces.insert(i + 1, right);
            }
        }
        let begin = self.pieces.partition_point(|p| p.bytes.end <= bytes.start);
        let end = self.pieces.partition_point(|p| p.bytes.end <= bytes.end);
        Ok(&mut self.pieces[begin..end])
    }

    fn coalesce(&mut self) {
        self.pieces.dedup_by(|b, a| {
            let merge = a.generation == b.generation
                && a.location == b.location
                && a.writer == b.writer
                && a.readers == b.readers;
            if merge {
                a.bytes.end = b.bytes.end;
            }
            merge
        });
    }

    fn prepare(&mut self, request: Request) -> Result<Plan, Error> {
        use Request::*;
        if matches!(request, Decode(..) | CpuWrite(..) | Move { .. }) {
            self.generation = self.generation.checked_add(1).ok_or(Error::Exhausted)?;
        }
        let generation = self.generation;
        let sent = self.sent;
        let mut plan = Plan::default();
        let read_gpu = |plan: &mut Plan, bytes: &mut [Piece], queue, op| -> Result<(), Error> {
            for p in bytes {
                if p.location == Location::Cpu {
                    plan.gpu(Op::Upload, p, queue, sent)?;
                    p.location = Location::Both;
                }
                plan.gpu(op, p, queue, sent)?;
            }
            Ok(())
        };
        match request {
            Decode(bytes, output) => {
                let pieces = self.covered(bytes)?;
                for p in &mut *pieces {
                    p.generation = generation;
                    plan.gpu(Op::Decode, p, Queue::Compute, sent)?;
                    p.location = Location::Gpu;
                }
                if output != Output::Resident {
                    for p in &mut *pieces {
                        plan.gpu(Op::Readback, p, Queue::Compute, sent)?;
                        p.location = if output == Output::Cache {
                            Location::Both
                        } else {
                            Location::Cpu
                        };
                    }
                    for p in pieces {
                        plan.emit(
                            if output == Output::Cache {
                                Op::CacheStore
                            } else {
                                Op::CpuRead
                            },
                            p,
                        );
                    }
                }
            }
            Sample(bytes, queue) => {
                if queue == Queue::Copy {
                    return Err(Error::Invalid);
                }
                read_gpu(&mut plan, self.covered(bytes)?, queue, Op::Sample)?;
            }
            CpuRead(bytes) => {
                let pieces = self.covered(bytes)?;
                for p in &mut *pieces {
                    if p.location == Location::Gpu {
                        plan.gpu(Op::Readback, p, Queue::Copy, sent)?;
                        p.location = Location::Both;
                    }
                }
                for p in pieces {
                    plan.emit(Op::CpuRead, p);
                }
            }
            CpuWrite(bytes) => {
                for p in self.covered(bytes)? {
                    p.generation = generation;
                    p.location = Location::Cpu;
                    // Do not erase prior GPU hazards on the old physical backing.
                    plan.emit(Op::CpuWrite, p);
                }
            }
            Move { src, dst } => {
                if src.len() != dst.len() {
                    return Err(Error::Invalid);
                }
                read_gpu(&mut plan, self.covered(src)?, Queue::Copy, Op::Snapshot)?;
                for p in self.covered(dst)? {
                    p.generation = generation;
                    plan.gpu(Op::Restore, p, Queue::Copy, sent)?;
                    p.location = Location::Gpu;
                }
            }
        }
        if let Some(fence) = plan.signal {
            self.sent[fence.queue as usize] = fence.value;
            if plan.block_host {
                self.completed(fence)?;
            }
        }
        self.coalesce();
        Ok(plan)
    }
}
