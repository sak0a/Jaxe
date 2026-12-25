# Jaxe game-specific patches and hooks: engine-level levers on CPU-bound frame-time tails (static code audit)

Scope and method: read-only audit of the fork at HEAD `ea616ed` (paths below are repository-relative). No build, run or measurement was possible in this container (Linux, no GPU, no game), so **every effect stated here is a hypothesis**. Measured numbers are quoted only from a cited file, with the party that measured them. The upstream clone's 13 newer commits and its `linux` branch were checked with `git log`: none of the newer `origin/main` commits touches `crates/jaxe-game`, `apps/jaxe/src/hooks.rs`, `subrender.rs`, `phase_order.rs`, `joinwake.rs`, `placement.rs` or `frame_rate.rs` (the path-limited log ends at the same commit, `67f9bec`, in both trees).

Not examined in detail (stated so nothing is implied about them): `crates/jaxe-game/src/hooks.rs` lines 450-570 and most of the offsets table after line 1330 (except the render-phase table), `apps/jaxe/src/hooks.rs` lines 270-500, 900-1140, 1700-2640 and 3200-3674, `crates/jaxe-game/src/subrender_table.rs`, `early_pipelines/`, `prompts*`, `apps/jaxe/src/census.rs` body, `crates/jaxe-ultrawide` beyond its module doc, `crates/jaxe-hle/src/benchfly/`.

---

## Frame rate: how is the console cap lifted, how does the simulation step behave above the console rate, and is anything still ticking at a fixed rate or catching up?

### Takeaway
The cap is lifted by writing the title's own frame-rate setting and by making the title's "least simulation step" read as "no limit", so game time follows the real clock at any frame rate with the title's own 1/15 s ceiling; the code read shows no catch-up loop, only a slow-down of game time for frames longer than 66.7 ms. No fixed-rate subsystem was proven, but three title mechanisms still depend on the frame-rate setting (its own QPC limiter, a per-frame amount scaler, the script frame rate) and their effect on tails is unmeasured.

### Cited Findings
- The title turns its frame-rate setting (30 on Series X) into a frame time `frame_us = 1e6 / clamp(rate)`, with 0 and 1000 or more meaning "no limit"; it sets the device frame interval from a table, runs a limiter of its own on `QueryPerformanceCounter` that "waits until `1000 / trunc(1e6 / frame_us)` ms have passed since the last frame", hands `1e6 / frame_us` to scripts and "scales per-frame amounts by it (1.0 below 60 except 0.7 at 40, 0.5 from 60)" [crates/jaxe-loader/src/frame_rate.rs:5-25](../../crates/jaxe-loader/src/frame_rate.rs).
- Simulation: each title timer gets the real time since the last frame; the step is "at most 1/15 s and at least `1 / rate`", so on the console "every frame shorter than 33.3 ms still moves game time 33.3 ms: a fixed 30 Hz step for fast frames, delta time for slow ones" [crates/jaxe-loader/src/frame_rate.rs:27-33](../../crates/jaxe-loader/src/frame_rate.rs).
- Jaxe always patches the read of that rate to return 1000 unless `JAXE_SIM_STEP=title`: "each step is the real time since the last frame (at most 1/15 s, the title's own cap), so game time follows the clock at any frame rate"; left unpatched, 60 fps ran the game at twice its speed [apps/jaxe/src/run.rs:85-104](../../apps/jaxe/src/run.rs), [crates/jaxe-loader/src/frame_rate.rs:124-125](../../crates/jaxe-loader/src/frame_rate.rs).
- The rate itself is the settings-block field `frame_rate` (offset 0x660, env `JAXE_FRAME_RATE`, applied live) [crates/jaxe-game/src/settings.rs:448](../../crates/jaxe-game/src/settings.rs); the boot settings block is applied "before the device's frame interval and the game timer's least step are made from the frame-rate cap" [crates/jaxe-game/src/hooks.rs:650-689](../../crates/jaxe-game/src/hooks.rs). `JAXE_FRAME_INTERVAL_MS` is a second, opt-in route that rewrites the two loads of the setting [crates/jaxe-loader/src/frame_rate.rs:1-3, 35-42](../../crates/jaxe-loader/src/frame_rate.rs).
- The launcher's advanced default is `JAXE_FRAME_RATE=60` (0 = uncapped, 30 runs the game at its own 30 for frame generation) and the benchmark forces 0 [release/jaxe.ps1:4623, 9240](../../release/jaxe.ps1).
- Seven title timers exist, "each set up at +0x22261a9 with a step of 0.05 s and 50 ms" [crates/jaxe-loader/src/frame_rate.rs:168](../../crates/jaxe-loader/src/frame_rate.rs); `JAXE_TIMER_LOG=1` logs them each second [docs/runtime-switches.md](../../docs/runtime-switches.md).
- The title's own waits are "semaphores between its threads, and polls with `Sleep`: a spin with `Sleep(0)` on the fence's memory where its render thread ends a frame, and `Sleep(1)` loops where a pool has run out (its transient pages, its command lists, its job slots)" [crates/jaxe-gpu/src/framewaits.rs:16-19](../../crates/jaxe-gpu/src/framewaits.rs).
- One fence wait of the title (rva 0x4FB0AD0) is replaced by default with one load, a 64-iteration spin and `WaitOnAddress` with a 1 ms timeout (`JAXE_OPT_FENCE_WAIT=0` turns it off) [apps/jaxe/src/hooks.rs:17-146](../../apps/jaxe/src/hooks.rs).
- The process always runs with `timeBeginPeriod(1)`; `JAXE_TIMER_RES_US` (500-1000 us, off by default) asks for a finer tick [crates/jaxe-hle/src/runtime.rs:257-320](../../crates/jaxe-hle/src/runtime.rs).

### Inferences
- With the simulation-rate patch, a frame longer than 66.7 ms advances game time by only 66.7 ms. That is a slow-down, not a catch-up: nothing in the documented timer code replays missed steps, so a hitch should not be followed by a burst of simulation work (confidence: medium; only the timer code was read, not physics or AI internals).
- At the launcher default (60) and uncapped (rate read as 1000), the per-frame amount scaler is 0.5 in both cases, so it does not differ between capped and uncapped runs; at `JAXE_FRAME_RATE=30` it is 1.0. What it scales is unknown.
- In capped play the title's own limiter is in the frame path next to the layer's pacing. If its wait is `Sleep`-based it would quantize to about 1 ms, which would show as p99 jitter rather than CPU-bound cost (speculative).

### Gaps
- What the +0x234490 "per-frame amounts" are, and whether any subsystem (physics substeps, AI time slicing, population spawning, streaming requests) runs at a fixed sub-rate or a per-frame budget that produces periodic long frames. The settings fields `game_ai_timeslicing` and `game_physics` exist ([crates/jaxe-game/src/settings.rs:2790, 2799](../../crates/jaxe-game/src/settings.rs)) but their meaning is not documented in code.
- The wait primitive of the title's limiter at +0x120530 and whether it is active in gameplay ("once a flag ... is up").
- Whether any of the seven timers drives fixed-interval work.

---

## Threads and jobs: are worker pools sized from the console's core count, does Jaxe report a different processor count, and could more or better-placed workers shorten the main/render critical path?

