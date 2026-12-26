//! Emit normalized BC1 actions for a closed, single-mip replay.
pub mod planner;
#[cfg(test)]
mod tests;

use planner::{Op, Outcome, Output, Planner, Queue, Request::*};
use std::fmt::Write;

fn trace(args: &[String]) -> Option<String> {
    let [mode, size] = args else { return None };
    if mode != "--bc1" || !size.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let n = size.parse::<usize>().ok()?;
    if !(262_144..=2_097_152).contains(&n) || !n.is_multiple_of(8) {
        return None;
    }
    let sample = || Sample(0..n, Queue::Graphics);
    let mut rows = String::new();
    for (case, output, uses) in [
        ("gpu", Output::Resident, vec![sample()]),
        ("fallback", Output::Resident, vec![sample(), CpuRead(0..n)]),
        (
            "overwrite",
            Output::Resident,
            vec![CpuWrite(0..n), sample()],
        ),
        ("cache", Output::Cache, vec![sample()]),
        ("eager", Output::Eager, vec![sample()]),
    ] {
        let mut planner = Planner::bounded(n, 1).unwrap();
        for request in std::iter::once(Decode(0..n, output)).chain(uses) {
            planner
                .submit(request, |plan| {
                    for command in &plan.commands {
                        let op = match command.op {
                            Op::Decode => "decode",
                            Op::Upload => "upload",
                            Op::Readback => "readback",
                            Op::Sample => "sample",
                            Op::CpuWrite => "cpu_write",
                            Op::CpuRead => "cpu_read",
                            Op::CacheStore => "cache_store",
                            Op::Snapshot | Op::Restore => unreachable!(),
                        };
                        writeln!(
                            rows,
                            "{case}\t{op}\t{}\t{}\t{}",
                            command.bytes.start,
                            command.bytes.len(),
                            command.generation
                        )
                        .unwrap();
                    }
                    Outcome::Accepted
                })
                .unwrap();
        }
    }
    Some(rows)
}

fn main() {
    let Some(rows) = trace(&std::env::args().skip(1).collect::<Vec<_>>()) else {
        eprintln!("usage: owner --bc1 BYTES (262144..2097152, multiple of 8)");
        std::process::exit(2);
    };
    print!("{rows}");
}
