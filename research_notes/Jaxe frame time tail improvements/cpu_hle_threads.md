# CPU-side frame-time tail risks: HLE system modules, threads and synchronisation

Static, read-only code audit of the fork at HEAD `ea616ed` (Windows path). Nothing was built or run: this container has no GPU and no game. **Every effect below is a hypothesis.** Numbers are quoted only from code comments, commit messages or docs, and each quote says whose measurement it is. Paths are relative to the repository root. "Engine default" means the value with no environment variable set; "launcher default" means what `release/jaxe.ps1` sets for a normal Play.

Upstream check: `origin/main` in the upstream clone is 13 commits ahead; of the files audited here it changes only `crates/jaxe-core/src/logging.rs` (the synchronous warning write now ignores a write error; still synchronous) and `crates/jaxe-loader/src/crash.rs`. No finding below is already fixed upstream.

## Thread mapping: priorities, affinity, processor numbers, and competition from Jaxe's own pools

### Takeaway
On most PCs Jaxe places nothing: any CPU that is not "two equal L3 domains" or "hybrid with at least 14 fast logical processors" runs in `Free` mode, where the title's affinity requests are answered "success" and dropped and Windows schedules everything. Tail protection therefore rests on per-pool priority conventions (title threads clamped by the launcher, compilers and storage below normal with boosts, submit worker highest) while the title's process-wide "no priority boost" also applies to Jaxe's own threads.

### Cited Findings
- The console model is 14 title processors (7 cores x 2); the title places threads only with `SetThreadGroupAffinity`: task workers on processors 0-7, five recording threads sharing 8-12 (`crates/jaxe-hle/src/modules/placement.rs:83`, `:47-55`, hook at `:952-1014`).
- Automatic mode selection (`crates/jaxe-hle/src/modules/placement/topology.rs:80-119`): process mask clips a core -> `Free`; mixed core classes -> `Fast` only if the fastest class has at least 14 logical processors and even cache coverage, else `Free` ("too few fast processors on a mixed CPU"); uniform cores -> `SplitL3` only for exactly two equal, whole L3 domains, else `Free` ("no pair of L3 domains", "unknown or unequal L3 sizes"). `docs/cpu.md` states the same rules and that asymmetric X3D (96+32 MiB) is left to the OS.
- `Fast` mode binds title threads and the layer's frame threads to "fastest class and largest L3" only when that set differs from the process mask and has at least `MIN_BOUND = 12` processors; every other thread keeps the full mask (`placement.rs:246`, `:334-362`).
- A dropped placement returns success to the title without placing the thread (`placement.rs:665`, `:743`, `:972`, `:1004`). In `Fast` mode the title's `SetThreadAffinityMask` is not passed on (`placement.rs:578-596`).
- Title `SetThreadPriority` passes through unless `JAXE_TITLE_PRIO_CLAMP` is set (engine default: no clamp). The code comment gives the motive: "the priority inversion that cost the reference 13-28 % of its frames over 50 ms on a 6-core host (2 % with the clamp)" - the reference layer's measurement, as cited by the comment (`placement.rs:1016-1031`). **The launcher always sets `JAXE_TITLE_PRIO_CLAMP=1`** (cap at above normal) and `normal` for the 9800X3D ("Measured on this model: its job threads no longer hold up command recording") and the i5-13500H (`release/jaxe.ps1:1411-1412`, `:1451`, `:1740-1743`).
- The title disables dynamic priority boost for the whole process at start, "our host threads included"; `JAXE_PRIORITY_BOOST=keep` swallows the disable (engine default: passed on). The launcher lists it only as an Extra: "Testing: keeps Windows' thread priority boost on ... Aimed at fewer short hitches" (`placement.rs:1033-1048`, `release/jaxe.ps1:9259`).
- The layer's frame (recording) threads are raised to HIGHEST only with `JAXE_RECORD_PRIORITY=1` (off by default) (`placement.rs:459-490`, `:905-945`).
- Every title thread is created suspended through a wrapper that sets flush-to-zero/denormals-are-zero (one `Box` per thread) and is bound when a binding exists (`placement.rs:443-455`, `:517-573`).
- Jaxe's own pools and their priorities:
  - Pipeline compilers run BELOW_NORMAL and are raised to `JAXE_WAIT_BOOST` level (default normal) while a draw waits for the pipeline being made; the comment says lowest priority was rejected because "a worker is preempted by every thread of the running title" (`crates/jaxe-gpu/src/pipeline/make.rs:2639-2697`, `crates/jaxe-gpu/src/perf_flags.rs:160-174`).
  - Submit-ahead worker defaults to HIGHEST; helper priority is unset unless the launcher picked a model; list recyclers stay "as spawned" unless `JAXE_RECYCLE_PRIORITY` is set (`perf_flags.rs:187-232`). Launcher model overrides: i5-12400F `JAXE_HELPER_PRIORITY=above`, i5-12600K `JAXE_SUBMIT_AHEAD_PRIORITY=above`, i5-13600KF `JAXE_SUBRENDER_ORDER=1` (`release/jaxe.ps1:1447-1453`); `docs/cpu.md` calls these "candidate settings for local comparison, with no guaranteed frame-rate gain".
  - DirectStorage unpack workers: a quarter of the logical processors (2-8) up to 16 processors, RAM-capped; the comment records "A quarter of them measured 28 -> 20 % of the frames over 60 ms in their swings, at the cost of throughput while the camera turns" (the code author's measurement). They start below normal; one leader (two above 12 processors) is lifted to normal or above normal on a backlog of 8 or a queue age of 4 / 10-30 ms (`crates/jaxe-hle/src/modules/dstorage.rs:786-799`, `:836-847`, `:883-947`).
  - XAsync pool workers, the serialized-queue worker and the input poll thread call `placement::title_thread()`, so in `Fast` mode they are bound with the title's threads (`crates/jaxe-hle/src/modules/xasync.rs:106-110`, `:189-191`; `crates/jaxe-hle/src/modules/gameinput.rs:1252-1258`).
- Launcher worker budgets on Ryzen 4/6/8-core SMT presets: `JAXE_SUBRENDER_WORKERS=5`, compilers = threads/3, `JAXE_APU_WORKERS` = threads/4 (`release/jaxe.ps1:1402-1412`); the preset is kept only after a two-run benchmark comparison (`docs/cpu.md`, `JAXE_CPU_BALANCED`).
- `JAXE_D3D_BG_IDLE` (off) would put the D3D12 runtime's background threads at idle priority; its doc quotes one run ("1,000-1,200 ms a frame on one shot while those threads ran, 830-950 ms once they stopped") and says the cost is unknown because a runtime wait on such a thread "lasts until Windows' starvation boost runs it (a few seconds)" (`crates/jaxe-gpu/src/bgidle.rs:1-12`).
- Opt-in placement refinements, all off by default: `JAXE_CCD_SINGLE`, `JAXE_L3_RENDER_CORE`, `JAXE_L3_SPREAD`, `JAXE_L3_BURST` (`placement.rs:190-199`, `:713`, `:834`, `:878`).

### Inferences
- **6-core/12-thread and 8-core single-L3 CPUs get no placement at all.** The title creates workers for 14 console processors; Jaxe adds a submit worker, 5-8 recording threads, compilers, 2-4 storage workers, sound decoders, input, log and watcher threads. On 12 logical processors this is oversubscribed during streaming bursts, which is exactly when frame tails form.
- **Disabled priority boost removes a safety net for Jaxe's normal-priority threads.** With boosts off process-wide, a Jaxe thread at normal priority that a frame thread waits on gets no wake boost when its event is signalled, and competes with title threads at above normal (clamped) or highest (unclamped). Only pools with explicit handling (compilers, storage leaders, submit worker) are protected. A per-thread policy (re-enable boost only on Jaxe's own frame-critical threads) would be narrower than `JAXE_PRIORITY_BOOST=keep`, which changes the title's threads too.
- **Hybrid CPUs with fewer than 14 fast logical processors run `Free`** (for example 6 P-cores with SMT = 12, or 8 P-cores without SMT = 8). Windows then decides which Jaxe helper lands on an E-core; a frame thread waiting on such a helper waits longer. Soft steering with CPU Sets (not hard affinity) could keep background pools on E-cores and frame-critical helpers on P-cores.
- **Asymmetric X3D parts run `Free`**, so behaviour depends on the vendor's game-mode core parking recognising the process. The existing manual `JAXE_CORES=fast` already computes "largest L3" cores; an automatic rule for a V-cache CCD with at least 14 logical processors is a testable extension.
- Nothing keeps a background thread off the SMT sibling of the main, render or submit thread outside `SplitL3` with `JAXE_L3_RENDER_CORE=1`.