### Takeaway
The command-recording thread count is compiled in at five (Jaxe can run six to eight at the price of the title's async compute), and the title's job workers live in pools whose size Jaxe reads but does not set; no processor-count answer to the title was found. The strongest code evidence for a CPU-bound tail lever is the job system's wake rule: the main thread is parked in task-graph joins while workers sleep with work queued, which Jaxe corrects only as an opt-in and only at the moment a join is entered.

### Cited Findings
- Console model: 8 cores x 2 threads, 7 cores the title's = 14 processors; the title places threads only with `SetThreadGroupAffinity`; its recording threads are on console processors 8 to 12, "apart from its task workers (0 to 7)" [crates/jaxe-hle/src/modules/placement.rs:1-135, 692-694](../../crates/jaxe-hle/src/modules/placement.rs).
- "On the console recording threads and task workers run on disjoint cores so their Windows priorities never collide; on a PC they share cores and highest-priority task workers preempt normal-priority recording threads" [crates/jaxe-hle/src/modules/placement.rs:920-926](../../crates/jaxe-hle/src/modules/placement.rs). `JAXE_RECORD_PRIORITY=1` (off by default) raises recording and frame threads to the task workers' priority.
- The title's `SetThreadPriority` can be held at above normal (`JAXE_TITLE_PRIO_CLAMP=1`) "so that the threads it lifts to the highest cannot crowd out the ones it waits for - the priority inversion that cost the reference 13-28 % of its frames over 50 ms on a 6-core host (2 % with the clamp)" (the reference fork's measurement, quoted in the code comment) [crates/jaxe-hle/src/modules/placement.rs:1016-1021](../../crates/jaxe-hle/src/modules/placement.rs). The launcher sets it to `1` for every host, and to `normal` on the Ryzen 7 9800X3D ("Measured on this model: its job threads no longer hold up command recording", the project's note) and the i5-13500H [release/jaxe.ps1:1740-1743, 1412, 1451](../../release/jaxe.ps1).
- Job pools: `Job_CreatePoolN` (title+0x582cab0) makes pool i at title+0x71bfd00 + i x 0x40; Jaxe reads each pool's worker count at +0x14 (accepting 1 to 64), per-worker busy flags and queue cursors [crates/jaxe-hle/src/joinwake.rs:66-78, 120-160](../../crates/jaxe-hle/src/joinwake.rs).
- "the title's main thread spends a large part of each frame parked in such joins. Its wake rule wakes `min(ceil(weight / 16), workers)` minus the workers whose busy flag is set, and a flag is set at `SetEvent`, before the worker's thread runs: a woken worker that has not run yet stands for a queued job while others sleep, and nothing looks again while the main thread waits" (measured by the GPL-3.0 fork the code was ported from) [crates/jaxe-hle/src/joinwake.rs:8-14](../../crates/jaxe-hle/src/joinwake.rs).
- `JAXE_JOIN_WAKE=report|1|all` is off by default in the engine; `1` asks pools 0 and 1 for `min(busy + queued, workers)` workers once, when the main thread enters a join; only the thread that made the world join (return address title+0x67b779) is handled; joins over 12 ms are counted apart [crates/jaxe-hle/src/joinwake.rs:1-24, 79-83, 162-222](../../crates/jaxe-hle/src/joinwake.rs). The launcher sets `JAXE_WAIT_SPIN_US=50` and `JAXE_JOIN_WAKE=1` when the host has 12 or more logical processors [release/jaxe.ps1:1811](../../release/jaxe.ps1).
- `JAXE_WAIT_SPIN_US` (off by default in the engine) lets title-imported single-object waits poll briefly before blocking, "reducing wake latency on short worker-job handoffs" [crates/jaxe-hle/src/modules/waits.rs:6-8](../../crates/jaxe-hle/src/modules/waits.rs).
- Recording threads: the build has five (`BUILT = 5`); Jaxe moves the per-thread static arrays and grows objects to run up to eight; "Async compute is turned off by the title's own switch: each recording thread would have a second context for it, and the title has twelve track slots for all its contexts (the render thread's and five threads' two each are eleven)" [apps/jaxe/src/subrender.rs:28-41, 52](../../apps/jaxe/src/subrender.rs).
- Default worker choice: explicit F10 choice or `JAXE_SUBRENDER_WORKERS`; otherwise five on hosts with 12 or fewer logical processors and the maximum (eight) above [apps/jaxe/src/subrender.rs:783-809](../../apps/jaxe/src/subrender.rs). The launcher overrides this to five in the Radeon lighting profile, the Ryzen 4/6/8-core SMT profile and on RDNA hosts above 16 threads with host async compute [release/jaxe.ps1:895, 1408, 2055-2057](../../release/jaxe.ps1).
- Recording queue order: `JAXE_SUBRENDER_ORDER=1` (off by default) keeps a moving average of each phase's cost and promotes the longest ready task of 3 ms or more within the next 24 queued tasks, one promotion at a time; adapted from two fork commits [apps/jaxe/src/phase_order.rs](../../apps/jaxe/src/phase_order.rs) (whole file, 307 lines). The launcher sets it only for the i5-13600KF and drops it when the worker count is not five [release/jaxe.ps1:1452, 1963](../../release/jaxe.ps1). [docs/cpu.md](../../docs/cpu.md) calls these "candidate settings for local comparison, with no guaranteed frame-rate gain".
- Frame chain: "its update thread waits for its render thread, which waits for its submit thread's present and for the card's fence to reach the frame before's value" [crates/jaxe-gpu/src/framewaits.rs:5-10](../../crates/jaxe-gpu/src/framewaits.rs). A view's phases "are recorded only after the job that follows releases the view's waiters", the finish job running on a job worker [crates/jaxe-game/src/hooks.rs:851-956](../../crates/jaxe-game/src/hooks.rs).
- With `JAXE_CORES=title` the original mapping "put the five recording threads on two cores and a half on Windows", with "the other hardware thread of a recording thread's core busy for 76 to 84% of its running time, kernel traces" (the project's traces) [crates/jaxe-hle/src/modules/placement.rs:1-135](../../crates/jaxe-hle/src/modules/placement.rs). Unset, `JAXE_CORES` is automatic [docs/cpu.md](../../docs/cpu.md).
- No export answering a processor count to the title was found: a search of `crates/jaxe-hle/src`, `crates/jaxe-loader/src` and `apps/jaxe/src` for `GetSystemInfo`, `GetNativeSystemInfo`, `NumberOfProcessors`, `GetActiveProcessorCount` matched nothing; the host queries found are the layer's own topology reads [crates/jaxe-hle/src/modules/placement.rs:132-134, 261](../../crates/jaxe-hle/src/modules/placement.rs). The emulated `rdpid` returns the host's `GetCurrentProcessorNumber` [crates/jaxe-loader/src/console_insn.rs:683-688](../../crates/jaxe-loader/src/console_insn.rs).

### Inferences
- Recording thread count is a constant of the build, not a function of a core count; the same is plausible for the job pools (console-specific title, affinity masks hard-coded to processors 0-7), but that is not shown by the code read.
- If job pools 0 and 1 have about as many workers as the console's seven title cores, then on a 12- to 32-thread PC the main thread's joins are bounded by wake latency and by pool size, not by host cores. Two different remedies follow: better waking (cheap, partly present) and more workers (expensive, unknown feasibility).
- The join hook wakes workers only at join entry. Jobs that enqueue further jobs during the join fall back to the title's under-waking rule, so part of the effect described in the module comment may remain with `JAXE_JOIN_WAKE=1` (speculative; `report` mode would show it only indirectly).
- On PCs the recording stage and the job workers compete for the same cores; which one is on the critical path differs by CPU, which is why the project carries per-model rows (priority clamp `normal` on one model, queue order on another). A general default cannot be inferred from code.

### Gaps
- How the worker count of each job pool is decided (constant, console processor mask, or a system query), and whether per-worker static state would have to be moved as it was for recording threads.
- Whether the title imports a processor-count API that passes through to the host.
- How often joins end with all workers busy and work still queued (saturation) as opposed to workers asleep with work queued (missed wake). The existing report counts only the second case.
- Whether the render thread or the recording threads make joins of their own that the main-thread-only hook does not cover.

---

## Streaming and memory budgets inside the engine: does the title size pools from console memory, and does Jaxe raise them?

### Takeaway
The title's streaming budgets are constants chosen by console type, not queried from the system; Jaxe replaces the pager and only ever keeps or lowers the pool budget (never raises it above the console's), while it does enlarge four capacity pools that PC resolutions and draw counts overflow (write-combined heap, alias pool, UI pool, draw record pool). Remaining fixed pools that the title polls with `Sleep(1)` when exhausted (transient pages, command lists, job slots) are counted by the layer but not enlarged.

### Cited Findings
- "The title's budgets are constants its graphics init sets by the console it sees (`xmem_set_stream_budgets`: the pool's and one for each category), sized for a console's memory; it asks the system nothing." The launch-time budget is "Only lower: one at or above the title's leaves the title's" [crates/jaxe-gpu/src/pager.rs:283-303](../../crates/jaxe-gpu/src/pager.rs).
- On cards of 14 GiB or more with automatic memory management the pool starts at the title's native budget ("Preserve native detail on roomy cards until pressure actually occurs"); below that it starts at a floor, and a card under 10 GB starts at a third of its memory [crates/jaxe-gpu/src/pager.rs:304-334](../../crates/jaxe-gpu/src/pager.rs). The automatic ceiling is the title's own budget [crates/jaxe-gpu/src/pager.rs:435-441](../../crates/jaxe-gpu/src/pager.rs). [release/MemoryManagement.md](../../release/MemoryManagement.md) states the same tiers and calls its thresholds initial tuning values.
- Category budgets: "on Series X categories 5..8 are 64, 8, 64 and 1 MiB (while the five world categories are 80..1855 MiB on both)"; a unit test uses 6,236 MiB as a title pool budget [crates/jaxe-gpu/src/pager.rs:417-421, 463-468](../../crates/jaxe-gpu/src/pager.rs).
- The pager's entry points are replaced whole; the arena is "a reservation of the window's size"; its pages are committed at each hand-out and decommitted at each release (`VirtualAlloc(MEM_COMMIT)` / `VirtualFree(MEM_DECOMMIT)`), with the calls and their time counted and printed in a per-frame debug line ("commits and ... decommits a frame, ... ms in them") [crates/jaxe-gpu/src/pager.rs:15-24, 1305-1389, 1905-1909, 1994-2001](../../crates/jaxe-gpu/src/pager.rs), [apps/jaxe/src/hooks.rs:1394-1482](../../apps/jaxe/src/hooks.rs).
- A hand-out that does not fit under the budget is refused and sets `g_mem_stream_starved`; `tex_mip_job_add_entry_q` sets `starved` when a mip job's page budget is passed; the title's fit lowers level caps of the lowest-priority owners of a category over its budget [crates/jaxe-gpu/src/pager.rs:54-62, 287-296](../../crates/jaxe-gpu/src/pager.rs), [crates/jaxe-game/src/hooks.rs:574-648, 691-749](../../crates/jaxe-game/src/hooks.rs).
- Kept mip textures (a layer-side cache that answers a reload without a read) are limited to "a twenty-fourth of the card's target, between 128 and 512 MB" unless `JAXE_KEPT_MIPS_MB` is set [crates/jaxe-gpu/src/mips.rs:3725-3747](../../crates/jaxe-gpu/src/mips.rs).
- Enlarged by Jaxe: the write-combined heap (now a reservation committed on demand) and the alias pool ("the pool's placer wanted 811 and 1293 MiB of its 710") [apps/jaxe/src/hooks.rs:690-885](../../apps/jaxe/src/hooks.rs), [crates/jaxe-game/src/hooks.rs:298-339](../../crates/jaxe-game/src/hooks.rs); the UI pool for custom resolutions [apps/jaxe/src/hooks.rs:193-268](../../apps/jaxe/src/hooks.rs); the draw record pool from 20,000 to 40,000 records by default (`JAXE_RECORD_POOL`) [docs/record-pool.md](../../docs/record-pool.md).
- The transient page pool's base, size, page count and page size are "written once by `transient_pool_init`" and only read by the layer [crates/jaxe-game/src/hooks.rs:1058-1082](../../crates/jaxe-game/src/hooks.rs). `Sleep(1)` loops run "where a pool has run out (its transient pages, its command lists, its job slots)"; with `JAXE_CARD_TIMES` the layer reports the title's `Sleep` calls per frame by call site [crates/jaxe-gpu/src/framewaits.rs:16-23, 292-348](../../crates/jaxe-gpu/src/framewaits.rs). `JAXE_SLEEP_CAP=<rva>:<ms>` is an existing test switch that caps a `Sleep` from a given title call site "to find which of the title's sleeps hold its frame back" [crates/jaxe-hle/src/modules/waits.rs:22-68](../../crates/jaxe-hle/src/modules/waits.rs).
- `XMemGetWorkingSetStatistics` reports the console's title limit against the whole process commit (layer and card memory included): "27 GB in one run's gameplay against a limit of 13.5 GB. A title that budgets its streaming from these two figures believes it is far over its limit"; the comment marks it a shortcut to fix "if this line shows the title asking" [crates/jaxe-hle/src/modules/xmem.rs:1612-1650](../../crates/jaxe-hle/src/modules/xmem.rs). The console model's own comment says "the title sizes nothing from this figure (it goes by the device type)" [crates/jaxe-gpu/src/console.rs:16-27](../../crates/jaxe-gpu/src/console.rs).
- Streaming burst handling already present: `JAXE_AIM_STREAMING` (default on; the doc says upstream measurements "do not establish an FPS improvement in Jaxe") [docs/stream-bursts.md](../../docs/stream-bursts.md); the `JAXE_STREAM_WORK` and `JAXE_FRAME_WORK` groups (default on) [docs/stream-work.md](../../docs/stream-work.md), [docs/frame-work.md](../../docs/frame-work.md); `JAXE_MIP_TILES` off by default [docs/hybrid-mip-allocation.md](../../docs/hybrid-mip-allocation.md).

### Inferences
- Because the budgets are console constants and Jaxe never raises them, a 16 GB or 24 GB card streams exactly as much as a Series X: when the camera moves fast, the title evicts and reloads at the console's thresholds. Each reload costs storage reads, decode, upload and, for geometry, ray-tracing structure work. A larger pool would trade VRAM and RAM for fewer reloads (hypothesis; whether the pool is at its budget during a drive is not known here).
- The arena's synchronous commit and decommit per hand-out are system calls on the streaming path; on Windows a decommit also has to invalidate the pages on every processor the process runs on (general OS behaviour, not from the code). The debug line already measures the time spent, so the size of this cost can be read from a log without new code.
- The two comments about memory statistics disagree only in emphasis: one says the title does not size from the figure, the other keeps a counter in case it asks. If it never asks, correcting the figure changes nothing.
- A `Sleep(1)` loop costs at least one timer tick (about 1 ms with the 1 ms period Jaxe sets) per pass on the thread that hits it. If such a loop runs at all during gameplay on a recording or update thread, it is a direct tail contributor.

### Gaps
- Whether `g_mem_stream_pool_used` reaches the budget, and how often `starved` is set, on a 16 GB card during the 20 m/s and 50 m/s drives.
- The ratio of window (arena) size to pool size, which bounds how far the budget could be raised without touching the title's window setup.
- Whether the transient page, command list or job slot pools run out in gameplay on PC (the `JAXE_CARD_TIMES` sleep line would show it), and where the command list and job slot pools are sized (no table for them in the files read).
- Whether the title calls `XMemGetWorkingSetStatistics` during gameplay (the debug line "title memory: the title asked how much it uses" answers it).

---

## What do the "subrender", "phase order", "pieces", "rain", "weather", "reflections" patches do: correctness, quality or speed? Which are default, and do any lower quality below console?

### Takeaway
Most game patches are correctness or capacity fixes; the speed patches are the recording-thread expansion, the recording queue order, the fence wait, in-place constant binding and the join wake. Nothing in the examined game patches lowers quality by default on a card with 14 GiB or more, but several switches and automatic memory paths do lower it and are listed here so they stay out of any tail work.

### Cited Findings

| Patch | What it does | Kind | Default | Quality vs console | Source |
|---|---|---|---|---|---|
| Pieces | Streamed buffers are read by the card as pieces of the layer's buffers; all-or-none | Architecture / correctness | Always | Same | [apps/jaxe/src/pieces.rs](../../apps/jaxe/src/pieces.rs) (module doc) |
| Stream pager, mips | Title pager and the mip functions that name memory replaced whole | Architecture | Always | Same at native budget; lower when the budget is lowered (cards under 14 GiB) | [crates/jaxe-gpu/src/pager.rs:1-121](../../crates/jaxe-gpu/src/pager.rs), [apps/jaxe/src/mips.rs:1-64](../../apps/jaxe/src/mips.rs) |
| Subrender | Six to eight recording threads instead of five; turns the title's async compute off | Speed option | Auto above 12 logical processors when nothing overrides it; launcher forces five in most Radeon profiles | Same picture (compute lists run on the graphics queue) | [apps/jaxe/src/subrender.rs:28-41, 783-809](../../apps/jaxe/src/subrender.rs) |
| Phase order | Longest ready recording task of 3 ms or more started first | Speed option | Off (`JAXE_SUBRENDER_ORDER`, launcher: i5-13600KF only) | Same | [apps/jaxe/src/phase_order.rs](../../apps/jaxe/src/phase_order.rs) |
| Fence wait | Spin then `WaitOnAddress` in place of the title's wait | Speed | On (`JAXE_OPT_FENCE_WAIT=0` off) | Same | [apps/jaxe/src/hooks.rs:17-146](../../apps/jaxe/src/hooks.rs) |
| Constant uploads | Constant views bound in place, no copy | Speed | On | Same | [apps/jaxe/src/hooks.rs:148-191](../../apps/jaxe/src/hooks.rs) |
| Join wake | Wakes sleeping job workers at main-thread joins | Speed option | Engine off; launcher `1` at 12+ logical processors | Same ("No job runs that would not, no order changes") | [crates/jaxe-hle/src/joinwake.rs:1-24](../../crates/jaxe-hle/src/joinwake.rs) |
| Phases created | After the title's own pipeline wait, waits for all host pipelines before the world starts | Hitch prevention | On | Same | [apps/jaxe/src/hooks.rs:1564-1579](../../apps/jaxe/src/hooks.rs) |
| After-load reset | Frame reset 5 s after a load, at most once a minute, to cure flickering shadows or lights | Correctness cure with a cost | On; launcher sets `JAXE_LOAD_RESET=0` under 12 GB VRAM | Same or better | [apps/jaxe/src/hooks.rs:1581-1603](../../apps/jaxe/src/hooks.rs), [release/jaxe.ps1:1883-1885](../../release/jaxe.ps1) |
| Range allocator | Holds the allocator's lock across `slot_ensure` (race, list cycle, watchdog kill) | Correctness | Always | Same | [crates/jaxe-game/src/hooks.rs:341-364](../../crates/jaxe-game/src/hooks.rs), [apps/jaxe/src/hooks.rs:511-542](../../apps/jaxe/src/hooks.rs) |
| View probe | Bounds the view finish job's instance lookup that could loop forever (#99) | Correctness (hang) | Always | Same | [crates/jaxe-game/src/view_probe.rs:1-8](../../crates/jaxe-game/src/view_probe.rs) |
| Capacities, UI pool, record pool | Larger write-combined heap, alias pool, UI pool, draw record pool | Capacity | Always / default | Same | see previous section |
| Weather | Dynamic weather progression and seasonal schedule fixes (1 byte patch and 10 detours) | Correctness | On (`JAXE_WEATHER_FIX=0` off) | Same or better | [apps/jaxe/src/weather.rs](../../apps/jaxe/src/weather.rs) (module doc), [apps/jaxe/src/run.rs](../../apps/jaxe/src/run.rs) (install order) |
| Rain | Restores missing free-roam rain; caches mapped ranges so the weather tick makes no `VirtualQuery` | Correctness | Opt-in (`JAXE_RAIN_FIX=1` or F10) | Better when on | [apps/jaxe/src/rain.rs](../../apps/jaxe/src/rain.rs) (module doc) |
| Rain range | Fixes a fog jump in rain | Correctness | Installed at start | Same or better | [crates/jaxe-hle/src/rainrange.rs](../../crates/jaxe-hle/src/rainrange.rs), [apps/jaxe/src/hooks.rs:2795-2864](../../apps/jaxe/src/hooks.rs) |
| Reflections | Full-size car paint, optional glass and water reflections at High GI | Quality increase | Off; "May lower FPS" | Better when on | [crates/jaxe-hle/src/reflections.rs](../../crates/jaxe-hle/src/reflections.rs), [crates/jaxe-game/src/settings.rs](../../crates/jaxe-game/src/settings.rs) |
| Console preset | PS5 Pro preset, only with the expanded graphics pools | Quality option | Off | Different preset | [apps/jaxe/src/hooks.rs:544-591](../../apps/jaxe/src/hooks.rs) |
| Population | Crowd and traffic density 0 to 150 %; detours only when not 100 % | Option, both directions | 100 % (title code untouched) | Lower below 100 % | [apps/jaxe/src/hooks.rs:3089-3126](../../apps/jaxe/src/hooks.rs) |
| Camera turn limit | Removes the motion-vector clamp in fast turns | Picture fix option | Off (smear while driving) | n/a | [apps/jaxe/src/hooks.rs:3161-3190](../../apps/jaxe/src/hooks.rs) |
| Stream band | Replaces the texture band choice and subtracts a texture-detail drop | Memory option | Zero drop unless Texture detail is lowered or memory pressure is High or worse | **Lower when it drops** | [apps/jaxe/src/hooks.rs:2666-2722](../../apps/jaxe/src/hooks.rs), [release/MemoryManagement.md](../../release/MemoryManagement.md) |
| Screen effects | Vignette values made neutral; film grain kept; lens flare scale | Cosmetic | Vignette off by default | **Differs from the console picture by default** (not a speed measure) | [crates/jaxe-hle/src/screenfx.rs:1-14](../../crates/jaxe-hle/src/screenfx.rs), [apps/jaxe/src/run.rs](../../apps/jaxe/src/run.rs) |
| Shadows | Optional shadow distance Low and sun cascade count 1 to 3 | Option | Unset keeps the title's | **Lower when used** | [docs/scene-diagnostics.md](../../docs/scene-diagnostics.md), [docs/runtime-switches.md](../../docs/runtime-switches.md) |
| Console instructions | Zen 2 instructions emulated on hosts that lack them; zeroing loops and SSE4a field sites patched after the first fault | CPU compatibility / speed | Loops and fields on; spin-wait replacement off | Same | [crates/jaxe-loader/src/console_insn.rs:1-110, 1205-1230](../../crates/jaxe-loader/src/console_insn.rs) |

- The global tables and descriptor tables hooks exist because the recording threads rewrite shared tables in no fixed order [crates/jaxe-game/src/hooks.rs:771-790](../../crates/jaxe-game/src/hooks.rs).
- Spin-wait replacement (`JAXE_CONSOLE_PATCH` bit 2) is "Not by default: the title's waits then spin without the exception's pause between tries; measured neutral so far (07.2, Intel host, runs cp-*)" (the project's measurement) [crates/jaxe-loader/src/console_insn.rs:1209-1212](../../crates/jaxe-loader/src/console_insn.rs).
- The benchmark camera disables depth of field for its own view only [crates/jaxe-hle/src/benchfly.rs:1-4](../../crates/jaxe-hle/src/benchfly.rs).

### Inferences
- The only game patch whose default changes the console picture is the vignette; it is not a performance measure and can be restored by the launcher option. It is flagged because the quality floor is "equal or better only" and whether a removed vignette counts as lower is a judgement for the coordinator.
- The stream band drop is the mechanism by which Jaxe trades texture detail for memory. On a card with ample VRAM it should stay at zero, but any experiment that raises memory use (larger pools, more kept textures) can push the automatic manager into High pressure and so lower texture detail indirectly. Every memory-for-speed candidate below therefore needs the pressure level logged as a guard.
- The after-load reset is a deliberately scheduled long frame during play. How often it fires per session depends on how often the title rebuilds its render phases, which the code comment describes as "a loading screen's end".

### Gaps
- Whether automatic variable-rate shading on RX 6000 (mentioned in [docs/scene-diagnostics.md](../../docs/scene-diagnostics.md) line 25) is a default below the console picture; it is outside the files in scope and was not read.
- Whether `frame_render_phases_create` runs once per session or at every load.

---

## Which engine settings does Jaxe expose, which hidden ones does it know, which could be raised for free on PC and which cost tails?

### Takeaway
Jaxe knows the offsets of roughly a hundred fields of the title's settings block, including LOD scale, per-frame texture upgrades, streaming quality, HD vehicle count, ray-traced shadow toggles, async compute and transfer queues, plus world budgets for AI, physics and population; all default to the title's console value and the file itself says performance has not been measured. None of them is a free tail win: the ones that raise quality add CPU or streaming work, and the ones that would cut work lower quality.

### Cited Findings
- The settings block is 0x6F8 bytes; the title applies it through `frame_settings_mgr_apply`, and `needs_update` is the condition of a node "in a job graph the title begins every frame" [crates/jaxe-game/src/hooks.rs:650-689](../../crates/jaxe-game/src/hooks.rs).
- Picture page: `frame_rate` (0x660), sync interval, scaling mode, TAA, motion blur, `texture_detail` (0 to 2 levels coarser), full-size reflections [crates/jaxe-game/src/settings.rs:448, 681](../../crates/jaxe-game/src/settings.rs).
- Untested graphics fields with offsets include `desired_fps` (no reader found), `async_compute_enabled` (0x4f0, at start), `grass_lod`, `hair_gpu_memory_budget`, `lod_scale` (0x524, choices 0.25 to 4, live), `small_cull_threshold`, `max_tex_upgrades_per_frame` (0x560, choices 1 to 40, "Texture detail upgrades the streamer makes a frame at most"), `texture_streaming_quality` (0x564), `transfer_queues_enabled` (0x5c4, at start), `vehicle_hd_count` (0x5dc), `vrs_enabled`, plus quality tiers for shadows, GI, reflections, volumetrics, water, particles, tessellation and the ray-traced shadow toggles [crates/jaxe-game/src/settings.rs:892, 1018, 1099, 1116, 1134, 1372, 1387, 1403, 1571, 1739, 1883](../../crates/jaxe-game/src/settings.rs).
- World budgets, applied at start: `game_ped_density`, `game_vehicle_density`, `game_ai_timeslicing`, `game_physics` and AI component, motion and behaviour levels, voice and environment budgets; "Default keeps the game's choice. Changes take effect at the next start. Performance has not been measured." [crates/jaxe-game/src/settings.rs:2745, 2754, 2790, 2799, 2815](../../crates/jaxe-game/src/settings.rs).
- Fields the game makes once are listed separately and wait for the next start [crates/jaxe-game/src/settings.rs:216, 2910](../../crates/jaxe-game/src/settings.rs); commit `ab032dd` "wait for the next start on fields the game makes once" and `c003f9f` "defer world budgets to startup" are the history.
- Texture streaming picks a band 0 to 3 per texture, "one mip level a band, 3 the finest, from its distance against thresholds four times apart"; the title also demotes a rising band by camera speed (`tex_stream_band_motion_demote_q`, a speed threshold global) [apps/jaxe/src/hooks.rs:2666-2722](../../apps/jaxe/src/hooks.rs), [crates/jaxe-game/src/hooks.rs:574-648](../../crates/jaxe-game/src/hooks.rs).
- No dynamic-resolution field appears in the settings table; the upscaler mode is `scaling_mode` (0x594).

### Inferences
- Raising on PC, quality up, tail cost likely (all unmeasured): `lod_scale` above 1, `grass_lod`, `vehicle_hd_count`, full-size reflections, population above 100 %. Each adds draws, streaming or simulation to the critical path.
- `max_tex_upgrades_per_frame` is a burst limiter the title already has. Raising it would sharpen textures sooner than the console but concentrate streaming work in fewer frames; lowering it would spread the work but delay texture arrival past the console's, which is a transient quality loss. Neither direction is a free tail win.
- The motion demotion means the console itself shows coarser textures at speed. Removing it on PC would be a quality gain that adds streaming load exactly in the fast-traversal case where tails are worst, so it belongs with quality upgrades, not tail work.
- `async_compute_enabled` and `transfer_queues_enabled` are scheduling switches without a quality side. Their interaction with the layer's own async-compute and copy-queue choices (launcher note dated 2026-12-18: forcing copies onto the graphics queue "tripled frame-to-frame jitter on a player's RX 9070 XT", a player report recorded by the project in [release/jaxe.ps1:2040-2041](../../release/jaxe.ps1)) makes them test-only.

### Gaps
- The semantics and value ranges of `texture_streaming_quality`, `game_ai_timeslicing` and `game_physics`.
- Whether any field controls the job pool size, streaming request rate or ray-tracing structure update budget.

---

## What other engine functions look like cheap, safe hook points for tail reduction (spreading periodic work, moving blocking IO off the main thread)?

### Takeaway
The code points to four places where the engine's console assumptions can stall a frame on PC and where Jaxe already has the instrumentation to check: the job system's wake rule at joins, `Sleep(1)` polls on exhausted fixed pools, the synchronous commit and decommit of streamed memory, and the frame reset scheduled 5 s after a load. Blocking save IO, pipeline creation at world entry, `VirtualQuery` in the weather tick and the console-instruction faults are already handled.

### Cited Findings
- Join wake hook points and their limits: entry of `TaskGraph_WaitAndReset` (title+0x5098940), `Job_PoolWakeWorkers` (title+0x4da4240, compared whole before it is called), main thread only, one wake request at entry [crates/jaxe-hle/src/joinwake.rs:36-44, 162-222](../../crates/jaxe-hle/src/joinwake.rs).
- Exhausted-pool polls and their instrumentation: see the memory section ([crates/jaxe-gpu/src/framewaits.rs:16-23](../../crates/jaxe-gpu/src/framewaits.rs), [crates/jaxe-hle/src/modules/waits.rs:22-68](../../crates/jaxe-hle/src/modules/waits.rs)).
- Arena commit and decommit per hand-out and release, timed [crates/jaxe-gpu/src/pager.rs:1305-1389](../../crates/jaxe-gpu/src/pager.rs).
- After-load reset thread: sleeps 5 s, then `reset_frame("after a load")` [apps/jaxe/src/hooks.rs:1581-1603](../../apps/jaxe/src/hooks.rs).
- Already handled: save writes go to the layer's async worker (`JAXE_ASYNC_SAVES`, on unless `0`) "instead of stalling the title's thread on disk flushes" [crates/jaxe-hle/src/modules/xgamesave.rs:1247-1256](../../crates/jaxe-hle/src/modules/xgamesave.rs); host pipelines are awaited before the world starts [apps/jaxe/src/hooks.rs:1564-1579](../../apps/jaxe/src/hooks.rs); the rain fix caches mapped ranges because `VirtualQuery` "contends on the process-wide Windows VAD lock with GPU page-watch/pager VirtualProtect/VirtualAlloc calls and stalls the update thread" [apps/jaxe/src/rain.rs](../../apps/jaxe/src/rain.rs) (module doc); the console-instruction handler caches `VirtualQuery` answers per thread because one "takes milliseconds in the title's large heaps" and does the title's `clzero` zeroing loop whole [crates/jaxe-loader/src/console_insn.rs:1-110](../../crates/jaxe-loader/src/console_insn.rs); the launcher sets `JAXE_LAZY_COMPUTE=0` at 23 GB RAM or more because "players' 2-10 s freezes since 2026.12.10.2 went with" it (the project's note) [release/jaxe.ps1:1813-1815](../../release/jaxe.ps1).
- The render-phase table names 46 phases (g-buffer passes, four cascade shadow phases, ray-traced local and directional shadows, reflection map, water, hair) and the layer can time each under Tracy [crates/jaxe-game/src/hooks.rs:1604-1671](../../crates/jaxe-game/src/hooks.rs), [apps/jaxe/src/hooks.rs:1516-1562](../../apps/jaxe/src/hooks.rs).
- The frame-lab `hitch attribution` log and the `JAXE_CARD_TIMES` report are the existing attribution tools [docs/frame-lab.md](../../docs/frame-lab.md), [crates/jaxe-gpu/src/framewaits.rs:1-30](../../crates/jaxe-gpu/src/framewaits.rs).
- Linux-branch measurements are GPU-side and were taken GPU-limited by the Jaxe Linux build's authors (RX 9070 XT, Ryzen 7 9800X3D, 1080p); the doc says "Nothing here has been measured on Windows yet", and moving the whole buffer pool to the card ran at 7 fps because the title reads buffers back while culling [docs/linux-findings.md](../../docs/linux-findings.md).

### Inferences
- The project has twice found the Windows address-space lock to be a stall source on title threads (rain tick, console-instruction handler). The pager's commit and decommit calls take the same lock on the streaming path, which is why they are worth timing before anything else in that area.
- A hook that lets the joining thread run queued jobs itself would remove wake latency entirely, but it changes which thread runs title jobs and so is far riskier than waking workers; nothing in the code supports calling it cheap or safe.
- Per-phase timing plus the queue-order hook give enough information to tell whether one long phase (for example a cascade shadow or g-buffer pass) bounds the recording stage; if so, the lever is recording order or worker count rather than anything in the job system.

### Gaps
- No function that performs blocking file IO on the update or render thread was identified in the files read; the storage path (DirectStorage emulation) is outside this audit's scope.
- Whether `reset_frame` is effective against the flicker when run before the first world frame rather than 5 s after it.

---

## Candidates

Common test, referred to as "the matched test" below, from [.agents/skills/jaxe-performance/references/protocol.md](../../.agents/skills/jaxe-performance/references/protocol.md): one release build with `--features bench`, the built-in warm drive (`JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`), two ABBA blocks in fresh processes, at least 60 scored seconds and 1,000 intervals, compared with `compare.py --variable <switch>`; the 20 m/s drive and the 50 m/s stress drive are separate comparisons; `JAXE_CPU_BALANCED` pinned on supported Ryzen. A candidate fails on FPS loss over 3 %, p95 over 8 %, p99 over 12 %, p99.9 over 15 %, more than 3 extra 50 ms or 0.5 extra 100 ms hitches per minute, or any added freeze of 500 ms or more. A CPU-bound configuration is needed for these candidates to show anything (low internal resolution on the test card). Each also needs the separate visual review (A, unchanged A, B).

### C1. Job-worker waking at task-graph joins
- Mechanism: the title under-wakes workers (busy flag set at `SetEvent`, nothing re-checks during the wait). Three steps: (a) compare `JAXE_JOIN_WAKE` 0, 1 and `all` on the target CPUs, including hosts under 12 logical processors where the launcher leaves it off; (b) add a saturation counter to the report (queued work with every worker busy) to separate missed wakes from too few workers; (c) re-issue the wake while the join is open instead of once at entry, and cover joins made by other threads.
- Location: [crates/jaxe-hle/src/joinwake.rs:8-24, 162-222](../../crates/jaxe-hle/src/joinwake.rs); [release/jaxe.ps1:1811](../../release/jaxe.ps1).
- Prior art: opt-in switch `JAXE_JOIN_WAKE` (engine default off; launcher `1` at 12+ logical processors). Steps (b) and (c) are new.
- Expected tail effect: shorter main-thread joins on CPU-bound frames, mainly p99. Confidence: medium that joins matter (the fork measured them), low on how much is left after mode `1`.
- Quality: none. Risk: low for (a) and (b); medium for (c) (calling the wake loop more often or from another thread; oversubscription on small CPUs). Effort: S for (a) and (b), M for (c).
- Smallest test: the matched test with `--variable JAXE_JOIN_WAKE` (0 against 1, then 1 against `all`), plus one `report` run reading the 5 s line (joins, joins with queued work while a worker slept, joins over 12 ms).

### C2. `Sleep(1)` polls on exhausted fixed pools
- Mechanism: the title polls with `Sleep(1)` when its transient pages, command lists or job slots run out. If that happens in gameplay on PC, enlarge the pool as was done for the draw record pool.
- Location: [crates/jaxe-gpu/src/framewaits.rs:16-23, 292-348](../../crates/jaxe-gpu/src/framewaits.rs); [crates/jaxe-hle/src/modules/waits.rs:22-68](../../crates/jaxe-hle/src/modules/waits.rs); [crates/jaxe-game/src/hooks.rs:1058-1082](../../crates/jaxe-game/src/hooks.rs) (transient pool globals).
- Prior art: new for these three pools; the record pool is already default at 40,000 ([docs/record-pool.md](../../docs/record-pool.md)). The diagnostic (`JAXE_CARD_TIMES`, `JAXE_SLEEP_CAP`) exists.
- Expected tail effect: if any such loop runs during play, each pass is a stall of about 1 ms or more on a frame thread, so removing it would act on p99.9 and hitch counts. Confidence that it occurs: unknown; no log was available.
- Quality: none. Risk: low to measure; medium to enlarge (the layer mirrors the transient pool's layout; an oversized pool costs memory). Effort: S to measure, M per pool.
- Smallest test: one stress drive with `JAXE_CARD_TIMES=1` and read the "title's own Sleep calls ... by the place" line; a pool-exhaustion site with non-zero time is the go signal. Then the matched test of the enlarged pool behind a new switch.

### C3. More job workers than the console's
- Mechanism: if pools 0 and 1 are sized for the console's seven title cores and C1's saturation counter shows joins ending with all workers busy, add workers on PCs with spare cores.
- Location: [crates/jaxe-hle/src/joinwake.rs:66-78, 120-160](../../crates/jaxe-hle/src/joinwake.rs); [crates/jaxe-hle/src/modules/placement.rs:692-694](../../crates/jaxe-hle/src/modules/placement.rs).
- Prior art: new. The recording-thread expansion ([apps/jaxe/src/subrender.rs](../../apps/jaxe/src/subrender.rs)) shows the cost of such work: about 4,000 instruction sites moved.
- Expected tail effect: potentially the largest on CPUs with more than eight cores if the pools are saturated. Confidence: low; pool sizing is not known.
- Quality: none. Risk: high (per-worker title state, memory safety). Effort: L.
- Smallest test: C1 step (b) first. No build of this candidate is justified before that counter shows saturation.

### C4. Keep a reserve of committed streamed-memory pages
- Mechanism: the layer's pager commits pages at every hand-out and decommits at every release. On a PC with ample RAM, keep a bounded reserve committed and decommit lazily, so streaming bursts make fewer system calls and fewer first-touch page faults.
- Location: [crates/jaxe-gpu/src/pager.rs:15-24, 1305-1389, 1994-2001](../../crates/jaxe-gpu/src/pager.rs).
- Prior art: new for the arena. `JAXE_AIM_STREAMING` does a comparable thing for GPU heaps ([docs/stream-bursts.md](../../docs/stream-bursts.md)).
- Expected tail effect: fewer stalls on the streaming path during fast traversal. Confidence: low until the existing per-frame figure is read.
- Quality: none. Risk: medium: the design relies on decommitted pages faulting on stale access ([crates/jaxe-gpu/src/pager.rs:24-36](../../crates/jaxe-gpu/src/pager.rs)), and RAM use rises. Effort: M.
- Smallest test: no code first: a stress drive with debug logging and read "commits and decommits a frame, ms in them". Only if that time is material, the matched test of a new switch.

### C5. Recording queue order and worker count on Ryzen with Radeon
- Mechanism: start the longest ready recording task first (`JAXE_SUBRENDER_ORDER=1`), and compare five workers with host async compute against six to eight without.
- Location: [apps/jaxe/src/phase_order.rs](../../apps/jaxe/src/phase_order.rs); [apps/jaxe/src/subrender.rs:783-809](../../apps/jaxe/src/subrender.rs); [release/jaxe.ps1:895, 1408, 1452, 1963, 2055-2057](../../release/jaxe.ps1).
- Prior art: opt-in switches (`JAXE_SUBRENDER_ORDER` default 0, set by the launcher only for the i5-13600KF; `JAXE_SUBRENDER_WORKERS`, F10 Quick "Recording workers"). [docs/cpu.md](../../docs/cpu.md): "no guaranteed frame-rate gain".
- Expected tail effect: shorter recording stage when one long phase bounds it. Confidence: low; the answer is per CPU.
- Quality: none. Risk: low. Effort: S (tests only).
- Smallest test: the matched test with `--variable JAXE_SUBRENDER_ORDER` at five workers; separately `--variable JAXE_SUBRENDER_WORKERS` (5 against 6 and 8) with `JAXE_ASYNC_COMPUTE` held fixed and reported.

### C6. Stream pool and world category budgets above the console's on cards with 16 GB or more
- Mechanism: the budgets are console constants and Jaxe only lowers them. Raising them where VRAM and RAM allow would let the title keep more of the world resident and reload less.
- Location: [crates/jaxe-gpu/src/pager.rs:283-394, 435-441, 463-468](../../crates/jaxe-gpu/src/pager.rs); [apps/jaxe/src/hooks.rs:1394-1482](../../apps/jaxe/src/hooks.rs); [crates/jaxe-game/src/hooks.rs:691-749](../../crates/jaxe-game/src/hooks.rs).
- Prior art: new in this direction (`--stream-budget`, `JAXE_STREAM_FLOOR_MB` and `JAXE_STREAM_AUTO` only lower or restore).
- Expected tail effect: fewer reload bursts on the stress drive and on revisits. Confidence: low; it only helps if the pool sits at its budget.
- Quality: equal or better (fewer level-cap reductions by the title's fit). Risk: medium: the arena is the title's window size, more VRAM is used, and higher memory pressure can trigger the automatic texture-detail drop, which would be a quality loss; the pressure level must be logged as a guard. Effort: M.
- Smallest test: first read pool use against budget and the count of budget refusals from the pager's per-frame debug line on a 16 GB card. Then the matched test of a raised budget, stress drive first, with pressure level and texture drop reported.

### C7. Priority and placement set
- Mechanism: stop highest-priority job workers preempting recording threads on shared cores: `JAXE_RECORD_PRIORITY=1`, `JAXE_TITLE_PRIO_CLAMP=normal` on more CPUs than the two that have it.
- Location: [crates/jaxe-hle/src/modules/placement.rs:920-926, 1016-1058](../../crates/jaxe-hle/src/modules/placement.rs); [release/jaxe.ps1:1412, 1451, 1740-1743](../../release/jaxe.ps1).
- Prior art: opt-in switches; clamp `1` is the launcher default, `normal` is set for the 9800X3D and the i5-13500H only.
- Expected tail effect: fewer long recording stalls on CPUs where workers and recorders share cores. Confidence: low to medium, CPU-specific.
- Quality: none. Risk: low. Effort: S.
- Smallest test: the matched test with `--variable JAXE_TITLE_PRIO_CLAMP` (1 against normal) and `--variable JAXE_RECORD_PRIORITY` on each target CPU.

### C8. Take the after-load frame reset out of gameplay
- Mechanism: the reset runs 5 s after a load ends. Running it before the loading screen ends, or only when needed, would remove one planned long frame per load.
- Location: [apps/jaxe/src/hooks.rs:1571-1603](../../apps/jaxe/src/hooks.rs); [release/jaxe.ps1:1883-1885](../../release/jaxe.ps1).
- Prior art: exists, default on (`JAXE_LOAD_RESET`; launcher sets 0 under 12 GB VRAM).
- Expected tail effect: one hitch fewer per load; no effect on steady-state percentiles and none on the benchmark if its settle time is longer than 5 s. Confidence: medium that the hitch exists, unknown size.
- Quality: must keep the flicker cure. Risk: medium (the cure may depend on running after the first frames). Effort: S to M.
- Smallest test: ten loads each with `JAXE_LOAD_RESET` 1 and 0, counting frames over 50 ms and 100 ms in the 10 s after the load ends from the frame-lab `hitch attribution` log, plus a visual check for the shadow or light flicker.

### C9. The title's own limiter and frame-end fence spin in capped play
- Mechanism: identify the wait primitive of the title's QPC limiter and of the render thread's `Sleep(0)` fence spin, and cap or replace a call site if it adds jitter.
- Location: [crates/jaxe-loader/src/frame_rate.rs:21-23](../../crates/jaxe-loader/src/frame_rate.rs); [crates/jaxe-gpu/src/framewaits.rs:16-19](../../crates/jaxe-gpu/src/framewaits.rs); [apps/jaxe/src/hooks.rs:17-146](../../apps/jaxe/src/hooks.rs).
- Prior art: fence wait replacement already default; `JAXE_SLEEP_CAP` test switch exists.
- Expected tail effect: pacing jitter in capped play only, not CPU-bound throughput. Confidence: low.
- Quality: none. Risk: low. Effort: S to diagnose, M to replace.
- Smallest test: `JAXE_CARD_TIMES=1` at `JAXE_FRAME_RATE=60`, read the sleep sites; then the matched test with `--variable JAXE_SLEEP_CAP` at the capped rate (a capped comparison is its own comparison, not mixed with uncapped runs).

### C10. Async compute together with more than five recording threads
- Mechanism: the title has twelve context track slots, eleven used by the render thread and five recorders with two contexts each; expansion therefore turns the title's async compute off. Finding room for the compute contexts would remove that trade.
- Location: [apps/jaxe/src/subrender.rs:38-41](../../apps/jaxe/src/subrender.rs); [crates/jaxe-game/src/settings.rs:1018](../../crates/jaxe-game/src/settings.rs).
- Prior art: new.
- Expected tail effect: only if C5 shows that more recorders help and the loss of async compute is what holds the default at five. Confidence: low.
- Quality: none. Risk: high. Effort: L.
- Smallest test: C5's worker-count comparison decides whether this is worth starting.

### C11. Report the title's own memory in the working-set statistics
- Mechanism: the title is told its use is the whole process commit against the console limit; a title that asked would believe it is far over.
- Location: [crates/jaxe-hle/src/modules/xmem.rs:1612-1650](../../crates/jaxe-hle/src/modules/xmem.rs); [crates/jaxe-gpu/src/console.rs:16-27](../../crates/jaxe-gpu/src/console.rs).
- Prior art: known shortcut, documented in the code as unverified.
- Expected tail effect: none unless the title asks during play; two code comments say it does not size from this figure. Confidence: low.
- Quality: none. Risk: low. Effort: S.
- Smallest test: one session at debug log level, counting the line "title memory: the title asked how much it uses".

### Excluded: quality trade-off
These would cut CPU or streaming work but lower the picture or the world below the console's, so they are not candidates:
- Texture detail below 0 and the automatic texture drop under memory pressure ([apps/jaxe/src/hooks.rs:2666-2722](../../apps/jaxe/src/hooks.rs), [release/MemoryManagement.md](../../release/MemoryManagement.md)).
- Crowd or traffic density below 100 %, `game_ped_density` or `game_vehicle_density` below the title's level ([apps/jaxe/src/hooks.rs:3089-3126](../../apps/jaxe/src/hooks.rs), [crates/jaxe-game/src/settings.rs:2745, 2754](../../crates/jaxe-game/src/settings.rs)).
- Shadow distance Low and fewer sun cascades ([docs/scene-diagnostics.md](../../docs/scene-diagnostics.md)).
- `lod_scale` or `grass_lod` below the title's value, a higher `small_cull_threshold`, a lower `vehicle_hd_count`, lower tiers of any quality field, ray-traced shadow toggles off ([crates/jaxe-game/src/settings.rs:1099, 1134, 1372, 1739](../../crates/jaxe-game/src/settings.rs)).
- `max_tex_upgrades_per_frame` below the title's value (textures would sharpen later than on the console) ([crates/jaxe-game/src/settings.rs:1387](../../crates/jaxe-game/src/settings.rs)).
- AI component, motion, behaviour, time-slicing or physics levels below the title's ([crates/jaxe-game/src/settings.rs:2790, 2799](../../crates/jaxe-game/src/settings.rs)).
- A stream pool budget below the title's on a card that can hold it (`--stream-budget`, `JAXE_STREAM_FLOOR_MB`) ([crates/jaxe-gpu/src/pager.rs:283-303](../../crates/jaxe-gpu/src/pager.rs)).
- Depth of field off, variable-rate shading, and the vignette default (picture differences, outside this audit's speed scope but below or different from the console picture).

Quality increases that are not tail candidates because they add work: `lod_scale` above 1, population above 100 %, full-size reflections, more texture upgrades per frame, removing the title's speed-based texture band demotion.

### Candidates table (ranked by expected tail impact; all effects are hypotheses, nothing measured here)

| Rank | Candidate | Prior-art label | Expected tail effect (confidence) | Quality | Risk | Effort | Smallest confirming or refuting test |
|---|---|---|---|---|---|---|---|
| 1 | C1 Job-worker waking at joins (`JAXE_JOIN_WAKE` 0/1/all, saturation counter, re-wake during the join) | Opt-in switch, engine default off, launcher `1` at 12+ threads; extension new | Shorter main-thread joins, p99 (medium that joins matter, low on remaining gain) | None | Low to medium | S / M | Matched test `--variable JAXE_JOIN_WAKE`; one `report` run |
| 2 | C2 `Sleep(1)` polls on exhausted pools (transient pages, command lists, job slots) | New for these pools; record pool already default | Removes stalls of 1 ms or more per pass, p99.9 and hitch count (unknown whether they occur) | None | Low / medium | S / M | `JAXE_CARD_TIMES=1` sleep-site line on the stress drive, then matched test of the enlarged pool |
| 3 | C3 More job workers than the console's | New | Largest on CPUs above eight cores if pools are saturated (low) | None | High | L | C1's saturation counter first |
| 4 | C4 Committed-page reserve in the stream pager | New | Fewer streaming-path stalls in fast traversal (low) | None | Medium | M | Read "commits and decommits a frame, ms in them" on a stress drive, then matched test |
| 5 | C5 Recording queue order and worker count | Opt-in switches (`JAXE_SUBRENDER_ORDER` default 0; `JAXE_SUBRENDER_WORKERS`) | Shorter recording stage when one phase bounds it (low, per CPU) | None | Low | S | Matched test `--variable JAXE_SUBRENDER_ORDER`; `--variable JAXE_SUBRENDER_WORKERS` |
| 6 | C6 Stream budgets above the console's on 16 GB or more | New | Fewer reload bursts on the stress drive (low) | Equal or better; guard against the pressure-driven texture drop | Medium | M | Pool use against budget from the debug line, then matched stress-drive test with pressure level reported |
| 7 | C7 Priority and placement set | Opt-in switches; clamp `1` launcher default, `normal` on two CPUs | Fewer preempted recording threads (low to medium, per CPU) | None | Low | S | Matched test `--variable JAXE_TITLE_PRIO_CLAMP`, `--variable JAXE_RECORD_PRIORITY` |
| 8 | C8 After-load reset out of gameplay | Exists, default on (`JAXE_LOAD_RESET`) | One hitch fewer per load; no steady-state effect (medium that it exists) | Must keep the flicker cure | Medium | S to M | Ten loads per setting, frames over 50 and 100 ms in the 10 s after load, visual flicker check |
| 9 | C9 Title limiter and frame-end fence spin when capped | Fence wait already default; `JAXE_SLEEP_CAP` test switch | Pacing jitter in capped play only (low) | None | Low | S / M | `JAXE_CARD_TIMES=1` at 60, then capped matched test `--variable JAXE_SLEEP_CAP` |
| 10 | C10 Async compute with more than five recorders | New | Only if C5 shows more recorders help (low) | None | High | L | Decided by C5 |
| 11 | C11 Title-only memory in working-set statistics | Known shortcut in code | None unless the title asks (low) | None | Low | S | Count the "title asked how much it uses" debug line in one session |
