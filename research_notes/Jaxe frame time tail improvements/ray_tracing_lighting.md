# Ray tracing and lighting translation in Jaxe as a source of frame-time spikes (static code audit)

Method and limits: a read-only audit of the fork at HEAD `ea616ed`, with the upstream clone (`origin/main`, `origin/linux`) used only for comparison. Nothing was built or run: this container has no GPU and no game. Every expected effect below is a hypothesis. Measured numbers are quoted only from the repository's own comments, docs and commit messages, and each one names whose measurement it is. No web sources were consulted, so statements about general D3D12 or driver behaviour are marked as unsourced. Paths are relative to the repository root. Line numbers are those of `ea616ed`.

Scope corrections found while reading:
- `crates/jaxe-gpu/src/shadow.rs` is not shadow rendering. It is the layer's host copies of title buffers (write-watched mirrors of title memory). Ray tracing uses it to find and refresh the vertex, index and instance buffers a build reads (`shadow::find`, `Shadow::refresh`, `static_rt_source`).
- `crates/jaxe-gpu/src/corona.rs` is the user's lens-flare/halo slider (a blend-factor override on one pixel shader). It has no frame-time role.
- `crates/jaxe-gpu/src/local_shadow.rs` is an AMD-only opt-in workaround (`JAXE_LOCAL_SHADOW_ISOLATION=1`) that redirects local shadow clears and depth-only draws to a private 1024x1024 D16 texture.
- `crates/jaxe-gpu/src/reflection.rs` is an opt-in extra filter pass (`JAXE_RDNA_REFLECTIONS=1`). `crates/jaxe-hle/src/reflections.rs` is the full-size reflections option (a quality increase for build 1.0.2.1).

## Does the console title hand over prebuilt acceleration structures, and when, where and how are host BLAS built?

### Takeaway
Yes. The title streams in "dehydrated" prebuilt structures and calls the console builder's rehydrate entry point, which Jaxe answers with a full host BLAS build from the geometry descriptions, recorded on the title's own command list in the same call. Jaxe adds no queue, thread or frame of its own between the title's call and the host build, and it uses the title's build flags unless an opt-in switch changes them.

### Cited Findings
- The four imports of `XboxBvhBuilder.dll` (prebuild info, `BuildRaytracingAccelerationStructureBatched2X`, `RehydrateRaytracingAccelerationStructureBatched2X`, `CopyRaytracingAccelerationStructure`) are redirected to `jaxe_hle::bvh` only when all four are present and both title memory functions are detoured (`apps/jaxe/src/run.rs:398-425`). The hooks therefore run on whichever title thread makes the call.
- The module comment of `crates/jaxe-gpu/src/rt.rs` (lines 1-98) states the mapping: the DLL's own functions are never called; a prebuild is answered with the host device's sizes; a build is a host BLAS from the geometry descriptions or a host TLAS from the instance descriptions; a rehydrate is "a full build from the call's geometry descriptions" that does not read the dehydrated bytes and uses scratch of the layer's own; a copy is a clone or a compaction.
- Lazy start: `ready()`/`make_ready()` (`rt.rs:221-308`) initialise at the first builder hook, need DXR tier 1.1, compile the layer's compute passes with `D3DCompile` and build an empty TLAS synchronously. `JAXE_RT=off` disables host ray tracing.
- Build path: `built()` (`rt.rs:2833-2890`) caps a call at 4096 descriptions and, per description, runs `job()` (3275), `size_job()` (3377, which calls `GetRaytracingAccelerationStructurePrebuildInfo` at 3443-3447), `placed()` (2299, which maps tiles of the reserved structure buffer for the destination) and `title_scratch()` (2903), then `record(list, jobs, false)`.
- Rehydrate path: `rehydrated()` (`rt.rs:3019-3067`) reads up to 4096 descriptions, drops adjacent equivalent static jobs, tries static reuse, and otherwise clears `PERFORM_UPDATE`, sizes the job and pushes it. The whole surviving batch goes to `record(list, jobs, true)` in that call.
- Recording: `record_jobs()` (`rt.rs:4156-4872`) emits, on the host list of the title's list: one "decoded inputs" buffer per call (4184) with compute dispatches that decode the console's packed index format and quantised vertex format (4221, 4255); per TLAS a new instance buffer and an instance-translation dispatch (4299-4371); a position copy per BLAS into the positions pool (4590, `write_copies` 5286-5369); then every `BuildRaytracingAccelerationStructure` of the call in one loop (4783-4833).
- Build flags: the title's flags are masked with `0x3F` in `header()` (`rt.rs:3548-3560`). Two test switches, both off unless set, change them: `JAXE_RT_NO_UPDATE=1` and `JAXE_RT_FAST_BUILD=1` (`rt.rs:3562-3591`). `JAXE_RT_FAST_TRACE` (unset by default) applies one of four flag policies in `rt::host_inputs` (`crates/jaxe-gpu/src/rtfast.rs:1-111`).
- Scratch: a title build uses the title's scratch range when the host copy is the layer's own (`rt.rs:2903-2936`). A rehydrate call gets one layer buffer sized as the sum of its builds' scratch, each rounded to 256 bytes (4537-4538, 4711-4715). Idle scratch is reused only on an exact size match, with at most 32 buffers and 32 MiB held (4126-4154), and only buffers of 32 MiB or less are returned (4864-4865).
- Prebuilt structures live in the layer's 4 MiB slabs (`SLAB`, `rt.rs:1866`; `Lease::take`, 1935) and end when the streaming allocator takes the resource's memory back (`released()`, 1678-1701).
- Compaction is the title's choice: `copied()` (`rt.rs:3074-3271`) performs a clone or a compaction when the title asks, and post-build sizes are handed back in `give_sizes` (5098-5188). Other copy modes are only counted (`C_COPY_OTHER_MODE`, 1092).
- GPU zones exist for each stage: `layer: RT vertex unpack` (4254), `layer: RT instance translation` (4370), `layer: RT BLAS build`, `BLAS refit`, `TLAS build`, `TLAS update` (4822-4825). `docs/frame-lab.md:9` says the sampled report sums them under `RT GPU time`.