### Gaps
- Live thread counts, priorities and which Jaxe threads a frame actually waits on at normal priority cannot be read statically; a `JAXE_CPU_PROFILE` or kernel scheduler trace on a 6-core host is needed.
- No measurement in the repository for `JAXE_PRIORITY_BOOST=keep`, `JAXE_RECORD_PRIORITY`, `JAXE_WAIT_BOOST`, `JAXE_RECYCLE_PRIORITY` or `JAXE_D3D_BG_IDLE` beyond the comments quoted.
- Whether Windows honours a per-thread boost re-enable after a process-wide disable was not verified here.

## Waits: events, semaphores, critical sections, WaitOnAddress, Sleep, and timer resolution

### Takeaway
There is no emulation layer for synchronisation: the title's events, semaphores, critical sections, SRW locks and `WaitOnAddress` are the host's own, bound straight into the import table. Jaxe wraps only `Sleep` (always) and `WaitForSingleObject(Ex)` (when the spin switch is set, which the launcher does at 12 or more threads); the timer tick is 1 ms process-wide, and the residual jitter sources are the title's own `Sleep(0)`/`Sleep(1)` polling loops.

### Cited Findings
- "Only the differences live here; everything else passes through to the host" (`crates/jaxe-hle/src/modules/kernel.rs:1-4`); host DLL allow-list in `crates/jaxe-hle/src/host.rs`; imports are written once into the IAT (`crates/jaxe-loader/src/windows.rs`, `bind_imports`).
- `Sleep` is a naked trampoline into `sleep_from`, which computes the caller's offset, scans the (normally empty) `JAXE_SLEEP_CAP` table, runs the pacer detector for sleeps of 2 ms or less, then calls the host `Sleep` (`crates/jaxe-hle/src/modules/waits.rs:25-48`, `:50-68`). Without `JAXE_CARD_TIMES` the accounting wrapper is the call alone (`crates/jaxe-gpu/src/framewaits.rs:292-295`).
- The title's own waiting pattern, as documented by the layer: "semaphores between its threads, and polls with `Sleep`: a spin with `Sleep(0)` on the fence's memory where its render thread ends a frame, and `Sleep(1)` loops where a pool has run out (its transient pages, its command lists, its job slots)" (`framewaits.rs:16-23`). `JAXE_CARD_TIMES=1` reports these per call site (`framewaits.rs:316-353`).
- The render thread's fence wait is replaced by default (`JAXE_OPT_FENCE_WAIT=0` turns it off): one load, 64 spins, then `WaitOnAddress` with a 1 ms timeout in a loop; counters for fast, spin, wake and timeout hits are logged at info (`apps/jaxe/src/hooks.rs:17-43`, `:58-146`; `crates/jaxe-gpu/src/perf_flags.rs:105-109`). Jaxe's fence signal calls `WakeByAddressAll` (`crates/jaxe-gpu/src/fence.rs:102-106`, `:232`).
- `JAXE_WAIT_SPIN_US` (engine default off, maximum 200 us): hooks `WaitForSingleObject(Ex)` only when set ("so the default path adds zero per-wait overhead"); each non-alertable wait first polls with a zero timeout, then alternates spin and zero-timeout polls until the window ends, then blocks (`waits.rs:70-112`, `:118-181`, `:344-349`). **The launcher sets `JAXE_WAIT_SPIN_US=50` and `JAXE_JOIN_WAKE=1` when the CPU has 12 or more threads** (`release/jaxe.ps1:1811`).
- Timer setup, always on: opt out of power throttling and of timer-resolution throttling, `timeBeginPeriod(1)` for the whole run; `JAXE_TIMER_RES_US` (off by default, 500-1000 us) calls `NtSetTimerResolution`. The comment notes the title's audio mixer "sleeps about 4 ms per 5.3 ms block" (`crates/jaxe-hle/src/runtime.rs:258-319`).
- `JAXE_JOIN_WAKE` (engine default off; launcher on at 12+ threads): when the main thread enters a task-graph join with queued work and sleeping workers, it wakes the title's job workers through the title's own routine. Rationale in the file: "the title's main thread spends a large part of each frame parked in such joins" (ported from a GPL-3.0 fork "which measured the joins"). `report` mode counts joins over 12 ms every 5 s (`crates/jaxe-hle/src/joinwake.rs:1-13`, `:83`, `:242-306`).
- On hosts without `monitorx`/`mwaitx` the title's spin waits raise an illegal-instruction exception that is emulated; replacing them in place is off by default: "measured neutral so far (07.2, Intel host, runs cp-*)" (the code author's measurement) (`crates/jaxe-loader/src/console_insn.rs:1206-1229`).
- Jaxe-side periodic sleepers: input poll every 8 ms and rumble every 8 ms (`gameinput.rs:283`, `:1247-1267`), SDL thread 1 ms tick (`crates/jaxe-hle/src/modules/gameinput/sdl.rs:42-45`), Steam Input 4 ms (`gameinput/steam_input.rs:13`), XMA decoder `park_timeout(2 ms)` while voices play (`crates/jaxe-hle/src/modules/audio.rs:1158-1165`), `XDspDeactivate` spins on `yield_now` while a command is pending (`crates/jaxe-hle/src/modules/dsp.rs:650-653`).

