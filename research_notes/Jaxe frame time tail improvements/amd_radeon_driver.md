# AMD Radeon hardware and Windows driver behaviour affecting frame-time tails (RDNA 2/3/4), with NVIDIA and Intel differences

State: 25 December 2026. Nothing here was measured in this container. Every candidate is a hypothesis. Numbers are quoted only with their source, who measured them and on what hardware. Sources older than 2025 are marked "(pre-2025)". Jaxe-internal facts are cited by repository-relative path.

## 1. AMD's published performance guidance for RDNA (GPUOpen RDNA Performance Guide)

### Takeaway
The GPUOpen RDNA Performance Guide is still the only consolidated AMD guidance. It was posted 22 March 2023 and covers RDNA 1 to 3 only, so nothing in it is RDNA 4 specific. The items that bear on tails for a translation layer are: few and larger command lists, batched barriers, driver lock contention during pipeline creation, staying near 80% of VRAM, full initialization of placed/aliased resources (AMD names hangs as the consequence) and a per-frame TLAS rebuild on the compute queue.

### Cited Findings
All from the guide unless noted. The guide is (pre-2025). — [GPUOpen RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)

CPU overhead and command lists
- The driver does not spawn threads for recording. Record on several threads. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Avoid many small command buffers and aim for at least 10 draws or dispatches each. Batch submissions and submit mainly at queue sync points or end of frame. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- One command allocator per recording thread per frame in flight. Reuse an allocator for the same workload because it grows to its largest list. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Avoid bundles. Keep `ExecuteIndirect` signatures to draw/dispatch only. The fastest path has no root signature changes. If changes are needed keep updated root entries contiguous and low, and supply a count buffer. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Minimize cross-queue synchronization. Each fence costs CPU and GPU time. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Pipeline creation
- Compile PSOs on several threads, not on small-stack or latency-sensitive threads. Avoid just-in-time PSO compilation. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Avoid compiling pipelines that share shaders at the same time (lock contention). — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Prefer D3D12 pipeline libraries over cached blobs because they avoid locks. Minimize PSO count because each uses VRAM. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Barriers
- Minimize barriers per frame, never issue read-to-read barriers, batch barriers into single calls, avoid `COMMON`, combine as few states as possible, and keep pixel-shader and non-pixel-shader resource states separate where possible. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- AMD's GDC 2017 material calls barriers the main cause of poor performance over higher-level APIs, and a 2019 talk says D3D12 barriers act as flushes (search summary of the decks, not read in full). (pre-2025) — [GDC 2017 deck](https://gpuopen.com/download/GDC2017-D3D12-And-Vulkan-Done-Right.pdf), [GDC 2019 deck](https://gpuopen.com/download/gdc-2019-agtd5-breaking-down-barriers.pdf)