### Inferences
- On the console a rehydrate is presumably a cheap fix-up of an offline-built structure; that is inferred from the name and from the fact that Jaxe ignores the dehydrated bytes, not from console documentation. If so, the title's streaming pacing was tuned for a cost that Jaxe replaces with index decode, vertex decode, a position copy and a full BVH build per mesh. A burst of streamed-in drawables would then put a burst of GPU build work in front of that frame's rendering. This is the main hypothesis for RT-related 0.1% lows.
- CPU cost on the calling title thread scales with the number of jobs: one driver prebuild call per job, buffer lookups per vertex and index buffer (`geometry()`, `rt.rs:3808-3936`), slab and pool allocation under global locks, and several `MAP` mutex acquisitions per job (4275, 4432-4443, 4495).
- The one-time `D3DCompile` of the layer's passes at the first builder hook is a start-up cost, not a recurring tail.

### Gaps
- Which title thread calls the builder, and which host queue the list is submitted on, were not traced.
- The flags the title passes for rehydrates and for static builds are not visible statically. Bench builds count them (`rt_blas_rehydrate`, `rt_blas_fixed`, `rt_preference_changed` in `rtfast.rs:98-120`).
- No measurement of build GPU time per frame exists in the repository docs. The one-minute summary line (`rt.rs:4994-5065`) and `RT GPU time` would supply it.
- `rt.rs:420-600` (Radeon tests) and `rt.rs:5837-7313` (diagnostics report and tests) were read only in fragments.

## Is BLAS build work budgeted per frame, and are builds batched, deferred, compacted, cached or reused?

### Takeaway
There is no per-frame budget and no deferral: everything the title asks for in a call is recorded in that call. The only savings are static BLAS reuse (default on, limited to a repeat rehydrate at the same destination while the original record is alive) and adjacent duplicate elimination. Nothing survives stream-out, and nothing is cached on disk.