### Inferences
- **`Sleep(1)` pool-exhaustion loops are a direct worst-frame cost.** With a 1 ms tick a `Sleep(1)` lasts roughly 1-2 ms; a recording or render thread that finds a pool empty mid-frame adds whole milliseconds to that frame, and pools run dry in heavy frames, which are the tail. The repository already has the measuring tool (`JAXE_CARD_TIMES`) and a per-site test switch (`JAXE_SLEEP_CAP`), but no per-site fix apart from enlarged pools elsewhere.
- **The spin window is a trade on exactly-12-thread CPUs.** At `JAXE_WAIT_SPIN_US=50`, every blocking title wait burns up to 50 us at the title's (clamped) priority with one kernel poll per microsecond-scale step. On a 6-core/12-thread host this takes processor time from Jaxe's normal-priority threads during the same bursts that form tails; the launcher's threshold of 12 includes that host.
- Fence waits should be wake-driven, not timeout-driven: if the logged `timeout_hits` dominate `wake_hits`, the fence value is being advanced by a writer that does not call the wake, and each such frame end costs up to a timer tick.
- Hosts with fewer than 12 threads get neither join wake nor spin; these are the hosts where long joins are likeliest, but also where waking more workers costs most. Untested either way.

### Gaps
- Which `Sleep(1)` sites fire during play, and how often, is unknown without a `JAXE_CARD_TIMES` capture.
- No recorded measurement for the launcher's choice of 50 us or of the 12-thread threshold was found in docs or commit messages.
- Sleep/tick durations and `Sleep(0)` semantics are stated from general Windows knowledge, not from a source checked in this session.

## Memory: how the title's virtual-memory calls are serviced, and whether commit churn or page faults can land on a frame thread

### Takeaway
Title memory is real host virtual memory with console flags stripped: no large pages, write-watch added to title reservations, and "physical pages" emulated with pagefile-backed sections whose map/unmap calls take one global mutex. Remapping is the main frame-thread risk: several system calls per change, done under a lock that is deliberately held while waiting for GPU-side readers.

