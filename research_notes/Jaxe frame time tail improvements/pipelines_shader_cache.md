# Shader translation and pipeline-state (PSO) stutter in Jaxe: static code audit

Read-only audit of the fork at HEAD `ea616ed`, compared against the upstream clone (`origin/main`, 13 commits ahead). Nothing was built, run or measured: this container has no GPU and no game. Every "expected effect" below is a hypothesis. Every number is quoted from a code comment or a doc in the repository and is the project's own measurement, on hardware the source names or leaves unnamed.

Paths are relative to the repository root. `pipeline/` is short for `crates/jaxe-gpu/src/pipeline/`.

## 1. When a draw needs a pipeline that is not ready, what happens?

### Takeaway

With defaults on this title, the title's render thread stops and waits until the pipeline exists, however long that takes. Nothing is skipped and nothing is substituted. Usually the waiting thread builds the pipeline itself: translation lookup, root signature, blob read and the driver call all run inside the frame. So every not-ready pipeline is one frame-time spike as long as its build. Dropping the draw instead is opt-in ("Smooth") and is a quality loss.

### Cited Findings

**The decision tree** is `ready()` in `pipeline/make.rs:828-879`. In order:

1. Shaders marked `cull` with cull-first on: wait until made (`make.rs:853-854`).
2. `JAXE_PIPELINE_SMOOTH=1` or `JAXE_PIPELINE_WAIT_MS` set, and the pipeline is not "lasting" (compute or pixel bake, `make.rs:680-686`): wait at most the budget (8 ms unless set), then drop the draw for this frame (`make.rs:886-947`). Opt-in only.
3. `waits_for_all()` (`make.rs:867-870`, `956-967`): true whenever the title's watchdog heartbeat is known, which is this build of the title. The thread calls `wait_for()` and blocks. This is the default path.
4. Otherwise (no heartbeat): a 500 ms per-frame budget shared across threads (`WAIT_BUDGET`, `make.rs:800`), up to 4 s per frame and an 8 s bank for lasting work (`make.rs:1249`, `1320`).

**Why blocking is the default.** The comment above `waits_for_all()` (`make.rs:948-955`) records that two cold runs which dropped work "stayed wrong minutes after every pipeline was made (hair broken, the scene darker)", and that "a warm run's late pipeline is rare (18 first drops in all of it) and costs one load or compile (a tenth of a second mostly; graphics ones are made on the waiting thread)". Project's measurement, hardware not named.

**Who builds it.** `wait_for()` (`make.rs:1039-1116`) calls `claim()` (`make.rs:1279-1291`). If no worker has taken the pipeline yet, the title thread takes it and runs `make_here()` (`make.rs:1298-1304`), which is the full build. `claim()` has no compute exception, so compute pipelines are built on the title thread too on this path. If a worker already has it, the title thread sleeps on a condvar and lends the worker its priority (`pipeline/inherit.rs`, `JAXE_PIPELINE_INHERIT`, default on). Waits of 250 ms or more are logged as `pipeline: long wait on a title thread` (`make.rs:1089-1096`); compute waits of 50 ms or more are recorded for the next launch (`make.rs:1104`, `pipeline/opening.rs:121`).

**What a title-thread build contains** (`pipeline/host.rs:714-1343`): translation of each stage if not already loaded (`crates/jaxe-gpu/src/pipeline.rs:515-536`); `CreateRootSignature` under a driver-gate permit (`host.rs:936-937`, `1640-1689`); a full copy and BLAKE3 hash of every stage's DXIL to name the blob (`host.rs:1620-1627`, `blobs.rs:425-436`); a synchronous `std::fs::read` plus hash check of the blob (`blobs.rs:512-545`); `Create{Graphics,Compute}PipelineState` under a second permit (`blobs.rs:692`, `747`); `GetCachedBlob` after a fresh compile (`blobs.rs:773`); and, for eligible graphics pipelines, a second uncached wireframe PSO (`host.rs:1264-1280`, see question 6).

**When there is no pipeline at all** (untranslatable, refused by the host, on a leave-out list, or dropped by Smooth), the draw or dispatch is dropped with no substitute (`crates/jaxe-gpu/src/draw.rs:3545-3612`, `5752-5800`, `9240-9320`).

**Startup holds.** The menu wait and the world-loading wait each last until the queue drains, capped at `JAXE_HOLD_MAX_S` (120 s default, `make.rs:1892-1898`) and released after 60 s with no completed work (`STALLED`, `make.rs:1900`). Work continues on the same queue after release. `JAXE_DRIVE_BENCH=1` or `JAXE_STRICT_SHADERS=1` wait for the full drain (`make.rs:1868-1875`; `docs/shader-cache-and-frame-analysis.md`, "Play" section).

**Where a pipeline is "not ready" at its first draw, with defaults.** Each item is a place a frame can hitch:

| # | Situation | Why it is not ready | Source |
|---|---|---|---|
| H1 | Graphics pipeline never drawn on this PC before | Made at preload only for its blob, then released; first draw rebuilds it on the title thread | `make.rs:550-578`, `643-647` |
| H2 | Same, on native AMD Windows | The blob holds only a ~954-byte key into the driver's `DxcCache`; if the driver no longer has the code, the "load" is a full compile | `make.rs:237-244` |
| H3 | Compute pipeline never dispatched before, lazy compute on | Not queued at all; first dispatch translates and compiles on the title thread | `make.rs:1447-1450` |
| H4 | Compute pipeline dispatched before but outside the recorded opening and not yet measured slow | Blob only, not resident; first dispatch loads it on the title thread | `make.rs:1455-1467`, `opening.rs:1-11` |
| H5 | Quad-mask variant (LOD cross-fade, entity alpha fade) | Never created before its first draw each session unless `JAXE_QUAD_PREWARM=1` | `make.rs:1610-1618`, `1674-1691`; `pipeline.rs:737-746` |
| H6 | Background queue still busy during play | Cold cache after a hold release, idle prewarm, or new creations; the title thread competes for the same driver gate | `compile.rs:51-112` |
| H7 | Commit headroom fell below 4 GiB once | Retention of drawn, hot and quad pipelines is paused for the rest of the session | `make.rs:117-139` |
| H8 | Cache invalid after a Jaxe, driver, GPU or shader-option change | Everything retranslates or recompiles; the hold releases at 120 s and work continues in play | question 2 |
| H9 | Pipeline first created by the title during play | Queued to a worker at creation; hitches only if the draw arrives first | `make.rs:1496-1515` |