### Cited Findings
- No cap other than 4096 descriptions per call exists in `built()` or `rehydrated()` (`rt.rs:2833-2890`, `3019-3067`).
- Batching: builds of one call are recorded back to back. A UAV barrier is inserted only on a detected hazard, when `JAXE_RT_BUILD_BARRIERS` is set, or when the RDNA2 guard's limit of four builds is reached (`rt.rs:4783-4806`, `batch_full` at 615-617). The comment at 4792-4794 says D3D12 runs builds with no barrier between them at once.
- Static reuse: `crates/jaxe-gpu/src/rt/static_reuse.rs` is enabled when diagnostics are off, `JAXE_FRAME_WORK` is on and `JAXE_STATIC_BLAS_REUSE` is not turned off (default on since commit `ff9b8b0`; first added in `43cfa5a`, following ReVIctory `fc748cc`). A recipe is eligible only for a bottom level with no update flags, 1 to 64 triangle geometries, no transform and no post-build asks. A hit needs an existing entry at the same destination with its lease and range alive, unchanged inputs and a finished original build. The file states that a destination address alone is not an identity.
- Reuse misses are classified (`STATIC_INFLIGHT`, `STATIC_CHANGED`, `STATIC_DIRTY` and 17 `SourceMiss` reasons) and counted for bench builds (commit `6869887`).
- Packed index meshes: `JAXE_RT_EXACT_PACKED_REUSE=1` lets a mesh whose worst-case size estimate exceeds its upload pass the source check by proving every aligned decoder load against a snapshot of the original upload (`crates/jaxe-gpu/src/pieces/packed.rs:1-62`, `crates/jaxe-gpu/src/pieces.rs:250-280`; commit `2acc69a`). `JAXE_RT_PACKED_INDICES=1` changes the position-copy shader's index loads (commit `ae1f9b3`).
- These two switches are launcher defaults only for the RX 6000 and RX 7000 profiles. `cardmem/radeon.rs:20-47` selects a series only for discrete AMD cards whose name is an RX 6xxx on a Navi 2x device or an RX 7xxx, and excludes device IDs `0x7550` and `0x7590`. `docs/scene-diagnostics.md` says RX 9000 and integrated Radeon do not get these defaults and that the exact check "costs CPU time and temporary memory".
- What blocks a general default: commit `ea616ed` records that the maintainer accepted "a one-time exception for unmatched performance and visual evidence" for the RX 6000 group and that a reported taxi hang remains open (Refs #541, #644).
- `docs/frame-work.md` lists the default-on `JAXE_FRAME_WORK` items for RT (adjacent static duplicate elimination, exact-size scratch return limited to 32 entries and 32 MiB) and says "Performance needs separate measurements on Jaxe."
- Structure memory is a reserved buffer mapped on demand. `crates/jaxe-gpu/src/sparse.rs:80-96` records the code author's measurement on an RX 9070 XT with AMD driver 32.0.32012: a submission that maps or unmaps anything holds the graphics queue for 0.23 to 0.31 ms for one tile and 0.5 ms for four calls, and the structures' chunks alone were mapped and unmapped 100 to 200 times a second. Commit `0d43c93` keeps idle chunks mapped while the card has 2 GiB of room under the layer's target and batches the rest once a second.
- The upstream Linux branch has a separate Vulkan implementation (`linux/crates/jaxe-gpu/src/host_rt/`) with a 16 MiB scratch bound per batch (`SCRATCH_BATCH_BUDGET`) and a 64 MiB step for moving pooled structures per TLAS build (`MOVE_STEP`). Its `skips_refit` applies only when the user has turned rays off. It has no static reuse module.

### Inferences
- Static reuse cannot help the common driving case of leaving an area and coming back, because `released()` ends the host structure with the streamed memory. A cache that outlives the title's release would be new work (candidate C2).
- Exact-size scratch matching will rarely hit for rehydrate calls, because the size is a sum over a varying set of builds. A new device-local buffer is then created on the recording thread for most rehydrate calls (candidate C4).
- The Linux scratch bound limits memory, not time, so it is not a frame-time budget either.

### Gaps
- The hit rate of static reuse and the mix of miss reasons on a real route are not in any doc that was read.
- No on-disk structure cache exists. Whether serialised host structures could be reloaded across runs depends on driver behaviour that was not researched (unsourced).
- The linux `host_rt` code was only grepped, not read in depth.

## TLAS: rebuilt or refit each frame, instance count, culling and CPU-side instance preparation

### Takeaway
The title builds a top level every frame from a fresh instance list. On every AMD card Jaxe turns each of those into a full rebuild; other vendors refit when the title asks. Instance preparation is mostly on the GPU, but each TLAS build allocates a new instance buffer and, whenever any BLAS has changed, rebuilds an address table over every live BLAS on the CPU under two global locks.

### Cited Findings
- A diagnostics comment by the code author says "A top level is built every frame from another instance list" and describes one run with one top-level build a frame (`rt.rs:5893-5897`).
- Radeon policy: `adapter()` sets `RADEON_BUILDS` for vendor `0x1002` unless `JAXE_RT_FULL_TLAS=0` (`rt.rs:319-336`). `can_refit` (344-354) never refits a TLAS on Radeon and allows a BLAS refit only when flags and the geometry signature match the prior build. `build_flags` (364-370) strips `PERFORM_UPDATE` from a Radeon TLAS. `docs/amd/radeon-tlas.md` says this was adapted from Vodka v0.9.0 (#1160); commit `db55cbe` added it.
- Instance translation: per TLAS build a new buffer of `count * 64` bytes is created (`rt.rs:4299-4305`), `live()` supplies a sorted table of (title address, host address) pairs, and a compute dispatch of `count / 64` groups rewrites each instance's BLAS address by binary search (4369-4371; shader at 5443-5835). An instance whose BLAS is not found gets mask 0 and is counted (module comment, `rt.rs:1-98`).
- `live()` (`rt.rs:1543-1594`) returns the cached table only if no bottom level changed since it was made (`BOTTOMS`, 1403; bumped by `put` and `gone`, 1421-1438). Otherwise it walks the whole structure map while holding the `LIVE` and `MAP` mutexes, fills two vectors and clones each BLAS's lease, span and range (`live_parts`, 1442-1494; the comment at 1467 says thousands of BLASes can share a handful of slabs). A new upload buffer is created per table generation (`Live::upload`, 1516-1532) when `JAXE_PERSISTENT_TABLES` is on, which is the default (`crates/jaxe-gpu/src/perf_flags.rs:10-32`, `242-245`).
- `docs/rdna4-rendering.md` says ray tracing "reuses table uploads within a batch while the live snapshot is identical".
- Binding: `structure()` (`rt.rs:1787-1858`) takes the `MAP` mutex for each bind. `heap_structures()` (2573-2646) walks the heap slots for each dispatch of a heap-reading program and takes the `HEAP_SLOTS` and `MAP` mutexes.
- `JAXE_RT_CURRENT_FRAME=1` (off by default) gives AMD stable instance arrays and submit-ordered TLAS dependencies at the cost of deferred closures per TLAS build and per bind (`crates/jaxe-gpu/src/rt/current.rs`).
- Jaxe adds no instance culling. The instance list is the title's.

### Inferences
- On Radeon the full TLAS rebuild is a per-frame GPU cost that grows with the instance count, so it is largest in dense scenes, which are also the frames that set the 1% low. The opt-in `tlas_fast` mode would ask the driver for a fast build of exactly this structure (candidate C3).
- During streaming every frame changes some BLAS, so `live()` does its full rebuild and upload in precisely the frames that already carry rehydrate work (candidate C5).
- The per-frame instance buffer and per-generation upload buffer are resource creations on the recording thread; pooling would remove them (candidate C4).

### Gaps
- Instance counts per TLAS and the number of TLAS builds per frame were not measured. The diagnostics report prints them (`rt.rs:6737`, `6859`).
- Whether the title asks for TLAS updates (`rt_tlas_update`) on non-AMD hosts is not known statically.
- The CPU time of `live()` at realistic BLAS counts is unmeasured.

## Ray queries: how console programs map to inline RayQuery, what the guards cost, and vendor-specific slow paths

### Takeaway
The console compiler inlines a walk of the console's own BVH format into each trace program. Jaxe replaces the walk in listed programs with a DXIL inline ray query against the host TLAS, or uses a hand-written replacement shader. The guards are a few compares per ray and are unlikely to matter for frame time. The vendor-specific costs are structural: full TLAS rebuilds on all Radeon cards, serialised BLAS builds on RDNA2, and a default-on picture sampler on AMD.

### Cited Findings
- `crates/jaxe-shader/src/emit/sites.rs:1-58` describes the substitution: programs listed by hash have each inlined walk replaced at decode time by synthetic instructions that the lowering turns into a host ray query; a program that is not listed, or fails any check, is translated with its walks.
- `crates/jaxe-shader/src/emit/rayquery.rs:1-30` gives the two shapes. A site without a candidate body becomes `AllocateRayQuery`, `TraceRayInline`, a `Proceed` loop and `CommittedStatus`. A site with a candidate body (title code run for each non-opaque candidate) becomes a per-lane `Proceed` loop around that body with `CommitNonOpaqueTriangleHit`.
- Every query adds `RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES`, because the layer builds triangle geometry only (`rayquery.rs:38-42`, `166-168`, `355-357`).
- Validity guard, all vendors: `ray_valid` requires `tmin <= tmax` and ordered (non-NaN) origin and direction, six ordered compares and an AND chain, and skips the trace otherwise (`rayquery.rs:289-298`, used at 157 and 361).
- `JAXE_RT_MIN_T` (on by default for AMD, `0` turns it off) clamps a non-positive ray start to zero with one compare and one select per query unless the start is a non-negative constant (`rayquery.rs:258-270`). `release/AMD-lighting.md` notes that it changes the shader cache key.
- Diagnostics-only counters and hit samples are compiled in only with the `diagnostics` feature (`sites.rs:67-71`).
- A node test that stays in a program is lowered as inline DXIL that reads the title's nodes through host copies of title memory (`crates/jaxe-shader/src/emit/intersect.rs:1-27`; formats in `crates/jaxe-shader/src/bvh.rs`).
- Hand-written replacements declare the structure view themselves and use `RayQuery<RAY_FLAG_NONE>` on `t248+k, space1` (`shaders/replace/README.md:248-276`). `crates/jaxe-gpu/src/bvh.rs` names 13 such programs, including the screen-probe trace `f22a76fcb967ee59`, the irradiance-cache gathers and the distant-shadow traces.
- `tools/test_ray_query_guards.py` checks compiled replacement DXIL for input guards and for committed-attribute reads gated by the committed status in 12 programs, and checks seven bounded queries in `6d7fe7745ab9c6d8`.
- Ray-binning guard: `JAXE_RAY_BINNING_GUARD` is automatic for AMD devices `0x7550` and `0x7590` and requires finite origin and direction and a nonzero direction in the guarded variant of `6d7fe7745ab9c6d8`. `docs/amd/ray-binning-hangs.md` says no epsilon, normalisation, forced opacity, dispatch clamp or new GPU pass is involved, and that the cause of the device hang is unknown.
- RDNA2 guard: for Navi 2x device IDs (`rt.rs:314-330`), at most four builds run between UAV barriers, position copies are ordered before builds and compacted sizes are staged in a local buffer plus an upload buffer created per call (`rt.rs:615-617`, `4735-4736`, `4801`). `JAXE_RDNA2_RT_GUARD=0` turns it off. `docs/radeon-streaming.md` documents it; commit `69e970e` added it.
- AMD default: `JAXE_DROP_UNBUILT_RT` drops a dispatch whose structure address has no built TLAS (`rt.rs:1705-1721`).
- AMD default: `JAXE_LIGHTING_MONITOR` is on for the AMD vendor unless set to `0` (`crates/jaxe-gpu/src/flash.rs:22`, `monitor()`). Each present records 36 single-row `CopyTextureRegion` calls of the presented picture into one of four readback slots (`flash.rs:153-272`, called from `crates/jaxe-gpu/src/host.rs:19696-19698`), and `flash_poll` maps and reduces the rows on the CPU (`flash.rs:328-400`, called from `crates/jaxe-gpu/src/queue.rs:1576`). `release/AMD-lighting.md` lists the switch as default 1 and says to set it to 0 "for a performance baseline without automatic frame sampling".

### Inferences
- The guards cost a handful of scalar operations per ray against a traversal that costs far more, so removing them would gain nothing measurable and would reopen crash paths. They are not candidates.
- A site with a candidate body runs title code per non-opaque candidate. That cost is the title's own design and exists on the console too.
- On RDNA2 a rehydrate burst is split into groups of four builds separated by barriers, so the GPU cannot overlap the builds of a batch. That lengthens exactly the burst frames. Because it is a hang workaround, it is listed as a card-specific cost, not as something to remove.
- Trace speed depends on the quality of the driver-built BVH, which depends on the build flags. If the title passes no preference for rehydrated meshes, the host BVH is the driver's default quality. That is why the flag policy (candidate C1) is the main lever for both build bursts and trace cost.

### Gaps
- The table of substituted programs (`sites.rs`, 3.8k lines, and `sites/table.rs`) was not read, so the count of substituted versus hand-replaced programs is not stated here.
- No per-vendor trace timing exists in the docs that were read.
- The body of `emit/intersect.rs` and the rest of `rayquery.rs` after line 420 were not read.
- `rows()` assumes the presented texture is already in a copy-source state; whether the monitor adds a transition was not traced.

## Lighting probes and irradiance: what the budget, guard and limit mechanisms do, and whether any lower quality

### Takeaway
None of them lowers quality to gain speed. They are diagnostics or AMD correctness workarounds, all opt-in except the picture monitor, and each one costs time when enabled. The "limit" is the title's own irradiance allocation limit, which Jaxe only observes.

### Cited Findings
- `crates/jaxe-gpu/src/lighting_probe/budget.rs:1-19` is an "optional capture of the irradiance allocation limit". It is on only with `JAXE_IRRADIANCE_LIMIT_TRACE=1`, the monitor on and the probe chain off. It copies an 88-byte count table and one constant-buffer dword to a readback with barriers around the copies (`budget.rs:76-110`). `release/Jaxe-Irradiance-Limit.cmd` launches this diagnostic. `release/AMD-lighting.md` says the extra copies, ordering and logging can affect timing and reports a limit of 32,768 throughout.
- `crates/jaxe-gpu/src/lighting_probe/guard.rs:1-22` is the irradiance guard: "Same-list ExecuteIndirect records for the two irradiance work lists. No edits to game counters, argument records, or work lists." It needs both `JAXE_IRRADIANCE_GUARD=1` and `JAXE_ASYNC_COMPUTE=0`. `observe` copies each 12-byte indirect argument record into a private counter buffer with four barrier waits per copy (`guard.rs:57-119`). The temporal shader `34fb51b8a0312e82` then reports "split detected and pixels changed" (`guard.rs:121-147`).
- `release/AMD-lighting.md` describes the guard as checking for an extreme workload switch and validating history before changing lighting, and says it "does not impose a minimum work count". The Radeon lighting fix is off by default on all cards; enabling it sets `JAXE_RADEON_LIGHTING=1`, `JAXE_IRRADIANCE_GUARD=1` and `JAXE_ASYNC_COMPUTE=0`. The doc reports about 1.3 GB more VRAM with the fix in the RX 9070 XT benchmark, and a December 17 run of 16,147 frames with zero severe dark events. Its frame-time table (mean 25.59 ms with sorter and guard against 22.50 ms for the same profile with allocation trace) carries the doc's own caveat that it does not isolate a shader or establish a performance gain. These are the doc author's measurements.
- Per-dispatch cost when everything is off: `lighting_probe::before` returns after three cached flag reads (`crates/jaxe-gpu/src/lighting_probe.rs:1790-1810`; called from `crates/jaxe-gpu/src/draw.rs:5839`, `9711`). Probes need `JAXE_LIGHTING_PROBES=1` on top of the monitor.
- Other opt-in diagnostics: `JAXE_PROBE_CHAIN` (`lighting_probe/chain.rs:1-9`), `JAXE_PROBE_WRITERS` (`trace.rs:1-9`), `JAXE_LIGHTING_EDGES` (`edge.rs:1-19`), `JAXE_LIGHTING_STATS` (`stats.rs:1-20`), `JAXE_LIGHTING_DEEP`.
- Sync switches, all off by default, each add a wait on the list: `JAXE_LIGHTING_SYNC`, `JAXE_PROBE_CHAIN_SYNC`, `JAXE_FINAL_GATHER_SYNC`, `JAXE_REFLECTION_SYNC` (`crates/jaxe-gpu/src/lighting.rs`). `release/AMD-lighting.md` says the reflection sync "can cost performance".
- `docs/probe-optimizer.md`: `JAXE_PROBE_OPT` Auto applies PLACE and Split Joins to `CS_ScreenProbes_ActivateRays` (`39f0e9aeb156a61c`) on every GPU, calls the default experimental, says earlier RX 9070 XT trials did not establish a repeatable frame-rate gain, and warns not to enable plain multiplication because it can turn a zero contribution into a NaN.
- Reflections: the title traces three layers; at global illumination quality High each is half the render size and Ultra is full size. `JAXE_FULL_SIZE_REFLECTIONS` raises High's opaque layer to full size (`crates/jaxe-hle/src/reflections.rs:1-43`).

### Inferences
- The lighting fix trades frame time and VRAM for correctness on Radeon: it forces the ordered queue, so native async compute for lighting is lost. That is a cost to be aware of when comparing AMD numbers, not a quality reduction.
- Options that do reduce quality exist elsewhere and are listed under "Excluded: quality trade-off" below.

### Gaps
- Most of `lighting_probe.rs` (2.4k lines) and the bodies of `chain.rs`, `edge.rs`, `injection.rs`, `stats.rs` and `trace.rs` were not read beyond their headers.
- Which global illumination preset corresponds to the Series X picture is not stated in the files that were read, so the console baseline for reflection resolution is not established here.
- `tools/inspect_lighting.py`, `docs/lighting/lens-effects.md` and `docs/lighting/shader-map.csv` were not read.

## Which RT-related switches are opt-in or card-specific, and why?

### Takeaway
Card-specific defaults are stability workarounds for Radeon drivers. Opt-in switches are either unproven optimisations waiting for matched evidence or diagnostics. `docs/runtime-switches.md` is only an index of switch to consumer file, so each default below is taken from the code.

### Cited Findings
| Switch | Default | Scope | Why | Source |
|---|---|---|---|---|
| `JAXE_RT_FULL_TLAS` | on for AMD | all Radeon | TLAS rebuild instead of update, with BLAS refit validation; from Vodka v0.9.0 | `rt.rs:319-370`, `docs/amd/radeon-tlas.md`, commit `db55cbe` |
| `JAXE_RDNA2_RT_GUARD` | on for Navi 2x | RX 6000 | four builds between barriers, ordered position copies, staged sizes | `rt.rs:314-330`, `615-617`, `docs/radeon-streaming.md`, commit `69e970e` |
| `JAXE_RAY_BINNING_GUARD` | auto for `0x7550`, `0x7590` | RX 9000 | finite and nonzero ray inputs in one program after device hangs | `docs/amd/ray-binning-hangs.md` |
| `JAXE_DROP_UNBUILT_RT` | on for AMD | all Radeon | skip a dispatch whose TLAS is not built | `rt.rs:1705-1721` |
| `JAXE_RT_MIN_T` | on for AMD | all Radeon | non-negative ray start | `rayquery.rs:258-270`, `release/AMD-lighting.md` |
| `JAXE_LIGHTING_MONITOR` | on for AMD | all Radeon | automatic dark-flash sampling | `flash.rs`, `release/AMD-lighting.md` |
| `JAXE_KEEP_READBACK` | on for AMD | all Radeon | lighting readback kept | `lighting.rs`, `release/AMD-lighting.md` |
| `JAXE_STATIC_BLAS_REUSE` | on | all | repeat rehydrate at the same destination reuses the BLAS | `rt/static_reuse.rs`, commit `ff9b8b0` |
| `JAXE_PERSISTENT_TABLES` | on | all | one upload per live-table generation | `perf_flags.rs:242-245` |
| `JAXE_RT_EXACT_PACKED_REUSE`, `JAXE_RT_PACKED_INDICES` | launcher default for RX 6000 and RX 7000 profiles; off elsewhere | RX 6000, RX 7000 | packed-index meshes admitted to static reuse; packed index loads in the position copy | `cardmem/radeon.rs`, `docs/scene-diagnostics.md`, commits `2acc69a`, `ae1f9b3`, `2bfa1d8`, `ea616ed` |
| `JAXE_RT_FAST_TRACE` | unset | all | build-flag policies (`1`, `all`, `blas`, `tlas_fast`) | `rtfast.rs:1-96` |
| `JAXE_RT_FAST_BUILD`, `JAXE_RT_NO_UPDATE` | off | all | A-B and stability test switches | `rt.rs:3562-3591` |
| `JAXE_RT_BUILD_BARRIERS` | off | all | a barrier after every build | `rt.rs:4967-4979` |
| `JAXE_RT_CURRENT_FRAME` | off | AMD RT | stable instance arrays, submit-ordered TLAS dependencies | `rt/current.rs` |
| `JAXE_RT_WHOLE` | unset | all | RT buffers made whole instead of reserved; for frame captures and as a hang test | `sparse.rs:265-276` |
| `JAXE_RT_POSITIONS_MB` | 512 | all | size of the positions pool | `rt.rs:135-146` |
| `JAXE_RADEON_LIGHTING`, `JAXE_IRRADIANCE_GUARD` | off | Radeon | lighting fix; needs `JAXE_ASYNC_COMPUTE=0` | `guard.rs:12-22`, `release/AMD-lighting.md` |
| `JAXE_RDNA_REFLECTIONS`, `JAXE_REFLECTION_SYNC`, `JAXE_LOCAL_SHADOW_ISOLATION` | off | Radeon | optional outlier filter, ordering wait, local shadow isolation | `reflection.rs:11-15`, `lighting.rs`, `local_shadow.rs` |

### Inferences
- The Radeon defaults are hang or corruption workarounds. Turning them off to gain frame time is a stability trade, not a quality trade, and none is recommended without driver-level evidence: `JAXE_RT_FULL_TLAS=0`, `JAXE_RDNA2_RT_GUARD=0`, a higher build limit between barriers, `JAXE_RAY_BINNING_GUARD` off and `JAXE_RT_MIN_T=0`.
- The opt-in optimisations are opt-in because `AGENTS.md` requires matched evidence before a default change, and the docs that were read contain none for them.

### Gaps
- `release/RX6000.md` and the launcher (`release/jaxe.ps1`) were not read, so the exact set of variables each launcher profile exports is taken from `docs/scene-diagnostics.md` and `cardmem/radeon.rs` only.
- `apps/jaxe/src/run/shadows.rs` (the consumer of `JAXE_SHADOW_DISTANCE` and `JAXE_SHADOW_CASCADES` per the switch index) was not read.

## Which changes would cut worst-frame cost while keeping ray-traced quality equal to or better than the console?

### Takeaway
The most promising direction is the cost of host BLAS builds at stream-in, because Jaxe turns a cheap console operation into a full build with no smoothing. Three levers keep the picture identical: a build-flag policy for rehydrated meshes, keeping host structures alive across stream-out, and removing per-call allocations and table rebuilds that land in the same frames. One observational run should come first, because the repository contains no measurement that says how much of a hitch frame is RT work.

### Cited Findings
- Attribution tools already exist: `RT GPU time` and `hitch attribution` in the log (`docs/frame-lab.md:9-11`, `crates/jaxe-gpu/src/cardzones.rs:1076`, `crates/jaxe-gpu/src/frame_trace.rs:160`), the one-minute RT summary with calls, builds, updates, top levels, rehydrates, most builds in a call and tiles mapped (`rt.rs:4994-5065`), and bench counters for build kinds and reuse misses (`rtfast.rs:98-120`, `rt/static_reuse.rs`).
- Test protocol: `.agents/skills/jaxe-performance/references/protocol.md` requires a bench build (`cargo build --locked --release -p jaxe --features bench`), the built-in drive (`JAXE_DRIVE_BENCH=1`, `JAXE_PERF_LOG=1`), the order A1 B1 B2 A2 then A3 B3 B4 A4, `compare.py` with `--variable NAME` for a single environment change on one binary, and a separate visual review of A, unchanged A and B. Its limits flag FPS loss above 3%, p95 above 8%, p99 above 12%, p99.9 above 15%, extra 50 ms or 100 ms hitches above 3 or 0.5 per minute, and any extra freeze of 500 ms or more. A claimed gain must point the intended way in both blocks and exceed the baseline range.
- All code locations used by the candidates are cited in the sections above.

### Inferences
Step 0, before any candidate (observation only, no code change): one bench-build drive with GPU timestamps sampled, then read `RT GPU time`, the RT summary line and `hitch attribution` for the frames at p99.9. If BLAS builds and vertex unpack are a small share of those frames, candidates C1, C2 and C10 drop to the bottom and C3 to C8 are judged on their own.

**C1. Fast builds for rehydrated meshes at stream-in, with an optional later upgrade.** Label: new policy; the flag machinery exists as opt-in switches (`JAXE_RT_FAST_TRACE`, `JAXE_RT_FAST_BUILD`, both off by default) but no mode targets rehydrates.
- Mechanism: build a rehydrated static BLAS with `PREFER_FAST_BUILD` in the frame the title asks for it. Phase 2: rebuild it with `PREFER_FAST_TRACE` (and compaction) later, a few per frame, when the frame has room. The destination of a rehydrate is the layer's own lease sized from the job's own prebuild info (`rt.rs:4491`), so the flag change does not conflict with sizes told to the title.
- Location: `rtfast.rs:68-111` (policy takes only level and `ALLOW_UPDATE`; rehydrate is known at `build_kind`, 113-120), `rt.rs:3019-3067`, `rt.rs:3377-3464`.
- Expected effect: lower GPU build time in stream-in frames, so lower p99.9 and fewer hitches while driving. Confidence low to medium: it depends on the title's flags for rehydrates and on how much faster the driver's fast build is, neither of which is known here.
- Quality: none. Same triangles, same hits; `rtfast.rs:16-19` makes the same statement for its modes. Trace speed can fall for meshes not yet upgraded, which is a frame-rate risk, not a picture change.
- Risk: phase 2 replaces a live BLAS, so the live table, holds and position copy must switch atomically; Radeon build paths have a hang history.
- Effort: phase 1 S, phase 2 L.
- Smallest test: read `rt_blas_rehydrate` and `rt_preference_changed` in a baseline bench run to learn the title's flags. Then run the drive with `--variable JAXE_RT_FAST_BUILD` (exists; it only changes builds for which the title set `PREFER_FAST_TRACE`). Pass needs lower p99 and p99.9 in both blocks with FPS loss within the limit, plus the visual review of shadows, global illumination and reflections.

**C2. Keep host BLAS alive across stream-out and stream-in.** Label: new; nearest prior art is static reuse (default on, same destination only).
- Mechanism: when the streaming allocator takes a resource's memory back, park the host structure in a bounded cache keyed by build recipe plus a proven source identity, and hand it back when the same mesh is rehydrated again, at whatever destination.
- Location: `rt.rs:1678-1701`, `rt/static_reuse.rs` (recipe and source rules), `rt.rs:1935-1984`.
- Expected effect: repeat visits build nothing. First visits are unchanged. Confidence low to medium; the revisit rate on real routes is unknown.
- Quality: none if the identity proof is exact.
- Risk: identity is the hard part; static reuse already needs 17 miss reasons to stay safe. VRAM grows by the cache size and must be evictable. The code author recorded host structures of 144.1 MB in one run and 229.4 MB in another (`rt.rs:144-145`), which suggests the order of magnitude.
- Effort: L.
- Smallest test: a counter-only change that records how many rehydrates match a structure released in the previous N seconds on the bench route. A low would-hit rate refutes the idea before any behaviour changes.

**C3. `JAXE_RT_FAST_TRACE=tlas_fast` on Radeon.** Label: exists as opt-in, default unset.
- Mechanism: `PREFER_FAST_BUILD` on the top level only, which Radeon rebuilds in full every frame.
- Location: `rtfast.rs:88-95`, `rt.rs:344-370`.
- Expected effect: lower per-frame TLAS build time, most in dense scenes. Confidence low: the TLAS build may be a small share of the frame.
- Quality: none. Traversal of the top level may be slower.
- Risk: `release/AMD-lighting.md` says to keep RT fast trace off in the Radeon lighting-fix profile.
- Effort: S.
- Smallest test: drive with `--variable JAXE_RT_FAST_TRACE` (unset against `tlas_fast`) on an AMD card; compare `layer: RT TLAS build` and the tail percentiles.

**C4. Pool the per-call RT buffers and reuse scratch by size class.** Label: new; partial prior art in the default-on exact-size scratch pool of `JAXE_FRAME_WORK`.
- Mechanism: round scratch requests up to a size class and accept any idle buffer at least that large; pool the decoded-inputs buffer, the per-TLAS instance buffer and the RDNA2 size-query pair in the same way.
- Location: `rt.rs:4126-4154`, `4864-4865`, `4184`, `4299`, `4735-4736`, `999-1057`.
- Expected effect: fewer resource creations on the recording thread in every frame, and none in burst frames. Confidence low to medium for p99.9; the cost of a creation is unmeasured and is worst when a heap grows or the committed fallback is taken.
- Quality: none.
- Risk: lifetimes must extend to list retirement, as `hold_rt_scratch` already does for scratch; idle memory must stay bounded.
- Effort: S to M.
- Smallest test: count `buffer()` calls and bytes per frame before and after, then a default engine-hash comparison on the streaming drive.

**C5. Maintain the live BLAS table incrementally.** Label: new; prior art is the default-on persistent table upload.
- Mechanism: update the sorted table and its holds on `put` and `gone` instead of rebuilding it from the whole map at the next TLAS build.
- Location: `rt.rs:1403`, `1421-1438`, `1442-1494`, `1516-1532`, `1543-1594`.
- Expected effect: removes a walk over every live BLAS, three clones per BLAS and an upload-buffer creation from each streaming frame, and shortens the time the `MAP` mutex is held against binds on other threads. Confidence low to medium.
- Quality: none.
- Risk: a published table is immutable by design (`rt.rs:1514-1515`), so this needs copy-on-write or chunked storage.
- Effort: M.
- Smallest test: a timer around `live()` in a bench build. Proceed only if it shows in hitch frames.

**C6. Cache prebuild info by layout signature.** Label: new.
- Mechanism: key the driver's prebuild answer on flags plus the geometry signature already computed for refit validation and skip the driver call on a match.
- Location: `rt.rs:3377-3464`, `374`, `3729-3800`.
- Expected effect: one driver call fewer per BLAS per frame for refits and per rehydrate. Confidence low.
- Quality: none.
- Risk: assumes the driver returns the same sizes for identical inputs (unsourced); a diagnostics-build assertion comparing cached and fresh answers would check it.
- Effort: S to M.
- Smallest test: total `size_job` time per frame in a bench build.

**C7. Remove residual tile mapping for RT memory on cards with room.** Label: exists as an opt-in switch (`JAXE_RT_WHOLE`, unset by default); commit `0d43c93` already keeps idle chunks mapped.
- Mechanism: make the structure memory and positions pool whole so that no submission maps tiles.
- Location: `sparse.rs:80-96`, `265-282`, `rt.rs:2299-2329`.
- Expected effect: removes the first-touch mappings that remain at stream-in, each of which held the graphics queue for 0.23 to 0.31 ms in the code author's RX 9070 XT measurement. Confidence low.
- Quality: none.
- Risk: more VRAM committed (the 512 MiB positions pool plus the structure arena), which can cause worse tails on cards with 12 GB or less.
- Effort: S.
- Smallest test: drive with `--variable JAXE_RT_WHOLE`; compare tiles mapped in the RT summary, VRAM and tail percentiles.

**C8. Make the AMD lighting monitor cheaper or opt-in.** Label: already default on for AMD.
- Mechanism: sample every Nth present, or require the switch.
- Location: `flash.rs:153-272`, `328-400`, `host.rs:19696-19698`, `queue.rs:1499`, `1576`.
- Expected effect: removes 36 row copies per present and the readback reduction. Confidence low; probably a small constant.
- Quality: none. It is a diagnostic.
- Risk: loses automatic evidence for AMD lighting reports.
- Effort: S.
- Smallest test: drive with `--variable JAXE_LIGHTING_MONITOR` on an AMD card, as the release doc itself suggests for a baseline.

**C9. Extend packed exact reuse and packed index loads beyond RX 6000 and RX 7000.** Label: exists as opt-in; launcher default only for those two profiles.
- Mechanism: admit packed-index meshes to static reuse on other cards.
- Location: `cardmem/radeon.rs:20-62`, `pieces/packed.rs`, `pieces.rs:250-280`.
- Expected effect: more static hits. The snapshot adds a copy of up to 512 KiB per placed upload on the upload path (`pieces/packed.rs:50-62`), which could add stream-time CPU. Confidence low.
- Quality: none intended; commit `ea616ed` notes missing visual evidence and an open hang report.
- Risk: as that commit states.
- Effort: S.
- Smallest test: `rt_packed_checks`, `rt_packed_hits` and the `rt_src_*` counters, then a drive with `--variable JAXE_RT_EXACT_PACKED_REUSE`.

**C10. Spread rehydrate builds over frames only where the title leaves slack.** Label: new.
- Mechanism: delay a rehydrate build while no top level references the mesh yet.
- Location: `rt.rs:3019-3067`, `4299-4371`.
- Expected effect: flattens bursts. Confidence low, because instance lists are translated on the GPU and the CPU does not know when a mesh is first referenced.
- Quality: none only if the slack is real. Without it this becomes a dropped instance and moves to the excluded list.
- Risk: high.
- Effort: L.
- Smallest test: a diagnostic that reads back, per rehydrated mesh, the number of frames until an instance first names it.

**C11. Reduce lock traffic on RT binds.** Label: new.
- Mechanism: cache the heap-slot scan per frame generation and read the structure map without the global mutex on the bind path.
- Location: `rt.rs:1787-1858`, `2573-2646`.
- Expected effect: less waiting between recording threads in burst frames. Confidence low.
- Quality: none.
- Risk: lifetime bugs.
- Effort: M.
- Smallest test: lock time in `hitch attribution` for hitch frames.

**C12. Record rehydrate builds on a compute queue.** Label: new. A top level built in the same frame still has to wait for them, Radeon build paths are fragile, and the lighting fix needs the ordered queue. Confidence very low, risk high, effort L. Not recommended before C1 and C2 have evidence.

### Gaps
- No candidate has a measurement. Step 0 is required to rank them properly.
- The general claim that a fast build is materially quicker and a fast-trace build materially better to traverse on current Radeon drivers is unsourced here.
- Whether the console rehydrate is in fact cheap was not verified from console documentation.

### Excluded: quality trade-off
These would lower the ray-traced picture below the console and must not be recommended.
- A plain per-frame cap or deferral of BLAS builds. An instance whose BLAS has no host structure gets mask 0 (`rt.rs:1-98`), so its geometry disappears from shadows, global illumination and reflections until it is built.
- Skipping or delaying refits of dynamic meshes. The Linux branch's `skips_refit` does this only when the user has turned rays off.
- `JAXE_RT=off`, the F10 "Ray queries" toggle and the pause-rays diagnostic, which bind an empty top level (`docs/frame-work.md`, `rt.rs:1787-1858`).
- Lower shadow distance or fewer cascades (`JAXE_SHADOW_DISTANCE`, `JAXE_SHADOW_CASCADES`, per the switch index).
- Forced opacity in the ray-binning program, which `docs/amd/ray-binning-hangs.md` says changes how rays interact with glass, fences and foliage.
- The ordered-traversal experiment with a 16-step limit, which `release/AMD-lighting.md` says can miss deeper intersections.
- Fewer rays, shorter rays, clamped ray extents, instance-mask changes, distance culling of instances, or smaller RT buffers, including reflection layers below the console's preset.
- Widening `JAXE_DROP_UNBUILT_RT`. It is an existing AMD stability guard that skips a dispatch, and it loses that dispatch's lighting whenever it triggers.
- Plain multiplication in the probe optimiser, which `docs/probe-optimizer.md` says can turn a zero contribution into a NaN.

### Candidates
Ranked by expected effect on frame-time tails. Every effect is a hypothesis.

| Rank | Candidate | Prior art | Location | Expected tail effect (confidence) | Quality | Risk | Effort | Smallest matched test |
|---|---|---|---|---|---|---|---|---|
| 0 | Attribute RT share of hitch frames | exists (logs) | `docs/frame-lab.md:9-11`, `rt.rs:4994-5065` | none; decides the ranking | none | none | S | one bench drive, read `RT GPU time`, RT summary, `hitch attribution` |
| 1 | C1 fast builds for rehydrated meshes, later upgrade | new; switches exist, off | `rtfast.rs:68-111`, `rt.rs:3019-3067` | lower p99.9 at stream-in (low to medium) | none | medium; phase 2 replaces live BLAS | S, then L | `--variable JAXE_RT_FAST_BUILD` after reading `rt_preference_changed` |
| 2 | C2 keep host BLAS across stream-out | new; static reuse is default on | `rt.rs:1678-1701`, `rt/static_reuse.rs` | no builds on revisits (low to medium) | none if identity exact | high; identity, VRAM | L | counter of would-hit rehydrates on the route |
| 3 | C3 `tlas_fast` on Radeon | opt-in, unset | `rtfast.rs:88-95`, `rt.rs:344-370` | lower per-frame TLAS cost in dense scenes (low) | none | medium; doc advises against in lighting-fix profile | S | `--variable JAXE_RT_FAST_TRACE` |
| 4 | C4 pool per-call buffers, size-class scratch | new; exact-size pool default on | `rt.rs:4126-4154`, `4184`, `4299`, `4735` | fewer allocation stalls in burst frames (low to medium) | none | low | S to M | `buffer()` counters, engine-hash drive |
| 5 | C5 incremental live table | new; persistent upload default on | `rt.rs:1442-1594` | less CPU and lock hold in streaming frames (low to medium) | none | medium | M | timer around `live()` |
| 6 | C6 cache prebuild info | new | `rt.rs:3377-3464` | fewer driver calls per frame (low) | none | low to medium | S to M | `size_job` time per frame |
| 7 | C7 whole RT memory on cards with room | opt-in, unset | `sparse.rs:80-96`, `265-282` | no first-touch tile mapping stalls (low) | none | medium; VRAM | S | `--variable JAXE_RT_WHOLE` |
| 8 | C8 lighting monitor sampled or opt-in | default on for AMD | `flash.rs:153-272`, `328-400` | small constant removed (low) | none | low; loses diagnostics | S | `--variable JAXE_LIGHTING_MONITOR` |
| 9 | C9 packed exact reuse beyond RX 6000 and 7000 | opt-in; profile default on two series | `cardmem/radeon.rs`, `pieces/packed.rs` | more reuse hits, with added upload-path CPU (low) | none intended; evidence missing | medium; open hang report | S | `--variable JAXE_RT_EXACT_PACKED_REUSE` |
| 10 | C10 slack-aware build spreading | new | `rt.rs:3019-3067`, `4299-4371` | flatter bursts (low) | none only if slack is proven | high | L | first-reference delay diagnostic |
| 11 | C11 fewer locks on RT binds | new | `rt.rs:1787-1858`, `2573-2646` | less thread waiting (low) | none | medium | M | lock time in `hitch attribution` |
| 12 | C12 rehydrate builds on a compute queue | new | `rt.rs:4028-4047` | uncertain (very low) | none | high | L | not before C1 and C2 |
