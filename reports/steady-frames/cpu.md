# Can a queued texture miss a frame while two workers sleep?

**High confidence in a scheduling gap at `ea616ed`. Its contribution to gameplay tails is unverified.** A worker can defer a texture until it is 4 ms old, then sleep past that threshold even if the game has already asked for it. This warrants a targeted check on the 9800X3D and RX 9070 XT. Late texture arrival is the direct risk. It could also bunch uploads into a later frame. A pending texture alone does not establish that the game waited or missed a present.

## How it happens

For a current launcher with 16 available logical processors and no override, `release/jaxe.ps1:1812` leaves storage sizing to the engine. In `crates/jaxe-hle/src/modules/dstorage.rs`, `shared_workers` and `dstorage_workers_for` (797–848) give four workers. By default `scheduler` (619–640) sets the adaptive threshold at two. `Lanes::start` (1017–1100) counts running requests with the BCPack flag, including cache hits. It charges the slot before `execute` checks the decoded store and holds it through `mips::landed` until `Lanes::finish` (1101). Completing a transient buffer can include detiling and queuing uploads (`crates/jaxe-gpu/src/mips.rs:1118`).

With two such requests running, `defer_decode` (1009) can skip a low or normal lane head when fewer than 32 reads await service in that lane, its age since submission is below 4 ms and the class has at least 16 consecutive nonpending texture first polls. If no other work qualifies, `work` (908–998) waits without a timeout. New reads can wake a worker through `Scheduler::publish` (679), and a completion after deferral wakes sleepers. The clock crossing 4 ms triggers neither. A pending first poll clears the class counter through `StatusEntry::poll` (415), `dstorage/stats.rs:first_poll` (360) and `observe_texture` (1001) without waking a worker.

## Offline counterexample

An in-memory Python model evaluated the extracted deferral condition using the waits and notifications found in the Rust source. Eight model cases passed. No Windows, game or real timings were involved. Assume two unrelated BCPack jobs running, two idle workers, ample staging, 16 prior timely polls and one normal BCPack read submitted on another lane at 0 ms. Its first poll finds it pending at 2 ms. Assume no new submissions, incidental wakes or completions until 20 ms. The next selection occurs at 20 ms with or without that poll. A hypothetical timed recheck selects at 4 ms. High priority, only 15 timely polls, a backlog of 32 or adaptive decode disabled each allowed immediate selection. A completion at 1 ms allowed selection then. The illustrative 20 ms wait exceeds one 16.67 ms frame budget. It is not a measured frame delay.

## Which queues to measure

The earlier B9 proposal relies on a class-3 queue statistic. [Lane creation](../../crates/jaxe-hle/src/modules/dstorage.rs#L1188) clamps priority to −1 through 1 before adding one. This produces classes 0, 1 and 2. Identify the actual streaming lanes by submission and retirement order before applying a FIFO policy from another port. High priority alone does not establish a dependency between queues.

## How to rule this out

Check the lap delta of cumulative `decode_deferrals` (`crates/jaxe-gpu/src/work.rs:41`). Zero rules this out for the covered interval. A positive delta counts scheduler passes, including those finding other work. Correlate with `bcpack_pending` and `bcpack_pending_age_max_us` in the storage summary. Frame trace `storage_us` excludes time asleep before pickup. A diagnostic capture needs per-request submission, first deferral, pickup, status and upload times plus concurrent sleepers. Drop this explanation if no over-age deferrals coincide with delayed textures or later upload bursts around slow frames.

Compare default against `JAXE_ADAPTIVE_DECODE=0` first, holding worker count and CPU profile fixed. This tests the whole gate. If warranted, separately test one sleeper rechecking at the earliest deferred deadline, preserving submission order and status semantics. Use two ABBA blocks per workload, fast streaming at 50 m/s, warm 20 m/s and a quiet control, FG off. Require p99.9 to improve beyond baseline spread and a predeclared minimum, with fewer missed 60 Hz budgets. Reject worse contention, hitches, input, memory or texture detail. Review motion separately. Remove the override and restart for rollback.