**Project's own size-of-problem figures.** "One run: 1,050 first uses in 19 minutes of driving, 809 made by title threads" (`make.rs:9-10`, a historical run that predates the keep-drawn default). Graphics pipelines "took a driver at most 2.1 s in those runs (90% under 0.45 s); compute pipelines up to 14 s (90% under 2.6 s)" (`make.rs:1270-1271`). A compute pipeline with no blob, left to its first dispatch, was compiled by the title's thread in play: "5-20 s freezes (RX 6900 XT, RX 9070 XT on 2026.12.10.2)" (`make.rs:1457-1459`) and "2-5 s synchronous freezes" for `CS_RaytracingResolve` permutations (`make.rs:239-241`).

### Inferences

- Because the frame blocks for the whole build, the 1% and 0.1% lows are set by how many builds happen in play and how long each takes, not by scheduling. The two levers are (a) make the pipeline before the draw and (b) shorten the title-thread build.
- H5 is likely the largest recurring source in warm sessions. Drawn pipelines are kept resident across sessions, but their quad-mask variants are rebuilt on the title thread every session. One run counted 382 of 451 variant-carrying pipelines drawing to the six-target sets (`make.rs:1530-1532`), so a session plausibly sees a few hundred such builds. Not measured here.
- H3 and H2 produce the longest single stalls (seconds), concentrated on PCs under the memory floors in question 5.

### Gaps

- No current measurement of how many title-thread builds a warm session has, or their duration split (translation lookup, root signature, blob read, driver). The `MADE_HERE` counter and the `long wait` log lines exist; nobody's log was available here.
- Whether a warm AMD blob load is typically 1 ms or 20 ms is unknown. The only hint is the code's own threshold: a mean of 20 ms or more over the first 256 compute loads is treated as a cold driver cache (`blobs.rs:577-614`).
- `pipeline/make.rs:2848-3729` (leave-out lists, reticle relay, tests) was outlined, not read line by line.

## 2. What is cached on disk, how is it keyed and invalidated, and what does precompilation miss?

### Takeaway

Three things are cached: translated DXIL, one driver blob per pipeline (`GetCachedBlob`), and lists of what the title created and used. There is no `ID3D12PipelineLibrary`, no whole-PSO store and no shader-cache-session API. On AMD the per-pipeline blob is only a key into the driver's own cache, so Jaxe's disk cache cannot guarantee a fast load. Precompilation covers what earlier runs on this PC recorded, minus never-used compute pipelines (under lazy compute), all quad-mask variants and all wireframe variants.

### Cited Findings

**Translation cache** (`crates/jaxe-gpu/src/shader_cache.rs`, `shader_cache/packed.rs`).
- Content-addressed loose files plus one memory-mapped pack, `translations-v1.pack`, with an in-memory index (`packed.rs`). The pack fills as shaders are read; `jaxe pack-shaders` rebuilds it (`apps/jaxe/src/main.rs:349-356`).
- Key (`shader_cache.rs:156-245`, `347-427`): BLAKE3 over every translator source file (`crates/jaxe-shader/src/lib.rs:53-130`), host limits and flags (wave width, AMD vendor and generation flags, heap limits), every switch in `jaxe_shader::SWITCHES` (`lib.rs:134-162`, includes `JAXE_SHADER_OPT`), a per-program rules digest (`crates/jaxe-shader/src/emit/by_hash.rs:788-830`) and the original container.
- Invalidation: any edit to a keyed translator source, a different GPU vendor or generation, or a changed keyed switch misses every entry. `key_sources` pins the upstream text of files whose edits do not change output, to avoid this (`lib.rs:41-52`). `JAXE_SHADER_MIGRATE` (default on) tries two legacy identities (`docs/shader-cache-and-frame-analysis.md`).
- Entries are sealed with a keyed BLAKE3 digest that is verified on every load.

**Driver blobs** (`pipeline/blobs.rs`).
- One file per pipeline, `blobs/<2 hex>/<rest>`, written by a dedicated thread with temp-and-rename (`blobs.rs:1-60`).
- Name (`blobs.rs:425-436`): BLAKE3 over kind, serialized root signature, the full translated DXIL of each stage and the state string. A changed translation therefore gets a new name automatically.
- Driver or adapter change: the host refuses the blob, Jaxe recompiles and replaces the entry (`blobs.rs:671-794`).
- AMD: "`GetCachedBlob()` stores only a ~954-byte key into `DxcCache`, so a cached blob on disk does not guarantee compiled machine code is present" (`make.rs:237-239`).
- Cold-driver detection (`blobs.rs:577-614`): the first 256 compute loads from blob are timed; a mean of 20 ms or more marks the driver cache cold. Then, with `JAXE_PRELOAD_COLD` at its default `drawn`, graphics pipelines drawn in earlier runs are recompiled at startup and released (`make.rs:181-227`). Compute pipelines are excluded from this (`make.rs:209`, `!compute`).
- Under vkd3d-proton the folder is per host and `VKD3D_CONFIG=pipeline_library_app_cache` is set (`blobs.rs`, `prepare_host`, line 185 onward).

**Lists** (`pipeline/created.rs`, `warm.rs`, `wait_rank.rs`, `opening.rs`): every creation (`created-pipelines.bin`, `created-shaders.bin`), used, drawn, hot and quad keys, a warm order of up to 2,048 keys, the top 128 foreground waits, the compute keys dispatched in the first 600 presented frames after world entry, and compute keys that once waited 50 ms or more.

**Tried and rejected: the host pipeline library.** It "was written whole at every save: 5.35 GB with the pipelines of earlier translations in it, over 79 s under Proton" (`blobs.rs:9-13`), so per-pipeline files replaced it.

