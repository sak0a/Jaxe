# Exact root views behind live shader writes

**Off by default. Hold for hardware validation.** `JAXE_FORWARD_EXACT=1` tests a narrower alternative to settling a producer before a setter-sized root SRV can read overlapping memory through a different host buffer. The proposed benefit is removing a CPU dependency and a CPU copy at that consumer. The original producer still publishes its changed bytes to title memory. A graphics copy into a shared system-memory buffer can itself cross PCIe.

## Replay

Use an engine checkout with the proposed `JAXE_FORWARD_EXACT` change and the base Git object `ea616edb5ce8159b25ef49859bce68cf57e6114b`. From the root of this checkout on a 64-bit host, use Python 3.10+, Git and a recent stable Rust compiler.

~~~sh
python3 -B reports/residency/consumer/replay.py
~~~

The script uses `git show` for the base, reads the working tree for the candidate, compiles extracted engine code in a temporary directory and runs three isolated processes. It unsets the flag for the baseline and default and sets it for the opt-in. No Cargo build, driver or game assets are needed.

## What was exercised

A registered 4 MiB card-backed buffer A contains a separately registered 512 KiB CPU-visible buffer B. The larger lookup starts at A's base and the root lookup starts inside B. The extracted `shadow::holding_span` selects different owners. `draw::refresh_root_srv`, the memo and the list record one exact request even after a duplicate bind. The engine clamps the setter size to the remaining bytes in B. This is a constructed route. Capture frequency is unknown.

The replay extracts the planner, step conflict checks, source span collection, journal query, recheck, deferred refresh arms, batch gathering, closure declarations, exact-range subtraction, flight counts and release. A changed-byte merge uses the engine's scalar run finder. A synthetic line, journal and buffer arrays stand in for kernel write tracking, actual resource creation, CPU copies, queue execution, GPU writes and readback. Wait counts are conflicting-step decisions. They exclude other reasons to wait, overlap and scheduling costs.

| 64 KiB view | Conflict wait | CPU mirror copy | Graphics copy | Writer bytes published |
|---|---:|---:|---:|---:|
| Base and candidate default | 1 | 65,536 | 0 | 16,384 |
| Candidate enabled, clean source | 0 | 0 | 65,536 | 16,384 |
| Stale last page, all modes | 1 | 65,536 | 0 | 16,384 |

All three modes passed 35 admission and fallback cases, 13 byte replays including unaligned and end-clamped ranges, and a negative staged-destination example. A shader changes every fourth byte. The stale case changes a different byte on the CPU. The checks compare the draw, untouched neighbours, original publication, closure release and a later CPU refresh. The enabled case also tests paired and unpaired later shader writes before retirement.

## Why the restrictions matter

Independent review found that forwarding into a two-sided destination would leave its CPU comparison reference stale. If A changes 0 to 1, a subsequent shader restoring 0 through B could compare equal to B's old CPU side. The title would retain 1. The replay reproduces this merge failure. The candidate accepts only a single-backed destination and makes a later overlapping writer wait before taking a CPU snapshot. That conservative guard can also stall unrelated single-backed shadows with overlapping owners while the feature is active.

Require one complete live writer, current source pages, no conflicting sibling access in either buffer and no overlapping queued or landing labels. Untracked, final or privately owned ranges, pending destination writes, missing resources and signal batching fall back. Timing modes that disable the relay bypass this path. The queue code already holds both resources through the consumer flight. The replay cannot establish device visibility, queue ordering, racing CPU writes or mapped heap compatibility.

## Hardware decision

Follow [the experiment plan](plan.md) and the engine's matched-performance protocol. Use a separate diagnostic capture to verify nonzero `considered`, `forwarded` and `bytes` on the exact-root debug line. Verify actual submit and relay waits, CPU mirror volume, PCIe traffic, GPU copy time, queue transitions and snapshots on both mapped and shared resources. Include unpaired shader writes, queue switches, CPU title changes and resource reuse. Reject the experiment on a single content mismatch, device error, missing engagement, new stall or failure to improve native end-to-end results. Unset the switch to return to normal behavior.
