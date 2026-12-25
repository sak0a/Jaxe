# GPU-side cost of Jaxe's translated and hand-replaced shaders: output-preserving optimizations

Static code audit of the fork at HEAD `ea616ed`, with the upstream clone (`origin/main`, `origin/linux`) used for comparison. Nothing was built, run or measured: this container has no GPU and no game. **Every expected effect below is a hypothesis.** Measured numbers are quoted only from the cited source and attributed to whoever measured them. Paths are relative to the repository root; links are relative to this file.

Two corrections to the brief, found while reading:

- `shaders/replace/` holds 178 files, not 163 (root files plus the subfolders `fast-cs/`, `finalgather/`, `lighting-history/`, `vignette/`).
- There are two disjoint families of 32 light-gather programs, which the code treats differently: `Gather_Classified_0..31` (`FOLDED_PROGRAMS`, [mod.rs:559](../../crates/jaxe-shader/src/emit/mod.rs)) and `GatherRaymarchedLocalLightsClassified0..31` plus `308ea2eba12a6cdb` (`SPLIT_RAYMARCHED`, [mod.rs:453](../../crates/jaxe-shader/src/emit/mod.rs)). The two lists share no hash (checked by intersecting them).

## 1. Why does each family of replacement shader exist, which were written for speed, and are those default or opt-in?

### Takeaway

Most replacements exist because the console program cannot run on a PC as translated: about 65 ray-tracing programs walk the console's own BVH in software, and the replacement swaps each walk for a host DXR inline ray query. A second group fixes vendor-specific faults. Only three items were written for speed: the opt-in `fast-cs/` set (9 shaders, off by default), the default `7c1419b5888b6d38` light gather (1 of 32), and the default tiled-cascade shadow program `191ecaed66eea3b1`.

### Cited Findings