Descriptors
- Keep root signatures below 13 DWORDs (table 1, root constant 1, root descriptor 2). Put frequently changing parameters first. Avoid `ALL` visibility. Avoid copying descriptors unless the source heap is not shader-visible. Prefer `CopyDescriptorsSimple`. Consider bindless. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Memory and residency
- Use large heaps (256 MB recommended) and sub-allocate. Prefer placed over committed resources. Call `MakeResident`/`Evict` per heap, not per resource. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Use only about 80% of total VRAM to reduce eviction risk. Do not query the budget every frame. Use `RegisterVideoMemoryBudgetChangeNotificationEvent`. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- "Fully initialize placed resources (Clear, Discard, or Copy) to avoid hangs or corruption" when aliasing transient resources. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Tiled/reserved resources are not recommended. Never place render targets, depth, UAVs or acceleration structures in them. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- With ReBAR all VRAM is CPU-visible. Use it for CPU-written, GPU-read buffers, write sequentially and never read. The driver also uses device-local host-visible memory, so do not overuse it. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Use the copy queue for PCIe transfers. It does not block other work and can defragment VRAM asynchronously. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Clears and discards
- Fast clears are about 100 times faster than normal clears (AMD's figure, no hardware stated). They need full-image clears, colour values of all 0 or all 1 per channel combinations (0,0,0,0), (0,0,0,1), (1,1,1,0), (1,1,1,1), and depth 1.0 or 0.0 with stencil 0. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Use Discard to skip a clear and break dependencies. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Async compute and wave size
- Use async compute when graphics is front-end bound. It performs poorly next to export-bound shaders. Prefer 64-thread workgroups when async. Small dispatches work better pipelined than async. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- GCN uses wave64 and RDNA uses wave32. Make workgroup sizes multiples of 64. LDS has 32 banks of 32 bits. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Avoid `discard` in long shaders. Compute can beat pixel shaders for divergent work on pre-RDNA 3 GPUs. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Ray tracing
- "Smaller BVHs are always better." Use high-quality build flags wherever possible. Do not rebuild dynamic geometry every frame. Rebuild or refit only the LODs needed. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Rebuild the TLAS every frame, on the compute queue if possible. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Use 8×4 thread groups for ray tracing. Avoid heavy groupshared memory in RT shaders because traversal uses LDS. Keep only one active `RayQuery` object in scope at a time. Use explicit ray flags to skip procedural and non-opaque primitives when possible. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Debugging
- Buffer markers help track TDRs. Use one per pass in shipping builds, not per draw. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

### Inferences
- The guide's command-list and barrier advice is generation-agnostic. Jaxe applies two matching optimizations (`JAXE_SKIP_EMPTY_LISTS`, `JAXE_FSR_BATCH_BARRIERS`) by default on RDNA 4 only (Jaxe: `docs/rdna4-rendering.md`). Nothing in AMD's text suggests RDNA 2/3 would not benefit.
- The placed-resource initialization rule is the only item in the guide where AMD names hangs as a consequence. Jaxe aliases targets in pool heaps (Jaxe: `crates/jaxe-gpu/src/residency.rs` mentions `crate::poolheap`, `crate::texheap`) and a search of `crates/` found no `DiscardResource` call and no `D3D12_TEXTURE_BARRIER_FLAG_DISCARD` use. Whether every aliased target is cleared or fully copied before first use was not traced.
- The guide does not cover acceleration structure compaction, per-frame build budgets or descriptor heap layout.

### Gaps
- No AMD performance guide revision for RDNA 4 was found. The page footer says 2026 but the only dated content is from March 2023.
- No AMD statement on recommended per-frame BLAS/TLAS build budget on any RDNA generation was found.
- Barrier and descriptor sections of the GDC decks were not read in full.

## 2. Driver behaviour: shader cache, DXR builds, VRAM pressure, ReBAR, Enhanced Barriers, HAGS, 2025-2026 Adrenalin releases

### Takeaway
On Radeon the compiled code lives in the driver's own `DxcCache`, not in the application's cached PSO blob, so an application-side "warm" cache can be cold after a driver change. Radeon BVHs are about twice the size of GeForce BVHs per triangle, which raises VRAM pressure in ray-traced scenes. The 2026 Adrenalin line has several tail-relevant fixes and regressions, and no single version is clean for all three families.

### Cited Findings

Shader cache
- The DX12 driver cache is `%LOCALAPPDATA%\AMD\DxcCache` (added in driver 22.3.1). `DxCache` is the DX11 cache. Source is a user post on AMD's forum, not AMD documentation. (pre-2025) — [AMD community thread](https://community.amd.com:443/t5/drivers-software/dx12-shader-cache/m-p/523741)
- No AMD setting for cache size was found. Users ask AMD for one. — [AMD community thread](https://community.amd.com:443/t5/graphics-cards/how-do-you-set-the-shader-cache-to-use-more-memory/m-p/656218/highlight/true)
- Adrenalin has a "Reset Shader Cache" control that deletes stored driver cache files (third-party guide). — [macmyths guide](https://macmyths.com/amd-shader-cache-what-it-does-and-how-to-reset-it-safely/)
- A forum user reports the DX11 cache is cleared with every driver install and the DX12 folder is not. Unverified, single report, thread not individually confirmed. — [AMD community thread](https://community.amd.com/t5/pc-drivers-software/missing-shader-cache-folders-since-23-3-2-rx-570/m-p/664336/highlight/true)
- Jaxe's own finding: on `amdxc64`, `GetCachedBlob()` stores only a ~954-byte key into `DxcCache`, so an on-disk blob does not guarantee machine code. Unwarmed compute variants (448+ `CS_RaytracingResolve` permutations) cause 2-5 s synchronous freezes on title threads at first dispatch (Jaxe project's figure, hardware not stated). — Jaxe: `crates/jaxe-gpu/src/pipeline/make.rs` lines 228-245
- D3D12 refuses a cached blob from another driver version (`D3D12_ERROR_DRIVER_VERSION_MISMATCH`). Jaxe then creates the pipeline without it and replaces the entry. — Jaxe: `crates/jaxe-gpu/src/pipeline/blobs.rs` lines 26-31
- The D3D12 runtime's "D3D Background Thread"s keep recompiling shaders for minutes after pipelines are made or loaded. In one Jaxe run the same shot took 1,000-1,200 ms per frame while they ran and 830-950 ms after they stopped (Jaxe project, one run, hardware not stated). — Jaxe: `crates/jaxe-gpu/src/host.rs` lines 3039-3046
- Radeon Developer Panel has a "Disable shader cache" driver experiment that turns off the driver's compiled shader cache. (pre-2025) — [GPUOpen Driver Experiments](https://gpuopen.com/learn/rdts-driver-experiments/)
- Adrenalin 26.12.1 (16 December 2026) fixed "Stuttering and reduced frame rate ... during initial gameplay after launch of Overwatch 2" on RX 5000/6000 and lists the same symptom as a known issue on RX 7000 and above. — [26.12.1 release notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html)

DXR acceleration structures
- BLAS size for the Bistro scene (1.754 M triangles, `PREFER_FAST_TRACE`, compacted, Vulkan, drivers of late March 2025), measured by Arseny Kapoulkine: RDNA 2 (Ryzen 7950X iGPU) 57.0 bytes/triangle, RDNA 3 (RX 7900 GRE) 57.0, RDNA 4 (RX 9070) 47.9, GeForce RTX 4090 25.7, RTX 5070 18.8, Arc B580 45.0. — [zeux.io](https://zeux.io/2025/03/31/measuring-acceleration-structures/)
- The same author measured the RX 7900 GRE BLAS falling from 88.4 bytes/triangle (AMDVLK 2024.Q3) to 57.0 (2025.Q1), so Radeon BVH size depends strongly on driver version. — [zeux.io](https://zeux.io/2025/03/31/measuring-acceleration-structures/)
- No AMD figures for BLAS/TLAS build time per generation were found. Chips and Cheese give no build-time data. — [Chips and Cheese](https://old.chipsandcheese.com/?p=35892)
- Jaxe's own findings: Radeon rebuilds the TLAS every frame by default (`JAXE_RT_FULL_TLAS`), and RDNA 2 is limited to four independent builds between barriers with position copies ordered before builds. — Jaxe: `docs/amd/radeon-tlas.md`, `docs/radeon-streaming.md`
- Driver fixes touching ray tracing in 2026: crash in UE 5.6 editor with Lumen HWRT on RX 5000-9000 (fixed 26.1.1), crash in The Finals with RT on RX 7000 (fixed 26.2.1), Cyberpunk 2077 path tracing save-load timeout (known from 25.9.1, fixed 26.3.1). — [26.1.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-1-1.html), [26.2.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-2-1.html), [26.3.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-3-1.html)

VRAM over budget
- Microsoft: applications should not rely on the kernel's over-budget behaviour. Budgets are per process, change over time and are generally imposed under memory pressure. — [Microsoft residency](https://learn.microsoft.com/en-ie/Windows/Win32/direct3d12/residency), [Process residency budgets](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/process-residency-budgets)
- `SetResidencyPriority` is the per-allocation lever for what gets demoted first. — [Microsoft residency](https://learn.microsoft.com/en-ie/Windows/Win32/direct3d12/residency)
- An Unreal developer forum post reports Windows demoting video memory to non-local even when the app is under its budget. Single developer report. — [Unreal forum](https://forums.unrealengine.com/t/dx12-residency-priorities-can-be-improved/2652509)
- An AMD engine talk says moving memory is expensive and can cause stutter, and recommends staying under the DXGI budget. (pre-2025, date not confirmed) — [AMD APEX memory talk](https://gpuopen.com/download/MemoryManagementInAPEX_v2.pdf)
- GPU upload heap allocations that go over budget may fall back to system memory. — [Microsoft GPU upload heaps spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12GPUUploadHeaps.html)

ReBAR and GPU upload heaps
- GPU upload heaps need the whole frame buffer CPU-visible on discrete GPUs (Resizable BAR). Detection is `D3D12_FEATURE_D3D12_OPTIONS16.GPUUploadHeapSupported`. The memory is write-combined and must not be read. — [Microsoft GPU upload heaps spec](https://microsoft.github.io/DirectX-Specs/d3d/D3D12GPUUploadHeaps.html)
- Known issue from 26.7.1 through 26.11.1: "AMD Smart Access Memory may become disabled after driver installation on Windows 10 systems." Not listed in 26.12.1. — [26.7.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-7-1.html), [26.11.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-11-1.html), [26.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html)

Enhanced Barriers and newer D3D12 features
- Jaxe requires Enhanced Barriers (`D3D12_OPTIONS12.EnhancedBarriersSupported`) and skips adapters without it. — Jaxe: `crates/jaxe-gpu/src/host.rs` lines 2960, 3386-3460
- Agility SDK 1.620 retail (28 October 2026) adds Fence Barriers Tier 1 and Batched Asynchronous Command List APIs. AMD supports both on RX 7000 and 9000 only. NVIDIA supports Fence Barriers on RTX 30 and newer and the batched APIs on all RTX. Intel supports both on Arc B-series. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/?p=14319)
- AMD's matching drivers are "AMD Software: Agility SDK Retail Edition" 26.20.12.02 (1.620) and 26.20.12.04 (1.621, adds Shader Model 6.10 items). RX 6000 is not in either feature list. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/?p=14319), [AMD Agility SDK 26.20.12.04 notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-MS-AGILITY-SDK-26-20-12-04.html)
- Agility SDK 1.722 preview adds clustered geometry, partitioned TLAS (keeps unchanged scene partitions instead of rebuilding) and indirect acceleration structure builds. AMD supports these on RX 9000 only, in Developer Preview driver 26.20.12.01. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/?p=14319)

HAGS
- Adrenalin 26.10.2 (30 October 2026) fixed "Intermittent driver timeout ... while playing video on Windows 11 with Hardware-Accelerated GPU Scheduling (HAGS) enabled on Radeon RX 7000". — [26.10.2 release notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-2.html)
- Press reports say video playback stutters or loops after 26.12.1 and that disabling HAGS or rolling back may help. AMD's 26.12.1 notes do not list it. Unconfirmed. — [Wccftech](https://wccftech.com/amds-latest-adrenalin-26-12-1-driver-reportedly-breaks-hardware-accelerated-video-playback-causing-stuttering-and-endless-frame-loops/)
- A user report describes severe stutter with HAGS on an RX 9070 XT in Apex Legends. Single report. — [EA forum](https://forums.ea.com/idea/apex-legends-bug-reports-en/hags-causes-severe-stutter-amd-overlay-temporarily-fixes-it/12853273)

Adrenalin 2025-2026 releases with tail-relevant fixes or regressions (all from AMD's release notes, driver package versions where the page shows them)

| Version | Date | Tail-relevant content | Source |
|---|---|---|---|
| 25.3.1 | 2025 (date not captured; RRA 1.8, posted 11 March 2025, already requires it) | RX 9070 launch driver. FSR 4 exclusive to RX 9070. Needed for RRA captures on RDNA 4. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-3-1.html) |
| 25.9.1 (25.10.25.10) | 2025 | Known: stutter with some VR headsets at 80/90 Hz on RX 7000. First driver with Application Specific Driver State. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-9-1.html), [Microsoft](https://devblogs.microsoft.com/directx/agility-sdk-1-716-0-preview-application-specific-driver-state/) |
| 25.12.1 | 10 Dec 2025 | FSR "Redstone" support. Fixed intermittent application freeze with the in-game Radeon Overlay. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-12-1.html) |
| 26.3.1 | 19 Mar 2026 | FSR Upscaling 4.1 on RX 9000. Fixed Cyberpunk path tracing load timeout. Fixed system crash on alt-tab on RX 7000+. Later notes recommend this version as the fallback for Blender, Subnautica 2 and Marvel Rivals crashes. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-3-1.html), [26.5.2](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-5-2.html) |
| 26.5.1 | 6 May 2026 | Fixed intermittent stuttering in Resident Evil Requiem ("Raccoon City") on RX 9000. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-5-1.html) |
| 26.6.2 (26.10.21.01) | 22 Jun 2026 | FSR Upscaling 4.1 on RX 7000. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-6-2.html) |
| 26.8.1 | 20 Aug 2026 | Regression: intermittent Starfield crash on RX 9000, AMD recommends 26.7.1. Fixed in 26.9.1. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-8-1.html), [26.9.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-9-1.html) |
| 26.10.1 (26.20.15.07) | 20 Oct 2026 | FSR Upscaling 4.1 on RX 6000. Fixed stuttering in Call of Duty: Modern Warfare 4 on RX 6000 and above. Known: crash or timeout when toggling other overlays with the Performance Metrics Overlay on; crash or hang with in-game FSR Frame Generation on RX 9000 when switching apps. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-1.html) |
| 26.10.2 (26.20.15.12) | 30 Oct 2026 | Fixed the two overlay/frame-generation issues above and the HAGS video timeout on RX 7000. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-2.html) |
| 26.11.1 (26.20.15.16) | 12 Nov 2026 | Fixed "Excessive writes to the system drive ... while the system is idle" on RX 7000 and above and while moving or resizing windows. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-11-1.html) |
| 26.12.1 (26.20.31.05) | 16 Dec 2026 | Fixed kernel memory leak on repeated app launch (RX 5000+), Overwatch 2 post-launch stutter (RX 5000/6000), driver timeouts in Delta Force and with OBS streaming (RX 7000). Known: Overwatch 2 post-launch stutter on RX 7000+. | [notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html) |

### Inferences
- A Radeon driver update is a cold start for Jaxe even though Jaxe's own caches are intact: D3D12 rejects the old blobs, and on AMD the blob was only a key anyway. The first session after an update is where 2-5 s compute freezes can return on cards below the `JAXE_WARM_COMPUTE` floor (15 GiB VRAM and 23 GiB RAM).
- The Overwatch 2 "stutter during initial gameplay after launch" entry and Jaxe's own observation of background recompilation are consistent with driver background work competing for CPU in the first minutes. That link is my inference, not AMD's statement.
- Radeon BLAS memory of roughly 48-57 bytes per triangle against 19-26 on GeForce means the same console RT scene costs a Radeon about twice the acceleration structure memory. That is one mechanism for Radeon-specific VRAM pressure. The figures are Vulkan and early 2025, so the current D3D12 ratio is unknown.
- The 26.11.1 disk-write fix implies that earlier drivers on RX 7000 and above wrote heavily to the system drive. If Jaxe's caches or the game data are on that drive, streaming I/O could have competed with it. The affected version range is not stated.

### Gaps
- AMD publishes no documentation of `DxcCache` limits, eviction or invalidation on driver update. Everything here is forum reports plus Jaxe's observation.
- No source says how HAGS changes VidMm demotion or eviction timing on Radeon. AMD's own HAGS recommendation was found only second-hand.
- BVH build speed per RDNA generation: no data found.
- I could not confirm the claim in a search snippet that a regional copy of the 26.12.1 notes lists driver version 25.10.45.35. The English page fetched here says 26.20.31.05.
- The semantics of Fence Barriers Tier 1 and the Batched Asynchronous Command List APIs were not read. Only names and vendor support are confirmed.

## 3. Vendor libraries: AGS, Anti-Lag 2, FSR 4 / Redstone, Radeon developer tools

### Takeaway
Jaxe already integrates Anti-Lag 2 through the driver extension. AGS offers application registration that Jaxe does not use. FSR ML upscaling now reaches all three families but the wider Redstone feature set does not. The Radeon tools most useful for tails are RGP (GPU-side timing), RMV (allocation and paging) and Radeon GPU Detective plus DirectX Dump Files for hangs.

### Cited Findings

AGS
- AGS requires `agsDriverExtensionsDX12_CreateDevice` in place of `D3D12CreateDevice` to reach AMD's DX12 extensions. — [AGS DX12 init docs](https://gpuopen-librariesandsdks.github.io/ags/group__dx12init.html)
- App registration lets an application register an app name and version and an engine name and version with the driver. Profile choice uses the app first, then the engine, and the closest match. Supported from Radeon Software 17.9.2. (pre-2025) — [AGS app registration docs](https://gpuopen-librariesandsdks.github.io/ags/group__dxappreg.html)
- Jaxe has no AGS integration (search for `amd_ags`, `agsInit`, `AGSContext`, `agsDriverExtensions` in `crates`, `apps`, `release` returned nothing). — Jaxe: repository search, 25 December 2026
- Application Specific Driver State (Agility SDK 1.618 retail, AMD Adrenalin 25.9.1 and later) lets capture/replay tools apply the driver's per-application workarounds for another application. Microsoft describes it for capture/replay tools only. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/agility-sdk-1-716-0-preview-application-specific-driver-state/)

Anti-Lag 2
- Anti-Lag 2 inserts its delay inside the game just before input is sampled. The DX12 flow is `Initialize`, `Update(&context, enable, maxFPS)` just before input polling, `DeInitialize`. `maxFPS` is an optional frame-rate limiter and zero disables it. — [GPUOpen Anti-Lag 2 SDK](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- With frame generation the game must call `MarkEndOfFrameRendering` after submitting the main workload and before the FSR present, and `SetFrameGenFrameType` per presented frame. — [GPUOpen Anti-Lag 2 SDK](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- Requirements: RDNA 1 and newer, Adrenalin 24.7.1 or later for DX12. The page gives no latency numbers and makes no claim about frame-time variance. — [GPUOpen Anti-Lag 2 SDK](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- ComputerBase (14 August 2026; RX 9060 XT 16 GB, RTX 5060 Ti 16 GB, Arc Pro B70; 1440p, Quality upscaling, seven games, LDAT hardware latency), as summarized by The FPS Review: every latency reducer costs frame pacing. Reflex cost up to 8% of percentile frame rate. XeLL cost 25% in one title and 14% in another. Anti-Lag 2 had the smallest average latency reduction and was the gentlest on frame pacing. It did nothing in one game. — [The FPS Review](https://thefpsreview.com/2026/08/15/the-fps-review-weekender-every-latency-reducer-costs-you-frame-pacing-and-reflex-costs-the-least-plus-9-more-hardware-reviews), [ComputerBase](https://www.computerbase.de/artikel/grafikkarten/reflex-anti-lag-2-xell-benchmark-vergleich.98595/)
- Jaxe calls the driver interface directly (`amdxc64.dll`, `AmdExtD3DCreateInterface`), always passes `max_fps: 0`, implements both frame-generation calls, pauses with XeSS frame generation, and stops for the run after three frame-start updates longer than 100 ms in 300 calls. — Jaxe: `crates/jaxe-gpu/src/antilag.rs`
- Known issue from 26.10.1: crash or timeout in Cyberpunk 2077 with FSR Upscaling, Anti-Lag and in-game frame generation during video playback on a second display on RX 9000. The 26.12.1 page places it at the end of the Fixed list but keeps the "disable in-game frame generation" workaround sentence, so its status is ambiguous. — [26.10.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-1.html), [26.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html)

FSR 4 / Redstone per generation
- FSR 4 launched exclusive to RX 9070 (25.3.1). FSR "Redstone" support arrived in 25.12.1. FSR Upscaling 4.1 came to RX 9000 in 26.3.1, RX 7000 in 26.6.2 and RX 6000 in 26.10.1. — [25.3.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-3-1.html), [25.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-12-1.html), [26.3.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-3-1.html), [26.6.2](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-6-2.html), [26.10.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-1.html)
- AMD's FSR page lists RX 6000 and RX 7000 under "Upscaling Only". Redstone is the umbrella for Upscaling, Frame Generation, Ray Regeneration and Radiance Caching (search summary of AMD's page). — [AMD FSR page](https://amd.com/FSR)
- Redstone launched RX 9000 only. — [TechRadar](https://www.techradar.com/computing/gpu/amds-fsr-redstone-for-supercharged-gaming-debuts-on-december-10-but-its-rx-9000-only-leaving-older-radeon-gpus-in-the-cold)
- RX 7000 and RX 6000 use an INT8 model for FSR 4.1 upscaling. — [Tom's Hardware](https://www.tomshardware.com/pc-components/gpu-drivers/amd-brings-official-fsr-4-1-support-to-rx-7000-series-gpus-int8-model-now-available-in-300-games-rdna-3-apus-also-getting-fsr-4-1-soon)

Radeon developer tools
- The guide names Radeon GPU Profiler (RGP), Radeon Raytracing Analyzer (RRA), Radeon Memory Visualizer (RMV, allocations, leaks and paging) and Radeon GPU Analyzer. RGP can use PIX3 markers. (pre-2025) — [GPUOpen RDNA Performance Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- RRA 1.8 opens RDNA 4 captures and needs Adrenalin 25.3.1 or later. — [GPUOpen RRA 1.8](https://gpuopen.com/learn/radeon_raytracing_analyzer_v1-8_support_for_rx9000_series_gpus_and_more/)
- Driver Experiments (Radeon Developer Panel 3.2+, Adrenalin 24.9.1+, RX 5000/6000/7000 listed) include: disable shader cache, disable barrier optimizations, disable acceleration structure optimizations, force shader wave size, disable compute queue support, disable copy queue support, disable raytracing shader inlining, zero unbound descriptors. They last only while the panel runs and AMD says they are for in-house development and testing only. (pre-2025) — [GPUOpen Driver Experiments](https://gpuopen.com/learn/rdts-driver-experiments/)
- GPUOpen's tool list also includes Radeon GPU Detective, Frame Latency Meter, GPU Reshape and OCAT (names from the site navigation, pages not read). — [GPUOpen Anti-Lag 2 page navigation](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- Agility SDK 1.620 adds DirectX Dump Files and Extended PIX Markers for GPU hang diagnosis. AMD supports them on RX 7000 and 9000. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/?p=14319), [AMD Agility SDK 26.20.12.04 notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-MS-AGILITY-SDK-26-20-12-04.html)

### Inferences
- Anti-Lag 2 is a latency feature. The only independent 2026 test found says all three vendors' latency reducers cost percentile frame rate, with Anti-Lag 2 costing least. With 1% and 0.1% lows as the goal, Anti-Lag 2 should be scored for tails on each family before it stays on by default. Jaxe's 100 ms stall guard shows the project has already seen long `Update` calls.
- The "Disable shader cache" experiment is a non-destructive way to reproduce a cold driver cache without deleting any player's `DxcCache`, which fits the protocol's rule against deleting caches. RX 9000 support for Driver Experiments was not confirmed.
- AGS engine registration could in principle select an existing AMD profile for another RAGE title. That would import behaviour tuned for a different renderer. I rate it speculative and risky.

### Gaps
- ComputerBase's per-game numbers for Anti-Lag 2 on the RX 9060 XT are on pages not retrieved. Only the summary is cited.
- No source on how the Anti-Lag 2 `maxFPS` limiter affects pacing compared with an application limiter.
- Whether Ray Regeneration or ML frame generation run on RX 7000 was not confirmed. One secondary timeline claims it and AMD's page says "Upscaling Only".
- Radeon GPU Detective and Frame Latency Meter documentation was not read.

## 4. RDNA 4 specifics

### Takeaway
RDNA 4 changes the BVH (8-wide nodes, oriented bounding boxes, compressed primitive nodes) and doubles intersection throughput per ray accelerator. All of it is chosen by the driver. I found no verified application-facing D3D12 flag for it, and one circulating claim of such a flag is unsupported by its own cited source.

### Cited Findings
- RDNA 4 moves to 8-wide box nodes of 128 bytes (4-wide on RDNA 2/3), adds one OBB rotation per box node from a table of 104 matrices, and a 128-byte compressed primitive node holding up to eight triangle pairs. RDNA 2/3 triangle nodes are 64 bytes and hold one pair. — [Chips and Cheese, 14 April 2025](https://old.chipsandcheese.com/?p=35892)
- Each RDNA 4 ray accelerator has two intersection engines: 8 box tests or 2 triangle tests per cycle against 4 and 1 before. A dedicated ray transform block offloads the TLAS-to-BLAS transform. — [Chips and Cheese](https://old.chipsandcheese.com/?p=35892)
- Throughput in the 3DMark DXR feature test, captured by the Chips and Cheese author: RX 9070 111.76 G box tests/s and 19.61 G triangle tests/s; RX 6900 XT 38.8 G and 10.76 G. — [Chips and Cheese](https://old.chipsandcheese.com/?p=35892)
- The author saw 8-wide BVHs in 3DMark, Cyberpunk 2077, Elden Ring, GTA V Enhanced Edition and Quake 2 RTX, and names no API flag, driver setting or heuristic that enables OBBs. — [Chips and Cheese](https://old.chipsandcheese.com/?p=35892)
- AMD's RRA 1.8 post confirms OBB internal nodes, 8 children per node and up to 8 triangles per triangle node on RDNA 4, and says nothing about build flags or when the driver chooses OBBs. — [GPUOpen RRA 1.8](https://gpuopen.com/learn/radeon_raytracing_analyzer_v1-8_support_for_rx9000_series_gpus_and_more/)
- Hot Chips 2025 coverage says OBBs cut false-positive intersections significantly (search summary). — [ServeTheHome](https://www.servethehome.com/amd-rdna-4-gpu-architecture-at-hot-chips-2025/)
- A third-party stub page claims RDNA 4 gains "up to 10% RT performance" when the BLAS is built with `D3D12_RAYTRACING_GEOMETRY_FLAG_USE_ORIENTED_BOUNDING_BOX` and attributes this to Chips and Cheese. — [shader-clippy stub](https://nelcit.github.io/shader-clippy/blog/oriented-bbox-not-set-on-rdna4); contradicted by [Chips and Cheese](https://old.chipsandcheese.com/?p=35892), which contains neither the flag nor the figure, and not mentioned in [Microsoft's October 2026 Agility SDK post](https://devblogs.microsoft.com/directx/?p=14319)
- BLAS memory on RDNA 4 was 47.9 bytes/triangle against 57.0 on RDNA 2/3 in one Vulkan test (Kapoulkine, RX 9070, March 2025). — [zeux.io](https://zeux.io/2025/03/31/measuring-acceleration-structures/)
- Features AMD exposes on RX 9000 only: clustered geometry, partitioned TLAS and indirect AS builds (Agility 1.722 preview), DXCGC, Linear Algebra (SM 6.10), VPblit 3DLUT. RX 7000 and 9000 share Fence Barriers, batched command list APIs, Partial Programs, Cluster ID and `ALLOW_CLUSTERS`. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/?p=14319), [AMD Agility SDK 26.20.12.04 notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-MS-AGILITY-SDK-26-20-12-04.html), [26.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html)
- Jaxe's own RDNA 4 findings: `amdxc64` compiles unannotated mesh shaders as wave64 on RDNA 4, and declaring `[WaveSize(32)]` raised `.gs` occupancy from about 75% to over 93% (Jaxe project's figure). Device hangs at a ray-binning dispatch are guarded for Navi 48 and Navi 44 by PCI ID. — Jaxe: `crates/jaxe-shader/src/emit/lower.rs` lines 467-472, `docs/amd/ray-binning-hangs.md`

### Inferences
- Do not act on the OBB flag claim. No primary source supports it, and the page that makes it is a stub with no citation to Microsoft or AMD.
- Because OBBs and 8-wide nodes are driver decisions, the only application levers are the standard build flags and geometry layout. Whether the Radeon driver gates OBBs on `PREFER_FAST_TRACE` or on non-updatable BLASes is unknown. RRA on a Jaxe capture would show directly whether Jaxe's BLASes get OBB nodes.
- Per-family code paths are justified by: BVH node format and memory (RDNA 4 against 2/3), available D3D12 features (RX 6000 is excluded from the 2026 Agility feature drivers), Redstone availability, mesh shader wave size behaviour, and the family-specific hang and compiler guards Jaxe already carries.
- Partitioned TLAS is the first API that targets Jaxe's per-frame full TLAS rebuild on Radeon. It is preview only, needs a developer preview driver and is RX 9000 only on AMD, so it is a watch item.

### Gaps
- No AMD developer documentation of "driver options an app can use" for RDNA 4 ray tracing was found.
- No build-time comparison between RDNA generations.
- GPUOpen's 2026 articles "Ray Tracing Large, Dynamic Worlds with RT-MLAS" and "How Tetrahedral Cages Reduce BVH Memory Usage" appear in the site navigation and were not read.

## 5. Adrenalin user settings

### Takeaway
Few Adrenalin settings can change tails without touching the picture, and most of those are about what else runs beside the game (overlays, recording) or pacing mode. Several default-off features lower rendered resolution or filtering and must stay off for the quality floor.

### Cited Findings
Settings that can change frame-time tails without changing image quality
- Radeon Chill regulates frame rate based on input to save power. It is off by default and disables Anti-Lag and Boost when on. — [AMD DH3-033](https://www.amd.com/en/resources/support-articles/faqs/DH3-033.html)
- Radeon Enhanced Sync is an alternative vsync mode that reduces tearing without capping frame rate. — [AMD DH3-012](https://www.amd.com/en/resources/support-articles/faqs/dh3-012.html)
- Performance Metrics Overlay: crash or timeout when other overlays open or close (26.10.1 known issue, fixed 26.10.2). The in-game Radeon Overlay caused intermittent freezes before 25.12.1. — [26.10.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-1.html), [26.10.2](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-2.html), [25.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-12-1.html)
- Record and Stream / Instant Replay: texture flicker in Battlefield 6 with recording (known through mid-2026) and driver timeouts while streaming with OBS on RX 7000 (fixed 26.12.1). — [26.6.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-6-1.html), [26.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html)
- Smart Access Memory state (can be switched off by a driver install on Windows 10, see section 2). — [26.11.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-11-1.html)
- Reset Shader Cache empties the driver cache and causes recompilation. — [macmyths guide](https://macmyths.com/amd-shader-cache-what-it-does-and-how-to-reset-it-safely/)
- An older AMD article describes a Shader Cache option set to "AMD optimized" by default that can be turned off globally. The article predates the current interface. (pre-2025) — [AMD DH-012](https://amd.com/en/resources/support-articles/faqs/DH-012.html)
- Driver-level Anti-Lag 1 adds a delay in the driver so the CPU does not run ahead of the GPU. — [GPUOpen Anti-Lag 2 SDK](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)

Settings that change image quality: see "Excluded: quality trade-off" at the end.

### Inferences
- For any Jaxe timing run the Adrenalin overlay, recording, Chill, Boost and driver-level upscaling should be recorded as off in the experiment note. The protocol already bans extra overlays and recording.
- HAGS is a Windows setting, not an Adrenalin one, but belongs in the same record because 2026 driver notes tie it to timeouts on RX 7000.

### Gaps
- No AMD source states which Adrenalin settings affect frame-time variance. The list above is derived from known-issue entries and feature descriptions.
- Whether the current Adrenalin UI still has a per-game shader cache toggle was not confirmed.
- Frame Rate Target Control was not sourced in this session.

## 6. NVIDIA and Intel differences

### Takeaway
The same Windows memory manager and D3D12 runtime sit under all three vendors, so the differences are in the driver cache controls, BVH size, wave width, low-latency SDK behaviour and which new D3D12 features each vendor ships.

### Cited Findings
- Shader cache: NVIDIA exposes a Shader Cache Size setting (Disabled through fixed sizes, Driver Default, Unlimited). A Windows-focused article says NVIDIA's support article gives the default as 16 GB. Secondary source. — [WindowsForum](https://windowsforum.com/news/nvidia-dxcache-using-too-much-disk-space-how-to-clear-shader-cache-safely.446181/)
- A cache limit that is too small prunes shaders still in use and brings stutter back (NVIDIA Linux forum reports). — [NVIDIA developer forum](https://forums.developer.nvidia.com/t/pre-compiled-shader-cache-cleaned-by-nvidia-driver-causing-stutter-when-launching-vulkan-apps/336196)
- The NVIDIA app has an auto shader compilation feature aimed at load times and stutter. — [TweakTown](https://www.tweaktown.com/news/110796/nvidia-apps-new-auto-shader-compilation-feature-speeds-up-game-loading-and-reduces-stuttering/index.html?type=Games)
- Intel Arc has no manual shader cache size control. — [Intel community](https://community.intel.com/t5/Graphics/Support-for-changeable-manual-custom-Shader-cache-size-on-arc/td-p/1744950)
- Intel's consumer page describes a Precompiled Shader Distribution system for select games (search summary). — [Intel Arc page](https://game.intel.com/technology/arc/)
- BVH size per triangle (same test as section 2): GeForce RTX 5070 18.8, RTX 4090 25.7, Arc B580 45.0, Radeon RX 9070 47.9, RX 7900 GRE 57.0. — [zeux.io](https://zeux.io/2025/03/31/measuring-acceleration-structures/)
- NVIDIA's guidance (GDC 2019 era, pre-2025): keep BLAS/TLAS build and update work near 2 ms per frame, rebuild the TLAS every frame, `PREFER_FAST_TRACE` plus compaction for static BLASes, `PREFER_FAST_BUILD` for geometry rebuilt every frame, move AS management to an async compute queue. Compaction cut BLAS memory by at least 50% in some games with no trace penalty. — [NVIDIA RTX best practices](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/), [NVIDIA compaction tips](https://developer.nvidia.com/blog/tips-acceleration-structure-compaction)
- Intel's ray tracing guide advises doing work in hit shaders, minimizing ray payload, and notes the driver compiles opaque and non-opaque intersection shader variants per hit group. — [Intel ray tracing developer guide](https://www.intel.com/content/www/us/en/developer/articles/guide/real-time-ray-tracing-in-games.html)
- Low latency: Reflex cost up to 8% of percentile frame rate and XeLL up to 25% in ComputerBase's August 2026 test, against the smallest cost for Anti-Lag 2. Reflex 2 adds Frame Warp. — [The FPS Review](https://thefpsreview.com/2026/08/15/the-fps-review-weekender-every-latency-reducer-costs-you-frame-pacing-and-reflex-costs-the-least-plus-9-more-hardware-reviews), [PC-Welt](https://www.pcwelt.de/article/2592982/nvidia-reflex-2.html)
- Agility 1.620/1.722 support: NVIDIA ships batched command list APIs, DirectX Dump Files and the 1.722 ray tracing features on all RTX GPUs and Fence Barriers on RTX 30 and newer. Intel ships them on Arc B-series. AMD limits them to RX 7000/9000 (RX 9000 for the ray tracing preview). Partial Graphics Programs are AMD only so far. — [Microsoft DirectX blog](https://devblogs.microsoft.com/directx/?p=14319)
- Wave width: NVIDIA and Intel run 32 lanes only. Radeon runs 32 or 64. Jaxe translates console wave64 compute programs into 32-lane halves for NVIDIA. — Jaxe: `release/jaxe.ps1` line 7698, `crates/jaxe-gpu/src/host.rs` lines 3058-3060
- VRAM pressure: a single user report describes a `dwm.exe` dedicated-memory leak on VidMM eviction with an RTX 5090 on driver 617.14. Not acknowledged by NVIDIA. — [NVIDIA developer forum](https://forums.developer.nvidia.com/t/rtx-5090-617-14-dwm-exe-leaks-dedicated-vram-on-every-vidmm-eviction-recurring-0x10e-0x2d-dxgmms2-bugcheck/386267.md)

### Inferences
- Jaxe's Radeon-specific warm-compute path exists because the Radeon blob is only a key. Whether GeForce or Arc cached blobs contain machine code was not sourced here, so the same cold-after-update risk on those vendors is unknown.
- A Radeon-specific VRAM margin is defensible from BVH size alone. A GeForce card with the same VRAM holds the same RT scene in about half the acceleration structure memory.
- Latency SDK defaults should be decided per vendor from tail data, since the measured pacing cost differs by vendor.

### Gaps
- No NVIDIA or Intel statement on what their D3D12 cached PSO blobs contain.
- No vendor comparison of BLAS build time.
- No Intel developer documentation on driver shader cache behaviour.
- XeLL integration details were not read.

## 7. What Jaxe already found on these cards, and agreement or conflict with vendor guidance

### Takeaway
Jaxe's Radeon work agrees with vendor guidance on TLAS rebuilds, driver concurrency limits, residency priorities and copy-queue uploads. It conflicts on pipeline libraries (Jaxe abandoned them for good reason), on VRAM headroom (88-92% of budget against AMD's 80% of VRAM) and, in several places, with the user's quality floor.

### Cited Findings
Agreements
- TLAS rebuilt every frame on Radeon by default. Matches AMD and NVIDIA guidance. — Jaxe: `docs/amd/radeon-tlas.md`; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- A shared limit of eight concurrent AMD driver calls for root signature creation, cached pipeline loads and pipeline creation. Consistent with AMD's lock-contention warning. — Jaxe: `docs/shader-workers.md`; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Residency priorities set so targets and placed-buffer heaps outrank streamed textures. Matches Microsoft's lever. — Jaxe: `crates/jaxe-gpu/src/residency.rs`; [Microsoft residency](https://learn.microsoft.com/en-ie/Windows/Win32/direct3d12/residency)
- Final buffer copies go to the copy queue. GPU upload heaps used where `OPTIONS16` reports support, with a ReBAR probe in the launcher. Matches AMD's copy-queue and ReBAR advice. — Jaxe: `crates/jaxe-gpu/src/queues.rs`, `docs/rebar.md`, `crates/jaxe-gpu/src/rebar.rs`
- Barrier deduplication, stage narrowing and empty-list skipping. Matches AMD's barrier and command-list advice. — Jaxe: `crates/jaxe-gpu/src/perf_flags.rs`, `docs/shader-cache-and-frame-analysis.md`, `docs/rdna4-rendering.md`
- Anti-Lag 2 integrated at the title's frame start with both frame-generation calls. Matches the SDK. — Jaxe: `crates/jaxe-gpu/src/antilag.rs`; [GPUOpen Anti-Lag 2 SDK](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)

Conflicts or tensions
- Pipeline libraries: AMD prefers them over cached blobs. Jaxe replaced its pipeline library with per-pipeline blobs because the library was rewritten whole at every save (5.35 GB, over 79 s under Proton, Jaxe project's figures). — Jaxe: `crates/jaxe-gpu/src/pipeline/blobs.rs` lines 10-14; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- VRAM headroom: Jaxe targets 88-92% of the current Windows budget and samples at most once per second. AMD suggests about 80% of total VRAM and an event instead of polling. No `RegisterVideoMemoryBudgetChangeNotificationEvent` or `SetVideoMemoryReservation` call was found in `crates/`. — Jaxe: `release/MemoryManagement.md`, repository search; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Committed against placed: `CreateCommittedResource` appears at 39 call sites in `crates/jaxe-gpu/src` and `CreatePlacedResource` at 9. Call sites, not runtime counts. AMD prefers placed. — Jaxe: repository search; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- RDNA 4-only defaults: `JAXE_SKIP_EMPTY_LISTS` and `JAXE_FSR_BATCH_BARRIERS` are on for RDNA 4 and off elsewhere, while AMD's advice is not generation-specific. — Jaxe: `docs/rdna4-rendering.md`; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Async compute: the Radeon lighting fix forces `JAXE_ASYNC_COMPUTE=0` and used about 1.3 GB more VRAM in an RX 9070 XT benchmark (Jaxe project's figure). It is off by default. AMD's guidance favours async compute for TLAS builds. — Jaxe: `release/AMD-lighting.md`; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)
- Background compilation is left at default priority. `JAXE_D3D_BG_IDLE` and `JAXE_D3D12_BACKGROUND=0` exist as off-by-default switches with a one-run observation behind them. — Jaxe: `crates/jaxe-gpu/src/bgidle.rs`, `crates/jaxe-gpu/src/host.rs`
- Ray query count: the ray-binning replacement shader has seven inline ray queries. AMD advises one active `RayQuery` object in scope at a time. Whether the seven are live at once was not checked. — Jaxe: `docs/amd/ray-binning-hangs.md`; [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Jaxe Radeon behaviours that touch the quality floor (see the excluded list)
- RX 6000 cards can enable 2×1 shading for eligible draws under sustained load. — Jaxe: `release/RX6000.md` line 5
- Memory management Auto reduces distant, then mid-distance, then nearby texture detail as pressure rises. — Jaxe: `release/MemoryManagement.md`
- Pipeline creation skips breakable-glass prepass `cad3ecfdcdcf2a7d` on AMD unless `JAXE_AMD_GLASS_PREPASS=1`, and the AMD compiler guard can skip a pipeline after a caught compiler fault. — Jaxe: `docs/amd/AMD_CRASH_FIXES.md`
- The Radeon lighting and shadow flicker fix is off by default. — Jaxe: `release/AMD-lighting.md`

### Inferences
- The lighting fix is the sharpest tension between the user's two goals on Radeon. Quality at or above console may need it on, and it costs about 1.3 GB of VRAM and async compute. On 12 GB and smaller cards that moves the card toward the pressure states that lower texture detail and cause demotion stalls.
- Jaxe's blob-per-pipeline design is reasonable evidence that AMD's pipeline-library advice does not scale to a translation layer with tens of thousands of pipelines. I would not reopen it.
- Jaxe's 180-day driver age reminder cannot catch the specific 2026 regressions listed in section 2.

### Gaps
- I did not trace whether Jaxe initializes every aliased placed target before first use.
- I did not check which host queue runs acceleration structure builds.
- The DXGI budget as a fraction of physical VRAM on each Radeon family is not recorded in the docs read, so 92% of budget cannot be converted to a share of VRAM.

## Candidates

Ranked by expected effect on p99/p99.9 and on ≥100 ms and ≥500 ms events. All are hypotheses. "Test" refers to `.agents/skills/jaxe-performance/references/protocol.md`: release `--features bench` build, isolated fixture, A1 B1 B2 A2 then A3 B3 B4 A4, `present_us` percentiles, hitch counts at ≥50/≥100/≥500 ms, cold and warm kept separate, `compare.py` with `--variable` for single-switch comparisons, and a separate A / unchanged A / B visual review.

| # | Candidate | Mechanism | Source | Lands in Jaxe | Expected tail effect (confidence) | Quality impact | Risk | Effort | Jaxe has it? | Smallest confirming test |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Detect a cold Radeon driver cache and re-warm before play; widen compute warm below 16 GB | On `amdxc64` the cached blob is a key into `DxcCache`. After a driver update, cache reset or eviction, pipelines recompile at first use, with 2-5 s freezes reported for unwarmed compute variants | Jaxe `pipeline/make.rs`, `pipeline/blobs.rs`; [AMD community](https://community.amd.com:443/t5/drivers-software/dx12-shader-cache/m-p/523741) | `crates/jaxe-gpu/src/pipeline/make.rs` (`warm_compute_enabled_for`), `pipeline/blobs.rs` mismatch counter, `release/jaxe.ps1` compile step | Large on the first session after a driver change and on 8-12 GB cards; none when warm (medium-high on mechanism, effect size unknown) | None | Longer start; RAM and commit spikes while warming on small systems | S-M | Partly: `JAXE_WARM_COMPUTE` defaults on only at ≥15 GiB VRAM and ≥23 GiB RAM | Cold condition only. On a dedicated test machine use the Radeon Developer Panel "Disable shader cache" experiment, or a fresh test user profile, to get a cold driver cache without deleting any player's cache. `--variable JAXE_WARM_COMPUTE` 0 against 1 on a 12 GB Radeon, two ABBA blocks with fresh seeds, count ≥500 ms and ≥100 ms events and report compile time separately |
| 2 | Verify and enforce initialization of aliased placed targets on Radeon | AMD: placed resources must be fully initialized by Clear, Discard or Copy "to avoid hangs or corruption". Jaxe aliases targets and has no Discard call; 27 of 34 sampled Radeon hangs had no breadcrumb | [Guide](https://gpuopen.com/learn/rdna-performance-guide/); Jaxe `docs/amd/ray-binning-hangs.md` | Alias pool and placed target paths (`crate::poolheap`, `crate::texheap`), `crates/jaxe-gpu/src/barriers.rs` | A device hang is the worst tail event. Effect is all-or-nothing and depends on whether an uninitialized path exists (low-medium) | None if correct; a wrong discard would corrupt a target | Medium: a discard on a target whose contents are still needed loses data | M | No Discard found; coverage by clears and copies not traced | Offline first: run the fixture with the D3D12 debug layer and GPU-based validation on a diagnostics build and look for uninitialized placed-resource reports (unscored). Then a long-session hang count with `JAXE_D3D12_DRED=1` on RX 9070 XT, same save and route, A against B, recording every attempt |
| 3 | Radeon VRAM headroom A/B | AMD advises about 80% of VRAM. Radeon BVHs are about twice GeForce size. Jaxe targets 88-92% of budget | [Guide](https://gpuopen.com/learn/rdna-performance-guide/); [zeux.io](https://zeux.io/2025/03/31/measuring-acceleration-structures/); Jaxe `release/MemoryManagement.md` | `crates/jaxe-gpu/src/cardmem.rs`, `cardmem/auto.rs` (`JAXE_VRAM_TARGET_PCT`) | Fewer demotion stalls on 10-16 GB Radeon with RT on (medium on mechanism, low on size) | Conditional. A lower target can enter the pressure states that cut texture detail. Accept only if both arms spend zero samples above Normal pressure and texture detail is identical | Low | S | Switch exists; default differs from AMD's figure | `--variable JAXE_VRAM_TARGET_PCT` at the current default against a lower value on RX 9070 XT and a 12 GB card, RT on, dense drive. Compare p99/p99.9, ≥100 ms counts, shared-memory usage, over-budget samples and pressure transitions. Visual check of nearby asphalt and buildings |
| 4 | Score background driver compilation switches on Radeon | D3D background threads recompile for minutes after pipelines load. One Jaxe run saw 1,000-1,200 ms frames while they ran against 830-950 ms after. 26.12.1 lists post-launch stutter on RX 7000+ | Jaxe `host.rs`, `bgidle.rs`; [26.12.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html) | `crates/jaxe-gpu/src/bgidle.rs`, `host.rs` | Better tails in the first minutes after load on CPU-limited systems (low-medium) | None expected. Unknown whether the driver keeps better shaders later, which would affect speed, not the picture | Waits on a starved thread can last seconds (noted in `bgidle.rs`) | S | Yes, off by default | `--variable JAXE_D3D_BG_IDLE` on a warm cache, scoring the first lap after load separately from a later lap. Repeat with `JAXE_D3D12_BACKGROUND=0`. Check average FPS in the later lap for lost optimized shaders |
| 5 | Anti-Lag 2 tail audit and default | Latency reducers cost percentile frame rate in ComputerBase's test. Jaxe's guard shows `Update` calls over 100 ms occur | [The FPS Review](https://thefpsreview.com/2026/08/15/the-fps-review-weekender-every-latency-reducer-costs-you-frame-pacing-and-reflex-costs-the-least-plus-9-more-hardware-reviews); Jaxe `antilag.rs` | `crates/jaxe-gpu/src/antilag.rs`, `release/jaxe.ps1` (`AntiLag`) | Small p99 gain with it off if the cost reproduces (low-medium) | None. Input latency rises with it off | Low | S | Yes, on in at least one launcher preset | `--variable JAXE_ANTILAG2` 0 against 1, frame generation off, uncapped and capped as separate conditions, on one card per family. Record guard trips |
| 6 | Extend RDNA 4 submission defaults to RDNA 2/3 | AMD's advice on small command lists and batched barriers is not generation-specific | [Guide](https://gpuopen.com/learn/rdna-performance-guide/); Jaxe `docs/rdna4-rendering.md` | Adapter defaults for `JAXE_SKIP_EMPTY_LISTS`, `JAXE_FSR_BATCH_BARRIERS` | Lower driver CPU time per frame; small tail gain where the submit thread is the limit (low-medium) | None expected. Check shadows, depth edges, history resets | Low-medium. RDNA 2 has its own build-order guards | S | On RDNA 4 only | The device checks in `docs/rdna4-rendering.md`, then `--variable JAXE_SKIP_EMPTY_LISTS` and `--variable JAXE_FSR_BATCH_BARRIERS` separately on RX 6000 and RX 7000, off/on/on/off, plus the visual review |
| 7 | TLAS build flags on Radeon full rebuilds | A structure rebuilt every frame gains nothing from a slow high-quality build. NVIDIA recommends fast build for per-frame rebuilds. AMD recommends the compute queue | [NVIDIA RTX best practices](https://developer.nvidia.com/blog/best-practices-for-using-nvidia-rtx-ray-tracing-updated/); [Guide](https://gpuopen.com/learn/rdna-performance-guide/); Jaxe `rtfast.rs` | `crates/jaxe-gpu/src/rtfast.rs` (`JAXE_RT_FAST_TRACE=tlas_fast` or `blas`), `rt.rs` | Lower GPU time in dense traffic frames; tails only where TLAS build spikes (low) | None: same geometry, same picture. Trace speed may fall | Low; watch the RDNA 2 four-build guard and device health | S | Switch exists, unset by default | `--variable JAXE_RT_FAST_TRACE` unset against `tlas_fast` and against `blas`, dense traffic drive with RT on, on RX 6000 and RX 9000. Check reflections and device health |
| 8 | Driver-state checks in the launcher | Known 2026 states that hurt tails: SAM switched off by a driver install on Windows 10, HAGS video timeouts on RX 7000 before 26.10.2, heavy idle disk writes before 26.11.1 on RX 7000+, overlay crashes on 26.10.1 | AMD release notes in section 2 | `release/jaxe.ps1` driver and ReBAR checks | Removes pathological cases for affected users; nothing for clean systems (medium for those users) | None | Low; advice can go stale | S | Partly: ReBAR status and a 180-day driver age reminder | No timing test. Unit-test the version and state mapping in the launcher tests; confirm the ReBAR status reports Limited after reproducing the SAM-off state |
| 9 | Budget-change event in place of 1 Hz polling | AMD recommends `RegisterVideoMemoryBudgetChangeNotificationEvent`. A budget drop is seen up to a second late today | [Guide](https://gpuopen.com/learn/rdna-performance-guide/); Jaxe `release/MemoryManagement.md` | `crates/jaxe-gpu/src/host.rs` budget sampling, `hostmem.rs` | Faster reaction when another process takes VRAM (low) | None | Low | S-M | No | Synthetic: start a VRAM-consuming process mid-lap at a fixed timestamp in both arms and compare time over budget and ≥100 ms events. Normal laps as the unchanged control |
| 10 | Ray query hygiene in replacement shaders | AMD: skip procedural primitives by flag, one active `RayQuery`, avoid groupshared in RT shaders, 8×4 groups | [Guide](https://gpuopen.com/learn/rdna-performance-guide/) | `shaders/replace/*.hlsl` (for example `6d7fe7745ab9c6d8.compute.hlsl`) | GPU time, mostly average (low for tails) | None if the scene has no procedural geometry and hit semantics are unchanged; must be verified per shader | Medium: these shaders sit next to known hang sites | M | Not known | `tools/test_ray_query_guards.py` and the packaged-variant test first, then a switch or pack A/B on the RT drive plus a matched visual review of glass, fences and foliage |
| 11 | Radeon tooling for attribution | RGP for GPU-side pass timing, RMV for paging, RRA to see whether Jaxe BLASes get OBB nodes on RDNA 4, GPU Detective and DirectX Dump Files for hangs | [Guide](https://gpuopen.com/learn/rdna-performance-guide/); [RRA 1.8](https://gpuopen.com/learn/radeon_raytracing_analyzer_v1-8_support_for_rx9000_series_gpus_and_more/); [Microsoft](https://devblogs.microsoft.com/directx/?p=14319) | Diagnostics docs; `crates/jaxe-gpu/src/pix.rs` | Enabler only | None | None; never in scored runs | S | PIX, DRED and Aftermath paths exist; no Radeon tool notes found | Not a timing test. One unscored capture per tool on the fixture |
| 12 | HAGS on and off per family | HAGS interacts with Radeon drivers in 2026 notes and user reports | [26.10.2](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-10-2.html); [EA forum](https://forums.ea.com/idea/apex-legends-bug-reports-en/hags-causes-severe-stutter-amd-overlay-temporarily-fixes-it/12853273) | User guidance only | Unknown direction (low) | None | Needs a reboot between arms, so drift control is weaker | S | No guidance found | Two machine-state conditions recorded in the experiment note, each with its own ABBA block of an unchanged build as a noise check, then compare conditions |
| 13 | Agility 1.620 batched command list APIs and Fence Barriers | New submission and cross-queue sync APIs; AMD support on RX 7000/9000 only | [Microsoft](https://devblogs.microsoft.com/directx/?p=14319); [AMD Agility notes](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-MS-AGILITY-SDK-26-20-12-04.html) | `crates/jaxe-gpu/src/queues.rs`, list submission in `host.rs` | Unknown until the specs are read (low) | None expected | Needs a newer Agility runtime and a feature-specific AMD driver; no RX 6000 path | L | No | Read the specs first. Then a device test like `time_empty_title_batch_on_device` before any drive |
| 14 | Partitioned TLAS and indirect AS builds | Keeps unchanged TLAS partitions instead of rebuilding | [Microsoft](https://devblogs.microsoft.com/directx/?p=14319) | `crates/jaxe-gpu/src/rt.rs` | Potentially large for RT frames later; not usable now (low today) | None expected | Preview SDK, developer preview driver, RX 9000 only on AMD | L | No | Watch item. No test until retail |
| 15 | AGS engine registration | Could select an existing AMD driver profile | [AGS docs](https://gpuopen-librariesandsdks.github.io/ags/group__dxappreg.html) | Device creation in `host.rs` | Unknown (very low) | Unknown; a profile may change driver behaviour | High | M | No | Not recommended before AMD confirms what a profile changes |
| 16 | Pipeline library | AMD says libraries avoid locks | [Guide](https://gpuopen.com/learn/rdna-performance-guide/) | `crates/jaxe-gpu/src/pipeline/blobs.rs` | None expected | None | Jaxe already measured the cost that made it drop libraries | L | Rejected earlier | None. Listed to record the conflict |

## Excluded: quality trade-off

These lower image quality below the console picture, or change it in a way the user has ruled out, and are not candidates.

Adrenalin and driver settings
- Radeon Boost: lowers resolution in real time based on input. — [AMD DH3-033](https://www.amd.com/en/resources/support-articles/faqs/DH3-033.html)
- Texture Filtering Quality set to Performance: AMD offers Standard, High and Performance. — [AMD DH3-012](https://amd.com/en/resources/support-articles/faqs/DH3-012.html)
- Tessellation Mode override: changes how many polygons are used. — [AMD DH-012](https://amd.com/en/resources/support-articles/faqs/DH-012.html)
- Surface Format Optimization: listed among Adrenalin graphics options in AMD's older article; its exact effect was not confirmed in this session, so it is excluded on caution. (pre-2025) — [AMD DH-012](https://amd.com/en/resources/support-articles/faqs/DH-012.html)
- HYPR-RX profiles: AMD lists HYPR-RX as a one-click technology on its site navigation. Which features each profile enables was not confirmed here, so it is excluded on caution. — [26.12.1 page navigation](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-26-12-1.html)
- AMD Fluid Motion Frames 2.1: driver frame generation. Presents interpolated frames. — [25.3.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-3-1.html)
- Radeon Image Sharpening 2: applies sharpening to the image. — [25.3.1](https://www.amd.com/en/resources/support-articles/release-notes/RN-RAD-WIN-25-3-1.html)
- Driver Experiments such as disabling acceleration structure optimizations or shader optimizations: debug only, and AMD says not for end users. — [GPUOpen Driver Experiments](https://gpuopen.com/learn/rdts-driver-experiments/)

Rendering changes
- Forcing all ray-traced triangles opaque: avoided a repeatable hang on an RTX 4080 in another project and changes how rays meet glass, fences and foliage. — Jaxe: `docs/amd/ray-binning-hangs.md`
- Skipping or deferring a draw until its pipeline is ready (the usual answer to just-in-time compile hitches): missing draws. AMD's alternative is an uber-shader, which a translation layer does not have. — [Guide](https://gpuopen.com/learn/rdna-performance-guide/)

Existing Jaxe behaviours on Radeon that already trade quality and should be reviewed against the user's floor
- RX 6000 adaptive 2×1 shading under sustained load (`JAXE_RX6000_AUTO`). — Jaxe: `release/RX6000.md`
- Automatic texture detail reduction under memory pressure (`JAXE_MEMORY_AUTO`). — Jaxe: `release/MemoryManagement.md`
- Breakable-glass prepass skipped on AMD, and pipelines skipped after a caught compiler fault. — Jaxe: `docs/amd/AMD_CRASH_FIXES.md`
- Radeon lighting and shadow flicker fix off by default. — Jaxe: `release/AMD-lighting.md`
- Series S profile on 6 GiB cards. — Jaxe: `release/MemoryManagement.md`
