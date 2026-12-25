# Upscaling, frame generation, frame pacing and latency libraries (state: 25 Dec 2026)

Scope note. Nothing here was measured: the container has no GPU and no game. Every idea is a hypothesis. Numbers are quoted with their owner and hardware. "Base" means frames the title renders. "Generated" means interpolated frames. Generated frames are never counted as an improvement in 1% or 0.1% lows. Local findings cite repository-relative paths at commit `ea616ed`.

Console reference used for the quality floor: Digital Foundry (as reported by Twisted Voxel, 18 Nov 2026) measured about 1440p internal on Series X, a 30 fps target with drops to about 20 fps, and about 180 ms input latency — [Twisted Voxel](https://twistedvoxel.com/gta-6-xbox-series-x-vs-series-s-performance/). Secondary reports conflict on whether Series X upscales 1440p to 4K with TAA — [MakeTechEasier](https://www.maketecheasier.com/gta-6-series-s-720p-fsr-4-upscaling/), [GodIsAGeek](https://godisageek.com/2026/11/gta-6-xbox-series-s-specs/).

## 1. Current versions and requirements (late 2026)

### Takeaway
AMD FSR SDK 2.4 (Oct 2026) is current: ML upscaling 4.1.2 now runs on RX 9000 (FP8), RX 7000 and RX 6000 (INT8), while ML frame generation, driver-assisted frame pacing and Ray Regeneration stay RX 9000 only. Jaxe's bundled pieces match these versions; the one outlier is OptiScaler, which is a v10 pre-release nightly rather than the stable 0.9.5.

### Cited Findings

AMD
- AMD FSR SDK is at 2.4 (October 2026). It contains FSR Upscaling 4.1.2, FSR Frame Generation 4.0.2, FSR Frame Generation (Swapchain) 4.0.0, analytical FSR 3.1.6, FG Swapchain 3.1.7 and Ray Regeneration 1.2.1 — [GPUOpen FSR SDK](https://gpuopen.com/amd-fsr-sdk/)
- FSR Upscaling 4.1.2 runs on RX 9000, 7000 and 6000 discrete GPUs. RX 9000 uses the full FP8 model. RX 7000 and RX 6000 use the full INT8 model. Other GPUs get analytical FSR 3.1.6 — [GPUOpen FSR SDK](https://gpuopen.com/amd-fsr-sdk/), [SDK 2.4 blog](https://gpuopen.com/learn/amd-fsr-sdk-2-4-rx-6000-ryzen-apus/)
- Upscaler version dates: 4.1.2 on 2026-10-28, 4.1.1 on 2026-06-24 (RX 7000 support), 4.1.0 on 2026-03-18 — [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/)
- FSR Frame Generation 4.0.2 (ML) needs Windows 11, an RX 9000 GPU, and DX12 with Agility SDK 1.4.9+ (Shader Model 6.6). Other GPUs get analytical FG 3.1.6 (RX 5000 and up) — [GPUOpen FSR SDK](https://gpuopen.com/amd-fsr-sdk/)
- FG (Swapchain) 4.0.0 is new in SDK 2.4 (2026-10-28) and adds Driver-Assisted Frame Pacing: RX 9000, Adrenalin 26.10.1+ (released 20 Oct 2026), Windows 11 with hardware-accelerated GPU scheduling as the validated setup — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/), [GPUOpen FSR SDK](https://gpuopen.com/amd-fsr-sdk/)
- When an application does not pin an effect version, the FSR API picks the newest and prefers a driver-provided version if strictly newer. Pinning a version opts out of driver upgrades — [GPUOpen FSR SDK](https://gpuopen.com/amd-fsr-sdk/)
- Ray Regeneration 1.2.1 is a standalone ML denoiser: RX 9000, DX12, SM 6.6, Windows 11. Radiance Caching 0.9.0 is still a technical preview, DX12 only, unchanged in SDK 2.4 — [GPUOpen FSR SDK](https://gpuopen.com/amd-fsr-sdk/)
- Anti-Lag 2 SDK is at 2.0.6 (November 2026, "performance and stability improvements"). It supports RX 5000 and newer, DX12 from Adrenalin 24.7.1 — [GPUOpen Anti-Lag 2](https://gpuopen.com/anti-lag-2/)
- Adrenalin 26.12.1 (16 Dec 2026) is the newest driver found; its notes list game fixes and DirectX Compute Graph Compiler support, and a known Cyberpunk 2077 instability on some RX 9000 systems with in-game frame generation (search snippet, page not opened) — [AMD release notes 26.12.1](https://www.amd.com/en/resources/support-articles/release-notes/rn-rad-win-26-12-1.html)
- AMD's AFMF page describes AFMF 2.1: driver-level frame generation, VSync must be off, RX 7000 and newer support borderless fullscreen, RX 6000 exclusive fullscreen only — [AMD AFMF](https://www.amd.com/en/products/software/adrenalin/afmf.html)

Intel
- XeSS SDK 3.0.2 is the newest release on GitHub (dated 24 Jul; the page omits the year). It updates XeLL to 1.3.2.10 and fixes a non-Intel memory leak and a `minimumIntervalUs` unit bug. 3.0.1 fixed a frame-rate limit wrongly lowered after `ResizeBuffers` or a multiplier change. 3.0.0 added 3x and 4x multi-frame generation on Arc — [intel/xess releases](https://github.com/intel/xess/releases)
- XeSS-FG runs on any non-Intel GPU with Shader Model 6.4, but "on non-Intel GPUs the maximum number of generated frames is one". It needs a working XeLL integration on all GPUs and does not support exclusive fullscreen — [XeSS-FG developer guide](https://github.com/intel/xess/blob/main/doc/xess_fg_developer_guide_english.md)
- Standalone XeLL (without XeSS-FG) is not supported on non-Intel GPUs — [intel/xess releases](https://github.com/intel/xess/releases)

NVIDIA
- DLSS 4.5 (CES, January 2026) shipped a second-generation transformer Super Resolution model for all RTX GPUs. Dynamic Multi Frame Generation and a 6x mode (RTX 50) were announced for spring 2026 — [NVIDIA DLSS 4.5](https://www.nvidia.com/en-us/geforce/news/dlss-4-5-dynamic-multi-frame-gen-6x-2nd-gen-transformer-super-res/)
- Reflex 2 Frame Warp launched on 10 Dec 2026 in one game (The Finals), on RTX 20 and newer. NVIDIA's own figures: 50 ms with Reflex off, 26 ms with Reflex, 13 ms with Frame Warp. It does not support DLSS Frame Generation and only reduces camera-movement latency. A public SDK is promised "in the near future" (search snippets) — [PC Gamer](https://www.pcgamer.com/hardware/nvidia-finally-launches-reflex-2-in-the-finals-claims-up-to-74-percent-latency-reduction-and-hopefully-more-games-to-join-soon), [gHacks](https://www.ghacks.net/2026/12/11/nvidia-reflex-2-with-frame-warp-is-out-in-the-finals-and-cuts-pc-latency-by-up-to-74/)

OptiScaler
- v0.9.5 (16 Nov) is the latest stable: FFX 2.4, FSR 4.1.2 with official INT8 for RDNA 2 and APUs, FSR-FG 4.0.2 with hardware flip metering on RDNA 4 (driver 26.10.1+), XeSS 3.0.2. The 0.9 branch is now in maintenance mode — [OptiScaler releases](https://github.com/optiscaler/OptiScaler/releases)
- The v10 nightly adds a Flip Meter swap chain for RDNA 4, Dynamic MFG, FG Overlap ("can pace worse unless Flip Meter is used"), LatencyFlex 2 and frame-limiter fixes (output freeze, FPS halving) — [OptiScaler releases](https://github.com/optiscaler/OptiScaler/releases)

What Jaxe ships (local)
- FSR runtime is loaded from `JAXE_FSR_PATH` by function pointer; comments name FSR SDK 2.4 and FG (Swapchain) 4.0 — `crates/jaxe-gpu/src/ffx.rs`, `crates/jaxe-gpu/src/fsrfg.rs:584-587`
- XeSS SDK is pinned to 3.0.2 — `release/jaxe.ps1:4438-4439`
- OptiScaler is `nightly-20261206 (v10.0.0-pre1 bb537f52)` plus MFG Unlocker v1.7.3 — `release/optiscaler/version.txt`
- Mochi neural rendering accepts `nvngx_dlssnr.dll` 310.9.16 or 310.8.0 — `README.md:240`

### Inferences
- FSR, FG swap chain and XeSS versions in Jaxe are current. No SDK upgrade is pending that would change base frame time.
- The bundled OptiScaler is a pre-release nightly while a stable 0.9.5 exists with the same FFX 2.4 and XeSS 3.0.2 content. The nightly carries features the launcher uses (Dynamic MFG, XeFG input), so a downgrade may not be possible; it is a stability risk to weigh, not an outdated version.
- DLSS and Reflex are irrelevant on Radeon except through OptiScaler's NGX replacement paths. Reflex 2's lack of frame-generation support means Jaxe's own "frame warp with frame generation" has no vendor reference to compare against.

### Gaps
- AFMF 3 could not be verified; AMD's page still describes AFMF 2.1 and no release note found mentions a newer version.
- Whether Radiance Caching reached production in 2026 could not be confirmed beyond "technical preview 0.9.0" on GPUOpen.
- Whether Anti-Lag 2 SDK 2.0.5 or 2.0.6 changed the driver interface structures Jaxe mirrors by hand (`APIData_v1`, `APIData_v2`) was not checked; curl to github.com is blocked and the SDK header was not read.
- DLSS 4.5 Dynamic MFG release status after "spring 2026" was not confirmed from a primary source.
- Year of the XeSS 3.0.2 and OptiScaler 0.9.5 releases is inferred as 2026 from context; the pages omit it.

## 2. Cost of each upscaler and its effect on real frame-time tails

### Takeaway
AMD's own table puts FSR 4.1.2 at about 1.3 ms at 4K on an RX 9070 XT but 2.0 to 3.2 ms on RX 7000 and RX 6000 cards at their target resolutions, a fixed per-frame GPU cost set mostly by output resolution. An upscaler can only help tails in GPU-bound frames; in CPU-bound frames it is pure overhead, and no source measured its effect on 1% lows directly.

### Cited Findings
- AMD reference cost of FSR 4.1.2 (Performance mode, RCAS off, peak GPU clocks; AMD's measurement) — [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/):

| GPU | Model | Target resolution | Cost |
|---|---|---|---|
| RX 9070 XT | Full FP8 | 3840x2160 | 1316 µs |
| RX 9070 XT | Full FP8 | 1920x1080 | 352 µs |
| RX 9060 XT | Full FP8 | 3840x2160 | 3433 µs |
| RX 9060 XT | Full FP8 | 1920x1080 | 583 µs |
| RX 7900 XTX | Full INT8 | 3840x2160 | 3070 µs |
| RX 7800 XT | Full INT8 | 2560x1440 | 2050 µs |
| RX 7600 | Full INT8 | 1920x1080 | 1998 µs |
| RX 6900 XT | Full INT8 | 3840x2160 | 3190 µs |
| RX 6700 XT | Full INT8 | 2560x1440 | 2460 µs |
| RX 6600 | Full INT8 | 1920x1080 | 2183 µs |
| RX 6500 XT | Full INT8 | 1920x1080 | 3130 µs |

- "Upscaling from a lower resolution is slightly faster than upscaling from a higher one, but performance is mostly bound by the target resolution" — [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/)
- FSR 4.1.2 working set is about 318 MB at 4K and 81 MB at 1080p (AMD, RX 9070 XT) — [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/)
- An independent user test with FFX SDK 2.0 on an RX 9070 XT measured FSR 3.1 at 0.51 ms and FSR 4 at 0.70 ms (resolution not stated in the snippet; reported second-hand) — [TechRadar](https://www.techradar.com/computing/gpu/watch-out-nvidia-amds-fsr-4-tech-offers-a-big-leap-for-pc-games-but-theres-a-catch)
- ComputerBase 4K geometric mean (as relayed by TechPowerUp, June 2026): FSR 4.1 Quality gave 52.6 fps on RX 7900 XTX and 56.5 fps on RX 9070 XT; Performance gave 65.2 and 71.9 fps. The headline is that FSR 4.1 on RDNA 3 is notably slower than FSR 3.1 (search snippet) — [TechPowerUp](https://www.techpowerup.com/350320/amds-fsr-4-1-performance-on-rdna-3-notably-slower-than-fsr-3-1)
- TechSpot noted that at 1440p upscaling does not benefit the RX 9070 XT over the 7900 XTX, "possibly due to a CPU bottleneck" (search snippet) — [TechSpot](https://www.techspot.com/review/3204-radeon-9070-xt-vs-7900-xtx-fsr-upscaling-performance/)
- PCGamesHardware (29 Jun 2026, RX 7900 XTX at 4K) found VRAM allocation with FSR 4.1 equal to or slightly below FSR 3.1 in three games (for example Forza Horizon 6 Native: 11.9 vs 12.3 GiB), and called FSR 4.1 "more resource-intensive than FSR 3.1" without fps figures on that page — [PCGH](https://www.pcgameshardware.de/FidelityFX-Super-Resolution-Software-277617/Specials/FSR-4-RDNA-3-Release-Test-Benchmarks-1546566/4/)
- The reset flag costs slightly more than a normal frame because FSR clears internal resources — [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/)
- Tom's Hardware found upscaling models carry overhead and that CPU limits remain visible with DLSS Performance at 4K mainly on lower-end CPUs; it did not report 1% lows or test FSR (search snippet) — [Tom's Hardware](https://www.tomshardware.com/tech-industry/cpu-scaling-with-dlss-investigating-cpu-performance-in-the-age-of-upscaling)
- Local: every title frame reset destroys and recreates the FidelityFX context — `crates/jaxe-gpu/src/dlss.rs` (module comment). XeSS recreates its context when the output size changes — `crates/jaxe-gpu/src/xess.rs` (module comment)
- Local: the launcher already runs an RDNA 3 benchmark trial that compares the profile with FSR 3.1 when FSR version is Auto — `release/jaxe.ps1:717-737`
- Local: native Mochi neural rendering "costs GPU time and can reduce FPS"; "Model Interleave" reuses a result for one more frame — `README.md:237-244`, `crates/jaxe-gpu/src/nr.rs`

### Inferences
- At a 60 fps target (16.7 ms), the AMD-quoted INT8 cost is roughly 12 to 15% of the frame on an RX 7800 XT or RX 6700 XT at 1440p and about 18 to 19% on an RX 7900 XTX or RX 6900 XT at 4K. On an RX 9070 XT at 4K it is about 8%. These are Performance-mode figures; Quality and Native AA should cost slightly more.
- GPU-bound frames: lowering shaded pixels helps the tail, but the console already renders at about 1440p, so the quality floor forbids going lower. What remains is the choice of reconstruction at the same internal resolution. The title's own TAA is the console picture by definition and avoids the 2 to 3 ms INT8 cost on RDNA 2 and 3.
- CPU-bound frames (the console's worst drops are described as CPU load): the upscaler cannot shorten them. Its cost only matters if it pushes a borderline frame over the GPU budget.
- Cost variability: the upscaler is a fixed compute workload, so its own variance should be small. The known variable parts are context creation (hundreds of MB and pipeline creation) and reset frames. A context recreated during play would be a hitch.
- Interleaved neural rendering alternates frame cost between consecutive frames, which raises base frame-time variance by design.

### Gaps
- No source measured upscaler cost variance, or 1% and 0.1% lows with and without an upscaler in a CPU-bound scene.
- No independent millisecond cost for FSR 4.1.2 INT8 on RX 6000 was found; only AMD's table.
- Cost of the title's own TAA and of XeSS-SR on Radeon was not found.
- Cost of FSR 4.1.2 in Native AA mode specifically is not published; AMD's table is Performance mode.

## 3. Frame generation: pacing, base-rate cost, latency, known judder causes

### Takeaway
Frame generation never improves base tails and usually costs base frame time (AMD quotes 2.1 to 2.2 ms for ML generation). AMD's 2026 fix for uneven generated-frame delivery is driver-assisted pacing, which only engages under strict conditions (RX 9000, driver 26.10.1+, borderless fullscreen covering the display, VSync off, output inside the VRR window, generation dispatched by AMD's swap chain).

### Cited Findings

How each SDK paces
- AMD's FG swap chain creates two CPU threads. A high-priority pacing thread tracks a moving average of frame time and waits for GPU work to finish. A present thread composes UI, waits for the target delta, then presents the generated and then the real frame. It uses a busy-wait loop because "Windows is not a real-time operating system and variable refresh rate displays are sensitive to timing imprecisions" — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- "To prevent any frame time spikes from impacting pacing too much, the moving average of several frames is used to estimate the frame time" — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- Driver-Assisted Frame Pacing delegates final present timing to the display driver. Requirements: RX 9000 or later, Adrenalin 26.10.1+, FG Swapchain 4.0.0+, exclusive or borderless fullscreen covering the display, VSync disabled, presenting within the VRR window. They are evaluated continuously; leaving them falls back to user-mode pacing — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- Driver-assisted pacing "requires frame generation to be dispatched by that swapchain during presentation. Integrations that dispatch frame generation manually and present through their own swapchain do not use it" — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- Manual dispatch is "possible, but highly discouraged" — [FG API manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-api/)
- XeSS-FG uses a proxy swap chain. On Intel GPUs the driver paces; on other vendors a high-priority background thread submits presents to an internal high-priority direct queue — [XeSS-FG developer guide](https://github.com/intel/xess/blob/main/doc/xess_fg_developer_guide_english.md)
- DLSS 4 uses hardware flip metering for generated-frame pacing; FSR Redstone at launch did not (Digital Foundry, December 2025, via search snippet; page returned 403) — [TechPowerUp](https://www.techpowerup.com/344255/amd-fsr-redstone-has-a-frame-pacing-problem-doesnt-use-flip-metering)

Cost on base frames and minimum base rate
- AMD reference cost of ML frame generation 4.0.2: 2.2 ms at 3840x2160 on RX 9070 XT, 2.1 ms at 2560x1440 on RX 9060 XT. Memory: 410 MB at 4K, 313 MB at 1440p (AMD, RX 9070 XT, excluding swap chain overhead) — [FSR FG 4.0.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-ml/)
- With `allowAsyncWorkloads` false, optical flow and generation run on the main graphics queue. With it true they run on an async compute queue and overlap the next frame, which "can improve performance depending on the GPU and workloads"; AMD strongly advises profiling it — [FG API manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-api/)
- Analytical FG 3.1.6 is designed for an input of at least 60 fps; ML FG 4.0.2 for at least 30 fps. FG Swapchain 3.1.7 works from 30 fps "but frame-pacing may not be optimal" — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- AMD recommends disabling generation when the rate stays below the threshold: it "can help performance in both CPU and GPU limited scenarios, since interpolation happens on the GPU and disabling ... will also disable the busy wait loops in the pacing logic and free up CPU resources". Re-evaluate over a couple of seconds and only reverse on a change larger than the generation cost — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- XeSS-FG: 40 fps minimum, 60 fps recommended. Changing the interpolated-frame count "may trigger shader compilation", so use it only on a user settings change. High-resolution motion vectors "can greatly reduce performance of frame generation" — [XeSS-FG developer guide](https://github.com/intel/xess/blob/main/doc/xess_fg_developer_guide_english.md)
- CapFrameX testing relayed by Notebookcheck found frame-time consistency and 1% lows can degrade under frame generation while average fps rises (search snippet) — [Notebookcheck](https://www.notebookcheck.net/Frame-generation-does-boost-FPS-but-at-what-cost.1252891.0.html)

VSync, VRR, tearing, windowing
- AMD: the application should keep the rendered rate "slightly below half the desired output frame rate"; with VSync on, rendering is implicitly limited to half the refresh rate — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- AMD: with VSync on and a base rate under half the refresh rate (or under the VRR minimum), some frames show for two refreshes, "resulting in micro-stuttering" — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- AMD: in windowed mode VRR and tearing are unavailable, not all generated frames get shown, and the rate should be capped to half the refresh rate (Frame Rate Target Control is suggested as an alternative) — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- AMD: toggling VSync dynamically resets VRR and pacing needs a few frames to adapt, so revisit the decision only every few seconds — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- AMD integration advice for even delivery: use `GetFrameLatencyWaitableObject` so the CPU does not run ahead; split the frame into multiple command-list submissions "to ensure presents can execute at the time intended ... avoid micro stuttering and assure good VRR response"; keep application GPU queues at normal priority; keep concurrent command lists short; no more than 2 back buffers — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- Frame IDs must increase by exactly one; any other step resets generation — [FG API manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-api/)

Measured pacing defects
- Hardware Unboxed retested FSR Frame Generation on 20 Aug 2026 (RX 9070 XT, Adrenalin 26.7.1, 240 Hz monitor, 10 games, PresentMon plus 960 fps camera). It found a "double tap" pattern, a generated frame shown briefly followed by a real frame held longer, in both driver-upgraded FSR 3.1 titles and native FSR 4 titles. In Crimson Desert, turning generation off (about 90 fps) gave more consistent intervals than about 115 fps with it on. Qualitative, one test system — [XenoSpectrum](https://xenospectrum.com/en/amd-fsr-framegen-pacing-retest/)
- That retest predates driver 26.10.1 and FG Swapchain 4.0.0 (28 Oct 2026), which introduced driver-assisted pacing — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)

Measurement
- FG Swapchain 4.0.0 reports each presented frame's type on DX12 so PresentMon-based tools can separate generated from application frames; current PresentMon shows the generated type as "Unknown" but still distinct — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- PresentMon 2.3.0 added frame-generation tracking and a FrameType metric; 2.1.0 added Animation Error (search snippet) — [PresentMon releases](https://github.com/GameTechDev/PresentMon/releases), [Gamers Nexus](https://gamersnexus.net/gpus-cpus-deep-dive/fps-benchmarks-are-flawed-introducing-animation-error-engineering-discussion)

What Jaxe does (local)
- Default frame generation is Off — `release/jaxe.ps1:442`
- FSR generation is dispatched by hand without AMD's swap chain, on the graphics queue, with `allow_async: false`; Jaxe's own pacer thread shows the pictures — `crates/jaxe-gpu/src/fsrfg.rs` (module comment, lines 496 and 807), `crates/jaxe-gpu/src/dlssfg.rs`
- Jaxe's pacer schedules generated and real pictures at even steps of the title's frame interval and waits with a condition-variable timeout; a late wake drops superseded generated pictures and counts `LATE` and `DROPPED` — `crates/jaxe-gpu/src/dlssfg.rs:1135-1152, 2384-2470`
- AMD's swap chain is used instead when `JAXE_FSR_FG_SWAPCHAIN=1`; the launcher's Auto turns it on for RDNA 4 — `crates/jaxe-gpu/src/fsrfg.rs:584-700`, `release/jaxe.ps1:1840`
- On other cards the launcher pins FSR generation to 3.1 and offers a "30 game, 60 shown" mode — `release/jaxe.ps1:1621, 10805`
- Even pacing (`JAXE_EVEN_PACING=1`) is set with frame generation, except XeSS — `release/jaxe.ps1:1846-1848`, `crates/jaxe-gpu/src/frame.rs`
- XeSS-FG runs through Intel's proxy swap chain; the launcher can also ask for 3x to 6x through OptiScaler with "Dynamic MFG" — `crates/jaxe-gpu/src/xefg.rs`, `release/jaxe.ps1:7691, 7790`
- No timer-resolution call (`timeBeginPeriod`) was found in `crates/` or `apps/`. The frame limiter uses a high-resolution waitable timer plus a 350 µs spin; the pacer does not — `crates/jaxe-gpu/src/frame.rs:339-415`, `crates/jaxe-gpu/src/dlssfg.rs:2424-2456`
- No VRR-aware cap exists: the cap list is fixed values and the display refresh rate is only used for the reported display mode — `release/jaxe.ps1:10805`, `crates/jaxe-gpu/src/dxgi.rs:346-365`
- The launcher has no check for hardware-accelerated GPU scheduling or for driver 26.10.1; it only checks driver age — `release/jaxe.ps1:1073-1087`

### Inferences
- With generation on, base frame time rises by roughly the generation cost whenever the GPU is the limit, because Jaxe runs it on the graphics queue with async off. Whether the async queue would overlap usefully with this title is untested; AMD says to profile.
- On RX 6000 and 7000, "30 game, 60 shown" feeds a generator designed for 60 fps input. That is a generated-frame quality concern, not a base-tail one.
- Driver-assisted pacing on RDNA 4 silently falls back whenever output leaves the VRR window, the window is not display-covering borderless, or VSync is on. Without a cap near half the refresh rate, an uncapped base rate will leave the window on many displays. `JAXE_BORDERLESS_SHORT=1` (window 1 px short) would also disqualify it.
- When a base frame hitches, AMD's moving average keeps the old cadence for a few frames while Jaxe's pacer uses the measured interval of that frame. Both show the hitch; neither hides it. The Hardware Unboxed finding suggests uneven generated-frame delivery is visible even at steady base rates when pacing is user-mode.
- Jaxe's pacer relies on a condition-variable timeout whose wake precision depends on the system timer. At a 120 Hz output (8.3 ms steps) even 1 ms of wake error is a 12% display-time error. This affects displayed cadence only.
- Dynamic multiplier changes on XeSS-FG can compile shaders per Intel, so a dynamic MFG mode is a plausible hitch source.

### Gaps
- No post-26.10.1 independent measurement of driver-assisted pacing was found, so its real effect is unverified.
- No published figure for how much FSR or XeSS frame generation lowers the base frame rate in percent, nor for XeSS-FG cost on Radeon.
- The Digital Foundry and TechSpot pages on Redstone pacing returned 403; their numbers are not quoted.
- Whether `present_us` in Jaxe's CSV counts only title presents when generation is on was not traced to its producer; the README says overlay milliseconds always refer to game frames (`README.md:310-316`).

## 4. Latency SDKs: Anti-Lag 2, Reflex, XeLL

### Takeaway
All three vendors require the sleep call immediately before input sampling at the start of simulation, with markers around the real phases. Jaxe does this for Anti-Lag 2 and Reflex, but its XeLL sleep and simulation markers are issued together at present time, which is not the documented integration.

### Cited Findings
- Anti-Lag 2: call `Update(&context, true, 0)` "at the point just before the game polls for input". The last parameter is "an optional framerate limiter. Specify zero to disable it" — [AMD Anti-Lag 2 integration](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- Anti-Lag 2 with FSR frame generation: call `MarkEndOfFrameRendering` after the main rendering is submitted and before the FSR present. `SetFrameGenFrameType` is called by FSR 3.1.1 onwards, but only if the game writes an `AntiLag2Data` struct (context pointer and enabled flag) into the swap chain's private data each frame under GUID `{5083ae5b-8070-4fca-8ee5-3582dd367d13}` — [AMD Anti-Lag 2 integration](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- AMD's built-in latency monitor (Alt+Shift+L) should show 1.0 to 2.0 GPU frames of latency with Anti-Lag 2, against 3 to 5 natively; above 3 suggests an integration problem. These values apply with frame generation disabled — [GPUOpen Anti-Lag 2](https://gpuopen.com/anti-lag-2/)
- Anti-Lag 2 targets GPU-bound scenarios — [GPUOpen Anti-Lag 2](https://gpuopen.com/anti-lag-2/)
- XeLL: "At the beginning of each frame, before sampling user input, an application should call `xellSleep`". It must be the first XeLL call with a new frame id. `XELL_SIMULATION_START` must be the first marker after it, and all marker types must be delivered each frame, delimiting simulation, render-submit and present — [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md)
- XeLL has its own limiter (`minimumIntervalUs`); "Passing frame limit to XeLL allows it to enable certain optimizations" and "Having both, application frame limiter and XeLL active at the same time is discouraged" — [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md)
- XeLL accounts for extra presents when frame generation is detected and limits the application to half the refresh rate in no-tearing mode — [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md)
- XeSS-FG: "Latency reduction solutions other than XeLL are not supported and may cause unexpected behavior" — [XeSS-FG developer guide](https://github.com/intel/xess/blob/main/doc/xess_fg_developer_guide_english.md)
- Reflex: the Vulkan low-latency extension describes calling the sleep "before input sampling to delay the start of the CPU side work" — [VK_NV_low_latency2](https://github.com/KhronosGroup/Vulkan-Docs/blob/e5dbdd580cf0696db8ed0aeb0736e0f512d9bbe1/appendices/VK_NV_low_latency2.adoc)
- NVIDIA Streamline: an incorrect Reflex integration causes "significant increases in input latency when FG is enabled" (search snippet) — [NVIDIA Streamline](https://developer.nvidia.com/rtx/streamline/get-started)

What Jaxe does (local)
- Anti-Lag 2 updates once per frame at the title's frame start, before input is read, through the driver interface directly. `max_fps` is always 0. Default is On, with frame generation Off or FSR 2x only — `crates/jaxe-gpu/src/antilag.rs`, `apps/jaxe/src/hooks.rs:1649`, `release/jaxe.ps1:442, 1717`
- A guard stops Anti-Lag 2 for the run after three frame-start updates longer than 100 ms within 300 calls — `crates/jaxe-gpu/src/antilag.rs` (module comment, `Guard`)
- With Jaxe's own pacer, only the end-of-frame signal is sent by default. A code comment records that the frame-type signal "held every present for 100-200 ms on an RX 9070 XT (driver 26.11)" — `crates/jaxe-gpu/src/antilag.rs:169-183`
- No write of the `AntiLag2Data` private data was found for AMD's swap chain path (search for the GUID and `SetPrivateData` in `fsrfg.rs`, `dlssfg.rs`, `antilag.rs`, `host.rs`)
- Reflex sleep and simulation markers stand around the title's in-game tick; frame numbers are carried from tick to present across three threads — `crates/jaxe-gpu/src/reflex.rs` (module comment)
- The launcher turns Reflex off for the ANR path because "through OptiScaler it held every frame about 200 ms" — `release/jaxe.ps1:9250`
- XeLL: `xellSleep` and the `SIMULATION_START`, `SIMULATION_END` and `RENDERSUBMIT_START` markers are all issued in `tag`, on the list that copies the frame to the back buffer at present time. Sleep mode is set with `minimum_interval_us: 0` — `crates/jaxe-gpu/src/xefg.rs:340-350, 462-485, 652-663`
- Anti-Lag 2 is paused while XeSS-FG is active — `crates/jaxe-gpu/src/antilag.rs:149-151, 306-318`
- The DXGI waitable swap chain is on by default with a maximum frame latency of 2 (`JAXE_FRAMES_IN_FLIGHT`), and the wait happens before the present — `crates/jaxe-gpu/src/host.rs:18271-18304, 19406-19418`

### Inferences
- The XeLL placement means XeLL sees a simulation phase of zero length and its sleep delays the presenting thread after the frame is already rendered. Per Intel's guide that is the opposite of the intended effect: it cannot reduce latency and may add a hold on the present path. Jaxe already has the tick-to-present frame-number hand-off in `reflex.rs` that a correct XeLL placement needs.
- Three local observations (Anti-Lag 2 frame-type holds of 100 to 200 ms, Reflex holds of about 200 ms through OptiScaler, the 100 ms guard) show that a mis-fed latency SDK is itself a source of long frames in this layer. Feeding each SDK only from the swap chain that owns pacing is the documented cure.
- On AMD's swap chain path the driver may not learn which frames are interpolated unless the private data is set. Whether FG Swapchain 4.0.0 with driver pacing still needs it is not stated.
- Anti-Lag 2's limiter would move the cap to the update thread before input sampling, the same point as its sleep. Jaxe's cap currently acts on the title's frame-event waits on the submit side, so two independent delays exist in one frame.
- Queue depth: AMD's "1.0 to 2.0 frames" target with Anti-Lag 2 implies the CPU no longer runs several frames ahead. That should shorten the recovery after a GPU-side hitch, but no source quantifies a frame-time-variance effect.

### Gaps
- No vendor document quantifies the effect of Anti-Lag 2, Reflex or XeLL on frame-time variance or 1% lows.
- The layout of `AMD::AntiLag2DX12::Context` needed for the private-data struct was not read from the SDK header (github blocked).
- Interaction of Anti-Lag 2's `maxFPS` with VRR caps is not documented in the pages read.
- The Reflex SDK programming guide was not retrieved; the sleep placement is cited from the Vulkan extension text instead.

## 5. Frame limiter practice

### Takeaway
Blur Busters' measured guidance is to cap at least 3 fps below the refresh rate under VRR and to prefer an in-engine limiter, since external CPU-level limiters add up to one frame and driver-level ones two or more. Jaxe's limiter is in-engine with a high-resolution timer, but it has no refresh-aware cap and its placement is on the present side rather than before simulation.

### Cited Findings
- "In-game framerate limiters, being at the game's engine-level, are almost always free of additional latency, as they can regulate frames at the source" — [Blur Busters G-SYNC 101, part 11](https://www.blurbusters.com/gsync/gsync101-input-lag-tests-and-settings/11/)
- RTSS (a CPU-level external limiter) "introduces up to 1 frame of delay". NVIDIA's legacy driver limiter added 2 frames, and 2 to 3.5 frames with G-SYNC. Uncapped G-SYNC at the ceiling adds 2 to 6 frames. A -2 fps limit was enough to stay below the ceiling in that test; -10 gave no further gain (Blur Busters' own measurements in Overwatch on NVIDIA hardware; an older article with later updates) — [Blur Busters G-SYNC 101, part 11](https://www.blurbusters.com/gsync/gsync101-input-lag-tests-and-settings/11/)
- Recommendation: a minimum of 3 fps below the maximum refresh rate, with VRR plus V-Sync on, because "frametime variances output by the system" cause tearing inside the VRR range when V-Sync is off; V-Sync on within the range adds "virtually no input lag" — [Blur Busters G-SYNC 101, part 15](https://www.blurbusters.com/gsync/gsync101-input-lag-tests-and-settings/15/)
- Special K's developer stated that delaying after Present gives a slim latency reduction suited to cases like G-SYNC, while the default should delay before Present (2020 forum thread, search snippet) — [Blur Busters forum](https://forums.blurbusters.com/viewtopic.php?p=59793)
- Special K's wiki describes Latent Sync (tear-free no-sync) and a "Low Latency" mode that caps a few frames below refresh for VRR users (search snippet) — [Special K wiki](https://wiki.special-k.info/Advanced/Video)
- OptiScaler added a VRR FPS limit calculator in v0.9 — [OptiScaler releases](https://github.com/optiscaler/OptiScaler/releases)
- AMD advises a waitable object or "a frame limiter set to half monitor refresh rate" with frame generation — [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- Intel discourages running an application limiter and XeLL together — [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md)

What Jaxe does (local)
- The cap is a clock the title waits on (origin and flip frame events). Ticks are absolute, so a late frame is followed by one begun at once; `JAXE_EVEN_PACING=1` instead spaces frame starts at least one interval apart. An adaptive controller damps alternating blocking flips — `crates/jaxe-gpu/src/frame.rs`, `crates/jaxe-gpu/src/frame/adaptive.rs`
- The title "is paced by a blocking wait for the flip before each present" — `crates/jaxe-gpu/src/frame.rs` (module comment)
- Sleeps use a high-resolution waitable timer plus a 350 µs spin tail — `crates/jaxe-gpu/src/frame.rs:339-415`
- Cap choices are Profile, 30, 40, 45, 60, 70, 75, 90, 120, 240, Uncapped and "30 game, 60 shown". Default is Profile — `release/jaxe.ps1:442, 10805`
- Presents use the flip model with tearing allowed and sync interval 0 unless `JAXE_VSYNC=1`; default V-Sync is Off — `crates/jaxe-gpu/src/host.rs:18239-18270, 19825-19860`, `release/jaxe.ps1:445`

### Inferences
- A user on a 120 or 144 Hz VRR display who picks 120 or Uncapped sits at or above the VRR ceiling, where Blur Busters measured the worst latency and where tearing or V-Sync backpressure begins. A derived cap (refresh minus 3, or half of that with 2x generation) is missing.
- A cap does not raise the hardware's capability, so it cannot raise absolute 1% lows of a GPU- or CPU-limited scene. What it can do is hold GPU load below saturation so transient spikes are absorbed, and remove ceiling-related stalls. The size of that effect in this title is unknown.
- Jaxe's present-side wait is equivalent to an in-engine limiter in Blur Busters' taxonomy (no external interception), but it sits after simulation. The vendor SDKs all sleep before input sampling. Moving the cap there is a latency change, not a tail change.
- For the default (no generation) case, VRR plus V-Sync on plus a refresh-minus-3 cap is the Blur Busters recipe. For FSR generation with driver-assisted pacing AMD requires V-Sync off. The two recipes conflict, so the default must depend on whether generation is on.

### Gaps
- No source measured frame-time variance (as opposed to input lag) for limiter placement before simulation versus before present.
- The Blur Busters tests are several years old and on NVIDIA hardware; no equivalent FreeSync measurement on Radeon was found.
- Special K statements are from search snippets of a 2020 thread; current documentation was not opened.

## 6. Image quality against the console's reconstruction

### Takeaway
The console picture is about 1440p internal at 30 fps. Any PC setting with at least 1440p internal resolution and a temporal resolve at least as good as the title's own TAA meets the floor; FSR 4.1 at the same internal resolution is reported as better than TAA or FSR 3.1 in most respects, at the cost in section 2.

### Cited Findings
- Series X: about 1440p internal in every tested scene, ray-traced global illumination and reflections, shadow maps rather than ray-traced shadows, 30 fps target (Digital Foundry via Twisted Voxel) — [Twisted Voxel](https://twistedvoxel.com/gta-6-xbox-series-x-vs-series-s-performance/)
- Series S: 720p internal upscaled to 1080p with FSR 4 (secondary reports of Rockstar's statement) — [GodIsAGeek](https://godisageek.com/2026/11/gta-6-xbox-series-s-specs/)
- FSR scaling presets: Native AA 1.0x, Quality 1.5x, Balanced 1.7x, Performance 2.0x, Ultra Performance 3.0x per dimension — [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/)
- TechSpot called the INT8 version of FSR 4.1 "a major step up from FSR 3.1" and found INT8 and FP8 "virtually identical" at 1080p render to 4K output (search snippet) — [TechSpot](https://techspot.com/article/3142-amd-fsr-4-upscaling-rdna-3)
- TechSpot on FSR 4.1: extra sharpness "comes with the downside of increased grain and reduced stability"; DLSS 4.5 Preset L "delivers the best image quality" in its testing (search snippet) — [TechSpot](https://www.techspot.com/article/3102-amd-fsr-41-tested/)
- OC3D found FSR 4 Performance removed ghosting that native TAA showed in Cyberpunk 2077, though native TAA looked better on trees in one scene (search snippet) — [OC3D](https://overclock3d.net/reviews/software/cyberpunk-2077-fsr-4-update-tested/3/)
- PCGH: "Native Mode" costs almost the same in FSR 3.1 as in FSR 4.1 on RDNA 3 (search snippet) — [PCGH](https://www.pcgameshardware.de/FidelityFX-Super-Resolution-Software-277617/Specials/FSR-4-RDNA-3-Release-Test-Benchmarks-1546566/2/)
- XeSS has a Native AA preset since SDK 1.3 — [intel/xess releases](https://github.com/intel/xess/releases)
- AFMF "takes cutting-edge frame generation technology and integrates it right into" the driver; it works without game integration — [AMD AFMF](https://www.amd.com/en/products/software/adrenalin/afmf.html)
- Local: a player on an RX 9070 XT saw approaching headlights flicker with FSR 4.1.2 and stay steady with 3.1.6 — `docs/lighting/lens-effects.md:29`
- Local: with Series S and Upscaler Game at 1080p the layer uses the game's built-in FSR 4; the launcher benchmark preset is Series X at 1080p — `README.md:195, 227`

Settings that meet the floor (internal resolution at least 1440p)

| Output | Setting | Internal | Extra cost over the title's TAA |
|---|---|---|---|
| 1440p | Title TAA, Series X profile | 1440p | none; this is the console resolve |
| 1440p | FSR 4.1 Native AA | 1440p | about 2.0 to 2.5 ms on RX 7800 XT or RX 6700 XT (AMD, Performance-mode figure) |
| 4K | FSR 4.1 Quality | 1440p | about 1.3 ms on RX 9070 XT, about 3.1 to 3.2 ms on RX 7900 XTX or RX 6900 XT (AMD, Performance-mode figure) |
| 4K | FSR 4.1 Native AA | 2160p | as above plus native 4K shading; README warns native 4K can run out of memory |

Excluded: quality trade-off
- FSR Balanced, Performance or Ultra Performance at 4K output (internal 1270p, 1080p, 720p).
- FSR Quality or lower at 1440p output (internal 960p or lower) and any 1080p-output preset with upscaling.
- The Series S profile and its 720p internal path.
- Radeon Super Resolution or other spatial driver upscaling in place of a temporal resolve.
- Forcing the lightweight INT8 model on a discrete GPU.
- Neural rendering "Low latency" (75% of render resolution) and "Model Interleave" (reuse can leave trails, per `README.md:237`).
- Replacing the title's TAA with analytical FSR 3.1 unless the visual review shows it is not worse than the console resolve.
- Dynamic resolution that can drop below 1440p internal.

### Inferences
- The cheapest floor-compliant resolve is the title's own TAA at the Series X internal resolution. FSR 4.1 at the same internal resolution is the "better than console" option and should be judged per GPU by its cost.
- FSR 4.1 is not uniformly better: the local headlight flicker report and TechSpot's grain and stability remarks mean the protocol's visual review (night city, reflections, fast motion) is required before it becomes a default on any card.
- Generated-frame quality is a separate axis. AFMF has no game motion vectors or HUD-less input, so it is weaker than the in-engine generators Jaxe already has; it is not recommended, but it is not a resolution trade.

### Gaps
- No direct comparison of FSR 4.1 Native AA against this title's TAA exists; Digital Foundry's original analysis was not opened.
- Whether the Series X output is a 4K temporal upscale or a plain 1440p image is unresolved between secondary sources.
- No Hardware Unboxed or Digital Foundry measurement of Native AA cost was retrieved.

## 7. Local integration review: outdated versions and missing integration points

### Takeaway
SDK versions are current. The gaps are integration details: XeLL sleep placement, no refresh-aware cap, no precondition checks for driver-assisted pacing, FSR generation always on the graphics queue, no Anti-Lag 2 private data on AMD's swap chain, and a timer-coarse wait in Jaxe's own pacer.

### Cited Findings
- XeLL sleep and simulation markers are issued at present time, contrary to Intel's "before sampling user input" rule — `crates/jaxe-gpu/src/xefg.rs:462-485`, [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md)
- FSR generation runs with `allow_async: false` on both the manual and the AMD swap chain path; AMD says async "can improve performance" and should be profiled — `crates/jaxe-gpu/src/fsrfg.rs:496, 807`, [FG API manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-api/)
- Driver-assisted pacing needs output inside the VRR window, a display-covering borderless window, V-Sync off, driver 26.10.1+, and is validated with hardware-accelerated GPU scheduling; the launcher checks none of these and has no refresh-derived cap — `release/jaxe.ps1:1073-1087, 1840, 10805`, [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- Anti-Lag 2's frame-type signal is meant to come from FSR's swap chain via private data; Jaxe does not set it and its own pacer saw 100 to 200 ms holds when sending the signal itself — `crates/jaxe-gpu/src/antilag.rs:169-183`, [AMD Anti-Lag 2 integration](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- Anti-Lag 2's built-in limiter is unused (`max_fps: 0`) — `crates/jaxe-gpu/src/antilag.rs`, [AMD Anti-Lag 2 integration](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/)
- XeLL's limiter is unused (`minimum_interval_us: 0`) and the launcher skips Jaxe's even pacing for XeSS because "our pacing on top of it cut fps for some players" — `crates/jaxe-gpu/src/xefg.rs:340-350`, `release/jaxe.ps1:1846-1848`
- Jaxe's pacer waits with a condition-variable timeout, while AMD's swap chain busy-waits for precision — `crates/jaxe-gpu/src/dlssfg.rs:2424-2456`, [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- No automatic pause of FSR generation below the generator's design rate was found; AMD recommends one with multi-second hysteresis — `crates/jaxe-gpu/src/dlssfg.rs`, [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/)
- A dynamic multi-frame mode is offered for XeSS-FG through OptiScaler; Intel says multiplier changes may compile shaders — `release/jaxe.ps1:7790`, [XeSS-FG developer guide](https://github.com/intel/xess/blob/main/doc/xess_fg_developer_guide_english.md)
- The bundled OptiScaler is a v10 pre-release nightly; stable 0.9.5 exists — `release/optiscaler/version.txt`, [OptiScaler releases](https://github.com/optiscaler/OptiScaler/releases)

### Inferences
- None of these is a version problem. Each is a place where the layer departs from the vendor's documented integration, and three of them match hold or judder symptoms already recorded in code comments.
- Items that only change displayed cadence or latency must be scored on those axes, not on base 1% lows.

### Gaps
- The search for an automatic generation pause and for `AntiLag2Data` was by text search in the four most relevant files, not a full trace; a mechanism under another name could exist.
- `OptiScaler.ini` leaves `FramePacingTuning`, `DisableFlipMetering`, `FramerateLimit` and the latency options at `auto`; what the nightly resolves `auto` to was not determined.

## Candidates

Ranked by expected effect on base (real) frame-time tails. Confidence is in the direction of the effect; magnitudes are unknown until measured. Display cadence of generated frames and latency are reported in their own column and are not tail improvements.

| # | Candidate | Base-tail effect (confidence) | Latency / displayed cadence (confidence) | Quality | Risk | Effort | In Jaxe? |
|---|---|---|---|---|---|---|---|
| C1 | Per-GPU resolve choice on RX 6000/7000: title TAA at console internal resolution as the low-cost default when GPU-bound, FSR 4.1 INT8 as the upgrade | Lower GPU-bound p99 by up to the INT8 cost (2.0 to 3.2 ms per AMD) minus the TAA cost (medium direction, low magnitude). None when CPU-bound | Latency follows frame time | Equal to console with title TAA; better with FSR 4.1 | Wrong default for users with GPU headroom | Low (launcher default and benchmark trial) | Partly: option exists, RDNA 3 trial compares FSR 3.1 only |
| C2 | Pause FSR generation automatically while the base rate stays under the generator's floor, with multi-second hysteresis | With generation on and GPU-bound: recovers about 2 ms per base frame and the pacing spin (medium). No effect with generation off | Removes generated frames during dips; lower latency in dips (medium) | Fewer artifacts below 30/60 fps input | Visible mode switch; oscillation if hysteresis is short | Medium | Not found for FSR path |
| C3 | Profile FSR generation on the async compute queue (`allowAsyncWorkloads`) on AMD's swap chain path | With generation on and GPU-bound: may lower base frame time by overlapping work (low; AMD says hardware dependent) | Neutral to slightly better | None expected | HUD-less input must be double buffered; more memory | Medium | No (`allow_async: false`) |
| C4 | Move `xellSleep` and simulation markers to the title's in-game tick; keep render-submit and present markers where they are | XeSS-FG users only: removes a sleep on the present path that can hold frames (low to medium) | Lower latency with XeSS-FG (medium, per Intel's guide) | None | Frame-id hand-off across three threads; XeSS-FG "ran well" today | Medium (reuse `reflex.rs` numbering) | No |
| C5 | Feed Anti-Lag 2 from AMD's swap chain: write `AntiLag2Data` private data each frame on the proxy path, keep the 100 ms guard | Avoids driver mis-pacing holds with FSR 2x on RDNA 4 (low; symptom seen on the other path) | Correct latency reduction with generation (medium) | None | Struct layout must match the SDK header exactly | Low to medium | No |
| C6 | Refresh-aware cap: refresh minus 3 fps without generation; (refresh minus 3)/N with Nx generation; warn when output leaves the VRR window | Removes ceiling backpressure and keeps GPU below saturation (low for absolute p99, medium for variance) | Avoids 2 to 6 frames of ceiling latency (Blur Busters); keeps driver-assisted pacing engaged (medium) | None | Wrong refresh on multi-monitor setups | Low to medium | No |
| C7 | Launcher preflight for driver-assisted pacing: RX 9000, driver 26.10.1+, Windows 11, GPU scheduling on, display-covering borderless, V-Sync off | None on base frames | Even generated-frame delivery on RDNA 4 (medium; unverified by independent tests) | None | False warnings | Low | No |
| C8 | Keep the XeSS-FG multiplier fixed during play; treat dynamic MFG as opt-in | AMD-NR/OptiScaler users: avoids shader-compile hitches on multiplier change (low to medium) | Steadier cadence | None | Less output-rate adaptation | Low | Dynamic mode is offered |
| C9 | Keep neural rendering off, or without interleave, when tails matter | NR users: removes alternating frame cost (medium direction) | Follows frame time | Interleave can leave trails; Off is the default picture | None | None (guidance) | Default is Off |
| C10 | Use Anti-Lag 2's `maxFPS` (and XeLL's `minimumIntervalUs`) as the cap when that SDK is active, instead of a second delay on the present side | Neutral expected (low) | Lower latency at the cap; one pacing authority (low to medium) | None | Title's own interval logic may fight it | Medium | No |
| C11 | High-resolution timer plus short spin in Jaxe's frame-generation pacer | None on base frames | More even generated-frame display on cards that use Jaxe's pacer (medium) | Smoother generated cadence | One core partly spinning | Low | No (limiter has it, pacer does not) |
| C12 | A/B AMD's FG swap chain 3.1.7 against Jaxe's pacer on RX 6000/7000 | None on base frames expected | May change displayed cadence either way (low) | None | Device-removal report noted for 4.0 on one RDNA 4 setup | Low (switch exists) | Switch exists; Auto uses Jaxe's pacer |
| C13 | Evaluate pinning OptiScaler to stable 0.9.5 where the launcher's features allow | Stability only | Unknown | None | Loses nightly-only features (Dynamic MFG, XeFG input, Flip Meter) | Low | Nightly bundled |

### Per-candidate detail and smallest confirming test

All timing tests follow `.agents/skills/jaxe-performance/references/protocol.md`: lock an experiment note first; isolated CLI drive with `JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`, unique `JAXE_DRIVE_DIR`; order A1 B1 B2 A2 then A3 B3 B4 A4; score with `compare.py` from `present_us` (p50, p95, p99, p99.9, max, hitch counts at 50, 100 and 500 ms); require the intended direction in both blocks and a gain above `baseline_range`; then a separate A, unchanged A, B visual review. The launcher benchmark forces 1080p with generation off, so C2 to C5, C8, C11 and C12 need the isolated CLI path. PresentMon or the driver latency monitor are diagnostics on separate unscored runs.

- C1. Mechanism: the ML upscaler is a fixed GPU cost set by output resolution; the title's TAA at 1440p internal is the console resolve. Source: [FSR Upscaling 4.1.2 manual](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-ml/). Lands in: `release/jaxe.ps1` (Upscaler default, trial at 717-737), `crates/jaxe-game/src/settings.rs` (`fsr_version`). Test: same binary, single setting change (`--variable` with the upscaler switch), RX 7800 XT or RX 6700 XT, Series X profile, 1440p, generation off, uncapped; A = FSR 4.1 Native AA, B = title TAA. Pass: p99 and p99.9 lower in both blocks; visual review shows B not worse than console reference in night city, reflections, fast motion.
- C2. Mechanism: AMD advises disabling generation below the design rate to recoup GPU time and stop busy-wait pacing. Source: [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/). Lands in: `crates/jaxe-gpu/src/dlssfg.rs` (`ask`, `switch`), `crates/jaxe-gpu/src/fsrfg.rs` (configure `frameGenerationEnabled`). Test: engine A vs B with FSR 2x on, a route with sustained dips (the 50 m/s stress drive), same cap; compare base `present_us` tails and confirm from the log that generation paused only in dips; check no extra 50 ms hitches at the switch.
- C3. Mechanism: async compute overlaps generation with the next frame. Source: [FG API manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-api/). Lands in: `crates/jaxe-gpu/src/fsrfg.rs:496, 807` plus HUD-less double buffering in `crates/jaxe-gpu/src/fsrfg/hudless.rs`. Test: RX 9070 XT, FSR 2x on AMD's swap chain, GPU-bound scene at 4K; A = async off, B = async on behind a new `JAXE_*` switch; compare base tails and VRAM peak; visual check for HUD trails.
- C4. Mechanism: Intel requires `xellSleep` before input sampling and real phase markers. Source: [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md). Lands in: `crates/jaxe-gpu/src/xefg.rs` (`tag`, `before_present`), tick hook in `apps/jaxe/src/hooks.rs`, numbering as in `crates/jaxe-gpu/src/reflex.rs`. Test: XeSS 2x on any Radeon, engine A vs B; base tails must not regress in both blocks; latency checked separately with a frame latency meter; confirm XeSS-FG still reports generated presents.
- C5. Mechanism: FSR's swap chain calls `SetFrameGenFrameType` itself when the private data is present. Source: [AMD Anti-Lag 2 integration](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/). Lands in: `crates/jaxe-gpu/src/fsrfg.rs` (proxy present), `crates/jaxe-gpu/src/antilag.rs`. Test: RX 9070 XT, FSR 2x with AMD driver pacing and Anti-Lag 2 on; A vs B; count frame-start updates over 100 ms and guard trips in the log, compare hitch rates; on a separate run read the Alt+Shift+L monitor.
- C6. Mechanism: stay inside the VRR window and below GPU saturation. Sources: [Blur Busters part 11](https://www.blurbusters.com/gsync/gsync101-input-lag-tests-and-settings/11/), [part 15](https://www.blurbusters.com/gsync/gsync101-input-lag-tests-and-settings/15/), [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/). Lands in: `release/jaxe.ps1` (cap choices at 10805, mapping near 1552), `crates/jaxe-gpu/src/frame.rs` (`ask_cap`), refresh from `crates/jaxe-gpu/src/dxgi.rs:346`. Test: single variable `JAXE_FRAME_RATE` on a 144 Hz VRR display where the scene can exceed refresh; A = 144, B = 141; compare p99, p99.9 and hitch counts. Note the protocol's warning that a cap can hide throughput changes, so report it as a variance test.
- C7. Mechanism: driver-assisted pacing silently falls back when a requirement is unmet. Source: [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/). Lands in: `release/jaxe.ps1` near 1840 and the driver check at 1073. Test: functional, not timing: on RX 9070 XT confirm from a PresentMon capture (unscored) that generated frames are evenly spaced with requirements met and uneven with V-Sync on or a windowed size; base tails as a nearby control must stay within `baseline_range`.
- C8. Mechanism: Intel says multiplier changes may compile shaders. Source: [XeSS-FG developer guide](https://github.com/intel/xess/blob/main/doc/xess_fg_developer_guide_english.md). Lands in: `release/jaxe.ps1` (AMD-NR settings 4303-4308, help 7790). Test: same binary, dynamic MFG on vs fixed multiplier on a route with varying load; compare 50 and 100 ms hitch rates per minute in `present_us`.
- C9. Mechanism: interleaved inference alternates per-frame cost. Source: `README.md:237-244`. Lands in: guidance only. Test: RX 7000 or 9000, Native Mochi Balanced with and without Model Interleave vs Off; compare p99 and the alternation of consecutive `present_us` values.
- C10. Mechanism: one limiter at the input-sampling point. Sources: [AMD Anti-Lag 2 integration](https://gpuopen.com/learn/integrating-amd-radeon-anti-lag-2-sdk-in-your-game/), [XeLL developer guide](https://github.com/intel/xess/blob/main/doc/xell_developer_guide_english.md). Lands in: `crates/jaxe-gpu/src/antilag.rs` (`max_fps`), `crates/jaxe-gpu/src/xefg.rs` (`minimum_interval_us`), `crates/jaxe-gpu/src/frame.rs`. Test: 60 fps cap with Anti-Lag 2 on, A = Jaxe clock, B = `maxFPS` 60 with the clock uncapped; base tails must not regress; latency on a separate run.
- C11. Mechanism: AMD busy-waits because VRR displays are sensitive to timing error. Source: [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/). Lands in: `crates/jaxe-gpu/src/dlssfg.rs` (`pacer`), reusing `pace_sleep` from `crates/jaxe-gpu/src/frame.rs`. Test: RX 7800 XT, FSR 2x with Jaxe pacing; compare the diagnostics counters for late and dropped pictures and an unscored PresentMon display-interval capture; base tails are the control and must stay within `baseline_range`.
- C12. Mechanism: AMD's 3.1.7 presenter uses a moving-average busy-wait pacer. Source: [FG Swapchain manual](https://gpuopen.com/manuals/fsr_sdk/techniques/frame-interpolation-swap-chain/). Lands in: existing switches `JAXE_FSR_FG_SWAPCHAIN=1` and `JAXE_FSR_FG_SWAPCHAIN_VERSION=3.1`. Test: `--variable JAXE_FSR_FG_SWAPCHAIN` on RX 6000 or 7000; base tails plus device health; display cadence from an unscored capture.
- C13. Mechanism: stable branch versus pre-release. Source: [OptiScaler releases](https://github.com/optiscaler/OptiScaler/releases). Lands in: `release/optiscaler/`. Test: functional matrix of the launcher's OptiScaler modes on 0.9.5, then the same drive comparison for the modes that still work.