**Tried and rejected: keeping every PSO alive.** "Kept alive, each of the 95,000 held its own cache of the driver's code ... 11.7 GB resident" (`make.rs:20-23`).

**Tried and rejected: loading every blob at each start.** "102,687 in 43 to 47 s of the menu's hold (two runs: 17 GB of blobs read)" (`make.rs:553-555`); now a pipeline whose blob is on disk is passed over (`blobs.rs:471-499`).

**Precompilation.**
- In Play, a background thread queues every recorded creation (`listed()`, `make.rs:1578-1728`), ordered by earlier use, the warm manifest and earlier foreground waits (`make.rs:1599-1602`).
- Offline, `jaxe precompile` (`apps/jaxe/src/main.rs:357-377`; `make.rs:2008-2061`) runs the same `listed()` with the same queue filter. The launcher's "Compile Shaders" tool starts it with the same environment as Play (`release/jaxe.ps1:7222-7247`).
- The launcher offers a compile only when `JAXE_SHADER_OPT` changed since the last Play (`release/jaxe.ps1:13030-13038`). It does not look at the Jaxe version or the driver version there, although it already collects the driver version (`release/jaxe.ps1:371`).
- A shipped `cache-pack\` of translations and pipeline lists is merged once per version if the release contains one (`release/jaxe.ps1:458-461`, `500-506`).

**What precompilation misses.**
1. Pipelines this PC has never recorded. The title makes "some 60,000 in its first seconds" and more after Start, and "tens more in minutes of play" (`created.rs:6-10`).
2. Never-used compute pipelines when lazy compute is on, in Play and offline alike (`make.rs:1447-1450`; the offline path sets no override).
3. Quad-mask variants, unless `JAXE_QUAD_PREWARM=1` (`make.rs:1610-1618`).
4. Wireframe inspection variants, which are never cached (`host.rs:1264-1266`).
5. On AMD, the driver's compiled code itself, which lives in `DxcCache` outside Jaxe's control.
6. Residency. Precompilation leaves blobs; in Play an undrawn graphics pipeline is still released after making (`make.rs:643-647`).

**Orphaned data.** `crates/jaxe-game/src/early_pipelines/b99f876b74d4a77f.txt` lists 1,970 keys that two cold runs both asked for early. No Rust source in the fork, in `origin/main` or in `origin/linux` refers to `early_pipelines`.

**One published A/B.** `docs/rendering-cache-ab.md`: one untrimmed pair on a Ryzen 9 9900X and RX 9070 XT at 1440p with 24 workers. Shader hold about 64 s versus 60 s, p99 27.0 ms in both arms, longest frame 57.9 versus 49.1 ms. The doc itself says one pair does not establish a repeatable gain.

### Inferences

- After a Jaxe update that edits a keyed translator file, a driver update, or a GPU swap, the next Play starts cold and nothing tells the player. Releases are frequent (three version commits dated 2026-12-19 in `git log`), so cold sessions are probably common.
- Because the blob name needs the translated DXIL, every scheduled pipeline's shaders are loaded from the translation cache at every start, even when the pipeline is then passed over. This costs startup CPU, not play-time tails.
- A cold `DxcCache` with a warm Jaxe cache is the worst-detected case: only drawn graphics pipelines are re-warmed, compute is not, and the judgment comes from a single startup sample.

### Gaps

- Whether this fork's releases ship a `cache-pack\`, and for which GPU configurations its keys match.
- Size limit, eviction policy and reset triggers of AMD's `DxcCache`. No external source was consulted.
- `pipeline/offline.rs`, `estimate.rs`, `samplers.rs`, `blobs/repair.rs` and `tools/test_pipeline_repair.ps1` were not read. `tools/test_precompile_cache.py` was only skimmed (it checks that `precompile` produces a readable pack).
- `origin/linux` was not inspected beyond one `git grep`.

## 3. How many threads compile, at what priority, and is the driver ever called on a title thread?

### Takeaway

Yes: with defaults the title thread calls `CreateGraphicsPipelineState` and `CreateComputePipelineState` itself whenever a draw asks for a pipeline no worker has started. Background workers run below normal priority, eight at most on AMD Auto. A single gate limits driver calls to eight on AMD, fewer when memory is short, and the title thread queues in that gate with no priority over the workers.

### Cited Findings

- **Worker count** (`make.rs:2603-2631`): up to 12 logical processors, half of them clamped to 2..6; above that, three quarters clamped to 2..24. `JAXE_PRELOAD_THREADS` or `JAXE_PRELOAD_CPU` accept `low`, `medium`, `high`, `max` or a number up to 32. On AMD, Auto is capped at 8. `docs/shader-workers.md` gives the same figures for a 24-thread Radeon PC: Auto 8, Max 24, Fewer 12, Few 6.
- **Launcher overrides** (`release/jaxe.ps1:1409`, `1421-1455`, `1912-1916`): per-CPU profiles, for example a third of the threads on small SMT Ryzens.
- **Priority** (`make.rs:2644-2695`): workers run at `THREAD_PRIORITY_BELOW_NORMAL`. A worker making a pipeline a title thread waits for is raised to the level of `JAXE_WAIT_BOOST`, default normal; `above` and `highest` are opt-in (`crates/jaxe-gpu/src/perf_flags.rs:161-171`).
- **Reserved workers** (`make.rs:2556-2558`): with four or more workers, the last quarter parks while a title thread is inside `ready()`.
- **Driver gate** (`pipeline/compile.rs`): ceiling 8 on AMD, 32 otherwise (`compile.rs:8-9`, `105-112`). The live limit is `((available memory - 2 GiB) / 512 MiB)` clamped to 1..ceiling, resampled every 250 ms (`compile.rs:14-18`, `58-76`). A released permit wakes one arbitrary waiter (`compile.rs:91-97`). The gate is taken for root-signature creation (`host.rs:1686`), blob loads (`blobs.rs:692`) and fresh compiles (`blobs.rs:747`), by workers and title threads alike.
- **Translation gate**: separate, ceiling 32 (`compile.rs:116-123`).
- **Queue order** (`make.rs:2319-2488`): requested, then shader pre-translation, then compute, then graphics, then compute warm-up. Graphics picks scan 256 entries to avoid two workers first-compiling the same shader, with a noted "-14 %" of pipeline CPU on a cold world load (`make.rs:2360`, `2460`).
- **Concurrency cost, project's measurement on a 32-thread PC** (`make.rs:2595-2602`): 176 slow compute pipelines took 344 s of compile time one or two at a time, 427 s with eight in flight (1.24 times each) and 710 s with 24 (2.06 times each). "Offline, 32 threads made the 83,579 listed pipelines anew in 253 s."
- **Idle prewarm** (`make.rs:1730-1813`): once the queue is empty and memory allows, at most two at a time and 64 per session of the previously used, non-resident pipelines are made resident. `JAXE_IDLE_PREWARM=0` disables it.
- **Watchdog**: a feeder thread keeps the title's heartbeat alive during waits (`make.rs:1190`).

### Inferences

- Title threads can be starved by the gate, not by CPU priority. If all permits are held by workers in multi-second compiles, a title thread that needs one for its own build waits for the next release and then competes with the waiting workers. With under about 2.5 GiB available the limit is 1 and every title-thread build queues behind any worker call. This matters when background work continues in play (H6).
- Workers can be starved by title threads on CPUs that are saturated in play, since they sit below normal. That slows background preparation but does not stall a frame, and priority inheritance covers the case where a frame is waiting.
- The eight-call AMD cap is a stability choice (`release/AMD-lighting.md:11` calls it "the driver's conservative automatic shader worker limit"), since the project's own figures show more throughput at 24.

### Gaps

- Whether the AMD driver compiles on the calling thread only, as the comment at `make.rs:2592-2593` states for "the driver's compiler", or also on driver-owned threads with their own priority.
- Time title threads actually spend waiting in the gate. There is no counter for it.

## 4. What does shader translation cost per shader, and what is repeated that could be cached?

### Takeaway

The code gives no per-shader translation time. There is no runtime validation or signing step to remove: translated shaders carry a container hash Jaxe computes itself. What is repeated on every run, even on a cache hit, is the decoding of the console program: two zlib inflates, three full instruction decodes and three hashes of the container per shader, plus a DXIL copy-and-hash and a root-signature creation per pipeline.

### Cited Findings

- **Pipeline of one translation** (`crates/jaxe-shader/src/emit/mod.rs:996-1135`): parse container, extract the native GFX10 program (`native_programs`), build spills, substitute host ray queries for listed BVH walks, lift and lower to DXIL bitcode with the optimisation passes, retry in wave32 if needed.
- **No runtime validator**: `emit/validator.rs` is "for the offline batch. Translated shaders do not need it: they carry the container hash we compute". The offline batch tool is `apps/jaxe/src/translate.rs` (validator optional, `translate.rs:188-190`). `apps/jaxe/src/shader.rs` is a survey tool only.
- **Translated once per run per container**: shaders are shared by BLAKE3 of the container and hold the result in a `OnceLock` (`pipeline.rs:126-155`, `196-358`).
- **Repeated on every cache hit**:
  - `translate()` parses the container and runs `native_programs`, which inflates the zlib stream, before asking the cache (`pipeline.rs:515-536`; `crates/jaxe-shader/src/native.rs:462-502`).
  - The cache lookup computes `rules_for`, which parses the container again, hashes it, and inflates the program a second time (`by_hash.rs:749-752`, `788-799`).
  - The cache key concatenates and hashes the whole container again (`shader_cache.rs:347-427`).
  - `native_half()` calls three helpers that each run `gfx10::decode` over the program (`pipeline.rs:539-571`, `605-661`).
  - The entry's seal is verified and the DXIL copied out (`shader_cache.rs`, `cached` and `decode`).
- **Repeated on every pipeline build**, before the on-disk pass-over check: `CreateRootSignature` (`host.rs:1640-1689`, no cache by serialized blob) and a full copy plus hash of each stage's DXIL for the blob name (`host.rs:1620-1627`, `blobs.rs:425-436`).
- **Where it runs**: scheduled pipelines get their shaders translated ahead on workers (`make.rs:1694-1699`, `2715-2725`). That lane loads only the plain translation, not the quad-mask one. Shaders of unscheduled pipelines (lazy compute) and quad-mask pixel shaders are loaded on whichever thread first asks, which is the title thread at first use.
- **Aggregate figures only**: `TRANSLATION_NS` counters and the `host pipelines: all made` log line. The shader corpus is 25,692 DXIL files (`docs/rendering-cache-ab.md:40`).

### Inferences

- The repeated work mostly lengthens the startup hold and the load on workers. It reaches a frame only in the title-thread cases: lazy compute first dispatch (H3) and quad-mask first draw (H5).
- A persisted side record per shader (native half, rules digest) and a per-pipeline memo from pipeline key to blob name would remove most of it without changing any translation.

### Gaps

- Per-shader translation time and its distribution. `crates/jaxe-shader/src/emit/lower.rs` and `emit/bitcode/opt.rs` were not profiled or read for cost; another agent reviews shader quality.
- `emit/container.rs` (the hash) and `io.rs` were not read.
- Cost of `differs_by_diagnostics` per lookup.

## 5. Do ray tracing or compute pipelines take a different, slower path?

### Takeaway

Ray tracing has no pipeline type of its own here. It runs as compute (and pixel) shaders with inline ray queries, so it takes the compute path. That path is the slowest to compile, is the only one that can be skipped entirely at preload, and holds the worst freezes the code documents.

### Cited Findings

- No `CreateStateObject`, `ID3D12StateObject` or pipeline-library call exists anywhere in `crates/` or `apps/` (grep; two comment hits in `blobs.rs` only). Console BVH walks are replaced by host ray queries at translation (`emit/mod.rs`, `sites::substituted`).
- Compute compiles are the slowest: up to 14 s, 90% under 2.6 s, against 2.1 s and 0.45 s for graphics (`make.rs:1270-1271`).
- Compute pipelines that were used before are kept resident because they are "slowest to make again from a blob" (`make.rs:1-30`, `570-571`).
- **Lazy compute** (`JAXE_LAZY_COMPUTE`, engine default on, `opening.rs:22-24`): a compute pipeline no earlier run dispatched is not queued (`make.rs:1447-1450`). Once an opening is recorded, used compute pipelines outside the opening and slow sets are made for their blob only (`make.rs:1455-1467`).
- **Launcher**: sets `JAXE_LAZY_COMPUTE=0` on PCs with 23 GB RAM or more (`release/jaxe.ps1:1814-1815`), with the comment that players' 2-10 s freezes went away with it and that it costs RAM. A troubleshooting preset offers the same to 16 GB PCs (`release/jaxe.ps1:12184`).
- **Warm compute** (`JAXE_WARM_COMPUTE`, `make.rs:228-288`): compiles deferred compute pipelines into the driver cache at startup and releases them. Default on only for AMD, not Wine, lazy compute off, VRAM of 15 GiB or more and RAM of 23 GiB or more. The stated reason: the "448+ `CS_RaytracingResolve` permutations triggered by Reflections Ultra / new scenes" otherwise cause "2-5 s synchronous freezes on title threads when first dispatched".
- **`JAXE_COMPUTE_ALL=1`** (`make.rs:1472-1478`): opt-in, makes every listed compute pipeline ahead.
- **Upstream** (`origin/main`): adds a path only for legacy Polaris cards that matches `CS_RaytracingResolve_<8hex>_Wrapped` and prepares those blobs on a worker, with the comment "Material permutations vary between flights through the same world ... a first-use driver compile can block the title for seconds per material." The default RX 6000 and newer policy is unchanged.
- Replacement shaders from `shaders/replace` are swapped in at translation (`pipeline.rs:196-358`, `crates/jaxe-gpu/src/shader_replace.rs:1600`) and then follow the normal pipeline path; their bytes are part of the blob name.
- Mesh pipelines use a separate stream-based creation call. The only special rule is an opt-in NVIDIA low-commit guard (`make.rs:581-594`).

### Inferences

- The configurations still exposed to multi-second ray-tracing freezes by default are: any PC under 23 GB RAM (lazy compute stays on, nothing warms never-used compute, and "Compile Shaders" skips them too), and AMD cards under 15 GiB VRAM even with enough RAM (compute is compiled once for its blob, but nothing refreshes the driver cache if it later goes cold).
- New resolve permutations keep appearing as play reaches new materials, so this does not fully heal with playtime.

### Gaps

- How many never-used compute pipelines a typical cache holds, and how long compiling all of them takes on an 8-thread CPU with the eight-call cap.
- Why the warm-compute default needs the VRAM floor when the PSOs are released immediately. The comment gives no measurement.
- The handwritten replacement shaders' compile cost was not examined.

## 6. Which switches already exist and what are their defaults?

### Takeaway

Almost every mechanism has a switch. The defaults favour correctness and memory safety: block instead of drop, lazy compute, no quad prewarm, eight AMD compiles. Three defaults look worth re-testing for tails: `JAXE_INSPECT_WIRE` (on), `JAXE_QUAD_PREWARM` (off, with no in-between), and the memory floors on `JAXE_WARM_COMPUTE`.

### Cited Findings

| Switch | Default | Effect | Source |
|---|---|---|---|
| `JAXE_PRELOAD` | on | Make recorded pipelines ahead; `0` makes each at first draw | `make.rs:1536-1549` |
| `JAXE_HOLD_MAX_S` | 120 | Cap on each startup hold | `make.rs:1892-1898` |
| `JAXE_STRICT_SHADERS` | off | Hold until the queue drains | `make.rs:1868-1875` |
| `JAXE_PRELOAD_THREADS`, `JAXE_PRELOAD_CPU` | Auto (8 on AMD) | Worker count | `make.rs:2603-2631` |
| `JAXE_KEEP_DRAWN_PIPELINES` | on | Keep graphics pipelines drawn in earlier runs resident | `make.rs:150-172` |
| `JAXE_PRELOAD_RESIDENT`, `JAXE_PRELOAD_HOT_MAX` | on, 4096 | Keep the hottest pipelines resident | `make.rs:313-330` |
| `JAXE_PRELOAD_COLD` | `drawn` | When the driver cache looks cold, recompile drawn graphics pipelines; `all`, `off` | `make.rs:181-227` |
| `JAXE_LAZY_COMPUTE` | on in engine; launcher sets `0` at 23 GB RAM or more | Skip never-used compute at preload | `opening.rs:22-24`; `release/jaxe.ps1:1815` |
| `JAXE_WARM_COMPUTE` | on only for AMD, 15 GiB VRAM, 23 GiB RAM, lazy off | Warm deferred compute into the driver cache and release | `make.rs:245-288` |
| `JAXE_COMPUTE_ALL` | off | Make every listed compute pipeline | `make.rs:1472-1478` |
| `JAXE_QUAD_PREWARM` | off | Make every quad-mask variant ahead | `make.rs:1552-1576` |
| `JAXE_IDLE_PREWARM` | on | Idle materialisation, 64 per session | `make.rs:1712`, `1730-1813` |
| `JAXE_WARM_MANIFEST` | on | Order hints from the hot list | `warm.rs:60` |
| `JAXE_PREWARM_WAITS` | on | Order by earlier foreground waits | `wait_rank.rs:13` |
| `JAXE_PIPELINE_INHERIT` | on | Waiter lends its priority to the worker | `inherit.rs:18` |
| `JAXE_WAIT_BOOST` | normal | Level a waited-for worker is raised to | `perf_flags.rs:161-171` |
| `JAXE_PIPELINE_SMOOTH`, `JAXE_PIPELINE_WAIT_MS`, `JAXE_PIPELINE_DROP_MS` | off | Wait a budget, then drop the draw | `make.rs:886-947`; `release/jaxe.ps1:1849` |
| `JAXE_INSPECT_WIRE` | on | Build a wireframe twin of eligible graphics pipelines for the F10 tool | `host.rs:1264-1280`; `crates/jaxe-gpu/src/frame_work.rs:77-80`; `crates/jaxe-core/src/config.rs:107-112` |
| `JAXE_COMPILER_GUARD` | on for AMD | Catch driver compiler faults | `blobs.rs:671-794` |
| `JAXE_NVIDIA_MESH_GUARD` | off | Defer mesh builds under low commit | `make.rs:100-114` |
| `JAXE_PACKED_SHADERS`, `JAXE_SHADER_MIGRATE` | on | Translation pack; legacy key migration | `docs/shader-cache-and-frame-analysis.md` |
| `JAXE_SHADER_OPT` | per GPU generation | Translator optimisation mask; part of the cache key | `release/jaxe.ps1:1865-1871` |
| `JAXE_BENCH_ON_DEMAND` | off | Benchmark mode that queues only pipelines that ran before | `make.rs:1496-1507` |
| `JAXE_SKIP_PIPELINES` | unset | Manual skip list (diagnostic) | `pipeline.rs` |

**The wireframe twin in detail.** `docs/frame-work.md:35` describes it: "Prepare inspection variants for eligible depth-tested triangle pipelines. Can increase compilation time and memory. Only the F10 action changes the displayed image." The code creates it with `CachedPSO` cleared, on the building thread, right after the real pipeline (`host.rs:1264-1280`). That call does not go through `blobs::pipeline`, so it takes no driver-gate permit and is not inside the compiler fault guard. The launcher never sets the switch. It is skipped when the real pipeline was passed over (`host.rs:1228-1232`), so it runs on real builds only: first draws on the title thread and cold compiles on workers.

**The commit guard.** When Windows commit headroom is under 4 GiB at a check, retention of drawn, hot and quad pipelines is paused and never resumes in that session (`make.rs:117-139`: the function returns early once the flag is set).

### Inferences

- The wireframe twin adds a second driver call to every eligible title-thread first draw and keeps a second PSO alive per resident pipeline, for a tool most sessions never open.
- The quad-mask data needed for a middle setting already exists: a variant's own key is written to the used, drawn and hot lists when it is first asked for (`make.rs:831-845`).

### Gaps

- `docs/runtime-switches.md` is an index of switch to source file without defaults, so defaults above come from the code.
- Whether mesh pipelines can reach the wireframe branch was inferred from the code layout (the branch edits the graphics description), not proven.

## 7. Which changes would remove or shrink the hitches?

### Takeaway

The highest-value changes move work off the title thread without touching the picture: compile never-used compute (ray-tracing resolve) pipelines in the background on every AMD configuration, premake the quad-mask variants earlier sessions drew, stop building the wireframe twin eagerly, and give title threads priority in the driver gate. Four of the top candidates can be tested today with existing switches, before any code is written.

### Cited Findings

Prior art per candidate is cited inside each card below. Labels: **new**, **already default**, **opt-in switch**, **tried and rejected**.

Already default, so not proposed again: keep drawn pipelines resident; hot resident preload; warm manifest and wait-rank ordering; idle prewarm; priority inheritance; reserved workers; shader pre-translation lane; translation pack; blob pass-over; cold-driver re-warm of drawn graphics; opening and slow compute recording; AMD compiler guard (all cited in questions 1 to 6).

Tried and rejected, so not proposed: a host pipeline library as the store (`blobs.rs:9-13`); keeping all PSOs alive (`make.rs:20-23`); loading every blob each start (`make.rs:553-555`); dropping draws by default (`make.rs:948-955`); prewarming every quad variant (`make.rs:1555-1560`, "11,217 of the 88,546" never drawn).

### Inferences

Test wording below follows `.agents/skills/jaxe-performance/references/protocol.md`: ABBA blocks (A1 B1 B2 A2, A3 B3 B4 A4), `JAXE_DRIVE_BENCH=1`, `JAXE_PERF_LOG=1`, and the pipeline/cache evidence rows (cold prepare, warm restart, obsolete cache, replacement and fallback, plus draws, pipeline activity, visuals and motion). Pipeline hitches are a first-lap effect, so the "warm restart" row has to score the first lap after world entry; the usual unscored warm-up would hide them. Each cold or never-used test needs the same private cache seed restored before every block, because a run changes the lists.

**C1. Compile never-used compute pipelines off the title thread on every AMD configuration**
- Mechanism: three parts. (a) `jaxe precompile` ignores the lazy filter and makes every listed compute pipeline; it releases each one, so it holds no memory. (b) In Play, warm-and-release deferred compute on a low-priority lane after world entry, once per driver version and translation identity (a stamp file), instead of at every start and only on large PCs. (c) When one `CS_RaytracingResolve_*` permutation is first dispatched, queue its unseen siblings to workers.
- Location: `make.rs:1447-1450` (filter), `245-288` (floors), `572-578` (`for_driver`), `2008-2061` (precompile); `release/jaxe.ps1:1815`.
- Prior art: opt-in switches `JAXE_WARM_COMPUTE=1`, `JAXE_LAZY_COMPUTE=0`, `JAXE_COMPUTE_ALL=1`; default only on large AMD PCs; upstream does (c) for Polaris only. Parts (a), the stamp in (b) and the widened default are new.
- Expected tail effect: removes the multi-second first-dispatch freezes (H2, H3) on PCs under 23 GB RAM or under 15 GiB VRAM. Confidence: medium-high that the freezes exist there (project's comments), medium that warming removes them (depends on `DxcCache` keeping the code).
- Quality: none. Risk: longer first load or background CPU; memory during compiles (the gate already budgets 512 MiB per job). Effort: M.
- Smallest test, no code: AMD PC with 16 GB RAM or a card under 15 GiB, Reflections Ultra, warm cache restored from one seed per block, variable `JAXE_WARM_COMPUTE` 0 against 1. Route through areas not in the seed's used list. Compare freezes of 500 ms or more, `long wait on a title thread` lines for compute keys, hold seconds, peak commit and VRAM.

**C2. Premake the quad-mask variants that earlier runs drew**
- Mechanism: in `listed()`, create and queue the variant for each listed pipeline whose variant key is in the drawn list, and keep it resident like its base. A third setting between off and `JAXE_QUAD_PREWARM=1`.
- Location: `make.rs:1610-1618`, `1636-1640`, `1682-1691`; data from `make.rs:831-845` and `created.rs:214-256`.
- Prior art: new. Prewarming all variants is tried and rejected as a default (`make.rs:1555-1560`).
- Expected tail effect: removes a few hundred title-thread builds per session during LOD cross-fades and entity fades (H5), which should lift 0.1% lows while driving. Confidence: medium on mechanism, low on magnitude.
- Quality: none; the same variants are drawn, earlier. Risk: more resident PSOs (bounded by what was drawn; subject to the commit guard) and a slightly longer hold. Effort: S-M.
- Smallest test, no code: upper bound with `JAXE_QUAD_PREWARM` 0 against 1, warm restart, first lap scored. Count `quad mask variant: made` lines on title threads, hitches of 50 and 100 ms, p99.9, hold seconds and resident memory. If the upper bound shows nothing, drop C2.

**C3. Build the wireframe twin only when the F10 tool is used**
- Mechanism: create the wireframe PSO lazily when wireframe mode is switched on (or for draws made while it is on), not with every pipeline.
- Location: `host.rs:1264-1280`; consumer `draw.rs:4441`; switch `frame_work.rs:77-80`.
- Prior art: opt-in to disable (`JAXE_INSPECT_WIRE=0`); default on. `docs/frame-work.md:35` already warns of compile time and memory.
- Expected tail effect: shortens every eligible title-thread first draw by one driver call, shortens cold compiles, and frees one PSO per resident eligible pipeline. Also removes driver calls that bypass the AMD call limit and the fault guard. Confidence: high that the extra call exists, low on its duration.
- Quality: none; the picture changes only under F10. Risk: a first F10 press becomes slow. Effort: S.
- Smallest test, no code: `JAXE_INSPECT_WIRE` 1 against 0. Cold prepare wall time from a fresh seed; warm restart first lap for title-thread build time and hitches; resident commit. Check F10 wireframe still works in the "on" arm.

**C4. Give title threads priority in the driver gate**
- Mechanism: a foreground lane. A title-thread build either bypasses the limit (bounded by the number of title threads) or takes the next free permit ahead of waiting workers, and the limit never drops below one background plus one foreground.
- Location: `compile.rs:51-97`; callers `host.rs:1686`, `blobs.rs:692`, `747`.
- Prior art: new. Reserved workers (`make.rs:2556-2558`) park threads but do not free permits already held.
- Expected tail effect: removes gate waiting from title-thread builds when background compiles run in play (H6): cold-cache sessions, and low-memory PCs where the limit is 1. Confidence: medium on mechanism, low on how often it bites.
- Quality: none. Risk: one more concurrent AMD driver call than the cap that was chosen for stability. Effort: S.
- Smallest test: first add a counter for time title threads wait in `Gate::enter` (instrumentation only) and read it in one cold-cache play session. If it is near zero, drop C4. Otherwise ABBA on an obsolete-cache seed.

**C5. Do not let Play start on a cold cache unnoticed**
- Mechanism: the launcher offers "Compile Shaders" (or runs it) when the engine's translator identity or the GPU driver version differs from the last compiled one, not only when `JAXE_SHADER_OPT` changes. Optionally hold strictly on the first Play after such a change.
- Location: `release/jaxe.ps1:13030-13038` (offer), `371` (driver version), `7203-7262` (compile); `make.rs:1868-1875` (strict).
- Prior art: partial. The offer exists for one trigger; `JAXE_STRICT_SHADERS=1` is an opt-in switch.
- Expected tail effect: removes compile-in-play sessions after updates (H8). Large in those sessions, zero in steady state. Confidence: medium-high.
- Quality: none. Risk: longer wait before the first Play after an update. Effort: S.
- Smallest test: "obsolete cache" row. One seed made by an older translator identity; compare hitches per minute in the first ten minutes with and without a compile first.

**C6. Make the commit-headroom guard recoverable and visible**
- Mechanism: re-check headroom with hysteresis instead of latching for the session, and surface the warning in the launcher's last-session card.
- Location: `make.rs:117-139`, `560-571`.
- Prior art: new. The latch itself is default behaviour.
- Expected tail effect: on PCs that dip under 4 GiB of commit headroom once (H7), restores resident drawn pipelines and so avoids a first-draw build per pipeline. Confidence: low; how often the latch trips is unknown.
- Quality: none. Risk: memory pressure if retention resumes too eagerly. Effort: S-M.
- Smallest test: search existing 16 GB session logs for `Windows commit headroom fell below 4 GiB`. If it never appears, drop C6.

**C7. Detect a cold driver cache per load, and include compute**
- Mechanism: when a title-thread load from blob takes far longer than a warm load, mark the driver cache cold then and start the background re-warm, for compute as well as graphics.
- Location: `blobs.rs:577-614`; `make.rs:203-225`.
- Prior art: extends a default (`JAXE_PRELOAD_COLD=drawn`); `all` is an opt-in switch; compute is excluded today.
- Expected tail effect: after a driver cache reset or partial eviction, limits the damage to the first slow load instead of every pipeline (H2). Confidence: low-medium.
- Quality: none. Risk: needless recompiles on a slow disk. Effort: M.
- Smallest test: reset the AMD driver shader cache, keep Jaxe's cache, warm restart; variable `JAXE_PRELOAD_COLD` `drawn` against `all`; count title-thread waits in the first lap.

**C8. Trim the title-thread build**
- Mechanism: cache root signatures by serialized blob; keep a digest of each translated shader so blob naming does not copy and hash the DXIL per pipeline; on AMD, where blobs are about 1 KB, hold them in memory or one packed file so no file read happens inside a frame.
- Location: `host.rs:1640-1689`, `1620-1627`; `blobs.rs:425-436`, `512-545`.
- Prior art: new.
- Expected tail effect: shortens every remaining title-thread build by its non-driver share. Confidence: low; that share is unmeasured.
- Quality: none. Risk: low. Effort: M.
- Smallest test: per-phase timers in the build (instrumentation only); if the non-driver share is under about a tenth, drop C8.

**C9. Speculative family warm and an adaptive idle budget**
- Mechanism: when a pipeline is first drawn, queue unseen pipelines that share its shaders; let the idle prewarm budget follow memory headroom instead of a fixed 64.
- Location: `make.rs:1730-1813`.
- Prior art: extends a default (`JAXE_IDLE_PREWARM`).
- Expected tail effect: fewer first-draw builds for new content (H1, H4). Confidence: low.
- Quality: none. Risk: memory and background CPU. Effort: M.
- Smallest test: ABBA warm restart on a route with unseen content from a fixed seed; count title-thread builds.

**C10. Stop redoing per-shader and per-pipeline work on cache hits**
- Mechanism: store the native half and rules digest in a side record per shader, and a memo from pipeline key to blob name, so warm starts skip inflates, decodes, hashes and root-signature creation for passed-over pipelines.
- Location: `pipeline.rs:515-571`, `605-661`; `by_hash.rs:788-799`; `host.rs:936-937`.
- Prior art: new.
- Expected tail effect: mainly a shorter hold; a small cut to H3 and H5 builds. Confidence: medium for startup, low for tails.
- Quality: none. Risk: a stale side record; it must be a sidecar so existing translations stay valid. Effort: M.
- Smallest test: warm restart hold seconds and worker CPU, same seed, ABBA.

**C11. Use the shipped early-pipeline list on a first run**
- Mechanism: on an empty cache, move the 1,970 listed keys to the front of the queue as the title creates them.
- Location: `crates/jaxe-game/src/early_pipelines/b99f876b74d4a77f.txt`; `make.rs:1496-1515`.
- Prior art: data exists, no consumer.
- Expected tail effect: fewer hitches in the first minutes of a first-ever run only. Confidence: low.
- Quality: none. Effort: S-M.
- Smallest test: "cold prepare" row from an empty cache, hitches in the first five minutes.

**C12. Title-thread locks at creation and first ask**
- Mechanism: avoid the global mutex and container clone in `created::note`, and the global maps in `shared` and `shader`, on title threads.
- Location: `created.rs:195-211`; `make.rs:1429-1436`; `pipeline.rs:126-155`.
- Prior art: commit `b374187` already took recording threads off shared counters.
- Expected tail effect: small. Confidence: low.
- Quality: none. Effort: S.
- Smallest test: lock-wait counters during world entry.

**Excluded: quality trade-off**
- `JAXE_PIPELINE_SMOOTH=1`, `JAXE_PIPELINE_WAIT_MS`, `JAXE_PIPELINE_DROP_MS` (launcher "Compile: Smooth"): drop the draw until the pipeline exists, which is visible pop-in (`make.rs:904-905`).
- `JAXE_PRELOAD=0` combined with Smooth: same loss, more often.
- Drawing a fading object with its base pipeline while the quad-mask variant compiles: the object pops instead of cross-fading.
- A generic placeholder or simplified shader while the real one compiles: wrong shading for those frames.
- `JAXE_SKIP_PIPELINES` or leave-out lists to avoid slow pipelines: removes draws.
- Lowering Reflections below Ultra to avoid the resolve permutations: lowers ray-tracing quality.
- Skipping draws judged "invisible": allowed in principle, but nothing in this audit can show which draws are invisible.

### Gaps

- All rankings rest on mechanism, not measurement. C2, C4, C6 and C8 each have a cheap check listed that could remove them from the list.
- No external sources were consulted (AMD driver cache behaviour, other ports' approaches). The audit was static and local.
- Interaction between candidates is untested: C1 and C2 both add startup work and resident memory on the PCs with the least of it.

### Candidates

Ranked by expected effect on frame-time tails. All effects are hypotheses.

| Rank | Candidate | Prior art | Hitch addressed | Expected tail effect | Confidence | Quality impact | Risk | Effort | Testable today |
|---|---|---|---|---|---|---|---|---|---|
| 1 | C1 Compile never-used compute in background on all AMD configs | Opt-in (`JAXE_WARM_COMPUTE`, `JAXE_LAZY_COMPUTE=0`, `JAXE_COMPUTE_ALL`); narrow default | H2, H3 | Removes 2-20 s first-dispatch freezes | Medium | None | Load time, compile memory | M | Yes, by switch |
| 2 | C2 Premake quad-mask variants drawn before | New (all-variants prewarm rejected) | H5 | Removes hundreds of in-play builds per session | Medium / low on size | None | Resident memory | S-M | Upper bound by `JAXE_QUAD_PREWARM=1` |
| 3 | C3 Wireframe twin on demand | Switch, default on | H1, H5, cold compile | One driver call less per eligible build | High / low on size | None | Slow first F10 | S | Yes, `JAXE_INSPECT_WIRE=0` |
| 4 | C4 Foreground lane in the driver gate | New | H6 | No gate wait for title threads | Medium / low on frequency | None | AMD call cap +1 | S | Needs a counter |
| 5 | C5 Compile after Jaxe or driver change | Partial (one trigger); `JAXE_STRICT_SHADERS` opt-in | H8 | Removes cold sessions after updates | Medium-high | None | Longer first load | S | Obsolete-cache run |
| 6 | C6 Recoverable commit guard | New | H7 | Restores resident pipelines on tight PCs | Low | None | Memory pressure | S-M | Log search |
| 7 | C7 Per-load cold detection incl. compute | Extends default; `JAXE_PRELOAD_COLD=all` opt-in | H2 | One slow load instead of many | Low-medium | None | Needless recompiles | M | Partly, by switch |
| 8 | C8 Trim title-thread build | New | H1, H4, H5 | Shorter builds by non-driver share | Low | None | Low | M | Needs timers |
| 9 | C9 Family warm, adaptive idle budget | Extends default | H1, H4 | Fewer builds for new content | Low | None | Memory, CPU | M | No |
| 10 | C10 Side records for cache hits | New | Startup, H3, H5 | Shorter hold, slightly shorter builds | Medium startup / low tails | None | Stale record | M | No |
| 11 | C11 Use the early-pipeline list | Data without consumer | First run | Fewer first-run hitches | Low | None | Low | S-M | No |
| 12 | C12 Title-thread locks | Related commit `b374187` | Creation bursts | Small | Low | None | Low | S | No |
