# Direct3D 12 and Agility SDK features that affect frame-time tails, and which of them Jaxe uses

Reading notes (they apply to every section):

- State of the world: 25 December 2026. The repo was read at HEAD `ea616ed`. Every `path:line` reference is repo-relative and was checked by reading or grep on that revision. Nothing was built or run, so every expected effect below is a hypothesis, not a result.
- "Standard matched test" means the procedure in `.agents/skills/jaxe-performance/references/protocol.md`: ABBA blocks (A1 B1 B2 A2, A3 B3 B4 A4) of the drive benchmark (`cargo build --locked --release -p jaxe --features bench`, `JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`, `JAXE_GPU_TIMING` unset), compared with `python -B .agents/skills/jaxe-performance/scripts/compare.py <root> --variable <JAXE_SWITCH>`, at least 60 scored seconds and 1,000 intervals per arm, reporting p50/p95/p99/p99.9/max of `present_us` and hitch rates at 50/100/500 ms, warm and cold caches as separate comparisons with a separate cache per arm, and an A / unchanged-A / B visual review.
- Quality: no candidate in this file changes shaders, lighting, ray tracing, textures, LOD or resolution. Where a candidate has another cost (input latency, RAM, disk) it is stated.
- AMD's RDNA Performance Guide is script-rendered and could only be read through an automated page summary. Its statements are reported as paraphrase, not verbatim, and are marked "(AMD guide, via summary)".
- NVIDIA's "Advanced API Performance" posts are written for NVIDIA hardware. They are used for API-level reasoning; hardware-specific numbers in them may not carry to Radeon.

## 1. Agility SDK releases in 2025 and 2026: which shipped features bear on stutter or CPU overhead, and which version does Jaxe load?

### Takeaway

Jaxe loads Agility SDK 1.621.0, the newest retail release (2 December 2026), so every retail feature is available to it at the runtime level; it uses enhanced barriers, GPU upload heaps, tight alignment (copy buffers only) and byte-offset views, and none of the 2025-2026 shader-delivery, batched-copy, fence-barrier or trim-notification APIs. Of the unused features, only two have a plausible effect on worst frames: an application-owned precompiled shader database (Advanced Shader Delivery, 1.618 to 1.621) and Batched Async Commands (1.620); the rest are tooling, preview-only, or need no application change.

### Cited Findings

Release list (retail unless marked):