### Cited Findings
- `XMemVirtualAlloc`: the console's 2 MiB flag becomes a 2 MiB alignment only ("the host reads this bit as large pages, which need a privilege"), 64 KiB flag dropped, write-combine/uncached protection bits dropped, address constrained (above 4 GiB, or the low bank for 32-bit requests), `MEM_WRITE_WATCH` added to constrained reservations, write-combined heap committed on demand (`crates/jaxe-hle/src/modules/xmem.rs:41-56`, `:77-202`).
- `XMemAlloc`/`XMemFree` use the title's own allocation hooks when it exports them; the default path uses the Rust global allocator with a 16-byte header (`xmem.rs:315` onward).
- Physical pages: one pagefile-backed section, committed whole or reserved with commit-on-map; "the title asks for 6.1 GiB" at a time (`xmem.rs:682-728`). The alias pool is committed on first touch by an exception handler (`xmem.rs:416` onward).
- `XMemMapPhysicalPages` takes the global `PHYSICAL` mutex; a change unmaps whole views, remaps what remains, splits or coalesces placeholders and maps new views joined up to `VIEW_MOST` = 64 pages (`xmem.rs:669`, `:785-845`, `:1159-1216`).
- The lock is held across the wait for in-place readers, and the code documents both the cost and the fix: "a change that waits for a reader in place stops every other mapping call ... What that costs is the log's 'ms of them waiting for reads in place' ... When that figure is no longer zero, the steps that lift it: under the table, compute the range ...; let the table go; wait for the readers holding nothing; take the table again ..." (`xmem.rs:816-840`).
- Mitigations already on by default: `JAXE_BATCH_REMAP` holds one lock acquisition for up to 16 runs of a scattered mapping (`xmem.rs:975-1048`; default-on semantics in `crates/jaxe-core/src/config.rs:103`), and `JAXE_PAGE_SHARDS` gives GPU-side reverse lookups 16 sharded maps so they avoid `PHYSICAL`; without it lookups `try_lock` the table (`xmem.rs:923-927`, `:1913`; `config.rs:127-130`).
- Scale of remapping, from a diagnostic header: "2,400 changes a frame while the world streams, 1.9 s a frame" under Wine (a Linux/Wine observation by the code author, not a Windows figure) (`crates/jaxe-gpu/src/vmcalls.rs:5-8`).
- `XMemGetWorkingSetStatistics` makes a system call on every ask and reports the whole process's `PagefileUsage` as the title's use: "27 GB in one run's gameplay against a limit of 13.5 GB. A title that budgets its streaming from these two figures believes it is far over its limit" (code author's observation; marked as a shortcut) (`xmem.rs:1615-1654`).
- The low bank reserves free space below 4 GiB at process start (`JAXE_LOW_BANK=0` disables) (`xmem.rs:1712-1779`).
- `release/MemoryManagement.md` describes a separate card/RAM pressure controller sampled at most once a second at a submission boundary; it does not cover title virtual-memory calls.

### Inferences
- **Remap stalls are streaming-coupled.** A title thread calling `XMemMapPhysicalPages` during a streaming burst can wait behind another thread that holds `PHYSICAL` while it waits for a GPU-side reader; with recording threads also faulting on lifted views, one slow reader can stall several frame threads at once. This only matters when the logged "waiting for reads in place" figure is non-zero.
- **First-touch soft faults are 4 KiB each.** Without large pages every freshly committed title page costs a demand-zero fault on whichever thread touches it first, possibly a frame thread after a large streaming commit. Pre-faulting by writing would mark pages dirty for the write watch and trigger GPU-side re-reads, so the obvious fix conflicts with the dirty tracking.
- **The working-set answer may distort the title's streaming budget.** If the title throttles or evicts on these figures, it may churn memory it would keep on the console. This belongs to the streaming owner; a truthful title-only figure could only move behaviour toward the console's.

### Gaps
- No log sample of the "waiting for reads in place" figure was available, so the remap candidate's relevance is unknown.
- How often the title calls `XMemGetWorkingSetStatistics` and what it does with the answer is unknown (debug log every 1,024th call only, `xmem.rs:1642`).
- Large pages were not evaluated for feasibility with write watch; treated as infeasible until shown otherwise.

## Per-call overhead: thunks, call hooks, TLS lookups, marshalling, and hot entry points

### Takeaway
A title-to-HLE call is a plain indirect call through the IAT into an `extern "system"` Rust function: no thunk, no marshalling, no lookup. The overheads that remain are structural (a call/ret on every static-TLS access, register-saving thunks at hooked code sites) plus one avoidable hot lock in the "call after" mechanism.

### Cited Findings
- Thunks exist only for unresolved imports (`crates/jaxe-loader/src/thunks.rs`); resolution happens once at bind time (`crates/jaxe-hle/src/registry.rs`, `host.rs`). Pass-through host calls made by HLE functions cache the address per call site in a `OnceLock` (`crates/jaxe-hle/src/modules/files.rs:27-37`).
- Static TLS: the title is mapped as a DLL with a non-zero TLS index, so every `mov r64, gs:[0x58]` in its code - "53,246 hits" - is rewritten to `call thunk; nop`, the thunk being a load, an add and a return (`crates/jaxe-loader/src/tls.rs:1-31`, `:89-118`, `:121-156`).
- Entry hooks (`hook_entry`, `redirect_call`) run a thunk that saves flags, seven general registers and six vector registers, calls the routine, restores and resumes (`crates/jaxe-loader/src/callhook.rs:51-90`, `:149-185`). Detours cost one near jump and one indirect jump (`crates/jaxe-loader/src/detour.rs`).
- **"Call after" sites take a process-wide mutex twice per call**: `enter` locks `SITES` to read the callee, `leave` locks it again to read the callback (`crates/jaxe-loader/src/after.rs:34-53`). Users: `track_made`, which runs "After the title cleared a record it just allocated" and does a sharded read-lock lookup (`apps/jaxe/src/subrender.rs:194-207`, installed at `:1090`); `built`, at construction sites (`subrender.rs:562` onward, installed at `:997`); `after_layout`, once at startup (`apps/jaxe/src/heap_events/records.rs:74-96`, `:130`).
- Every title `Sleep` goes through `sleep_from` (image lookup, cap scan, thread-local pacer counter) (`waits.rs:31-48`).
- Thread start and exit: a TLS callback in the loader runs for every thread attach/detach in the process; it locks the global image list, clones it, queries the thread's start address and two module handles, copies Jaxe's own TLS block for Rust-started threads, then runs the title's TLS callbacks (`crates/jaxe-loader/src/threads.rs:27`, `:233-279`, `:283-360`).
- XAsync: a global `Mutex<HashMap>` per async call; the pool spawns a new OS thread whenever queued tasks exceed idle workers and never retires them; **each delayed callback spawns its own thread that sleeps and then delivers** (`xasync.rs:173-197`, `:234-255`, `:532`). The per-call thread check every runtime call makes first is a no-op (`xasync.rs:1092`).
- Console-only instructions on hosts that lack them: "The handler runs very often: the title zeroes memory with a `clzero` loop all through a frame"; by default the zeroing loops and immediate SSE4a field forms are replaced with native code after their first fault, other forms stay emulated per execution (`console_insn.rs:13-21`, `:1206-1229`; `docs/radeon-streaming.md`, Intel row).
- Title debug output: `OutputDebugStringA/W` allocate a string, record it and emit an info log line on the calling thread (`kernel.rs:219-234`).

### Inferences
- **The `SITES` lock is the one avoidable hot-path lock found.** State records are allocated by the recording threads while they record a frame, so `track_made` plausibly runs many times per frame on 5-8 threads at once; two acquisitions of one process-wide mutex per call invite convoys when a holder is preempted. The table is written only before the title starts, so it can be read without a lock.
- The TLS thunk adds a call/ret pair to every static-TLS access. It is spread thinly over all title code, so it raises average cost rather than tails; removing it would require the title image to own TLS index 0, a large loader change.
- Thread-per-delayed-callback plus the attach callback makes each delayed XAsync callback cost a thread creation and exit. If the title schedules delayed callbacks during play (for example around saves), that is hitch-shaped work.

### Gaps
- Call rates of `track_made`, hooked entries and XAsync delayed callbacks during play are unknown; a sampled profile would settle the first, a counter the last.
- Which emulated instruction forms still fault per execution on current Intel hosts during play is not established here.
- Whether the retail title emits debug strings during play is unknown.

## Logging and tracing on hot paths in release builds

### Takeaway
Commit `f7d18d2` moved only information lines to the writer thread. Formatting still happens on the calling thread, and **every warning and error is still written synchronously by the caller after waiting up to two seconds for the queue to drain**, so the 50-330 ms file-write stall the commit describes still applies to any warning logged from a frame thread.

### Cited Findings
- Commit `f7d18d2` message: "A write to the log's file sometimes takes 50 to 330 ms, and the frame's own threads made it: a stutter in the middle of a drive. Information lines are now written by one thread. Warnings and errors are still on the file when their call returns." (the commit author's measurement).
- `make_writer_for` sets `at_once` for WARN and ERROR; an `at_once` line calls `flush()`, which waits up to 2 s for the queue to empty, then writes to stderr on the caller (`crates/jaxe-core/src/logging.rs:167-172`, `:181-183`, `:186-196`).
- Queued lines: formatted by the fmt layer on the caller, copied to a `Vec`, pushed under the global `WAITING` mutex, writer notified; the queue is unbounded (`logging.rs:113-122`, `:125-129`, `:140-161`, `:191-193`).
- Release cap is info; setting `JAXE_LOG` or `RUST_LOG` lifts it to debug (`logging.rs:100-109`). The launcher's Debug mode sets a debug-level filter plus `JAXE_CARD_TIMES`, `JAXE_PERF_LOG` and stack dumps and says "Costs frames" (`release/jaxe.ps1:1822-1828`).
- stderr is a file in normal play: the launcher starts the game with `-RedirectStandardError "$log.err"` (`release/jaxe.ps1:5257-5260`).
- There are 460 `warn!`/`error!` call sites in `crates/jaxe-gpu/src`, 142 in `crates/jaxe-hle/src` and 96 in `apps/jaxe/src` (grep count at HEAD); many are once-only guards, others are in draw, queue and stall paths (for example `crates/jaxe-gpu/src/draw.rs:773`, `:4354`, `:5310`, `:6895`, `:8107`; `crates/jaxe-gpu/src/queue.rs:823`, `:896`, `:1159`).
- Upstream `origin/main` changes this write only to ignore its error; it remains synchronous.
- The diagnostics call counters in `crates/jaxe-gpu/src/vmcalls.rs` compile to the bare call without the `diagnostics` feature (`vmcalls.rs:192-221`); `framewaits` accounting is skipped unless `JAXE_CARD_TIMES` is set (`framewaits.rs:97-100`, `:125-128`, `:292-295`).

### Inferences
- A warning from a recording, submit or render thread blocks that thread for the backlog wait plus a file write. One such event is a hitch; a burst (several threads warning about the same condition) serialises them all behind the stderr lock. Warnings cluster around abnormal frames, which are already the slow ones.
- Queuing warnings and keeping synchronous delivery for errors and for exit/crash paths would keep the "nothing runs after it" guarantee where it matters; the exit path already flushes.
- Information lines still cost formatting plus a short global lock per line; periodic reports are infrequent, so this is a minor average cost, not a tail driver.

### Gaps
- How many warnings fire during a normal drive is unknown; the performance panel's warning counter (`logging.rs:68-76`) and the `.err` log of any existing run would answer it without a new build.
- Whether any per-frame information line exists on a frame thread in default settings was not exhaustively checked outside the scoped files.

## Audio and input threads: priorities and work that can preempt render threads

### Takeaway
Jaxe's sound threads and several of the title's run in the Windows "Pro Audio" class, and Jaxe's own additionally at time-critical priority, so they preempt any render or job thread when they wake. The single XMA decoder thread is the exposed case: its pass length grows with the number of voices to several milliseconds.

### Cited Findings
- `sound_worker`: flush-to-zero, "Pro Audio" class and `THREAD_PRIORITY_TIME_CRITICAL` for Jaxe's sound threads; on by default (`JAXE_SOUND_THREADS=0` disables) (`crates/jaxe-hle/src/modules/audio.rs:972-1038`). Title threads seen working on XMA rings are put in the class too (`audio.rs:1047-1062`).
- XMA decoder: one thread by default (`JAXE_XMA_THREADS=1..8`); with `JAXE_XMA_PRIORITY` unset and sound threads on it is classed and time-critical (`audio.rs:1079-1148`). The doc comment still says "not given: above normal", which the code no longer does (`audio.rs:1064-1066` versus `:1085-1087`). Pass length: "40 to 160 voices took 4 to 11 ms a pass on an i5-12600K, past the 2.7 ms of one block" (code author's measurement) (`audio.rs:1074-1078`). Loop: pump, then `park_timeout(2 ms)` while voices are active (`audio.rs:1153-1165`).
- Title pacer threads: a thread that sleeps 2 ms or less 600 times while under 30% busy is put in the class, three slots by default (`JAXE_SOUND_PACERS`); motive: at normal priority "their signal came 9 to 25 ms late about once a picture frame" (code author's observation); one run found fourteen pacers after the first three slots were taken (`waits.rs:240-296`, `:303-306`).
- Opus (APU) commands run on the title's thread unless `JAXE_APU_WORKERS` is set (engine default 0, up to 4 time-critical workers); the launcher sets threads/4 on Ryzen presets and 1 on small uniform Intel CPUs (`crates/jaxe-hle/src/modules/apu.rs:205-262`; `release/jaxe.ps1:1410`, `:1428`).
- Reverb convolution runs on the title's mixer thread unless `JAXE_DSP_THREAD=1` (off by default; a launcher fix for crackle enables it with 16 pacers) (`dsp.rs:104-146`; `release/jaxe.ps1:9294-9295`, `:12179`).
- Launcher description of the default: "At normal priority the sound breaks up (130-190 holes of 10 ms in 10 s ..." (`release/jaxe.ps1:9320`).
- Input: poll and rumble threads sleep 8 ms at default priority; empty XInput slots are asked about on a separate thread because that call is slow ("up to 67 ms") (`gameinput.rs:283`, `:1247-1267`, `:2251-2254`).

### Inferences
- On a busy 6- or 8-core host a time-critical thread that runs 4-11 ms per pass takes a processor from some title thread for that long; if it is the render, submit or a recording thread, the frame grows by the same amount. Busy city scenes have the most voices and the least idle processor time, so the risk aligns with the tail.
- On Ryzen presets up to four more time-critical Opus workers exist. The preset was accepted on average FPS and 1% low, which does not bound p99.9.
- Splitting XMA over two threads shortens each pass but adds a second time-critical thread; steering the decoders away from the processors the main, render and submit threads last ran on (soft CPU Sets or ideal processor) addresses the same risk without changing priority.
- Input threads are light; no tail risk found there.

### Gaps
- No trace shows which thread the decoder preempts; needs a scheduler trace in a busy scene.
- Any change here must be checked for sound break-up, which is why these priorities exist; audio underrun counters must be part of the test.
- Lines 1-880 and 1280-1497 of `audio.rs` were only searched for threads, locks and logging, not read in full.

## Allocator: how mimalloc is configured and whether title allocations go through it

### Takeaway
mimalloc is only the Rust global allocator of the layer, with stock options; the title's own heap, its CRT `malloc`, `XMemVirtualAlloc`, the graphics runtime and the driver do not use it.

### Cited Findings
- `#[global_allocator] static HEAP: mimalloc::MiMalloc`; "It replaces no `malloc`: only what goes through Rust's global allocator comes from mimalloc, while the title's CRT `malloc`, `XMemVirtualAlloc`, the graphics runtime and the driver keep the system's heaps" (`apps/jaxe/src/main.rs:33-48`).
- `mimalloc = { version = "0.1.52", default-features = false }`, locked with `libmimalloc-sys 0.1.49`; the stated purpose is that per-thread heaps keep "the translation workers and the title's threads from queueing on the system heap's locks" (`Cargo.toml:51-55`, `Cargo.lock`). No option call or `MIMALLOC_*` setting appears in the repository (grep).
- Title allocations reach Rust's allocator only through `XMemAllocDefault`, and only if the title does not export its own allocation hooks (`xmem.rs:315` onward).
- Release profile: fat LTO, one codegen unit (`Cargo.toml`).

### Inferences
- Layer-side allocation on frame threads (draw recording, log lines, per-call vectors) goes through mimalloc's thread-local heaps, which is the low-contention case. The remaining allocator risk is page-level: returning freed memory to the OS and recommitting it shortly after, on a frame thread. Longer purge delay or eager arena commit could remove that at the price of a larger resident set.
- The title's CRT heap stays on the Windows heap; its behaviour under 14+ threads is outside Jaxe's control short of hooking the CRT allocation imports, which would be a large and risky change.

### Gaps
- The bundled mimalloc version and its default purge/commit options were not readable here (crate source not vendored), so the candidate below is a blind test, not a diagnosis.
- No evidence in the repository that allocator page churn occurs on frame threads.

## Ranked changes to cut worst-frame CPU time

### Takeaway
The strongest candidates are the ones where the code or its own comments already document a multi-millisecond stall on a frame thread: synchronous warning writes, time-critical sound decoding bursts, the remap lock held across a reader wait, and `Sleep(1)` pool loops. Scheduling switches that looked like opt-ins in the engine (priority clamp, join wake, wait spin) are already launcher defaults and are listed as prior art, not as new ideas.

### Cited Findings
Prior-art labels (sources as cited in the sections above):
- **Already default (engine):** 1 ms timer and power-throttling opt-out; flush-to-zero on title threads; sound class for pacers, mixer and decoders; information log lines on a writer thread; `JAXE_BATCH_REMAP`; `JAXE_PAGE_SHARDS`; low bank; automatic `SplitL3`/`Fast` placement; storage workers at a quarter of the processors with adaptive priority; compilers below normal with raise-for-waiter; native fence wait; zeroing-loop and SSE4a field patches.
- **Already default (launcher only):** `JAXE_TITLE_PRIO_CLAMP=1` on every PC (`normal` on 9800X3D and i5-13500H); `JAXE_WAIT_SPIN_US=50` and `JAXE_JOIN_WAKE=1` at 12 or more threads; Ryzen/Intel worker presets after a two-run comparison; per-model helper and submit priorities.
- **Exists as opt-in, default off:** `JAXE_PRIORITY_BOOST=keep`; `JAXE_TIMER_RES_US`; `JAXE_RECORD_PRIORITY`; `JAXE_WAIT_BOOST` (default normal); `JAXE_RECYCLE_PRIORITY`; `JAXE_D3D_BG_IDLE`; `JAXE_XMA_THREADS` (default 1); `JAXE_XMA_PRIORITY`; `JAXE_SOUND_PACERS` (default 3); `JAXE_DSP_THREAD`; `JAXE_APU_WORKERS` (engine default 0); `JAXE_CORES=fast|split_l3|title|free`; `JAXE_CCD_SINGLE`; `JAXE_L3_RENDER_CORE`; `JAXE_L3_SPREAD`; `JAXE_L3_BURST`; `JAXE_SLEEP_CAP` (test switch).
- **Tried and rejected or neutral:** in-place replacement of `monitorx`/`mwaitx` spin waits, "measured neutral so far" (`console_insn.rs:1209-1210`); lowest priority for pipeline compilers (`pipeline/make.rs:2685-2692`); as many storage workers as processors (`dstorage.rs:786-797`); the console's own core mapping on Windows, which put five recording threads on 2.5 cores with the sibling thread busy "76 to 84% of its running time, kernel traces" (`placement.rs:47-55`); automatic split on mixed core classes (`docs/cpu.md`).
- Measurement rules that apply to every test below (`.agents/skills/jaxe-performance/references/protocol.md`): bench build, matched ABBA blocks (A1 B1 B2 A2, A3 B3 B4 A4) on the same route with `JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`; at least 60 scored seconds and 1,000 intervals; compare with `scripts/compare.py` (`--variable NAME` for a switch); a gain must show in both blocks and exceed the baseline range; limits on p99, p99.9 and extra 50/100/500 ms hitches; scheduling changes also need a busy-city run, a fast-streaming run, an input-response check and a low-thread-count topology; diagnostics (`JAXE_CARD_TIMES`, profiles) go in a separate unscored capture; pin `JAXE_CPU_BALANCED` to the same value in both arms; separate visual review.

### Inferences
Candidate details. Effort: S under a day, M days, L a week or more. Confidence is in the mechanism mattering for tails, not in a size.

**C1. Take warnings off the synchronous path.** Mechanism: queue WARN lines like info lines; keep ERROR (or only exit and crash paths) synchronous; optionally bound the queue. Location: `crates/jaxe-core/src/logging.rs:181-183`, `:186-196`, `:167-172`. Expected: removes a 50-330 ms-class stall (commit author's figure for the file write) plus up to 2 s of backlog wait each time a frame thread warns; fewer 50/100 ms hitches. Confidence: medium (mechanism certain, frequency unknown). Quality: none. Risk: a warning immediately before a hard kill may be lost; mitigate by flushing in the crash handler. Effort: S. Status: new. Test: first count timestamped WARN lines inside the scored laps of an existing drive's `.err` log and match them to the hitch trace - zero warnings refutes it for that route at no cost; otherwise ABBA of HEAD against the patch, judged on hitches per minute and p99.9.

**C2. Bound time-critical sound decoding bursts.** Mechanism: scale `JAXE_XMA_THREADS` with core count, and/or steer decoder and Opus workers away from the processors used by main, render and submit threads with soft CPU Sets or ideal processors; correct the stale doc comment. Location: `crates/jaxe-hle/src/modules/audio.rs:1064-1171`, `:1025-1038`; `crates/jaxe-hle/src/modules/apu.rs:205-262`. Expected: lower p99.9 in busy scenes by shortening or relocating 4-11 ms time-critical passes (code author's i5-12600K figure). Confidence: medium-low. Quality: picture none; sound must not break up. Risk: more time-critical threads on small CPUs; audio underruns. Effort: S for the switch test, M for steering. Status: opt-in exists (`JAXE_XMA_THREADS`, default 1); steering is new. Test: busy-city route, ABBA with `--variable JAXE_XMA_THREADS` (1 against 2), judged on p99.9, hitches and the audio underrun counters; repeat on a 6-core host.

**C3. Release the physical-page table before waiting for in-place readers.** Mechanism: implement the lock order the code comment already specifies. Location: `crates/jaxe-hle/src/modules/xmem.rs:816-845`. Expected: removes multi-thread stalls of mapping calls during streaming bursts, only where the logged "waiting for reads in place" time is non-zero. Confidence: low-medium until that log figure is seen. Quality: none if correct; a race would show as wrong texture data, so visual review is mandatory. Risk: high for correctness. Effort: M. Status: documented in code, not implemented; `JAXE_BATCH_REMAP` and `JAXE_PAGE_SHARDS` already default. Test: read that figure in existing fast-streaming logs first (zero refutes); then fast-streaming ABBA plus visual A/B.

**C4. Remove `Sleep(1)` pool-exhaustion waits from frame threads.** Mechanism: find the sites with `JAXE_CARD_TIMES`, then enlarge the exhausted pool or replace the sleep with an event or address wait at that site; `JAXE_TIMER_RES_US=500` is the blunt alternative. Location: `crates/jaxe-gpu/src/framewaits.rs:16-23`, `:292-353`; `crates/jaxe-hle/src/modules/waits.rs:31-68`; `crates/jaxe-hle/src/runtime.rs:263-319`. Expected: saves 1-2 ms per avoided sleep in exactly the frames where a pool runs dry. Confidence: medium that such frames exist, unknown how many. Quality: none. Risk: a zero sleep at raised priority can starve other threads; a 0.5 ms tick raises idle wake-ups. Effort: S to measure, M per site fix. Status: measuring tool and test switches exist; site fixes new. Test: unscored `JAXE_CARD_TIMES` capture on the busy-city route to rank sites; then ABBA with `--variable JAXE_TIMER_RES_US` or the site fix.

**C5. Priority-boost policy for Jaxe's own frame-critical threads.** Mechanism: keep the title's boost disable for its threads but re-enable boost (or set explicit above-normal) on Jaxe threads a frame waits on; evaluate the existing `JAXE_PRIORITY_BOOST=keep`, `JAXE_WAIT_BOOST=above` and `JAXE_RECYCLE_PRIORITY=above` on hosts with 12 or fewer threads. Location: `crates/jaxe-hle/src/modules/placement.rs:1033-1048`; `crates/jaxe-gpu/src/perf_flags.rs:160-232`. Expected: fewer short hitches from Jaxe helpers queued behind title threads. Confidence: low-medium. Quality: none. Risk: can lower average FPS or input response on large CPUs; gate by thread count. Effort: S. Status: opt-ins exist, default off; per-thread variant new. Test: 6-core host, ABBA with `--variable JAXE_PRIORITY_BOOST`, then each of the other two, with the input-response check.

**C6. Soft CPU steering on `Free`-mode hosts.** Mechanism: CPU Sets to keep compilers, storage workers, log and watcher threads off the processors preferred by title and frame threads; E-cores for background work on hybrids with fewer than 14 fast processors; prefer the large-cache domain automatically on asymmetric X3D when it has 14 or more processors. Location: `crates/jaxe-hle/src/modules/placement.rs:273-362`; `crates/jaxe-hle/src/modules/placement/topology.rs:80-119`. Expected: fewer preemptions and migrations of frame threads during streaming bursts. Confidence: low-medium, topology dependent. Quality: none directly; background work must not be slowed enough to delay texture arrival. Risk: wrong guesses on unusual topologies; slower streaming or compiles. Effort: M. Status: new mechanism; hard-affinity opt-ins exist. Test: one ABBA per topology class (6-core, hybrid, asymmetric X3D) on busy-city and fast-streaming routes, plus pipeline-wait and texture-arrival timings.

**C7. Make the "call after" table lock-free.** Mechanism: freeze the site table after install (static array or `OnceLock`), or bake callee and callback into each stub. Location: `crates/jaxe-loader/src/after.rs:34-53`; hot user `apps/jaxe/src/subrender.rs:194-207`, `:1090`. Expected: removes two process-wide lock acquisitions per state-record allocation on all recording threads; smaller tails from lock convoys. Confidence: low-medium (call rate unknown). Quality: none. Risk: low; sites are installed before the title runs. Effort: S. Status: new. Test: sampled profile for the share of `after::enter`/`leave` first; then ABBA.

**C8. Review the wait-spin and join-wake thresholds.** Mechanism: compare the launcher's 12-thread gate against 16 for `JAXE_WAIT_SPIN_US`, and try `JAXE_JOIN_WAKE=report` then `1` below 12 threads. Location: `release/jaxe.ps1:1811`; `crates/jaxe-hle/src/modules/waits.rs:118-181`; `crates/jaxe-hle/src/joinwake.rs`. Expected: on exactly 12 threads, less processor time burnt in spins during bursts; below 12, possibly shorter joins. Confidence: low. Quality: none. Risk: either direction can regress; that is the point of the test. Effort: S. Status: launcher default at 12+ threads. Test: 6-core/12-thread host, ABBA with `--variable JAXE_WAIT_SPIN_US` (50 against unset); `JAXE_JOIN_WAKE=report` capture for joins over 12 ms, then ABBA.

**C9. One timer thread and a bounded pool for XAsync.** Mechanism: replace thread-per-delayed-callback and unbounded spawning; this also avoids the loader's per-thread attach work. Location: `crates/jaxe-hle/src/modules/xasync.rs:173-197`, `:234-255`; `crates/jaxe-loader/src/threads.rs:233-279`. Expected: removes thread creation from play if the title schedules delayed callbacks then (for example around saves). Confidence: low. Quality: none. Risk: low; ordering of callbacks must be kept. Effort: S-M. Status: new. Test: count thread attaches during a drive and across a save (unscored); if non-zero, ABBA around the save.

**C10. Truthful, cached working-set statistics.** Mechanism: cache the system call briefly and report title-only use. Location: `crates/jaxe-hle/src/modules/xmem.rs:1615-1654`. Expected: if the title budgets streaming from this, less eviction churn. Confidence: low. Quality: equal or better (closer to console behaviour). Risk: memory growth if the title then keeps more. Effort: S-M. Status: new; code marks the current answer as a shortcut. Owner: streaming agent. Test: fast-streaming ABBA with memory, refusal and tail metrics.

**C11. mimalloc page-retention options.** Mechanism: longer purge delay or eager arena commit so freed layer memory is not returned and recommitted on frame threads. Location: `apps/jaxe/src/main.rs:33-48`; `Cargo.toml:51-55`. Expected: unknown; removes commit/decommit system calls from frame threads if they occur. Confidence: low. Quality: none. Risk: higher resident memory on 16 GB PCs. Effort: S. Status: new. Test: ABBA with the allocator's environment options set in arm B (no rebuild if the bundled build reads them), with peak memory recorded.

**C12. Rate-limit title debug output.** Location: `crates/jaxe-hle/src/modules/kernel.rs:219-234`. Expected: nothing unless the retail title emits debug strings in play. Confidence: low. Effort: S. Status: new. Test: count `title` lines in an existing log; zero refutes.

**C13. `JAXE_D3D_BG_IDLE` with the boost question settled.** Location: `crates/jaxe-gpu/src/bgidle.rs`. Expected: unknown; the doc itself warns of multi-second waits. Confidence: low. Status: opt-in, off. Test: only together with C5, on the fast-streaming route, watching for any 500 ms freeze.

**C14. Pre-fault freshly committed title memory off the frame thread.** Location: `crates/jaxe-hle/src/modules/xmem.rs:77-202`. Expected: fewer soft faults on frame threads after large commits. Confidence: low. Risk: a write pre-touch dirties the write watch and causes GPU-side re-reads; likely infeasible as stated. Effort: M. Status: new. Test: none proposed until a profile shows page-fault time on frame threads.

**C15. Remove the static-TLS call thunk.** Location: `crates/jaxe-loader/src/tls.rs:89-156`. Expected: small average CPU saving across all title code; little tail effect. Confidence: low. Risk: high (loader architecture). Effort: L. Status: new. Test: not worth scheduling before a profile shows the thunks' share.

### Gaps
- Nothing here is measured; the order below is by documented stall size and plausibility, and several entries are refutable from existing logs before any build.
- No Windows documentation was consulted in this session; platform behaviour is stated from general knowledge and should be confirmed where a candidate depends on it (boost flags, CPU Sets, sound class limits).

### Excluded: quality trade-off
None of the candidates above changes shaders, lighting, ray tracing, textures, LOD, draw distance or resolution. Ideas deliberately left out because they would trade quality or content for CPU time:
- Lowering crowd or traffic density (`JAXE_CROWD_DENSITY`) to shrink the job load.
- Throttling storage workers or streaming so far that textures or geometry arrive later than on the console (visible pop-in).
- Skipping or coarsening write-watch dirty tracking to save remap and fault cost (risk of stale texture or buffer contents).
- Reducing audio voices or decode fidelity to shorten sound-thread passes.
- Frame generation to mask low frames; it does not cut frame time and is outside this topic.

### Candidates
Ranked by expected tail impact (hypothesised, unmeasured).

| Rank | Candidate | Location | Status | Expected tail effect (hypothesis) | Confidence | Quality impact | Risk | Effort | Smallest confirming test |
|---|---|---|---|---|---|---|---|---|---|
| 1 | C1 Queue warnings instead of writing them on the caller | `crates/jaxe-core/src/logging.rs:167-196` | New | Removes 50-330 ms-class stalls (commit `f7d18d2` author's figure) when a frame thread warns | Medium | None | Low | S | Count WARN lines in scored laps of an existing `.err` log; if any, ABBA HEAD vs patch on hitches and p99.9 |
| 2 | C2 Bound time-critical sound decode bursts | `crates/jaxe-hle/src/modules/audio.rs:1064-1171`, `apu.rs:205-262` | Opt-in exists (`JAXE_XMA_THREADS`, default 1); steering new | Shorter or relocated 4-11 ms preemptions in busy scenes (code author's figure) | Medium-low | Picture none; sound must hold | Medium | S-M | Busy-city ABBA `--variable JAXE_XMA_THREADS`, with audio underrun counters, also on 6 cores |
| 3 | C3 Drop the physical-page lock before waiting for readers | `crates/jaxe-hle/src/modules/xmem.rs:816-845` | Documented in code, not implemented | Removes multi-thread remap stalls in streaming bursts when the logged wait is non-zero | Low-medium | None if correct; visual review required | High | M | Read "waiting for reads in place" in existing streaming logs; then fast-streaming ABBA |
| 4 | C4 Remove `Sleep(1)` pool waits from frame threads | `crates/jaxe-gpu/src/framewaits.rs:16-23`, `waits.rs:31-68`, `runtime.rs:263-319` | Tool and test switches exist; fixes new | 1-2 ms saved per avoided sleep in pool-starved frames | Medium (existence), unknown rate | None | Medium | S measure, M fix | Unscored `JAXE_CARD_TIMES` capture; then ABBA `--variable JAXE_TIMER_RES_US` or site fix |
| 5 | C5 Boost policy for Jaxe's frame-critical threads | `placement.rs:1033-1048`, `perf_flags.rs:160-232` | Opt-ins exist, off; per-thread variant new | Fewer short hitches from helpers queued behind title threads | Low-medium | None | Medium | S | 6-core ABBA `--variable JAXE_PRIORITY_BOOST`, plus input response |
| 6 | C6 Soft CPU steering on `Free`-mode hosts | `placement.rs:273-362`, `placement/topology.rs:80-119` | New | Fewer preemptions and migrations of frame threads | Low-medium | None if streaming speed holds | Medium | M | Per-topology ABBA on busy-city and fast-streaming routes |
| 7 | C7 Lock-free "call after" table | `crates/jaxe-loader/src/after.rs:34-53` | New | Removes a process-wide lock from recording threads' allocation path | Low-medium | None | Low | S | Sampled profile share, then ABBA |
| 8 | C8 Review spin and join-wake thresholds | `release/jaxe.ps1:1811`, `waits.rs:118-181`, `joinwake.rs` | Launcher default at 12+ threads | Less spin burn on 12 threads; maybe shorter joins below 12 | Low | None | Medium | S | 6-core ABBA `--variable JAXE_WAIT_SPIN_US`; `JAXE_JOIN_WAKE=report` |
| 9 | C9 XAsync timer thread and bounded pool | `xasync.rs:173-255`, `threads.rs:233-279` | New | No thread creation during play or saves | Low | None | Low | S-M | Count thread attaches across a drive and a save |
| 10 | C10 Truthful working-set statistics | `xmem.rs:1615-1654` | New (marked shortcut) | Less streaming churn if the title budgets on it | Low | Equal or better | Medium | S-M | Fast-streaming ABBA with memory and refusals |
| 11 | C11 mimalloc page retention | `apps/jaxe/src/main.rs:33-48` | New | Fewer commit calls on frame threads, if any occur | Low | None | Low | S | ABBA with allocator options in arm B |
| 12 | C12 Rate-limit title debug output | `kernel.rs:219-234` | New | None unless the title logs in play | Low | None | Low | S | Count `title` lines in an existing log |
| 13 | C13 `JAXE_D3D_BG_IDLE` after C5 | `crates/jaxe-gpu/src/bgidle.rs` | Opt-in, off | Unknown | Low | None | High (multi-second waits) | S | Fast-streaming ABBA, any 500 ms freeze fails |
| 14 | C14 Pre-fault committed title memory | `xmem.rs:77-202` | New | Fewer soft faults on frame threads | Low | None | High (write-watch conflict) | M | Profile page-fault time first |
| 15 | C15 Remove the static-TLS thunk | `crates/jaxe-loader/src/tls.rs:89-156` | New | Average CPU only | Low | None | High | L | Profile thunk share first |