Inventory by family (counts from a shell pass over the folder; names from each file's header comment):

| Family | Members (examples) | Why it exists | Default or opt-in |
|---|---|---|---|
| RT shadow traces `RTShadowTrace32*` | 20 programs, 10k to 40k lines each; `ffd9788ba9fec033` (40,324 lines, 36 query sites), `1250dc0656b3c091` (38,872, 36), `fb515ca95d694c18` (37,483, 36), FarOnly and 1/2, 1/4, 1/8 RPP variants | Feature: console BVH walk replaced by `TraceRayInline`; candidate body is the alpha test of a non-opaque caster | Default |
| `RaytraceVBuffer_*` (reflections) | 6 programs; `6d7fe7745ab9c6d8` (12,073 lines, 7 sites) | Feature, same substitution | Default; `ray-binning-guard` variant auto on Navi 48/44 ([ray-binning-hangs.md](../../docs/amd/ray-binning-hangs.md)) |
| `ScreenProbes_TraceRays_*` | 8 programs; `0f9382de73901605`, `f76abe011ea678b3` (64 threads as two 32-lane waves, 13 barriers), `ca91c1392fd098a4`, `d5f6125b52723fc9`, ray-binning variants | Feature | Default |
| `*_GatherVBuffer*`, `GatherAlphaVBuffer*` | 6 programs; `3592426e3e9142d8` (9,001 lines, 9 sites), `b58eb3ca6ee46427` | Feature | Default; `JAXE_VERIFY_GATHER=1` selects a checking variant |
| `CS_TraceShadowRays_*`, `TraceShadowRays_*` | 7 programs with `.interface` files | The console program does not translate at all | Default; `JAXE_RADEON_LIGHTING=1` overlays two of them |
| Distant-light shadows, deferred gather, PPR, collision, laser, irradiance-cache shadow traces | about 15 programs | Feature | Default |
| Local shadow atlas, tiled shadow classification, projected-decal resolve, water transmission, underwater mask | about 15 programs | Correctness and vendor workarounds | Default |
| Final picture pass `7c649c422f6208e4.pixel` | 1 (+ `vignette/` variant) | Correctness; vignette off unless `JAXE_VIGNETTE=on` | Default |
| `finalgather/`, `lighting-history/` | 2 + 2 | Radeon flicker guards | Opt-in via `JAXE_FINAL_GATHER_0/1`, `JAXE_GI_HISTORY`, `JAXE_GI_NORMALS` (set by the Radeon lighting profile) |
| Speckle filter (`motion_denoise.hlsli`) | variants | Image filter | Opt-in, `JAXE_MOTION_DENOISE`, off |
| **`7c1419b5888b6d38` `CS_Gather_Classified_4`** | 1 of 32 | **Speed**: march constants read once into group-shared memory | Default |
| **`191ecaed66eea3b1` `CS_ShadowRenderTiledCascades`** | 1 | Speed and structure | Default |
| **`fast-cs/`** | 9 | **Speed**: structured rewrites, native wave32, fewer barriers | **Opt-in**, `JAXE_FAST_COMPUTE_SHADERS`, off |

- The replacement contract is "you replace the code, not the interface": group size stays the console's, and host waves are 32 lanes. [README.md](../../shaders/replace/README.md)
- RT shadow traces state their substitution and what is not proven: "the host's stop never ends a ray the console would not have ended; it may let one go on that the console would have ended", followed by a "Not established" list. [1250dc0656b3c091.compute.hlsl:1-75](../../shaders/replace/1250dc0656b3c091.compute.hlsl)
- `CS_Gather_Classified_4` is "one of 32 programs of one source"; "a frame dispatches seven of them, each indirect over the tiles of its class". The console "reloads its descriptors (78 s_load) and constants (106 s_buffer_load) at each step"; the translation reads them at each step for each lane; the replacement computes every dispatch-constant value once "into the 247 group-shared dwords march_k, with one barrier before any branch". Its results were not compared by running ("Not established"). [7c1419b5888b6d38.compute.hlsl:48-110](../../shaders/replace/7c1419b5888b6d38.compute.hlsl)
- `JAXE_FAST_COMPUTE_SHADERS` is "Opt-in … (off by default)": unset or `0` disables; `1`/`on`/`all` loads every compute `.dxil` from `fast-cs\`; a comma-separated hash list loads only those. [shader_replace.rs:385-448](../../crates/jaxe-gpu/src/shader_replace.rs)
- The fast-cs overlay is applied last, after the Radeon lighting, FinalGather and history overlays. [shader_replace.rs:1029-1080](../../crates/jaxe-gpu/src/shader_replace.rs)
- The Radeon lighting profile enables exactly one fast-cs shader, the radix sorter: `$e.JAXE_FAST_COMPUTE_SHADERS = 'b1317a69b11072be'`, and strips all-mode and four hashes (`2dc364df5d3278b8`, `940c2635dc1312f4`, `34fb51b8a0312e82`, `f0c91b4d2578f5bf`) because they would overwrite the guarded FinalGather and history shaders. [jaxe.ps1:894, 924-931](../../release/jaxe.ps1), [AMD-lighting.md:9](../../release/AMD-lighting.md)
- fast-cs headers say they were ported from another port project's replacement set and carry that project's timings, hardware not stated: `2dc364df5d3278b8` "#1 compute shader in Sprint 6 (0.278 ms avg / 0.482 ms max, 18/24 windows)"; `940c2635dc1312f4` "0.243 ms avg / 0.458 ms max"; `34fb51b8a0312e82` "0.207 ms avg / 0.318 ms max"; `f0c91b4d2578f5bf` "0.160 ms avg / 0.271 ms max"; `0908c3a85098c08c` "0.113 ms avg / 0.150 ms max"; `a25ed0e3d4d521ba` "0.104 ms avg / 0.197 ms max". [fast-cs/](../../shaders/replace/fast-cs)
- One fast-cs file is declared not bit-exact: "Structured -O3 port of the flat shader. Rounding can differ in the filter taps." [fast-cs/191ecaed66eea3b1.compute.hlsl:12](../../shaders/replace/fast-cs/191ecaed66eea3b1.compute.hlsl)
- Replacements are compiled with dxc `-HV 2021 -O3 -Qstrip_reflect`, target `cs_6_6`. [build.rs:13-17, 180-195](../../apps/jaxe/build.rs)
- On Linux (Vulkan, separate SPIR-V translator) the upstream project measured its rewritten-shader set on an RX 9070 XT with a Ryzen 7 9800X3D at 1920x1080, FSR 4 Native AA, one lap each: before 69.3 fps average, 52.4 fps 1% low, 19.2 ms p99; with all rewritten shaders 70.6, 56.5 and 18.3 ms; "none was slower than the original by more than 0.007 ms, so RDNA 4 cards now use all of them". That page also says "Nothing here has been measured on Windows yet" and, for Windows, "Compare them shader by shader before leaving one off." [upstream linux/FINDINGS.md:12-36](https://github.com/JaxeMaster/Jaxe/tree/linux/linux), [linux-findings.md:5-10](../../docs/linux-findings.md)

### Inferences

- The speed-motivated set that is off by default on Windows is the largest ready-made item in this area: the code exists, the Linux build already defaults it on for RDNA 4, and Windows has no recorded matched measurement.
- Four of the nine fast-cs shaders replace the same hashes as the guarded Radeon-lighting variants, so "all" is not a safe value under that profile. Per-hash qualification is the only route that respects both.
- The RT families are large decompiled translations. They were written to be correct, not small, so mechanical redundancy in them (see question 3) is plausible.

### Gaps

- Whether the Linux "rewritten shaders" are the same nine programs as the Windows `fast-cs/` folder was not compared file by file. The upstream linux branch carries a `shaders/replace/fast-cs` folder with 10 entries, but its use by `display.fast_shaders` was not traced.
- No source states that the eight other fast-cs shaders are bit-identical to the translation. Their headers describe structure changes ("skips blur loops that evaluate to exact 0.0f", "removes redundant re-loads"), not an output comparison.
- The hardware and scene behind the fast-cs header timings are not stated in the files.

## 2. Which large compute passes have data-dependent loops whose cost can jump in specific scenes and drive 1% lows?

### Takeaway

By static evidence, the most likely tail drivers are the two light-gather families (raymarch loops bounded only by transmittance, distance or 10,000 steps; register-starved on AMD), the RT shadow traces (per-candidate alpha-test body with a texture sample, up to 36 query sites), and the screen-probe ray traces (`FORCE_NON_OPAQUE` sites run a body on every candidate). No per-pass timing exists in the repository for Windows, so this ranking is a hypothesis until `JAXE_CARD_TIMES` percentiles are collected.

### Cited Findings

- **`Gather_Classified_*`**: group 8x4; the march samples five 3-D volumes plus shadow compares per step and ends on transmittance, distance, or "after its 10000th pass". [7c1419b5888b6d38.compute.hlsl:1-110](../../shaders/replace/7c1419b5888b6d38.compute.hlsl). The translator comment calls them "the slow 20 ms passes": "with the iteration limit at the jump back, the host's compiler kept the whole program's values live in each loop (192 VGPRs where 144 do on AMD)". [mod.rs:556-559](../../crates/jaxe-shader/src/emit/mod.rs)
- Their indirect dispatch is bounded at "at most 9,180 [groups] at 2160p" per program. [indirect.rs:576-580](../../crates/jaxe-gpu/src/indirect.rs)
- **`GatherRaymarchedLocalLightsClassified0..31` and `308ea2eba12a6cdb`**: "RGA 2.15, gfx1100: 256 VGPRs and 816 to 1,920 bytes of scratch as they were; 140 to 144 and none split (192 to 203 with the loop limits alone)" (static compiler output recorded by the contributor named in the comment). [mod.rs:447-452](../../crates/jaxe-shader/src/emit/mod.rs)
- **`CS_ScreenProbes_ActivateRays`** (`39f0e9aeb156a61c`): "RGA 2.15, gfx1100: 256 VGPRs, 3,744 bytes of scratch and 127,594 instructions as it was; 88, none and 28,288 split". [mod.rs:436-445](../../crates/jaxe-shader/src/emit/mod.rs)
- **RT shadow traces**: each site is `TraceRayInline(..., RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH, mask, ray)` then `while (rq.Proceed())` with a cap of 65,535 candidates and a call to `siteN_commits(...)` for non-opaque triangles. [1250dc0656b3c091.compute.hlsl:6960-7010](../../shaders/replace/1250dc0656b3c091.compute.hlsl). The body does table loads, eight scalar buffer loads, one `SampleLevel` through `NonUniformResourceIndex`, and a software float-to-half conversion before the threshold compare. [1250dc0656b3c091.compute.hlsl:170-289](../../shaders/replace/1250dc0656b3c091.compute.hlsl)
- **Screen-probe traces**: sites 2 and 3 use `RAY_FLAG_FORCE_NON_OPAQUE`, so every candidate runs the body; "with the walks goes the translation's bound on their loops (4096 passes)". The tail loop runs up to 4,096 passes with 10 `GroupMemoryBarrierWithGroupSync` per pass. [0f9382de73901605.compute.hlsl:1-75, 3341-3400](../../shaders/replace/0f9382de73901605.compute.hlsl)
- **Large fixed-size passes** (cost scales with resolution, not content): `FinalGather_0_1_1_0` "115,200 at 1440p", `TemporalResolve2_Opaque_FrameStatistics` and `ProjDecalReduceClassification_Scalarized` "129,600 at 2160p" groups. [indirect.rs:594-600](../../crates/jaxe-gpu/src/indirect.rs)
- **`CS_ShadowRenderTiledCascades`** (`191ecaed66eea3b1`): 6,550 lines, `numthreads(256,1,1)`, 95 sample sites (PCSS and a contact-shadow march). **`ptfx_CS_lightAtlas_Sprite`** (`2561af9577c47289`): 10,036 lines, 76 sample sites, 7 barriers. (Shell inventory of [shaders/replace/](../../shaders/replace).)
- The repository's own tool for per-pass GPU time is `JAXE_CARD_TIMES`: "Top timestamp zones per queue on one recording frame in sixteen". [scene-diagnostics.md](../../docs/scene-diagnostics.md)
- AMD's public guidance for RDNA ray tracing: "Stop traversing after first hit for opaque shadows", "Skip procedural and non-opaque primitives when you can with explicit ray flags", "Avoid using too much groupshared memory in your ray tracing shaders", "Always have just 1 active RayQuery object in scope in your shader at any time". [AMD RDNA performance guide](https://gpuopen.com/learn/rdna-performance-guide/)

### Inferences

- Scene dependence, by mechanism: light gathers scale with tiles per class and march length (many local lights, fog and volumes, night city); RT shadow traces scale with ray count times non-opaque candidates per ray (foliage, fences, wire meshes near many shadow-casting lights); screen-probe traces scale with candidates per ray in dense geometry; the particle light atlas scales with effects on screen.
- A program at 192 to 256 VGPRs with scratch memory runs few waves at once on RDNA. A scene that multiplies its work therefore multiplies an already slow pass, which fits the pattern of a tail spike better than a fixed-cost pass does.
- The fixed-size passes (FinalGather, TemporalResolve) raise every frame equally. They matter for the average and the floor, less for the gap between average and 1% low.

### Gaps

- No Windows per-pass timing percentile is recorded in the docs read. The first measurement to take is `JAXE_CARD_TIMES` over the drive lap in a diagnostic run (not in the matched benchmark runs), reporting p50/p99 GPU ms per named pass. Without it the ranking in this section is unverified.
- Which seven of the 32 `Gather_Classified` programs a frame dispatches in a given scene is not recorded.
- How often the 65,535-candidate cap or the 10,000-step cap is approached in play is unknown.

## 3. What does the translator's optimizer already do, and which output-preserving transforms are missing?

### Takeaway

The translator has two optimizers. The older one (dead code, folding, value reuse, branch facts, in-block load reuse, immutable buffer-read reuse) is what RX 6000 and any launch without the launcher get. The newer one adds wide and dominated raw loads, loop-invariant hoisting of pure operations, heap-handle hoisting, wave-read folding and waterfall collapse, and is on for RX 7000/9000 through the launcher. Missing or partial: reuse of identical read-only texture reads across blocks, hoisting of reads, hoisting for the register-starved gathers (deliberately off), an exact subset of the legacy multiply, batching of wave-half exchanges, and any of the new passes on RX 6000.

### Cited Findings

Pass inventory:

- Pass bits: `DEAD`=1, `FOLD`=2, `REUSE`=4, `FACTS`=8, `LOADS`=16, `FIRST`=32, `FIXED`=64, `INT_RANGE`=262144, `IDIOMS`=524288, `GUARDS`=1048576, `WIDE`=2097152, `DOM_LOADS`=4194304, `NEW`=1<<23. "Float algebra and contraction require fast math. The other transformations are exact." [opt.rs:1-107](../../crates/jaxe-shader/src/emit/bitcode/opt.rs)
- Pipeline with `NEW`: up to six rounds of merge, select-tree simplification, prune, CFG simplification, `coalesce_raw_loads`, `hoist_loop_invariant` (only when `hoist_loops()`), `hoist_heap_handles`, `fold_uniform_wave_reads`, `collapse_invariant_wave_waterfalls`, `rewrite_interval_scan_loops`; then descriptor placement, diamond folding, `dedup_barriers`. Without `NEW` the old optimizer runs: merge, prune, drop dead. [opt.rs:714-848](../../crates/jaxe-shader/src/emit/bitcode/opt.rs), [opt_old.rs:478-496](../../crates/jaxe-shader/src/emit/bitcode/opt_old.rs)
- Reads are classed `Pure` / `Reads` / `Lanes` / `Writes`; only `cbufferLoadLegacy` and `getDimensions` are `Pure`. [opt.rs:669-702](../../crates/jaxe-shader/src/emit/bitcode/opt.rs)
- `merge` reuses `Reads` across blocks only when `fixed_read` holds (raw or typed buffer loads from a buffer the program does not store to, or host tables) or through `DOM_LOADS` for raw loads; other reads are merged only inside one block up to the next write. [opt.rs:3798-3842, 4354-4646](../../crates/jaxe-shader/src/emit/bitcode/opt.rs)
- `hoist_loop_invariant` moves only `Pure` instructions, needs an existing preheader that ends in an unconditional branch to the header, and does not create one. [opt.rs:6120-6267](../../crates/jaxe-shader/src/emit/bitcode/opt.rs)
- Hoisting is off for `FOLDED_PROGRAMS` and, when splitting is asked, for `SPLIT_RAYMARCHED`: "a value made before a loop holds its registers all through it, and these are the programs that lack registers". `JAXE_HOIST_LOOPS=all` restores the earlier behaviour. [mod.rs:236-262](../../crates/jaxe-shader/src/emit/mod.rs)
- `JAXE_SPLIT_JOINS`: `1` covers `ActivateRays`, `2` adds the 33 raymarched gathers, `all` every compute program. [mod.rs:398-452](../../crates/jaxe-shader/src/emit/mod.rs). The documented Auto behaviour applies splitting to ray activation only, and "Earlier RX 9070 XT trials did not establish a repeatable frame-rate gain". [probe-optimizer.md](../../docs/probe-optimizer.md)
- Defaults on Windows without a switch: `JAXE_UNIFORM_LOADS` on ("CS 6697dff1 198 -> 192 VGPRs, 7 -> 8 waves", "measured on an RX 7900 XT"), `JAXE_JOIN_EDGES` on ("CS 8cb27ccf 144 -> 72 VGPRs"), loop folding mode 3, `JAXE_FAST_FP` off, RDNA float forms `EXACT` = max/min, med3, fract. [mod.rs:222-309, 505-560, 743-778](../../crates/jaxe-shader/src/emit/mod.rs)
- Wave handling: console wave64 programs whose cross-lane code stays inside 32-lane halves run as `WaveSize(32)` halves; small native wave32 groups on AMD hosts that default to wave64 declare `WaveSize(32)` unless `JAXE_AUTO_WAVE=0`; mesh programs get `WaveSize(32)` with `JAXE_MESH_WAVE32`, which the launcher sets on RDNA together with `JAXE_RT_FAST_TRACE=1`. [lower.rs:467-485, 18460-18467](../../crates/jaxe-shader/src/emit/lower.rs), [jaxe.ps1:1796](../../release/jaxe.ps1)
- Loop limits: 4,096 passes for wave loops and compute, 128 for pixel, 256 for mesh; loops that count to a literal are exempt. [lower.rs:1056, 17051-17060](../../crates/jaxe-shader/src/emit/lower.rs), [counted.rs](../../crates/jaxe-shader/src/emit/counted.rs)
- Half precision: `OPT_F16_OPS` is documented exact; `OPT_F16_RNE` corrects the host's rounding; `OPT_F16_MAD` notes "the widened fallback can round the sum twice". [mod.rs:716-799](../../crates/jaxe-shader/src/emit/mod.rs)
- Legacy multiply (`0 x anything = 0`): exact form is two compares, an or, a select and the product; a value times itself is already emitted as the plain product. `OPT_PLAIN_LEGACY_MUL` (256) is "for measuring, not exact"; `OPT_SCRUBBED_LEGACY_MUL` (512) differs for NaN sources and the sign of zero; `rdna::LEGACY` "can give -0 for the console's +0; not exact, so not on by default". [lower.rs:6659-6688](../../crates/jaxe-shader/src/emit/lower.rs), [mod.rs:665-684, 762-766](../../crates/jaxe-shader/src/emit/mod.rs)
- The optimizer has a finite-range analysis (`bounded`) and a unit-interval test, used today for max/min. [opt.rs:1264-1325, 3111, 3414](../../crates/jaxe-shader/src/emit/bitcode/opt.rs)

Defaults by GPU family (mask values from the launcher; the bit decoding is my arithmetic against the constants above):

| Host | `JAXE_SHADER_OPT` | Decoded | Source |
|---|---|---|---|
| No launcher, switch unset | all old passes | `NEW` and its passes off | [mod.rs:598-652, 865](../../crates/jaxe-shader/src/emit/mod.rs) |
| RX 6000 | 196863 = 0x300FF | old optimizer + native f16 + f16 ops + f16 RNE | [jaxe.ps1:1865](../../release/jaxe.ps1) |
| RX 7000 | 16716031 = 0xFF10FF, plus 0x1000000 | `NEW` and all new passes; native half MAD | [jaxe.ps1:1865-1868](../../release/jaxe.ps1) |
| RX 9000 | 16716031 plus 256 | `NEW` and all new passes; **plain legacy multiply** | [jaxe.ps1:1865-1871](../../release/jaxe.ps1) |
| Other vendors | 200959 = 0x310FF | old optimizer + exact max/min by compare | [jaxe.ps1:1865](../../release/jaxe.ps1) |

- Launcher comments (the project's own measurements): new optimizer on RX 9000 "44.7 against 42.9 fps average over 4 interleaved bench runs each, better 1% lows (12-15)"; RX 6000 "back to its tested 196863. With the optimizer bits the AMD compiler faulted on ~90 compute programs (amdxc64 access violation) and precompile stopped at 96-97% on RX 6900 XTs"; plain legacy multiply "60 against 54 fps on an RX 9070 XT (2026-12-23). Not on other cards: there an infinity times zero could spread through the indirect light". [jaxe.ps1:1856-1871](../../release/jaxe.ps1)

Redundancy observed in hand-replaced shaders:

- Three replacement files carry a "Slots:" note saying list reads were hoisted to the nearest dominating point ("84 reads of the lists became 24, 53 reads of these slots' shifts 12. The lists do not change within a dispatch"). [3592426e3e9142d8.compute.hlsl:15-21](../../shaders/replace/3592426e3e9142d8.compute.hlsl). The other 81 compute replacements carry no such note.
- The RT shadow traces were not treated: `1250dc0656b3c091` has 620 textual `table_lists.Load` sites and 468 `view_shifts.Load` sites; `ffd9788ba9fec033` 651 and 485; `fb515ca95d694c18` 588 and 454. Inside the candidate body the same address is loaded three times (`b5`, `b14`, `b19`), with its shift three times (`b7`, `b16`, `b21`). [1250dc0656b3c091.compute.hlsl:184-200](../../shaders/replace/1250dc0656b3c091.compute.hlsl)
- Each query site declares its own `RayQuery` object: 36 in `1250dc0656b3c091`, 8 statics in `3592426e3e9142d8`. The translator likewise emits one `allocateRayQuery` per site. [3592426e3e9142d8.compute.hlsl:238-245](../../shaders/replace/3592426e3e9142d8.compute.hlsl), [rayquery.rs:360](../../crates/jaxe-shader/src/emit/rayquery.rs)
- Several RT replacements keep a 512-dword group-shared array that is only stored to: in `3592426e3e9142d8` all eight uses of `_67[...]` are stores of `4294967295u`; in `9ac4b1d124bf5473` all three uses of `_47[...]` are. In `1250dc0656b3c091`, `fb515ca95d694c18`, `ffd9788ba9fec033` and `43ce3255529b200a` the array is declared and never referenced. [3592426e3e9142d8.compute.hlsl:234, 813-8216](../../shaders/replace/3592426e3e9142d8.compute.hlsl)
- The screen-probe tail loop does four wave-half exchanges per pass, each as write, barrier, read both halves, barrier, plus two more barriers: 10 per pass. The first two exchanges write values that do not depend on each other's result, and so do the third and fourth. [0f9382de73901605.compute.hlsl:3341-3400](../../shaders/replace/0f9382de73901605.compute.hlsl). The same 13-barrier layout is in `f76abe011ea678b3`, `ca91c1392fd098a4`, `d5f6125b52723fc9`.
- Prior art for barrier reduction: `BATCHED_LANE_READS` ("2 barriers instead of 54" for one irradiance-cache program) and `dedup_barriers`. [by_hash.rs](../../crates/jaxe-shader/src/emit/by_hash.rs), [opt.rs:848](../../crates/jaxe-shader/src/emit/bitcode/opt.rs)
- AMD guidance on group shape: "Make the workgroup size a multiple of 64 to obtain best performance across all GPU generations"; for ray tracing "Use an 8×4 threadgroup size to optimally use the RDNA WGP". [AMD RDNA performance guide](https://gpuopen.com/learn/rdna-performance-guide/)

### Inferences

- **Dispatch tiling cannot be changed safely.** Group counts come from the title, often from indirect records written by other title programs, so a different `numthreads` changes which thread shades which pixel unless the writers change too. The exact route already in use is narrower: declare `WaveSize(32)` and drop the two-half emulation where cross-lane code allows it (fast-cs does this by hand for `f0c91b4d2578f5bf` and `2dc364df5d3278b8`).
- **Texture-read reuse across blocks is a real gap.** A read-only texture cannot change during a dispatch, so an identical `Load` or `SampleLevel` in a dominated block returns the same value. This is exact only if the layer never binds one subresource as both a read view and a write view in the same dispatch; the lighting notes mention "alias sharing", so this must be proven per binding, not assumed.
- **Whether the duplicated loads in RT bodies survive to the GPU is unknown.** dxc at `-O3` may already merge read-only calls in dominated blocks, and the driver's compiler may too. A disassembly of the built `.dxil` (`dxc -dumpbin`, count `rawBufferLoad` calls in the body) settles this without a GPU.
- **An exact legacy-multiply subset exists in principle.** The plain product equals the legacy result when neither factor can be infinite or NaN and a zero product cannot be negative zero (both factors proven to have a clear sign bit, for example a value times itself, an absolute value, or an unsigned-to-float cast). The existing `bounded` analysis gives the first half. The project's 60-against-54 fps figure for the inexact plain form on RX 9070 XT suggests the select chain is costly, so a proven subset could recover part of that on cards where the plain form is rejected. How large the provable subset is cannot be known without counting over the shader corpus.
- **RX 6000 runs without loop hoisting, wide loads or dominated loads.** The blanket attempt was withdrawn for compiler faults in about 90 compute programs. A deny list of the faulting hashes, or an allow list of proven ones, is the per-program route the codebase already uses elsewhere (`gather_opt.rs` for two programs).
- **Hoisting for the gathers trades registers for work**, which is why it is off. The hand-written `march_k` approach avoids that by parking constants in group-shared memory. The same idea could be a translator rule for dispatch-constant reads in `FOLDED_PROGRAMS`.

### Gaps

- No count of how many translated programs contain identical cross-block texture reads; `tools/shader_corpus.py` could produce it after a prototype.
- Whether the AMD driver gives each `allocateRayQuery` its own live state when the objects' lifetimes do not overlap is not documented in the sources read; only an offline compile (RGA: VGPRs, scratch bytes) of both forms would show it.
- Whether dxc removes store-only group-shared arrays at `-O3` was not checked (needs the built `.dxil`).
- Whether `OPT_F16_MAD` or the widened fallback matches the console's result is not stated.
- Why `JAXE_SPLIT_JOINS=2` is not the default for the raymarched gathers is not recorded in any doc read; only the ray-activation trials are documented.

## 4. Are there passes the console runs that are wasted on PC and can be skipped with no visible change?

### Takeaway

The obvious console-only work is already skipped: the console's BVH builder programs are never created or run, and the title's own upscaler is answered by the host one. No further skippable pass could be established by reading code alone. The remaining candidates need a reader trace before they can be called safe.

### Cited Findings

- The console's BVH builder compute programs are hooked and answered by host acceleration structures; they are not compiled or dispatched. [bvh.rs](../../crates/jaxe-gpu/src/bvh.rs), [draw.rs](../../crates/jaxe-gpu/src/draw.rs)
- `JAXE_RT_FAST_TRACE`: prefer-fast-trace on the top level and never-refitted bottom levels, "Same geometry, same picture: a slower build, a faster trace"; set to 1 on RDNA by the launcher. [rtfast.rs](../../crates/jaxe-gpu/src/rtfast.rs), [jaxe.ps1:1796](../../release/jaxe.ps1)
- Empty indirect lists are skipped on RDNA 4 (`JAXE_SKIP_EMPTY_LISTS`). [rdna4-rendering.md](../../docs/rdna4-rendering.md)
- `JAXE_PRESENT_CAP`: "Without it the console's 4K interface plane is presented on every PC and Windows scales it down every frame. On since 2026.12.14.1 for RX 9000 and for RX 6000 / 7000 under 10 GB". [jaxe.ps1:9256](../../release/jaxe.ps1)
- Upstream's Linux list of what did not help includes compression for compute-written images, grouping draws by material, sky compute beside graphics and structure builds beside graphics. It also reports "One pass alone sends 358 dispatches of a single group" and a per-dispatch cost of "about 0.76 µs on a compute queue and 0.18 µs on the graphics queue", with the note "Worth a test on RDNA 4: move the runs of small dispatches to the graphics queue" (their measurement, Linux). [linux-findings.md:11](../../docs/linux-findings.md)
- The translator's per-site ray counters are written in diagnostics builds only ("a site with a candidate body (diagnostics builds) counts the lanes that traced, the candidates, the commits"), and `1250dc0656b3c091` contains no counter write. [sites.rs:334-337](../../crates/jaxe-shader/src/emit/sites.rs)
- Some RT replacements keep a store-only group-shared array left over from the console walk (see question 3 and candidate C10).

### Inferences

- Candidates that would need a reader trace before any change: the frame-statistics half of `TemporalResolve2_Opaque_FrameStatistics` and `CS_GatherDensityAreaForReadBack` (its name says the CPU reads it back, so it is probably needed). If nothing on the host reads an output, the write is dead; if the title reads it back, it is not.
- The 358 single-group dispatches are a queue-placement question, not a shader question. It is listed here only as a cross-reference for whoever owns scheduling.

### Gaps

- No reader trace was done for any console statistics buffer, so nothing in this section is proposed as a skip.
- Whether presenting at monitor size instead of the console's 4K plane changes the picture on a sub-4K monitor was not examined; it belongs to presentation, outside this scope.

## 5. Do Auto VRS and "delaying pixel rejection" (commit ddf8a74) alter the picture?

### Takeaway

**Auto VRS is a quality trade.** It shades eligible geometry draws at 2x1 (or 2x2 if forced) when the card is saturated, and it is on by default for supported RX 6000 cards only. **Delayed pixel rejection is not a quality trade by design**: it is a correctness fix for one pixel program under the RX 6000 guard that keeps both coverage decisions and only postpones the discard so neighbours remain for texture derivatives. Its doc still asks for a visual check.

### Cited Findings

- VRS is "Experimental per-draw shading for RX 6000". It is active only on RDNA 2 with VRS tier 1 or higher, when `JAXE_VRS` is `1`/`2x1`/`2`/`2x2`, or automatically when `JAXE_VRS` is empty or `auto` and the RX 6000 card profile is enabled. Auto goes to 2x1 after three samples with GPU busy at or above 96%, frame time at or above 28 ms and a queue wait of at least 1 ms, and returns to native after six samples below 85% busy, below 21 ms, or below 0.25 ms wait. It applies `RSSetShadingRate` to indexed draws with at least 96 indices, depth write, two or more render targets and a viewport of at least 640x360, on pipelines classed as coarse geometry. [vrs.rs](../../crates/jaxe-gpu/src/draw/vrs.rs)
- "Supported RX 6000 cards can independently enable 2×1 shading for eligible draws under sustained load. Set `JAXE_RX6000_AUTO=0` to disable adaptive shading". [RX6000.md](../../release/RX6000.md)
- Commit `ddf8a74` adds `defer_alpha_clip` for pixel program `a5650efaef2741c6` only when the RX 6000 pixel guard is active, translating it with rejection deferred to the end. "The RX 6000 guard defers rejection in `a5650efaef2741c6` while keeping the alpha cutout and distance fade. Check that thin cutouts and fading objects still look right." [by_hash.rs](../../crates/jaxe-shader/src/emit/by_hash.rs), [AMD_CRASH_FIXES.md](../../docs/amd/AMD_CRASH_FIXES.md)
- AMD notes that some features "can cause VRS fill rate to drop to 1×1". [AMD RDNA performance guide](https://gpuopen.com/learn/rdna-performance-guide/)

### Inferences

- Under the stated quality floor, Auto VRS should be off (`JAXE_VRS=0` or `JAXE_RX6000_AUTO=0`, noting the second also turns off other RX 6000 adaptations) on any RX 6000 run meant to match the console picture. This costs performance exactly in the saturated frames where it engages, so it will make RX 6000 tails worse, not better. It is recorded under "Excluded".
- Deferred rejection makes rejected pixels run to the end of the program, a small extra shading cost for one material on RX 6000. It has no effect on RX 7000/9000.

### Gaps

- No hardware confirmation that the deferred-rejection material looks right is recorded.
- The size of the VRS effect on RX 6000 frame-time tails is not recorded in the docs read.

## Excluded: quality trade-off

These lower or may lower picture exactness. They are listed so that nobody mistakes them for free wins.

| Item | Switch and current default | Why excluded |
|---|---|---|
| Auto VRS 2x1 / 2x2 | `JAXE_VRS` auto; on for supported RX 6000 | Coarser pixel shading on geometry draws |
| Plain legacy multiply | `JAXE_SHADER_OPT` bit 256; **on by default on RX 9000** via the launcher | "not exact": zero times infinity gives NaN. The probe-optimizer doc warns it "can turn a zero contribution into a NaN". Already shipping, so flag for review against the quality floor |
| Scrubbed legacy multiply | bit 512; off | Differs for NaN sources and the sign of zero |
| `rdna::LEGACY` | `JAXE_RDNA_FLOAT` bit 2; off | Can give -0 for the console's +0 |
| Plain max/min | bit 2048; off | Sign of zero |
| Fast math | `JAXE_FAST_FP`; off | Reordering and contraction change rounding beyond one operation |
| `fast-cs/191ecaed66eea3b1` | part of `JAXE_FAST_COMPUTE_SHADERS=1`; off | "Rounding can differ in the filter taps": rounding only, but in shadow filtering; needs an image comparison before use |
| Speckle filter | `JAXE_MOTION_DENOISE`; off | "small details can soften" |
| Depth of field off, vignette off | launcher defaults | Deviations from the console picture already shipping; restoring them costs time |
| Lower loop limits, shorter shadow distance, lower ray counts | various | Change results |
| `fast-cs` in all-mode under Radeon lighting | stripped by the launcher | Overwrites the flicker guards |

## Candidates

All effects are hypotheses. "Matched test" means the protocol in [protocol.md](../../.agents/skills/jaxe-performance/references/protocol.md): matched release builds with `--features bench`, built-in drive, two ABBA blocks (A1 B1 B2 A2, A3 B3 B4 A4), `compare.py`, limits of 3% fps, 8% p95, 12% p99, 15% p99.9, hitch and freeze counts, and a separate visual review of A, unchanged A and B. For hand-edited shaders, A and B can be two replacement folders selected with `JAXE_SHADER_REPLACE=<folder>` on one build.

**Step 0, before any of these:** collect `JAXE_CARD_TIMES` per-pass GPU time (p50 and p99) over the drive lap and one light-dense night scene, in diagnostic runs. This turns the ranking below from a guess into a measurement.

### Details

**C1. Split joins for the raymarched light gathers.** Label: exists as opt-in switch `JAXE_SPLIT_JOINS=2`, default off (Auto splits ray activation only).
- Mechanism: emits joins so the driver's compiler does not keep every value live through the loops. Recorded static result on gfx1100: 256 VGPRs and 816 to 1,920 bytes of scratch become 140 to 144 and none.
- Location: [mod.rs:398-452](../../crates/jaxe-shader/src/emit/mod.rs).
- Tail effect: potentially large in scenes with many local lights, if these passes are a top p99 contributor. Confidence low to medium: the static register numbers are recorded, a frame-time gain is not.
- Quality: none by construction; the source states every loop in these programs is bounded far below the folded limit. Not verified by running.
- Risk: driver compiler faults (seen on RX 6000 with other optimizer changes); cache invalidation and a full recompile; hoisting turns off for these programs when splitting is on.
- Effort: S.
- Test: `compare.py $root --variable JAXE_SPLIT_JOINS` (unset against `2`), drive lap plus a night-city route; confirm cold prepare completes on each card family; RGA compile of two of the 33 programs for gfx1030 and gfx1200.

**C2. Dispatch-constant hoist for the other 31 `Gather_Classified` programs.** Label: new (one of 32 exists by hand and is default; unmeasured).
- Mechanism: read the 78 descriptor slots and 106 constants once per group into group-shared memory instead of per step per lane, as `7c1419b5888b6d38` does. Either 31 more hand files or a translator rule for `FOLDED_PROGRAMS`.
- Location: [7c1419b5888b6d38.compute.hlsl:58-66, 135](../../shaders/replace/7c1419b5888b6d38.compute.hlsl); [mod.rs:559](../../crates/jaxe-shader/src/emit/mod.rs).
- Tail effect: potentially large; this is the family the source calls "the slow 20 ms passes" and seven run each frame. Confidence low: the existing instance has no recorded timing.
- Quality: exact (same values, read once).
- Risk: group-shared memory use and one more barrier per group; a hand port of 4,000-line files is error-prone.
- Effort: L by hand, M to L in the translator.
- Test: first measure the existing instance: two replacement folders, one without `7c1419b5888b6d38.compute.dxil`, `compare.py $root --variable JAXE_SHADER_REPLACE`; per-pass time from `JAXE_CARD_TIMES` in a diagnostic run. Proceed only if that shows a gain.

**C3. Qualify the fast-cs shaders one by one on Windows.** Label: exists as opt-in switch `JAXE_FAST_COMPUTE_SHADERS`, default off (Radeon lighting enables `b1317a69b11072be` only).
- Mechanism: native wave32 without the two-half emulation, fewer barriers, loads read once, loops that evaluate to exact zero skipped.
- Location: [shaders/replace/fast-cs/](../../shaders/replace/fast-cs); [shader_replace.rs:385-448, 1029-1080](../../crates/jaxe-gpu/src/shader_replace.rs).
- Tail effect: moderate; the upstream Linux measurement on RX 9070 XT was 0.39 ms a frame, 1% low 52.4 to 56.5 fps, one lap each. Confidence medium for RDNA 4 on Windows, low elsewhere.
- Quality: per shader. Exclude `191ecaed66eea3b1` until an image comparison passes (rounding differs). Exclude the four lighting hashes under the Radeon lighting profile. The rest claim equal output but have no recorded comparison.
- Risk: flicker regressions on Radeon lighting; vendor-specific faults.
- Effort: S per shader.
- Test: `compare.py $root --variable JAXE_FAST_COMPUTE_SHADERS`, unset against one hash at a time, starting with `0908c3a85098c08c`, `a25ed0e3d4d521ba`, `b1317a69b11072be`; RenderDoc replay output comparison with `tools/gpu_replay.py` for each.

**C4. Hoist and merge dispatch-constant loads in RT candidate bodies.** Label: new for the RT shadow family; the same transform exists in three gather files.
- Mechanism: read each table slot and shift once before the `Proceed()` loop, merge the eight consecutive dword loads into two wide loads.
- Location: [1250dc0656b3c091.compute.hlsl:170-289, 6960-7010](../../shaders/replace/1250dc0656b3c091.compute.hlsl) and the 19 sibling files.
- Tail effect: moderate to large in foliage and fence-heavy lit scenes, where the body runs once per non-opaque candidate. Confidence low: the compilers may already remove the duplicates.
- Quality: exact; the lists do not change within a dispatch.
- Risk: more live registers across the traversal.
- Effort: M (mechanical, 20 large files; better done in the generator that produced them).
- Test: static first: `dxc -dumpbin` of the built `.dxil`, count `rawBufferLoad` in one body before and after. If the count drops, run the matched test with two replacement folders on a foliage route.

**C5. Share one ray-query object among sites.** Label: new.
- Mechanism: sites with equal static flags whose results are consumed before the next trace reuse one `RayQuery`, following AMD's "just 1 active RayQuery object" guidance.
- Location: [rayquery.rs:360](../../crates/jaxe-shader/src/emit/rayquery.rs); [3592426e3e9142d8.compute.hlsl:238-245](../../shaders/replace/3592426e3e9142d8.compute.hlsl).
- Tail effect: moderate if the driver keeps state per object. Confidence low.
- Quality: exact (same rays, same flags).
- Risk: lifetimes must be proven not to overlap; a wrong merge corrupts hits.
- Effort: M.
- Test: RGA compile of one program in both forms (VGPRs, scratch). Only if that improves, a matched test.

**C6. New optimizer passes on RX 6000, per program.** Label: tried and rejected as a blanket default ([jaxe.ps1:1862-1864](../../release/jaxe.ps1)); per-program enablement is new.
- Mechanism: skip the roughly 90 compute programs that fault the AMD compiler and enable `NEW` for the rest.
- Location: [jaxe.ps1:1865](../../release/jaxe.ps1); [mod.rs:617-652](../../crates/jaxe-shader/src/emit/mod.rs).
- Tail effect: moderate on RX 6000 only; the project measured 44.7 against 42.9 fps and better 1% lows on RX 9000 for the same passes. Confidence low to medium.
- Quality: exact passes by the module's own statement.
- Risk: driver compiler crashes and stalled precompile; this is a stability change first.
- Effort: M.
- Test: full cold precompile on an RX 6900 XT to 100% with zero faults, then `compare.py $root --variable JAXE_SHADER_OPT`.

**C7. Exact subset of the legacy multiply.** Label: new; inexact relatives exist (bit 256 default on RX 9000, bit 512 and `JAXE_RDNA_FLOAT` 2 opt-in).
- Mechanism: emit the plain product when both factors are proven finite and sign-clear, using the existing `bounded` analysis plus a sign proof.
- Location: [lower.rs:6667-6688](../../crates/jaxe-shader/src/emit/lower.rs); [opt.rs:1264](../../crates/jaxe-shader/src/emit/bitcode/opt.rs).
- Tail effect: small to moderate on RX 6000/7000; could also let RX 9000 drop the inexact bit at lower cost. Confidence low: the provable share is unknown.
- Quality: exact when both proofs hold.
- Risk: an unsound proof reintroduces NaN or -0.
- Effort: M.
- Test: `tools/shader_corpus.py` to count rewritten multiplies; unit tests on the proof; then the matched test.

**C8. Reuse identical read-only texture reads across blocks.** Label: new.
- Mechanism: extend `merge` so a texture `Load` or `SampleLevel` with identical operands in a dominated block reuses the earlier value when no bound write view can alias the texture.
- Location: [opt.rs:3798-3842, 4354-4646](../../crates/jaxe-shader/src/emit/bitcode/opt.rs).
- Tail effect: small and broad. Confidence low.
- Quality: exact given the no-alias proof.
- Risk: alias sharing between read and write views; longer live ranges.
- Effort: M.
- Test: corpus count of merged reads, replay comparison, matched test.

**C9. Batch wave-half exchanges in the screen-probe tail loop.** Label: new; related prior art `BATCHED_LANE_READS`, `dedup_barriers`.
- Mechanism: write the two independent values of exchanges 1 and 2 to separate slots under one barrier pair, likewise 3 and 4: 10 barriers per pass become 6.
- Location: [0f9382de73901605.compute.hlsl:3341-3400](../../shaders/replace/0f9382de73901605.compute.hlsl) and three siblings.
- Tail effect: small to moderate; the loop count depends on distinct bin keys per group. Confidence low.
- Quality: exact (same values exchanged).
- Risk: a race if a read moves before its barrier.
- Effort: M.
- Test: two replacement folders, matched test on a dense interior route.

**C10. Remove store-only group-shared arrays from RT replacements.** Label: new.
- Mechanism: delete leftover 2 KB arrays that are written and never read, per AMD's advice to limit group-shared memory in ray-tracing shaders.
- Location: [3592426e3e9142d8.compute.hlsl:234](../../shaders/replace/3592426e3e9142d8.compute.hlsl), `9ac4b1d124bf5473`, and siblings.
- Tail effect: small. Confidence low; dxc may already drop them.
- Quality: exact.
- Risk: minimal.
- Effort: S.
- Test: `dxc -dumpbin` for the global; if present, remove and run the matched test.

**C11. Create loop preheaders and hoist immutable reads.** Label: new.
- Mechanism: let `hoist_loop_invariant` build a preheader when none exists and move `fixed_read` loads.
- Location: [opt.rs:6120-6267](../../crates/jaxe-shader/src/emit/bitcode/opt.rs).
- Tail effect: small. Confidence low.
- Quality: exact.
- Risk: register pressure, the documented reason hoisting was narrowed.
- Effort: M.
- Test: corpus count, RGA on the ten largest changed programs, matched test.

### Ranked table

| Rank | Candidate | Label | Expected tail effect (hypothesis) | Confidence | Quality impact | Effort | Smallest confirming test |
|---|---|---|---|---|---|---|---|
| 1 | C1 Split joins for raymarched gathers | Opt-in `JAXE_SPLIT_JOINS=2`, off | Large in light-dense scenes | Low to medium | None by construction | S | `compare.py --variable JAXE_SPLIT_JOINS`, night route |
| 2 | C2 March-constant hoist for 31 more gathers | New (1 of 32 exists) | Large if gathers lead p99 | Low | Exact | L | Measure the existing `7c1419b5888b6d38` against its translation first |
| 3 | C3 fast-cs per shader | Opt-in `JAXE_FAST_COMPUTE_SHADERS`, off | Moderate | Medium on RDNA 4, low elsewhere | Per shader; one has rounding differences | S each | One hash at a time, with replay comparison |
| 4 | C4 Load hoist in RT candidate bodies | New for RT shadows | Moderate to large in foliage scenes | Low | Exact | M | `dxc -dumpbin` load count, then matched test |
| 5 | C5 One ray-query object | New | Moderate | Low | Exact | M | RGA compile of both forms |
| 6 | C6 New passes on RX 6000 per program | Blanket rejected; per program new | Moderate, RX 6000 only | Low to medium | Exact | M | Fault-free cold precompile, then matched test |
| 7 | C7 Exact legacy-multiply subset | New | Small to moderate | Low | Exact with proofs | M | Corpus count, then matched test |
| 8 | C8 Texture-read reuse across blocks | New | Small, broad | Low | Exact with no-alias proof | M | Corpus count, replay comparison |
| 9 | C9 Batched wave-half exchanges | New | Small to moderate | Low | Exact | M | Two replacement folders, interior route |
| 10 | C10 Remove store-only group-shared arrays | New | Small | Low | Exact | S | `dxc -dumpbin`, then matched test |
| 11 | C11 Preheaders and read hoisting | New | Small | Low | Exact | M | Corpus count and RGA |