- 1.613.0, 11 March 2024: GPU upload heaps, work graphs, Shader Model 6.8 — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/). GPU upload heaps in the retail SDK need Windows 11 Insider Preview Build 26080 or later — [Agility SDK 1.613.0 post](https://devblogs.microsoft.com/directx/agility-sdk-1-613-0/).
- 1.615.0, 30 January 2025: shader hash bypass officially supported — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/).
- 1.616, 30 May 2025: opacity micromaps, Tier 4 tiled resources — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/).
- 1.618, 25 September 2025 (1.618.5 on 5 December 2025): Advanced Shader Delivery (state object database capture, offline `D3D12StateObjectCompiler` with vendor plugins, shader cache registration, precompiled shader database), Application Specific Driver State, Recreate at GPUVA, Tight Alignment — [Agility SDK 1.618 post](https://devblogs.microsoft.com/directx/agility-sdk-1-618/). Point releases: 1.618.2 added `ID3D12StateObjectDatabase`; 1.618.4 fixed `AddToStateObject`; 1.618.5 reverted a pipeline library synchronization change "which caused unnecessary serialization during loads" — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/).
- 1.619, 26 February 2026 (1.619.6 on 14 September 2026): Shader Model 6.9, revised resource view creation (byte-offset buffer views, `TryCreate*` on `ID3D12Device15`), periodic trim notifications, CPU-timeline query resolves, larger 1D dispatch limit, more shader-delivery APIs — [Shader Model 6.9 retail post](https://devblogs.microsoft.com/directx/shader-model-6-9-retail-and-more/). Point releases: 1.619.2 added `--priority` and `--max-threads` to the state object compiler, 1.619.3 allowed `ShaderCacheControl` CLEAR outside developer mode, 1.619.4 lifted the tight-alignment `Alignment == 0` requirement and extended tight alignment to textures, 1.619.6 added `--processes` — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/).
- 1.620, 28 October 2026 (1.620.2 on 9 November 2026): DirectX Dump Files, driver-reported messages, extended PIX markers, Fence Barriers Tier 1, Batched Asynchronous Command List APIs, Partial Graphics Programs, explicitly specified precompiled shader databases, SODB enumeration and transaction API, `CheckFeatureSupport1` — [Agility SDK 1.620 and 1.722 post](https://devblogs.microsoft.com/directx/agilitysdk-1-620-retail-and-1-722-preview/).
- 1.621.0, 2 December 2026 (latest retail): Shader Model 6.10 retail, UAVs of depth/stencil, and a device-wide default explicit precompiled shader database (`ID3D12Device17::SetDefaultPrecompiledShaderCacheSession`) — [Agility SDK 1.621 post](https://devblogs.microsoft.com/directx/agility-sdk-1-621-retail-and-shader-model-6-10).
- Preview 1.722.1, 9 November 2026: GPU-timeline `CopyDescriptors`, DXR clustered geometry, partitioned TLAS and indirect acceleration structure builds; Fence Barriers Tier 2 (cross-queue waits) stays preview-only — [Agility SDK 1.620 and 1.722 post](https://devblogs.microsoft.com/directx/agilitysdk-1-620-retail-and-1-722-preview/).

Feature details that bear on stutter or CPU cost:

- Advanced Shader Delivery: an application collects its pipeline state objects into a State Object Database (SODB); an offline compiler produces a Precompiled Shader Database (PSDB) of driver binaries; Windows registers the PSDB as another source for driver cache lookups. Microsoft's claim for the first device is "up to 10x faster" first launch — [Introducing Advanced Shader Delivery](https://devblogs.microsoft.com/directx/introducing-advanced-shader-delivery/).
- Advanced Shader Delivery hardware and OS requirements as of 1 October 2026: Windows 11 24H2 or higher; AMD RDNA 1, 2, 3, 3.5 and 4 with Adrenalin 26.6.1 or higher. Vendor compiler plugins "are installed with the supported drivers or can be obtained from IHVs" — [Microsoft DirectX blog, 1 October 2026](https://devblogs.microsoft.com/directx/?p=14214).
- Microsoft's published measurement: Forza Horizon 6 loaded in 4 seconds against almost 1.5 minutes without the feature, on a Radeon RX 7600 with a Ryzen 7 5800 (Microsoft and AMD's measurement of a different title; it measures load time, not frame times) — [Advanced Shader Delivery expands public preview with AMD](https://devblogs.microsoft.com/directx/advanced-shader-delivery-expands-public-preview-with-amd/).
- Explicit PSDBs (1.620): a PSDB can be named per pipeline or state object creation. "Using this option does not override local driver caching. If driver does not find a cache value in the PSDB, the driver compiles that value locally and stores it in the local cache." Sessions in `D3D12_SHADER_CACHE_MODE_FILE` or `_REGISTERED` need `ID3D12Device16::CreateShaderCacheSession1` and need `ID3D12ApplicationIdentity::SetApplicationIdentity` to have been called before device creation. FILE sessions open or create a database for read-write access by default; REGISTERED sessions are read-only — [Explicit PSDBs spec](https://microsoft.github.io/DirectX-Specs/d3d/ExplicitPSDBs.html).
- Device default PSDB (1.621): `SetDefaultPrecompiledShaderCacheSession` changes PSDB selection only; "Local driver caching, local compilation on a cache miss, and storage of locally compiled values remain unchanged". The application should check `D3D12_FEATURE_EXPLICIT_PSDBS` first; beyond explicit PSDB support and application identity the feature "does not introduce a separate driver capability requirement" — [Device default PSDB spec](https://microsoft.github.io/DirectX-Specs/d3d/DeviceDefaultPSDB.html).
- Shader cache registration is an installer-side API (`CLSID_D3DShaderCacheInstallerFactory` through `D3D12GetInterface`): the installer registers the game's executable path with its SODBs, asks which adapter families and compiler versions to target, and registers the resulting PSDB — [Shader Cache Registration API spec](https://microsoft.github.io/DirectX-Specs/d3d/ShaderCacheRegistrationAPI.html).
- Creation statistics: `ID3D12DeviceStatistics` returns counters for pipeline state objects (`CreateGraphicsPipelineState`, `CreateComputePipelineState`, `CreatePipelineState`) and state objects, including how many were not found in a PSDB; "A PSDB miss may still be locally cached by driver from a previous creation" — [Device cache statistics spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12DeviceCacheStatistics.html).
- Batched Async Commands (1.620, `ID3D12GraphicsCommandList12`): "Sequential Copy*, Clear*, and Resolve* commands tend to execute in series because legacy ResourceBarrier cannot express synchronization between copies, clears or resolves." The batched forms (`CopyBufferRegions`, `CopyTextureRegions`, `CopyResources`, clears and fills) let independent operations run concurrently, with enhanced barriers marking the ones that must wait. Support is reported by `D3D12_FEATURE_ASYNC_COMMANDS` as `NATIVE`, `FALLBACK` or `NOT_SUPPORTED`; the runtime fallback is opt-in before device creation, requires Enhanced Barriers and "has limitations that the native path doesn't" — [Async commands spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12AsyncCommands.html); [fallback layer post](https://devblogs.microsoft.com/directx/async-commands-fallback-layer/).
- Fence Barriers Tier 1 (1.620) "lets you wait for and/or signal D3D12 fences within a command list"; Tier 2, "which adds support for cross-queue waits, is still restricted to preview Agility SDKs" — [Agility SDK 1.620 and 1.722 post](https://devblogs.microsoft.com/directx/agilitysdk-1-620-retail-and-1-722-preview/).
- AMD driver support listed by Microsoft for Fence Barriers Tier 1 is Radeon RX 7000 and 9000 series; RX 6000 is not listed — [Agility SDK 1.620 and 1.722 post](https://devblogs.microsoft.com/directx/agilitysdk-1-620-retail-and-1-722-preview/). AMD publishes a separate "Agility SDK" driver line; the release note for 26.20.12.04 is at [AMD release notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-MS-AGILITY-SDK-26-20-12-04.html).
- Periodic trim notifications (1.619): `ID3D12Device15::RegisterTrimNotificationCallback` exposes the kernel's existing trim notification to applications; it was added because mapping layers "provide less optimal residency management" than native D3D11 drivers with built-in periodic trimming. Callbacks may run on any system thread — [Periodic trim notifications spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12_PeriodicTrimNotifications.html).
- CPU-timeline query resolves (1.619): `ID3D12Device15::CreateQueryHeap1` and a device-level `ResolveQueryData` read query results on the CPU without a command-list resolve — [CPU timeline query resolution spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12CpuTimelineQueryResolution.html).
- Tight alignment (1.618): `D3D12_RESOURCE_FLAG_USE_TIGHT_ALIGNMENT` lets placed buffers be packed far below the old 64 KiB alignment, reducing wasted heap space — [Tight alignment spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12TightPlacedResourceAlignment.html); [tight alignment preview post](https://devblogs.microsoft.com/directx/agility-sdk-1-716-0-preview-tight-alignment/).
- GPU upload heaps (1.613): `D3D12_HEAP_TYPE_GPU_UPLOAD` gives CPU-writable memory in the card's own memory when the whole frame buffer is CPU-visible (Resizable BAR); support is `D3D12_FEATURE_DATA_D3D12_OPTIONS16.GPUUploadHeapSupported` — [GPU upload heaps spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12GPUUploadHeaps.html).
- Application Specific Driver State and Recreate at GPUVA (1.618) are capture and replay tooling features, not runtime performance features — [Application specific driver state post](https://devblogs.microsoft.com/directx/agility-sdk-1-716-0-preview-application-specific-driver-state/); [Recreate at GPUVA post](https://devblogs.microsoft.com/directx/agility-sdk-1-716-0-preview-recreate-at-gpuva/).
- Runtime Bypass ("zero overhead DDI"): the runtime hands the application a command list whose high-frequency methods jump straight to the driver; Microsoft's prototype figure is that it "could save around 5% of CPU time for heavy D3D12 API usage workloads (when measuring command list recording time)". It needs no application change but needs a runtime and a driver that support it — [Runtime bypass spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12RuntimeBypass.html).
- DXR clustered geometry, partitioned TLAS and indirect builds are preview-only in 1.722; a Microsoft sample figure on a Radeon RX 9070 (per-frame acceleration structure build 788 ms to 3.11 ms, 1.2 to 79 FPS; Microsoft's measurement of its own sample, with the warning that games should not assume gains of this size) was read through an automated summary of the linked preview post — [DXR preview post](https://devblogs.microsoft.com/directx/clas-ptlas-preview/).
- Execute Tile Mappings (a tile-mapping path on a queue, Tiled Resources Tier 5) is a specification in development, not a shipped feature — [Execute tile mappings spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12ExecuteTileMappings.html).

Jaxe status (repo, grep-verified):

- Jaxe exports `D3D12SDKVersion = 621` and `D3D12SDKPath = ".\\D3D12\\"`, that is package 1.621.0 — `apps/jaxe/src/agility.rs:20`, `apps/jaxe/src/agility.rs:31`, `apps/jaxe/build.rs:33-34`.
- Enhanced barriers are mandatory: device creation fails with "Jaxe requires D3D12 enhanced barriers" without `OPTIONS12.EnhancedBarriersSupported`, `ID3D12Device10` and `ID3D12GraphicsCommandList7` — `crates/jaxe-gpu/src/host.rs:2960`, `crates/jaxe-gpu/src/host.rs:3542-3562`.
- GPU upload heaps are used when supported (`JAXE_GPU_UPLOAD=0` turns them off) — `crates/jaxe-gpu/src/rebar.rs:6-19`, `crates/jaxe-gpu/src/host.rs:20535-20578`, `crates/jaxe-gpu/src/host.rs:20794-20824`.
- Tight alignment is used for the layer's copy buffers only (`JAXE_COPY_TIGHT`, on when supported), with hand-declared constants `D3D12_FEATURE(54)` and resource flag `0x400` — `crates/jaxe-gpu/src/heaps/copies.rs:37-38`, `crates/jaxe-gpu/src/heaps/copies.rs:52-80`.
- Byte-offset views through `ID3D12Device15` are used — `crates/jaxe-gpu/src/byteviews.rs`.
- Not used anywhere in `crates/` or `apps/` (0 grep hits): `StateObjectDatabase`, `ShaderCacheSession`, `ShaderCacheControl`, `SetDefaultPrecompiledShaderCacheSession`, `ApplicationIdentity`, `ID3D12Device16`, `ID3D12Device17`, `ID3D12DeviceStatistics`, `ID3D12GraphicsCommandList12` or any batched copy method, `SignalBarrier`, `WaitBarrier`, `RegisterTrimNotificationCallback`, `CreateQueryHeap1`, `D3D12GetInterface`, `ID3D12DeviceFactory`, `ID3D12DeviceTools`, `ID3D12DeviceDumpFile`.
- Timestamp queries are resolved on the GPU timeline (`ResolveQueryData`) only in timing and overlay paths — `crates/jaxe-gpu/src/host.rs:14877`, `crates/jaxe-gpu/src/overlay/glass.rs:1040`, `crates/jaxe-gpu/src/lighting_probe/trace.rs:291`.

### Inferences

Candidate A1. Application-owned precompiled shader database for the host pipelines.

- Mechanism: Jaxe's own notes say that on native AMD Windows a cached blob is only a key of about 954 bytes into the driver's `DxcCache`, that a missing entry costs "up to a second each on AMD", and that unwarmed compute variants freeze title threads for 2 to 5 seconds at first dispatch (`crates/jaxe-gpu/src/pipeline/make.rs:237-244`, `crates/jaxe-gpu/src/pipeline/make.rs:884`; in-repo observations, not measured here). The driver binaries therefore live in a cache Jaxe neither owns nor can size. A PSDB in FILE mode is a database file the application names; a hit avoids the local compile. Jaxe could write an SODB of its translated pipelines (`ID3D12StateObjectDatabase`, 1.618.2), compile it out of process with `D3D12StateObjectCompiler` and the AMD plugin at below-normal priority (`--priority`, `--max-threads`, `--processes`), and open the result as the device default PSDB (1.621).
- Sources: [Explicit PSDBs spec](https://microsoft.github.io/DirectX-Specs/d3d/ExplicitPSDBs.html), [Device default PSDB spec](https://microsoft.github.io/DirectX-Specs/d3d/DeviceDefaultPSDB.html), [State object database spec](https://microsoft.github.io/DirectX-Specs/d3d/StateObjectDatabase.html), [Microsoft DirectX blog, 1 October 2026](https://devblogs.microsoft.com/directx/?p=14214).
- Lands in: `crates/jaxe-gpu/src/host.rs` (application identity before device creation, default session after), `crates/jaxe-gpu/src/pipeline/make.rs` and `crates/jaxe-gpu/src/pipeline/blobs.rs` (SODB writing, cold-cache detection at `blobs.rs:577-611`), `release/jaxe.ps1` (offline compile step).
- Expected tail effect: removes the multi-second and up-to-one-second compiles that happen when the driver cache lacks an entry (after a driver update, a cache eviction, or on PCs where the launcher keeps compute pipelines lazy, `release/jaxe.ps1:1815`). No effect when the driver cache is already warm. Confidence: low to medium; the mechanism is documented but untested with a translation layer and 84,000 or more pipelines.
- Quality impact: none. Disk cost unknown.
- Risk: Windows 11 24H2 or later. Radeon RX 6000 is covered by Microsoft's Advanced Shader Delivery requirement list (RDNA 2, Adrenalin 26.6.1 or later), but Microsoft's 1.620 table lists only RX 7000 and 9000 for other 1.620 features and I found no statement about explicit PSDBs on RX 6000. The compiler plugin must be present on the player's PC. A PSDB or SODB is derived from the game's shaders, so it must be built locally from the player's own install and never distributed. `SetApplicationIdentity` changes how the system identifies the process; its interaction with driver application profiles is unknown.
- Effort: high (new COM interfaces that the `windows` crate may not expose; Jaxe already hand-declares newer constants at `heaps/copies.rs:37-38`).
- Already in Jaxe: no (0 grep hits, see above).
- Smallest matched test: no Jaxe code is needed for a first answer. On one RX 7000 or 9000 PC with developer mode on, capture an SODB of one benchmark drive with `d3dconfig`, compile it with the state object compiler and AMD plugin, point the runtime at it (`d3dconfig precompiled-db-path`, listed in the 1.721.3 preview notes on the [downloads page](https://devblogs.microsoft.com/directx/directx12agility/); whether the retail 1.621 tools have this option was not verified), then run the standard matched test in its cold-cache form: A = empty driver cache, no PSDB; B = empty driver cache, PSDB present. Pass if B has fewer 500 ms freezes and lower p99.9 `present_us` in both blocks and the pictures match.

Candidate A2. Batched Async Commands for the layer's own copies, clears and fills.

- Mechanism: independent copies and clears recorded one by one execute in series; the batched forms let the driver run them concurrently and cut the number of API calls. Jaxe's upload, copy-back and zero-clear paths issue many such operations.
- Sources: [Async commands spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12AsyncCommands.html), [fallback layer post](https://devblogs.microsoft.com/directx/async-commands-fallback-layer/).
- Lands in: `crates/jaxe-gpu/src/heaps/copies.rs`, `crates/jaxe-gpu/src/host.rs` (upload and copy submission), `crates/jaxe-gpu/src/host/stream_copy.rs`.
- Expected tail effect: shorter GPU time for streaming bursts (many small copies in one frame), which is where upload-heavy frames spike. Confidence: low; the share of worst frames caused by serial copies is unknown.
- Quality impact: none.
- Risk: native support unverified for Radeon RX 6000 (Microsoft lists RX 7000 and 9000 for the 1.620 command-submission features); the runtime fallback exists but has documented limitations. Jaxe already meets the Enhanced Barriers requirement.
- Effort: medium to high.
- Already in Jaxe: no.
- Smallest matched test: add `JAXE_ASYNC_COPIES=1` for one path (texture upload copies), log `D3D12_FEATURE_ASYNC_COMMANDS` at start, run the standard matched test on a streaming-heavy drive with `--variable JAXE_ASYNC_COPIES`, on an RX 7000 or 9000 (native) and separately on an RX 6000 (fallback).

Other 2025-2026 items, judged not worth a candidate now:

- Fence Barriers Tier 1 does not cover the case Jaxe needs. Jaxe orders its GRAPHICS and COMPUTE queues with cross-queue `ID3D12CommandQueue::Wait` (`crates/jaxe-gpu/src/queues.rs`), and cross-queue waits are Tier 2, which is preview-only.
- Periodic trim notifications duplicate what Jaxe already does by polling the budget once a frame (`crates/jaxe-gpu/src/cardmem.rs:14-16`).
- CPU-timeline query resolves only touch paths that are off in benchmark runs.
- Tight alignment for textures (1.619.4) could shrink small-texture pools; the bundled D3D12 Memory Allocator is 3.3.0 and its documentation says it uses tight alignment automatically since SDK 1.618.1 ([D3D12MA optimal allocation](https://gpuopen-librariesandsdks.github.io/D3D12MemoryAllocator/html/optimal_allocation.html)), so the remaining gain is likely small.
- Runtime Bypass needs no application work; Jaxe would get it from the runtime and driver if both support it.
- GPU-timeline `CopyDescriptors`, clustered geometry, partitioned TLAS, indirect builds and Execute Tile Mappings are preview or in development: watch items for 2027.

### Gaps

- Whether Runtime Bypass is active in any retail Agility SDK and Radeon driver in late 2026 could not be verified. The only driver reference found was an early 2025 AMD preview driver; the 1.620 and 1.621 release notes do not mention it.
- Whether AMD supports explicit PSDBs, FILE-mode sessions and `SetDefaultPrecompiledShaderCacheSession` on Radeon RX 6000 could not be verified.
- Whether `D3D12StateObjectCompiler.exe` and the AMD plugin may be redistributed or invoked by a third-party launcher was not checked.
- Whether a FILE-mode session is populated by the driver on a local compile, or only by explicit `StoreValue1` calls and the offline compiler, was not determined from the spec text read.
- Which Agility SDK first shipped Command Queue Dynamic Priority could not be verified (its feature enum was published in 1.620.2).
- AMD's own wording on Agility SDK feature support per GPU generation was read only through Microsoft's tables and search summaries.
- Whether the Rust `windows` crate version in use exposes the 1.618 to 1.621 interfaces was not checked.

## 2. Pipeline creation: pipeline libraries and cached blobs, driver shader cache control, background processing mode, worker-thread creation, state objects for ray tracing

### Takeaway

Jaxe already follows the main advice (pipelines are made ahead of time on low-priority worker threads, driver compile concurrency is capped, results are cached per pipeline), but two things stand out: graphics pipelines are re-made from a blob file at first draw on the thread that asks, and the `JAXE_D3D12_BACKGROUND=0` switch uses a mode the specification restricts to Windows developer mode, so on an ordinary PC it cannot take effect. The retail-legal way to influence the driver's background recompiles is the `COMMIT_RESULTS` hint, which Jaxe does not use.

### Cited Findings

- `ID3D12PipelineLibrary` stores and loads pipelines by name from one application-owned blob — [ID3D12PipelineLibrary](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nn-d3d12-id3d12pipelinelibrary).
- AMD recommends pipeline libraries over per-pipeline cached blobs, describing a driver fast path for libraries that needs no locks (AMD guide, via summary) — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/).
- NVIDIA's advice: create pipelines asynchronously on worker threads, avoid run-time pipeline compilation, use pipeline libraries, run compile threads at idle priority and raise it when a result is needed, and do not serialize hundreds of thousands of pipelines at once ("miss and update the PSO library") — [NVIDIA, pipeline state objects](https://developer.nvidia.com/blog/advanced-api-performance-pipeline-state-objects/).
- A pipeline library synchronization change in the D3D12 runtime "caused unnecessary serialization during loads" and was reverted in 1.618.5 (5 December 2025) — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/).
- Shader cache sessions (`ID3D12Device9::CreateShaderCacheSession`, memory or disk mode, driver-versioned option) are an application-controlled key/value cache intended for layers that convert shaders; `ShaderCacheControl` enables, disables or clears cache kinds — [Shader cache spec](https://microsoft.github.io/DirectX-Specs/d3d/ShaderCache.html). CLEAR is allowed outside developer mode since 1.619.3 — [Agility SDK downloads](https://devblogs.microsoft.com/directx/directx12agility/).
- Background processing: "Use of DISABLE_BACKGROUND_WORK, DISABLE_PROFILING_BY_SYSTEM, and COMMIT_RESULTS_HIGH_PRIORITY is restricted to systems where developer mode is enabled", to prevent "any games from shipping with these flags set". "The ALLOW_INTRUSIVE_MEASUREMENTS, COMMIT_RESULTS, and DISCARD_PREVIOUS hints are allowed on retail systems" — [Background processing spec](https://microsoft.github.io/DirectX-Specs/d3d/BackgroundProcessing.html).
- `COMMIT_RESULTS` "hints that the workload seen so far represents the complete set of what is worth optimizing based on"; the driver "should kick off any desired background processing based on what it has seen so far", and the call can take an event that is signaled when that work completes. Support is reported by `D3D12_FEATURE_DATA_D3D12_OPTIONS6.BackgroundProcessingSupported`; on drivers without the feature the call is "a benign no-op" — [Background processing spec](https://microsoft.github.io/DirectX-Specs/d3d/BackgroundProcessing.html).
- The same specification states the design priority: background tasks run at idle priority, yet idle-priority threads can still disturb critical-path work on SMT systems, and a 2 to 7 percent average gain "is not worth even momentary stutter elsewhere" — [Background processing spec](https://microsoft.github.io/DirectX-Specs/d3d/BackgroundProcessing.html).
- API reference for the call — [SetBackgroundProcessingMode](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device6-setbackgroundprocessingmode).
- Partial Graphics Programs (1.620) split a graphics pipeline into a pre-rasterization part and a pixel part that are compiled separately and linked in a generic program, to cut compile time and duplicated work — [Partial graphics programs post](https://devblogs.microsoft.com/directx/partial-graphics-programs/).
- Pipeline creation statistics, including PSDB misses, are available from `ID3D12DeviceStatistics` — [Device cache statistics spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12DeviceCacheStatistics.html).

Jaxe status (repo, grep-verified):

- About 84,000 pipelines are pre-made by workers at the menu; a graphics pipeline is released after making and re-made at its first draw from its cached blob "in milliseconds, on the thread that asks"; kept alive they would cost 11.7 GB; one recorded run had 1,050 first uses in 19 minutes, 809 of them made by title threads (in-repo notes, one run) — `crates/jaxe-gpu/src/pipeline/make.rs:1-33`.
- Each pipeline's `GetCachedBlob` result is a file of its own, read with `std::fs::read` and passed back as `CachedPSO` under a driver-call permit on the calling thread — `crates/jaxe-gpu/src/pipeline/blobs.rs:512-526`, `crates/jaxe-gpu/src/pipeline/blobs.rs:671-700`.
- The host pipeline library was removed because it was 5.35 GB and was written whole at every save, 79 seconds under Proton (in-repo note); `ID3D12PipelineLibrary` appears only in comments — `crates/jaxe-gpu/src/pipeline/blobs.rs:171-172`.
- Worker count is three quarters of the logical processors, capped at 8 concurrent driver compile calls on AMD, and workers run at `THREAD_PRIORITY_BELOW_NORMAL` — `crates/jaxe-gpu/src/pipeline/make.rs:2591-2695`, `crates/jaxe-gpu/src/pipeline/compile.rs:8-9`.
- A capped set of hot pipelines stays resident (`JAXE_PRELOAD_HOT_MAX`, default 4,096; `JAXE_PRELOAD_RESIDENT`) — `crates/jaxe-gpu/src/pipeline/make.rs:297`, `crates/jaxe-gpu/src/pipeline/make.rs:310-328`.
- Deferred compute pipelines are warmed into the driver cache at startup on AMD PCs with large memory (`JAXE_WARM_COMPUTE`), and the launcher sets `JAXE_LAZY_COMPUTE=0` only at 23 GB RAM or more — `crates/jaxe-gpu/src/pipeline/make.rs:237-283`, `release/jaxe.ps1:1815`.
- `JAXE_D3D12_BACKGROUND=0` calls `SetBackgroundProcessingMode(DISABLE_BACKGROUND_WORK, KEEP_ALL)` and only logs whether the call succeeded. The comment records one run in which the same shot took 1,000 to 1,200 ms a frame while the driver's background threads ran and 830 to 950 ms after they stopped (Jaxe's in-repo observation, one run) — `crates/jaxe-gpu/src/host.rs:3039-3056`. The launcher offers the switch as a testing option — `release/jaxe.ps1:9260`.
- `JAXE_D3D_BG_IDLE=1` (off by default) lowers the "D3D Background Thread" threads to idle priority — `crates/jaxe-gpu/src/host.rs:3058`, `docs/runtime-switches.md:136`.
- `BackgroundProcessingSupported` is never queried (the only `OPTIONS6` read is for variable rate shading) — `crates/jaxe-gpu/src/draw/vrs.rs:27-31`.
- No host state objects exist: `CreateStateObject` and `AddToStateObject` have 0 grep hits, and the title's ray tracing is translated as inline ray queries — `crates/jaxe-shader/src/emit/rayquery.rs:2-21`. The title's own precompiled pipeline library entry points return `E_NOTIMPL` — `crates/jaxe-gpu/src/device.rs` (`unknown_pipeline`).

### Inferences

Candidate P1. Take the first-draw pipeline re-make off the frame's critical path.

- Mechanism: in the one recorded run, first uses happened at about 0.9 a second, mostly on title threads. Each one opens and reads a file and then calls the driver. Three options, cheapest first: (a) keep more pipelines resident with the existing `JAXE_PRELOAD_HOT_MAX`; (b) on native AMD, hold all blob bytes in memory (84,000 keys of about 1 KB is about 80 MB by Jaxe's own figures) so that no file is opened at first draw; (c) on native AMD, put those small blobs in one `ID3D12PipelineLibrary` and load by name, which AMD describes as a lock-free fast path.
- Sources: [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/), [NVIDIA, pipeline state objects](https://developer.nvidia.com/blog/advanced-api-performance-pipeline-state-objects/), [ID3D12PipelineLibrary](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nn-d3d12-id3d12pipelinelibrary).
- Lands in: `crates/jaxe-gpu/src/pipeline/blobs.rs`, `crates/jaxe-gpu/src/pipeline/make.rs`.
- Expected tail effect: fewer frames that carry an extra pipeline creation of a few milliseconds; this is a 1% low effect more than a 0.1% low effect. Confidence: medium that the events exist at that rate (in-repo count, one run), low on how much of each event the three options remove, because the driver still has to fetch the real binary from its own cache.
- Quality impact: none. Option (a) costs memory (11.7 GB for all pipelines by Jaxe's figure, so roughly 140 KB each on average).
- Risk: option (c) must stay off under Proton, where the library was 5.35 GB; pipeline library behaviour changed in the runtime in late 2025 (1.618.5 reverted a regression). NVIDIA warns against serializing very large libraries at once.
- Effort: (a) none, (b) low, (c) medium.
- Already in Jaxe: (a) the switch exists (`make.rs:310-328`); (b) and (c) no.
- Smallest matched test: standard matched test, warm cache, `--variable JAXE_PRELOAD_HOT_MAX` with A = default 4,096 and B = 16,384 on a PC with spare memory, and count first-use creations per arm from the log. If p99 improves in both blocks, the event matters and (b) or (c) is worth building behind a new `JAXE_*` switch and testing the same way.

Candidate P2. Make the driver's background recompiles happen before play, by a retail-legal call.

- Mechanism: the existing switch asks for `DISABLE_BACKGROUND_WORK`, which the specification allows only with Windows developer mode on. On a player's PC the call should fail and the driver's background threads keep running for minutes after pipelines are made, which Jaxe's own note associates with slower frames. `COMMIT_RESULTS` with a completion event is allowed on retail systems and tells the driver to do that work now; issued at the end of the menu pre-make and waited on, it moves the work out of play.
- Sources: [Background processing spec](https://microsoft.github.io/DirectX-Specs/d3d/BackgroundProcessing.html), [SetBackgroundProcessingMode](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device6-setbackgroundprocessingmode).
- Lands in: `crates/jaxe-gpu/src/host.rs:3039-3056`, `crates/jaxe-gpu/src/pipeline/make.rs` (end of the menu pre-make), `crates/jaxe-gpu/src/bgidle.rs`.
- Expected tail effect: removes competition from driver compile threads during the first minutes of play. Confidence: low to medium. The one in-repo observation was a single run of an extreme case, and whether the Radeon driver honours `COMMIT_RESULTS` is not documented in anything I found.
- Quality impact: none. Any shader the driver re-optimizes renders the same picture.
- Risk: none for correctness (the call is a hint). Longer menu wait if the event is waited on.
- Effort: low.
- Already in Jaxe: partly. The developer-mode-only form exists (`host.rs:3039-3056`); the retail hint does not.
- Smallest matched test: first a one-line check with no benchmark: run with `JAXE_D3D12_BACKGROUND=0` on a PC with developer mode off and read `ok=` in the log line at `host.rs:3055`. Then, with developer mode on, the standard matched test with `--variable JAXE_D3D12_BACKGROUND`, starting each arm at the same time after pipeline pre-make, to learn whether the background work costs tails in play at all. Only if it does, add `JAXE_D3D12_COMMIT=1` and test it the same way with developer mode off.

Candidate P3. Count driver cache misses with the runtime's own counters (measurement aid).

- Mechanism: `ID3D12DeviceStatistics` reports pipeline creations and PSDB misses. Logged once a second, it would say exactly when play-time creations happen, replacing the timing heuristic at `crates/jaxe-gpu/src/pipeline/blobs.rs:577-611`. `ShaderCacheControl` CLEAR, allowed without developer mode since 1.619.3, could give the protocol's cold-cache arms a defined starting point.
- Sources: [Device cache statistics spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12DeviceCacheStatistics.html), [Shader cache spec](https://microsoft.github.io/DirectX-Specs/d3d/ShaderCache.html).
- Lands in: `crates/jaxe-gpu/src/perflog.rs`, `crates/jaxe-gpu/src/pipeline/blobs.rs`.
- Expected tail effect: none by itself; it makes A1, P1 and P2 testable. Confidence: high that it is harmless, unknown whether the counters are meaningful without a PSDB.
- Quality impact: none. Risk: low. Effort: low. Already in Jaxe: no.
- Smallest matched test: unchanged-A against A-with-logging in the standard matched test, to show the logging costs nothing.

Not candidates:

- Worker-thread creation and priority already match the published advice.
- `AddToStateObject` and other state-object features do not apply, because the host has no ray tracing state objects.
- Partial Graphics Programs would require re-expressing tens of thousands of pipelines as generic programs and are listed for Radeon RX 7000 and 9000 only: a long-term item.

### Gaps

- Whether the Radeon driver implements the background processing hints (`BackgroundProcessingSupported`) on RX 6000, 7000 and 9000 is unknown; Jaxe does not query it.
- Whether `ShaderCacheControl` CLEAR empties AMD's `DxcCache` (a driver-managed cache) was not verified.
- How long one first-draw re-make takes on a title thread is described in the repo only as "milliseconds"; no distribution was found.
- AMD's pipeline library recommendation was read through a summary; the exact wording and whether it still holds for 2026 drivers was not verified.

## 3. Memory: not-zeroed heaps, placed, committed and reserved resources, heap creation cost, residency, video memory budgets, D3D12 Memory Allocator options

### Takeaway

Jaxe already has the important pieces (a per-frame budget with a target below the system's figure, residency priorities, asynchronous `EnqueueMakeResident`, pooled placed resources through D3D12 Memory Allocator 3.3.0 with not-zeroed pools). What remains is narrower: heaps the Rust code creates itself are zeroed and may be created on frame-critical threads, and Jaxe states no memory reservation to the system.

### Cited Findings

- When a process is over its budget the system demotes memory and the "process will be intermittently frozen"; applications are "encouraged to use a reservation to denote the amount of memory they cannot go without", which "helps the OS kernel quickly minimize the impact of large memory pressure situations" — [Residency](https://learn.microsoft.com/en-us/windows/win32/direct3d12/residency).
- "Heap creation can be slow; but it is optimized for background thread processing. It's recommended to create heaps on background threads to avoid glitching the render thread" — [Residency](https://learn.microsoft.com/en-us/windows/win32/direct3d12/residency).
- Residency priorities (Windows 10 Creators Update) let an application say which heaps should stay resident under pressure — [Residency](https://learn.microsoft.com/en-us/windows/win32/direct3d12/residency).
- Reserved resources have their own virtual address range and are mapped to heap pages with `UpdateTileMappings` — [Memory management strategies](https://learn.microsoft.com/en-us/windows/win32/direct3d12/memory-management-strategies).
- `D3D12_HEAP_FLAG_CREATE_NOT_ZEROED` lets the system skip zeroing a new heap, without guaranteeing that it does — [D3D12_HEAP_FLAGS](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ne-d3d12-d3d12_heap_flags).
- `EnqueueMakeResident` makes objects resident asynchronously and signals a fence when done — [EnqueueMakeResident](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device3-enqueuemakeresident); `MakeResident` is the synchronous form — [MakeResident](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-id3d12device-makeresident).
- `QueryVideoMemoryInfo` returns the process budget and current use per memory segment group — [QueryVideoMemoryInfo](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_4/nf-dxgi1_4-idxgiadapter3-queryvideomemoryinfo).
- D3D12 Memory Allocator documentation: resource creation takes "from a small fraction of a millisecond to a significant fraction of a second"; "cases were observed where resource creation calls like ID3D12Device::CreateCommittedResource were blocking other D3D12 calls like ExecuteCommandLists or Present somewhere inside the graphics driver"; heap allocation is the most expensive part; the not-zeroed flags are "recommended to always use"; with GPU upload heaps "a graphics or compute queue should be used, not a copy queue" — [D3D12MA optimal allocation](https://gpuopen-librariesandsdks.github.io/D3D12MemoryAllocator/html/optimal_allocation.html).
- D3D12 Memory Allocator offers defragmentation as explicit passes the application drives, including the copies — [D3D12MA defragmentation](https://gpuopen-librariesandsdks.github.io/D3D12MemoryAllocator/html/defragmentation.html).
- NVIDIA's advice: poll `QueryVideoMemoryInfo` and register for budget change notifications, give the highest residency priority to GPU-written resources, batch `MakeResident` calls, keep resource creation off the critical path, avoid create-and-destroy patterns — [NVIDIA, memory and resources](https://developer.nvidia.com/blog/advanced-api-performance-memory-and-resources/).
- AMD's advice (AMD guide, via summary): prefer placed over committed resources, heaps of about 256 MB, residency calls per heap, use only about 80 percent of video memory, fully initialize placed resources — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/).
- GPU upload heaps count against the card's memory and can fall back to system memory when the budget is exceeded — [GPU upload heaps spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12GPUUploadHeaps.html).

Jaxe status (repo, grep-verified):

- One budget for the whole layer: the system's budget and use are "asked once a frame and held", the target is the budget less a margin, caches are dropped first, and the module records that being over budget made frames take seconds until device removal (two release runs on a card with a 7.1 GB budget; in-repo note) — `crates/jaxe-gpu/src/cardmem.rs:1-40`, `crates/jaxe-gpu/src/host.rs:20263-20290`.
- "The layer reserves none": `SetVideoMemoryReservation` and `RegisterVideoMemoryBudgetChangeNotificationEvent` have 0 grep hits — `crates/jaxe-gpu/src/host.rs:20376-20380`.
- Residency priorities are set by tier and on by default (`JAXE_RESIDENCY_PRIORITY=0` turns them off); there is no eviction pass, and `MakeResident(` and `Evict(` have 0 call sites — `crates/jaxe-gpu/src/residency.rs`.
- Committed read-only textures are created not resident and handed to `EnqueueMakeResident` with `D3D12_RESIDENCY_FLAG_NONE` (`JAXE_ASYNC_RESIDENT`, set by the launcher) — `crates/jaxe-gpu/src/paging.rs:60-121`, `release/jaxe.ps1:1756`.
- Texture pools go through D3D12 Memory Allocator 3.3.0 with `ALLOCATOR_FLAG_DEFAULT_POOLS_NOT_ZEROED`, fixed block sizes (64 MB top block by default), optional size-segregated pools and a pool residency priority; the shim makes no defragmentation calls and does not use `ALLOCATION_FLAG_WITHIN_BUDGET` — `crates/jaxe-gpu/d3d12ma/shim.cpp:91-104`, `crates/jaxe-gpu/d3d12ma/shim.cpp:230-250`, `crates/jaxe-gpu/src/texheap.rs:85-175`.
- `CREATE_NOT_ZEROED` appears nowhere in the Rust code. The Rust-side `CreateHeap` sites are `crates/jaxe-gpu/src/heaps.rs:358`, `crates/jaxe-gpu/src/host.rs:20771`, `crates/jaxe-gpu/src/host.rs:20812`, `crates/jaxe-gpu/src/host.rs:20947`, `crates/jaxe-gpu/src/poolheap.rs:559`, `crates/jaxe-gpu/src/ownedslab.rs:213` and `crates/jaxe-gpu/src/host/mip_tiles/arena.rs:125`. The copy heaps rely on new heaps being zero ("Fresh heaps are created zeroed") — `crates/jaxe-gpu/src/heaps/copies.rs:9`.
- Reserved buffers with `UpdateTileMappings` back the ray tracing memory — `crates/jaxe-gpu/src/sparse.rs`.
- The GPU upload reserve `JAXE_UPLOAD_RESERVE_MB` defaults to 0, in which case no budget query guards upload-heap growth — `crates/jaxe-gpu/src/host.rs:20546-20565`.

### Inferences

Candidate M1. Keep heap creation off frame-critical threads and skip zeroing where it is provably safe.

- Mechanism: a new heap of tens of megabytes is zeroed by the system unless the flag is given, and Microsoft and the allocator's authors both say heap creation can stall other D3D12 calls. Pools that grow during play (texture streaming, mip tile arenas, slabs) create heaps at unpredictable moments. Two steps: create growth heaps one step ahead on a background thread, and add `CREATE_NOT_ZEROED` only to heaps whose contents are always fully written before being read.
- Sources: [Residency](https://learn.microsoft.com/en-us/windows/win32/direct3d12/residency), [D3D12MA optimal allocation](https://gpuopen-librariesandsdks.github.io/D3D12MemoryAllocator/html/optimal_allocation.html), [D3D12_HEAP_FLAGS](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ne-d3d12-d3d12_heap_flags).
- Lands in: `crates/jaxe-gpu/src/poolheap.rs`, `crates/jaxe-gpu/src/ownedslab.rs`, `crates/jaxe-gpu/src/host/mip_tiles/arena.rs`, `crates/jaxe-gpu/src/heaps.rs`, `crates/jaxe-gpu/src/texheap.rs`.
- Expected tail effect: removes isolated hitches of the size of one heap creation when a pool grows in play. Confidence: low; how often heaps are created during play and on which thread was not established.
- Quality impact: none if the zeroing rule is respected. A heap that is read before it is written would show garbage, so the copy heaps (`heaps/copies.rs:9`) must keep zeroing.
- Risk: correctness risk from uninitialized memory; no driver or Windows version risk (the flag dates from Windows 10).
- Effort: low for the flag, medium for creating ahead.
- Already in Jaxe: only inside the allocator shim (`d3d12ma/shim.cpp:91`).
- Smallest matched test: first log each `CreateHeap` with its duration and thread in the performance log and check whether any coincides with a 50 ms hitch in an existing drive. If so, add `JAXE_HEAP_AHEAD=1` and run the standard matched test on a streaming-heavy drive, cold and warm.

Candidate M2. State a video memory reservation and react to budget events.

- Mechanism: Jaxe polls the budget once a frame but tells the system nothing. A reservation equal to what the layer cannot give up helps the system limit the damage when another program takes card memory; a budget change event lets the layer drop caches in the same frame the budget falls instead of at the next poll.
- Sources: [Residency](https://learn.microsoft.com/en-us/windows/win32/direct3d12/residency), [NVIDIA, memory and resources](https://developer.nvidia.com/blog/advanced-api-performance-memory-and-resources/).
- Lands in: `crates/jaxe-gpu/src/cardmem.rs`, `crates/jaxe-gpu/src/host.rs:20263-20420`.
- Expected tail effect: fewer multi-second over-budget episodes on 8 GB cards when other programs use the card. Confidence: low; the system gives no guarantee and the per-frame poll already covers most of the event's value.
- Quality impact: none. Risk: low. Effort: low. Already in Jaxe: no.
- Smallest matched test: standard matched test on an 8 GB card with the same second program (for example a fixed video playback) running in both arms, `--variable JAXE_VRAM_RESERVE_MB` (new switch), comparing 500 ms freezes and the shared-memory use the performance log already records.

Not candidates:

- Explicit `Evict` and `MakeResident` passes: Jaxe's design drops only caches and leaves the title's own demand to the title, after stepping the title's stream budget down made it retry refused loads tens of thousands of times a frame (in-repo note, `crates/jaxe-gpu/src/cardmem.rs:26-38`). An eviction pass would need a class of memory that is safe to evict, and none was identified.
- Allocator defragmentation: it trades fragmentation for extra GPU copies during play, which is a tail risk of its own.

### Gaps

- Which thread creates each Rust-side heap during play, and how often, was not traced.
- The semantics of `D3D12_RESIDENCY_FLAG_DENY_OVERBUDGET` (failing instead of going over budget) were not re-read from a primary page in this session, so it is not proposed.
- Whether D3D12 Memory Allocator 3.3.0 actually applies tight alignment in Jaxe's texture pools (the shim sets a 4 KiB small-texture alignment) was not verified.
- No public measurement was found of heap creation time with and without `CREATE_NOT_ZEROED` on Radeon drivers.

## 4. Command submission: allocator and list reuse, ExecuteCommandLists batching, multiple queues and cross-queue sync, bundles, ExecuteIndirect, descriptor heaps and binding

### Takeaway

Jaxe's submission design already matches most published advice: per-thread, per-frame allocators, submission moved to its own thread, no bundles, one large directly indexed view heap, root descriptors and SM 6.6 heap indexing. The open questions are measurable with existing switches or simple counters: whether uploads belong on the separate copy queue or on the graphics queue on Radeon, and how many `ExecuteCommandLists` calls a frame makes.

### Cited Findings

- NVIDIA's advice: aim for 5 to 10 `ExecuteCommandLists` calls a frame, because the OS takes 50 to 80 microseconds to schedule each; do not block on submission; do not frequently mix draw, dispatch and copy work — [NVIDIA, command buffers](https://developer.nvidia.com/blog/advanced-api-performance-command-buffers/).
- NVIDIA on copy queues: "Don't put work onto the copy queue to be used immediately or soon after, as it not only runs serially with the graphics queue but also incurs an overhead of switching engines"; "Don't move local GPU copies onto the async copy queue"; `UpdateTileMappings` is better issued on a copy queue "with sufficient latency" — [NVIDIA, async copy](https://developer.nvidia.com/blog/advanced-api-performance-async-copy/).
- NVIDIA on synchronization: "Do not create queues that you don't use. Each additional queue adds processing overhead"; "Multiple asynchronous compute queues will not overlap, due to the OS scheduler, unless hardware scheduling is enabled"; work under 0.2 ms is not worth moving to another queue, since that is roughly the cost of resolving a fence; "Every excessive semaphore/fence can introduce a bubble in a pipeline" — [NVIDIA, synchronization](https://developer.nvidia.com/blog/advanced-api-performance-synchronization/).
- NVIDIA on descriptors: prefer a bindless design with persistent descriptors; "Do not exceed 1M active descriptors and 2K samplers in total", otherwise "pipeline stalls across the whole GPU could occur when switching descriptor heaps"; root constants are fastest, root views second, descriptor tables slowest; "Prevent the excessive creation or copying of descriptors during the frame"; use SM 6.6 dynamic resource binding — [NVIDIA, descriptors](https://developer.nvidia.com/blog/advanced-api-performance-descriptors/).
- AMD's advice (AMD guide, via summary): avoid bundles; one allocator per recording thread per frame in flight; minimize submissions; `ExecuteIndirect` is on a fast path only when the command signature holds just the draw or dispatch arguments; avoid copying descriptors; keep root signatures small; rebuild the TLAS on the compute queue where possible — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/).
- Command allocators can be reset only when the GPU has finished the lists recorded from them; a list can be reset right after submission — [Recording command lists and bundles](https://learn.microsoft.com/en-us/windows/win32/direct3d12/recording-command-lists-and-bundles).
- Command Queue Dynamic Priority lets a queue created with `D3D12_COMMAND_QUEUE_FLAG_ALLOW_DYNAMIC_PRIORITY` change its process and global priority after creation, and describes scheduling groups of one direct queue with compute queues; it needs no driver change — [Command queue dynamic priority spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12_CommandQueue_Dynamic_Priority.html).
- GPU-timeline `CopyDescriptors` (ranged copies between shader-visible heaps recorded on a command list) is preview-only in 1.722 — [Agility SDK 1.620 and 1.722 post](https://devblogs.microsoft.com/directx/agilitysdk-1-620-retail-and-1-722-preview/).
- Runtime Bypass targets the CPU cost of command list recording, with Microsoft's prototype figure of about 5 percent of recording time — [Runtime bypass spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12RuntimeBypass.html).

Jaxe status (repo, grep-verified):

- Allocators are pooled per thread and per frame with leases, reset when their frame has landed; lists are reset onto a leased allocator or created closed with `CreateCommandList1` — `crates/jaxe-gpu/src/allocators.rs:134`, `:206`, `:355`, `:374`, `:394`, `:406`, `:418`.
- The title's `ExecuteCommandLists` calls are handed to a dedicated `jaxe-submit-ahead` thread that preserves call order (`JAXE_SUBMIT_AHEAD=1`, launcher default for the current engine) — `crates/jaxe-gpu/src/submitahead.rs:1-30`, `release/jaxe.ps1:1753`.
- Host queues at run time: one DIRECT and one COMPUTE queue with default descriptors (no priority, no flags), ordered by cross-queue fence waits only where needed — `crates/jaxe-gpu/src/host.rs:3119-3126`, `crates/jaxe-gpu/src/queues.rs`; one COPY queue for final copies, or the graphics queue instead when `JAXE_DIRECT_UPLOADS=1` on AMD — `crates/jaxe-gpu/src/host.rs:3254-3266`; a lazily created COPY queue for new texture uploads when the `JAXE_TEXTURE_QUEUE` frame feature is on — `crates/jaxe-gpu/src/host/stream_copy.rs:13-30`; a COMPUTE queue for GPU texture decode — `crates/jaxe-gpu/src/gpu_decode.rs:56-72`. The other `CreateCommandQueue` sites are in hardware tests.
- `JAXE_DIRECT_UPLOADS` is not set by the launcher (no hit in `release/jaxe.ps1`); it is listed without description in `docs/runtime-switches.md:142`.
- `ID3D12CommandQueue1`, `ALLOW_DYNAMIC_PRIORITY` and `D3D12_COMMAND_QUEUE_PRIORITY` have 0 grep hits.
- The host view heap mirrors the title's heap. It is capped at 1,000,000 views on hosts with that limit and is 2,097,152 views (`1 << 21`) on AMD, because the title's own heap is "a little over 1,000,000 views in the retail game"; the sampler heap has 2,048 entries — `crates/jaxe-gpu/src/descriptor/host.rs:359-368`, `crates/jaxe-gpu/src/descriptor/host.rs:456`. `CopyDescriptorsSimple` is called in one place — `crates/jaxe-gpu/src/descriptor/host.rs:752-759`.
- Root signatures are built with `CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED` and `SAMPLER_HEAP_DIRECTLY_INDEXED`, and root descriptors are used — `crates/jaxe-gpu/src/pipeline/host.rs:1660-1661`, `crates/jaxe-gpu/src/draw.rs:3008-3010`.
- `ExecuteBundle` and `BeginRenderPass` have 0 grep hits. `ExecuteIndirect` and `CreateCommandSignature` are used in nine files.

### Inferences

Candidate S1. Decide by measurement whether uploads belong on the copy queue or the graphics queue on Radeon.

- Mechanism: a separate copy queue costs a cross-queue fence wait before the first use of the uploaded data and an engine switch; NVIDIA advises against it for data used soon after, and the allocator documentation advises against a copy queue for GPU upload heaps. Jaxe already has the alternative behind a switch, restricted to AMD.
- Sources: [NVIDIA, async copy](https://developer.nvidia.com/blog/advanced-api-performance-async-copy/), [NVIDIA, synchronization](https://developer.nvidia.com/blog/advanced-api-performance-synchronization/), [D3D12MA optimal allocation](https://gpuopen-librariesandsdks.github.io/D3D12MemoryAllocator/html/optimal_allocation.html).
- Lands in: `crates/jaxe-gpu/src/host.rs:3254-3266` (existing), `release/jaxe.ps1` (default, only with evidence).
- Expected tail effect: could go either way. Fewer fence bubbles in frames that stream, against uploads now sharing the graphics timeline. Confidence: low on direction, medium that the difference is measurable in streaming-heavy drives.
- Quality impact: none. Risk: low; the path already exists. Effort: none to test.
- Already in Jaxe: yes, as an off-by-default switch.
- Smallest matched test: standard matched test on native AMD, streaming-heavy drive, `--variable JAXE_DIRECT_UPLOADS` (A unset, B = 1), once per GPU generation, with `JAXE_TEXTURE_QUEUE` held the same in both arms.

Candidate S2. Count submissions per frame before changing anything.

- Mechanism: each `ExecuteCommandLists` has a fixed scheduling cost. Jaxe forwards the title's calls and adds its own; the count per frame is not recorded. If it is far above the 5 to 10 NVIDIA suggests, adjacent submissions on the same queue with no wait or signal between them could be merged on the submit-ahead thread.
- Sources: [NVIDIA, command buffers](https://developer.nvidia.com/blog/advanced-api-performance-command-buffers/), [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/).
- Lands in: `crates/jaxe-gpu/src/perflog.rs` (counter), `crates/jaxe-gpu/src/submitahead.rs` (merge).
- Expected tail effect: small CPU saving per frame, mostly an average effect; tails only if the count spikes in heavy frames. Confidence: low.
- Quality impact: none. Risk: ordering bugs if merged across a fence operation. Effort: low for the counter, medium for merging.
- Already in Jaxe: no counter found.
- Smallest matched test: add the counter, read its p99 over an existing drive; proceed to a `JAXE_SUBMIT_MERGE=1` matched test only if the count is high.

Candidate S3. Raise the graphics queue's priority.

- Mechanism: queues are created at normal priority. A higher priority may protect the game's submissions from other programs' GPU work (browser, capture, overlays).
- Sources: [Command queue dynamic priority spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12_CommandQueue_Dynamic_Priority.html).
- Lands in: `crates/jaxe-gpu/src/host.rs:3119-3126`.
- Expected tail effect: only when another program competes for the GPU. Confidence: low.
- Quality impact: none. Risk: low; global priorities above normal may need privileges. Effort: low. Already in Jaxe: no.
- Smallest matched test: standard matched test with the same competing GPU load in both arms, `--variable JAXE_QUEUE_PRIORITY` (new switch).

Not candidates:

- Runtime Bypass needs nothing from Jaxe.
- GPU-timeline `CopyDescriptors` is preview-only and Jaxe copies descriptors in one place.
- Bundles are correctly unused.
- The view heap on AMD (2,097,152 slots) is above the 1,000,000 active descriptors NVIDIA names for its own hardware. The title's own heap is already a little over 1,000,000 views, so the layer cannot go below that without changing what the title does, and no AMD limit of this kind was found. Not a candidate.

### Gaps

- How many `ExecuteCommandLists` calls and how many cross-queue waits a typical and a worst frame contain is not recorded anywhere I found.
- Whether Jaxe's command signatures stay on AMD's `ExecuteIndirect` fast path was not determined; grep showed dispatch, mesh dispatch and dispatch-rays argument-type constants in `crates/jaxe-gpu/src`, and the full signatures were not traced.
- How often `SetDescriptorHeaps` changes the bound heaps within a frame was not traced.
- Root signature sizes against AMD's small-root-signature advice were not checked.
- No AMD statement was found on whether Radeon has a dedicated copy engine comparable to the one NVIDIA describes.

## 5. Presentation: flip model, waitable swap chains, maximum frame latency, tearing, independent flip, hardware-accelerated GPU scheduling

### Takeaway

Jaxe's presentation setup is already the recommended one: flip-discard swap chain, tearing allowed, waitable object with an explicit maximum frame latency, three buffers, swap chain sized to the monitor by default. No missing API was found; what remains is tuning (queue depth through an existing switch) and verifying on real machines that frames reach the screen by independent flip.

### Cited Findings

- The flip model lets a window that covers the screen be shown by DirectFlip or Independent Flip without a composition copy; `DXGI_SWAP_EFFECT_FLIP_DISCARD`, the waitable object and `DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING` are the recommended combination — [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model).
- A waitable swap chain starts with a maximum frame latency of 1; raising it allows more CPU and GPU parallelism at the cost of latency — [Reduce latency with DXGI 1.3 swap chains](https://learn.microsoft.com/en-us/windows/uwp/gaming/reduce-latency-with-dxgi-1-3-swap-chains).
- NVIDIA's advice: use flip-model swap chains; for unlimited frame rates on variable refresh displays use both the tearing swap chain flag and the tearing present flag; the flag for mode switches is not needed "if your window size matches the current screen resolution"; without the waitable flag there is a default limit of three queued frames before `Present` blocks; use about 1 to 2 more buffers than the frames you intend to queue and set the latency explicitly so the application, not the OS, decides where to wait — [NVIDIA, swap chains](https://developer.nvidia.com/blog/advanced-api-performance-swap-chains/).
- Before WDDM 3.0, a finished frame makes "a roundtrip to the CPU" before it is presented, and for "heavy GPU workloads that finish close to the VSync, this roundtrip might cause frames to be delayed and miss the intended target time, resulting in observable frame glitches". The advanced hardware flip queue avoids that roundtrip and "requires both basic hardware flip queue and GPU hardware scheduling stage 2 functionality"; the feature exists from Windows 11 (WDDM 3.0) and needs driver opt-in — [Hardware flip queue](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/hardware-flip-queue).
- AMD suggests a second direct queue dedicated to presenting (AMD guide, via summary; wording not verified) — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/).
- Fence Barriers Tier 2 "requires kernel and driver support for user mode submission queues and native fences (sometimes referred to as 'Hardware Scheduling Stage 3')", which ties future cross-queue features to hardware scheduling — [Fence Barriers post](https://devblogs.microsoft.com/directx/fence-barriers-fine-grained-gpu-synchronization-in-direct3d-12/).

Jaxe status (repo, grep-verified):

- `DXGI_SWAP_EFFECT_FLIP_DISCARD`, three buffers, created with `CreateSwapChainForHwnd` on the graphics queue — `crates/jaxe-gpu/src/host.rs:18219`, `:19857`, `:19880`.
- Tearing is requested at creation and at present unless `JAXE_NO_TEARING` is set; `JAXE_VSYNC` is off by default, so the present interval is 0 with `DXGI_PRESENT_ALLOW_TEARING` — `crates/jaxe-gpu/src/host.rs:18223-18269`, `:19836-19843`, `:19795`.
- The waitable flag is set unless `JAXE_WAITABLE_PRESENT=0`; `SetMaximumFrameLatency` is called with the frames-in-flight depth, default 2, range 1 to 3 (`JAXE_FRAMES_IN_FLIGHT`) — `crates/jaxe-gpu/src/host.rs:18271-18306`, `:19889-19892`.
- The window is borderless (`MakeWindowAssociation(DXGI_MWA_NO_ALT_ENTER)`); there is no exclusive fullscreen call — `crates/jaxe-gpu/src/host.rs:19919`.
- The swap chain is capped to the monitor's size (`JAXE_PRESENT_CAP`, which the launcher turns on by default); it only shrinks — `crates/jaxe-gpu/src/host.rs:20045-20069`, `release/jaxe.ps1:1800-1807`.
- `GetFrameStatistics` has 0 grep hits; Jaxe does not check how its frames are presented.

### Inferences

Candidate R1. Tune the frame queue depth with the existing switch.

- Mechanism: with depth 2 a short CPU stall drains the queue quickly and the GPU idles; with depth 3 the queue absorbs longer stalls; with depth 1 latency is lowest and every CPU stall shows. Three buffers with depth 2 already matches NVIDIA's buffer rule; depth 3 would not.
- Sources: [Reduce latency with DXGI 1.3 swap chains](https://learn.microsoft.com/en-us/windows/uwp/gaming/reduce-latency-with-dxgi-1-3-swap-chains), [NVIDIA, swap chains](https://developer.nvidia.com/blog/advanced-api-performance-swap-chains/).
- Lands in: `crates/jaxe-gpu/src/host.rs:18271-18306` (existing).
- Expected tail effect: small change in p99 either way. Confidence: low. Caution: the protocol scores `present_us`, the interval between present calls, and queue depth changes when `Present` returns without necessarily changing when frames reach the screen, so this comparison needs a display-time check as well.
- Quality impact: none on the picture. Depth 3 adds up to one frame of input latency.
- Risk: none. Effort: none. Already in Jaxe: yes, as a switch.
- Smallest matched test: standard matched test with `--variable JAXE_FRAMES_IN_FLIGHT` for 2 against 3 and 2 against 1, plus an external present-to-display capture in one block to confirm the direction.

Candidate R2. Verify independent flip on target machines (diagnostic).

- Mechanism: the flip model only avoids composition when the system grants direct or independent flip. A monitor-sized borderless window with tearing normally gets it, but overlays and capture tools can force composition, which adds a frame of latency and ties presents to the compositor.
- Sources: [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model), [NVIDIA, swap chains](https://developer.nvidia.com/blog/advanced-api-performance-swap-chains/).
- Lands in: no code; optionally a line in the launcher's diagnostics.
- Expected tail effect: none if independent flip is already granted; removes compositor-paced presents if it is not. Confidence: medium that most machines are already fine.
- Quality impact: none. Risk: none. Effort: low. Already in Jaxe: not checked anywhere.
- Smallest matched test: one present-mode capture per test machine before any benchmark block; record the mode in the run's notes.

Candidate R3. Record whether hardware-accelerated GPU scheduling is on, and test it once.

- Mechanism: Microsoft's driver documentation ties the path that avoids the CPU roundtrip at present to hardware scheduling, and NVIDIA states that separate compute queues only overlap with it on. Jaxe runs a DIRECT and a COMPUTE queue side by side, so the setting may change both present timing and queue overlap.
- Sources: [Hardware flip queue](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/hardware-flip-queue), [NVIDIA, synchronization](https://developer.nvidia.com/blog/advanced-api-performance-synchronization/).
- Lands in: `release/jaxe.ps1` diagnostics and the performance log header; no engine change.
- Expected tail effect: unknown direction on Radeon. Confidence: low.
- Quality impact: none. Risk: it is a system setting that needs a restart, and support differs by Radeon generation. Effort: low.
- Already in Jaxe: no reference found in the code read.
- Smallest matched test: standard matched test with the setting off and on (a restart between arms means blocks cannot interleave; run two full blocks per state and report it as weaker evidence).

Not a candidate: a second queue for presenting. The only source is a summary of AMD's guide, the swap chain is bound to the queue that created it, and no mechanism was found that would make it help Jaxe.

### Gaps

- The Microsoft page on hardware-accelerated GPU scheduling could not be fetched, so stage definitions and Radeon support by generation (RX 6000 in particular) are unverified.
- Whether Radeon drivers implement the advanced hardware flip queue is unknown.
- Whether Jaxe's overlay or frame generation paths ever cause composed presentation was not traced.
- No sourced number was found for the latency or frame-time effect of queue depth 1, 2 or 3 on Radeon.

## 6. Debug and telemetry features left on by accident, and what they cost

### Takeaway

Nothing costly is on by default: the debug layer, GPU-based validation, DRED and marker text are all behind environment switches, and command list interception exists only in diagnostics builds. The one trap is the launcher, which turns DRED on for one AMD launch in a specific setting and in Debug mode, so benchmark arms and player reports must record whether DRED was on.

### Cited Findings

- DRED auto-breadcrumbs: "Empirical measurements show between 2-5% performance loss on typical 'AAA' D3D12 graphics game engines" (Microsoft's figure); page fault tracking adds a small cost to object creation and destruction — [DRED spec](https://microsoft.github.io/DirectX-Specs/d3d/DeviceRemovedExtendedData.html).
- NVIDIA on debug checkpoints and DRED: "These markers are far from free and have a runtime cost associated with them (serializing GPU, CPU call overhead, and the time to capture call-stacks). Keeping them enabled by default could have a severe performance cost"; GPU-based validation "generally makes the application run extremely slow with complex scenes" — [NVIDIA, debugging](https://developer.nvidia.com/blog/advanced-api-performance-debugging/).
- DirectX Dump Files (1.620) default to a no-overhead mode; the medium and high overhead modes "can lower frame rates" — [DirectX dump files post](https://devblogs.microsoft.com/directx/directx-dump-files-are-now-released).
- Runtime Bypass is switched off dynamically by the runtime when tracing or debug layers need to observe calls — [Runtime bypass spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12RuntimeBypass.html).
- AMD suggests one marker per pass in shipping builds (AMD guide, via summary) — [AMD RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/).

Jaxe status (repo, grep-verified):

- The debug layer is enabled only with `JAXE_D3D12_DEBUG`, GPU-based validation only with `JAXE_D3D12_GBV` — `crates/jaxe-gpu/src/host.rs:2983-3009`.
- DRED breadcrumbs and page fault tracking are forced on only when `JAXE_D3D12_DRED` is present — `crates/jaxe-gpu/src/host.rs:3012-3020`, `crates/jaxe-gpu/src/host.rs:4435-4444`.
- Marker text (`SetMarker`) is recorded in release builds only when DRED is on — `crates/jaxe-gpu/src/host.rs:15644-15662`.
- Host command list interception (vtable patching) is compiled only with the `diagnostics` feature — `crates/jaxe-gpu/src/host.rs:8997-9009`, `crates/jaxe-gpu/src/passes.rs`.
- `JAXE_PIX=1` only loads the capture library — `crates/jaxe-gpu/src/pix.rs`. `SetStablePowerState` and `ID3D12DeviceDumpFile` have 0 grep hits.
- The launcher sets `JAXE_D3D12_DRED=1` for a game launch on AMD when the smooth-once setting is '6' and no `logs\dred-once` marker exists, when crash data is set to "Next game" or "On", and in Debug mode (which also sets card timing, the performance log and stack dumps) — `release/jaxe.ps1:1818-1827`. Its own option text says DRED "Costs frame rate (about 13 % measured elsewhere)" (launcher text; origin of the figure not stated) — `release/jaxe.ps1:9339`.
- The performance log module has no reference to DRED or the debug switches (0 grep hits for `dred` in `crates/jaxe-gpu/src/perflog.rs`).
- `JAXE_GPU_TIMING` disables submit-ahead, so it changes the path being measured — `crates/jaxe-gpu/src/submitahead.rs`.

### Inferences

Candidate T1. Record diagnostic state in every performance log and refuse mismatched arms.

- Mechanism: DRED costs 2 to 5 percent by Microsoft's figure and more by the launcher's own text, and the launcher can enable it for exactly one launch. A benchmark arm or a player report taken on that launch is not comparable with any other.
- Sources: [DRED spec](https://microsoft.github.io/DirectX-Specs/d3d/DeviceRemovedExtendedData.html), [NVIDIA, debugging](https://developer.nvidia.com/blog/advanced-api-performance-debugging/).
- Lands in: `crates/jaxe-gpu/src/perflog.rs` (header fields for DRED, debug layer, validation, diagnostics feature, card timing), `.agents/skills/jaxe-performance/scripts/compare.py` (reject arms that differ).
- Expected tail effect: none on the game; it protects every other test in this file from a false result, and it tells players' one-off slow first launch on AMD apart from a regression. Confidence: high.
- Quality impact: none. Risk: none. Effort: low. Already in Jaxe: no.
- Smallest matched test: unchanged-A against A in the standard matched test to show the header costs nothing; then one deliberate DRED-on arm to show `compare.py` rejects it.

Other inferences:

- No shipped default was found that leaves a debug feature on, so there is no frame time to recover here for ordinary launches.
- External capture tools that use D3D12 event tracing may disable Runtime Bypass where it exists, so benchmark runs should not be traced unless both arms are.

### Gaps

- The source and conditions of the launcher's "about 13 %" DRED figure are not stated in the repo.
- Whether the `bench` build feature enables any part of `diagnostics` was not checked.
- The cost of the single `SetMarker` path with DRED on, separate from breadcrumbs, is not known.
- No Radeon-specific measurement of DRED or debug layer cost was found.

### Candidates

Ranked by expected effect on worst frames. All effects are hypotheses; "Confidence" is confidence that the effect exists and has the stated direction. "Has it" refers to Jaxe at `ea616ed`. Quality impact is none for every row.

| Rank | ID | Candidate | Targets | Expected tail effect | Confidence | Radeon and Windows risk | Effort | Has it | Smallest matched test |
|---|---|---|---|---|---|---|---|---|---|
| 1 | A1 | Application-owned precompiled shader database (Advanced Shader Delivery, 1.618 to 1.621) | Driver compiles of up to a second, and 2 to 5 s compute freezes, when the driver cache lacks an entry | Large when the driver cache is cold or evicted; none when warm | Low to medium | Windows 11 24H2 or later; RX 6000 support for explicit PSDBs unverified; compiler plugin must be on the PC; must be built locally | High | No | Tool-only cold-cache A/B with `d3dconfig` and the state object compiler |
| 2 | P1 | Take first-draw pipeline re-make off the critical path (larger resident set, in-memory blobs, pipeline library on native AMD) | About 0.9 first uses a second in one recorded run, mostly on title threads | Fewer frames with an extra few milliseconds; mainly 1% lows | Medium that events exist, low on gain | Library path must stay off under Proton; runtime library regression fixed in 1.618.5 | None to medium | Switch for resident set only | `--variable JAXE_PRELOAD_HOT_MAX`, 4,096 against 16,384, warm |
| 3 | P2 | Retail-legal `COMMIT_RESULTS` hint; note that `JAXE_D3D12_BACKGROUND=0` needs developer mode | Driver background recompiles during the first minutes of play | Removes compile-thread competition in play | Low to medium | Radeon support for the hint unknown | Low | Developer-mode form only | Read `ok=` with developer mode off; then `--variable JAXE_D3D12_BACKGROUND` with developer mode on |
| 4 | M1 | Create growth heaps ahead on a background thread; `CREATE_NOT_ZEROED` where safe | Heap creation during play | Removes isolated hitches when pools grow | Low | None; correctness risk if a heap is read before written | Low to medium | Only in the allocator shim | Log heap creations against hitches, then `--variable JAXE_HEAP_AHEAD` |
| 5 | S1 | Uploads on the graphics queue instead of the copy queue on Radeon | Cross-queue fence waits in streaming frames | Either direction; measurable in streaming-heavy drives | Low on direction | None; path exists | None | Yes, off by default | `--variable JAXE_DIRECT_UPLOADS` per GPU generation |
| 6 | M2 | Video memory reservation and budget change event | Over-budget episodes on 8 GB cards with other programs running | Fewer multi-second episodes | Low | None | Low | No | `--variable JAXE_VRAM_RESERVE_MB` with a fixed competing load |
| 7 | A2 | Batched Async Commands (1.620) for copies, clears and fills | Serial copies in streaming bursts | Shorter GPU time in upload-heavy frames | Low | Native on RX 7000 and 9000 per Microsoft; RX 6000 unverified, runtime fallback has limits | Medium to high | No | `--variable JAXE_ASYNC_COPIES`, native and fallback separately |
| 8 | R1 | Frame queue depth 1, 2 or 3 | CPU stalls shown or absorbed by the present queue | Small p99 change either way; depth 3 adds latency | Low | None | None | Yes, switch | `--variable JAXE_FRAMES_IN_FLIGHT` plus a display-time capture |
| 9 | R3 | Record and test hardware-accelerated GPU scheduling | Present roundtrip and queue overlap | Unknown direction | Low | Support by Radeon generation unverified; needs restart | Low | No | Two full blocks per state |
| 10 | S2 | Count and, if high, merge `ExecuteCommandLists` calls | Per-submission scheduling cost | Small, mostly average | Low | None; ordering risk | Low to medium | No | Counter first; `--variable JAXE_SUBMIT_MERGE` only if high |
| 11 | S3 | Higher graphics queue priority | Competing GPU load from other programs | Only under competition | Low | Privilege limits for global priorities | Low | No | `--variable JAXE_QUEUE_PRIORITY` with fixed competing load |
| 12 | R2 | Verify independent flip on target machines | Composed presentation | None if already independent | Medium | None | Low | Not checked | One present-mode capture per machine |
| 13 | T1 | Record diagnostic state in the performance log; reject mismatched arms | False results from DRED or Debug mode | None on the game; protects every other test | High | None | Low | No | Unchanged-A against A; one deliberate DRED-on arm |
| 14 | P3 | Runtime pipeline creation statistics in the log; defined cold-cache start | Measurement of A1, P1, P2 | None by itself | High that it is harmless | Counter meaning without a PSDB unknown | Low | No | Unchanged-A against A with logging |
| Watch | - | Fence Barriers Tier 2, GPU-timeline `CopyDescriptors`, clustered geometry and partitioned TLAS, Execute Tile Mappings, Partial Graphics Programs, Runtime Bypass | - | Not usable or not actionable in late 2026 | - | Preview, in development, or RX 7000 and 9000 only | - | No | Re-check when retail |
