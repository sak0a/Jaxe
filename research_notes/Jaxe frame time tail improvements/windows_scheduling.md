# Windows 10/11 OS-level factors in frame-time tails, and what Jaxe can do about each

Scope notes for the report writer:

- State as of 2026-12-25. Jaxe revision examined (read-only): `ea616edb5ce8159b25ef49859bce68cf57e6114b`.
- Nothing was measured. Every Jaxe-side idea is a hypothesis. Numbers are quoted only with their owner and hardware.
- "Jaxe status" bullets are grep-verified against `crates/` and `apps/` at that revision and cite `path:line`.
- No candidate changes shader, lighting, ray tracing, texture, LOD or resolution quality. Auto SR is the one OS feature here that touches resolution, and it is listed as excluded.
- Sources that could not be opened directly (HTTP 403 or script-rendered pages) are marked "not read directly".

## 1. Scheduling: priorities, boosts, MMCSS, thread QoS, CPU Sets vs hard affinity, ideal processor, Game Mode

### Takeaway

Microsoft's own game guidance says to place frame-critical threads with CPU Sets on the performant cores, letting them float across several, because free-floating critical threads gave the same average but a worse 1% frame time. Jaxe uses hard affinity only on symmetric hosts, never uses CPU Sets or per-thread QoS, and leaves hybrid and unequal-L3 hosts to the OS by default.

### Cited Findings

Priorities and boosts

- Threads at one priority are round-robined; a higher-priority thread that becomes ready preempts a lower one without letting it finish its slice — [Scheduling Priorities, Microsoft Learn, updated 2025-07-16](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities)
- Base priorities in `NORMAL_PRIORITY_CLASS`: below normal 7, normal 8, above normal 9, highest 10, time critical 15. In `ABOVE_NORMAL_PRIORITY_CLASS`: 9, 10, 11, 12, 15. In `HIGH_PRIORITY_CLASS`: 12, 13, 14, 15, 15 — [Scheduling Priorities](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities)
- "Use HIGH_PRIORITY_CLASS with care. If a thread runs at the highest priority level for extended periods, other threads in the system will not get processor time." — [Scheduling Priorities](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities)
- "A thread with a base priority level above 11 interferes with the normal operation of the operating system." — [SetThreadPriority, Microsoft Learn, updated 2025-07-01](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadpriority)
- If a high-priority thread waits for a lower-priority one, it must block (wait function, critical section, Sleep); spinning can deadlock "because the thread with lower priority is never scheduled" — [Scheduling Priorities](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities)
- Dynamic boosts apply only to base priorities 0–15: when a `NORMAL_PRIORITY_CLASS` process comes to the foreground its class is boosted to at least that of any background process; a thread is boosted when its window receives input and when its wait is satisfied; the boost decays one level per completed time slice — [Priority Boosts, Microsoft Learn, updated 2025-07-16](https://learn.microsoft.com/en-us/windows/win32/procthread/priority-boosts)
- `SetProcessPriorityBoost` / `SetThreadPriorityBoost` disable that boosting — [Priority Boosts](https://learn.microsoft.com/en-us/windows/win32/procthread/priority-boosts)
- `THREAD_MODE_BACKGROUND_BEGIN` lowers the calling thread's "resource scheduling priorities"; CPU priority alone is "not sufficient" for background file I/O because "even an idle CPU priority thread can easily interfere with system responsiveness when it uses the disk and memory". A thread in background mode "should minimize sharing resources such as critical sections, heaps, and handles with other threads in the process, otherwise priority inversions can occur" — [SetThreadPriority](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadpriority)

Quality of Service and power throttling

- "While scheduling priority remains the main metric by which the system determines which thread to schedule next, QoS can influence core selection and processor power management. On platforms with heterogeneous processors, the QoS of a thread may restrict scheduling to a subset of processors, or indicate a preference for a particular class of processor." — [Quality of Service, Microsoft Learn, updated 2025-12-09](https://learn.microsoft.com/en-us/windows/win32/procthread/quality-of-service)
- QoS levels: High (foreground and in focus, or audible, or explicitly tagged; "standard high performance"); Medium; Low; Utility (Windows 11 22H2); Eco (explicitly tagged; "Always selects most efficient CPU frequency and schedules to efficient cores", Windows 11); Media and Deadline (tagged by MMCSS) — [Quality of Service](https://learn.microsoft.com/en-us/windows/win32/procthread/quality-of-service)
- Threads not classified by another source get a heuristic QoS: "threads running with reduced thread priority can imply a lower QoS level" — [Quality of Service](https://learn.microsoft.com/en-us/windows/win32/procthread/quality-of-service)
- Windows may lower a foreground application to Medium QoS after a period without user input, on battery only (feature listed as "Ge 2025.05"). Microsoft warns that "automated tests lacking user input may trigger this feature, lowering QoS and skewing results" and documents the `DisableUserPresenceQos` registry value under `HKLM\SYSTEM\CurrentControlSet\Control\Power\PowerThrottling` (administrator) — [Quality of Service](https://learn.microsoft.com/en-us/windows/win32/procthread/quality-of-service)
- `SetThreadInformation` supports only `ThreadMemoryPriority` and `ThreadPowerThrottling`. `ControlMask = THREAD_POWER_THROTTLING_EXECUTION_SPEED` with `StateMask` set means EcoQoS; with `StateMask = 0` it means HighQoS; `ControlMask = 0` lets the system decide. "EcoQoS should not be used for performance critical or foreground user experiences." — [SetThreadInformation, Microsoft Learn, updated 2025-07-01](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadinformation)
- The same flag exists per process (`ProcessPowerThrottling`), plus `PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION` — [SetProcessInformation, Microsoft Learn, updated 2025-07-01](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setprocessinformation)
- Intel's threading guidance: use Eco QoS or `SetThreadIdealProcessor` as soft affinity for latency-tolerant background work; raise critical-path threads to above normal only if that work is a small subset; priority controls order, not placement, so a free E-core may still take a high-priority thread — [Intel, "Optimizing Threading for Gaming Performance", Davies and Moerth, no publication date on the page](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html)

MMCSS

- MMCSS tasks shipped by default: Audio, Capture, Distribution, Games, Playback, Pro Audio, Window Manager. Scheduling categories map to priorities: High 23–26 (designed for Pro Audio), Medium 16–22 (foreground application), Low 8–15, and 1–7 for threads that "have used their quota of CPU resource" — [Multimedia Class Scheduler Service, Microsoft Learn, updated 2025-07-16](https://learn.microsoft.com/en-us/windows/win32/procthread/multimedia-class-scheduler-service)
- `SystemResponsiveness` is the share of CPU guaranteed to low-priority tasks; values are rounded to multiples of 10, and values below 10 or above 100 are clamped to 20 — [Multimedia Class Scheduler Service](https://learn.microsoft.com/en-us/windows/win32/procthread/multimedia-class-scheduler-service)

CPU Sets, affinity, ideal processor

- "CPU Sets provide APIs to declare application affinity in a 'soft' manner that is compatible with OS power management." Process Default sets apply to every thread without a Thread Selected assignment, which lets an application "reaffinitize all background threads in the process to a subset of processors"; a restrictive affinity mask wins over a conflicting CPU Set assignment — [CPU Sets, Microsoft Learn, updated 2025-07-16](https://learn.microsoft.com/en-us/windows/win32/procthread/cpu-sets)
- `SYSTEM_CPU_SET_INFORMATION` exposes `CoreIndex`, `LastLevelCacheIndex`, `EfficiencyClass` (higher is faster) and the `Parked` and `Allocated` flags; a thread runs on the home processor of one of its sets "unless the CPU Set is parked for thermal or power management reasons or assigned for exclusive use to another application" — [SYSTEM_CPU_SET_INFORMATION, Microsoft Learn, updated 2024-02-22](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-system_cpu_set_information)
- For time-critical threads: use `SetThreadSelectedCpuSets` for them and `SetProcessDefaultCpuSets` for everything else; "Worker threads should not be allowed to run on logical cores that share the same physical core as a thread that you want to run with real time responsiveness." Threads that share much data benefit from sets that share a last-level cache — [CPUSets for game development, Microsoft Learn (archived UWP article), updated 2024-10-30](https://learn.microsoft.com/en-us/previous-versions/windows/uwp/xbox-apps/cpusets-games)
- Microsoft GDK guide "Game Performance in Hybrid CPU Environments": on a desktop with one efficiency class "avoid setting hard thread affinities and instead let threads float across all cores"; "The recommendation is to use CPU Sets instead of explicit affinity masks"; title threads should be allowed "to run at a minimum on three to four cores" — [Xbox GDK docs, no date shown](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- Same guide, on a test with an AAA engine (simulation, render and job threads; data aggregated across hardware vendors; no figures or models given): "Even if the average is the same when the critical threads are free-floating", "the 1% high is worse than when the critical threads are locked to the performant cores." "This condition means the frame rate stutters more when the critical threads are free floating." Cause given: "the scheduler heuristics operate over a sliding window" and "It takes time to respond to a spike in the work needed for a frame." — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- Intel: "use hard affinity only when work must never leave a set of cores"; it can hurt utilization and should be benchmarked on each target SKU — [Intel, "Optimizing Threading for Gaming Performance"](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html)

Game Mode

- Game Mode grants "a game exclusive or priority access to hardware resources"; "The app must be in the foreground and have focus before exclusive resources are granted"; "The performance increase that comes from Game Mode is directly related to the number and impact of other activities running on the device." — [Game Mode, Microsoft Learn (archived), updated 2021-10-26](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/gamemode/game-mode-portal)
- "Game Mode works by default for most Windows games, requiring no action or opt-in by the customer, and no work by the game developer." — [Game Mode](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/gamemode/game-mode-portal)
- "The Game Mode APIs are deprecated in Windows 10, version 1809 and later." `ReleaseExclusiveCpuSets` is not supported in Win32 apps and needs a restricted packaged-app capability; giving up CPU exclusivity gives access to all cores "but at a higher latency due to other processes and system activities being scheduled on the same cores as the game" — [Game Mode](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/gamemode/game-mode-portal)
- In exclusive mode the documented pattern is `SetProcessDefaultCpuSets` and `SetThreadSelectedCpuSets` with cache information from `GetSystemCpuSetInformation` "to put busy threads on allocated cores that have dedicated cache" — [Game Mode](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/gamemode/game-mode-portal)

Jaxe status (grep-verified)

- Process-level HighQoS and "always honour timer resolution" are set at start: `crates/jaxe-hle/src/runtime.rs:283-299`.
- No per-thread QoS: `ThreadPowerThrottling` / `THREAD_POWER_THROTTLING` / `SetThreadInformation` have no hits in `crates/` or `apps/`.
- No CPU Sets: `SetThreadSelectedCpuSets`, `SetProcessDefaultCpuSets`, `GetSystemCpuSetInformation` have no hits.
- Hard affinity only: host `SetThreadAffinityMask` at `crates/jaxe-hle/src/modules/placement.rs:378` and `:731`, the title's `SetThreadGroupAffinity` shim at `placement.rs:952`, `SetThreadIdealProcessor` only for the burst plan at `placement.rs:987`. Topology comes from `GetLogicalProcessorInformationEx` (`placement.rs:134`).
- Modes are documented in `placement.rs:12-56` and `docs/cpu.md:20-44`: unset splits only two matched whole L3 domains on uniform cores; unequal L3 (96+32 MiB) and mixed core classes are left to the OS; `fast`, `split_l3`, `title` and `free` are manual.
- The title's `SetThreadPriority` is shimmed with a clamp (`placement.rs:1022`); the launcher sets `JAXE_TITLE_PRIO_CLAMP=1` by default (`release/jaxe.ps1:1743`) and `normal` for the 9800X3D and i5-13500H (`release/jaxe.ps1:1412`, `:1451`).
- The title's `SetProcessPriorityBoost(disable)` is passed through unless `JAXE_PRIORITY_BOOST=keep` (`placement.rs:1037-1048`; launcher lists it as a testing switch, `release/jaxe.ps1:9259`).
- Helpers: pipeline workers run below normal and are raised while a draw waits (`crates/jaxe-gpu/src/pipeline/make.rs:2641-2667`, `:2695`; `JAXE_WAIT_BOOST` in `crates/jaxe-gpu/src/perf_flags.rs:166-175`); storage workers have an adaptive below-normal priority (`crates/jaxe-hle/src/modules/dstorage.rs:898-951`); the D3D12 runtime's background threads can be set idle with `JAXE_D3D_BG_IDLE`, off by default (`crates/jaxe-gpu/src/bgidle.rs:1-13`).
- MMCSS is used only for sound ("Pro Audio", `crates/jaxe-hle/src/modules/audio.rs:990-994`); there is no "Games" task use.
- `SetPriorityClass` has no hits: the process stays in the normal class.

### Inferences

- Jaxe's default on hybrid Intel and unequal-L3 Ryzen X3D hosts (OS placement) is the configuration the GDK guide reports as having the worse 1% frame time. A soft, CPU-Set version of `fast` (critical title and frame threads selected onto the fastest class or the large-cache CCD, floating across at least four cores) is the best-supported untried OS-level change.
- Process Default CPU Sets would let Jaxe steer threads it does not create (driver, D3D12 runtime, thread pool), which `placement.rs:20-27` currently leaves on every processor, away from the SMT siblings of the critical cores.
- Because the process is tagged HighQoS explicitly, strictly offline helpers (log writer, statistics, cache writers) probably compete for P-cores as equals. Tagging those threads EcoQoS and tagging waited-on workers HighQoS while they are waited on would give the scheduler the distinction the documentation asks for. How a process-level tag interacts with the per-thread heuristic is not documented (see Gaps).
- EcoQoS on the D3D12 background threads is a possible alternative to `JAXE_D3D_BG_IDLE`: it keeps their priority (so no multi-second starvation wait, the cost `bgidle.rs:10-13` names) but prefers efficient cores. Only meaningful on hybrid CPUs.
- MMCSS "Games" is a poor fit for CPU-bound frame threads: the documented demotion to priority 1–7 once a quota is used would be a new source of long frames.
- Raising the process to `ABOVE_NORMAL_PRIORITY_CLASS` should add little while Jaxe is the foreground window, since the foreground boost already lifts a normal-class process to at least the class of background processes. `HIGH_PRIORITY_CLASS` would put Jaxe's highest-priority threads at 15, above the documented "interferes with the OS" line.
- The built-in drive benchmark has no user input. On a laptop on battery the inactivity feature can lower QoS mid-run, so laptop comparisons should run on AC power.

### Gaps

- The default registry values of the MMCSS "Games" task (priority, category) are not on the Learn page and were not verified from a primary source.
- No Microsoft source states whether an explicit process-level HighQoS overrides the reduced-priority heuristic for individual threads.
- The only first-party description of Game Mode found is the archived Windows 10 page (2021). Nothing describes its behaviour in Windows 11 24H2 or 25H2, or how the system decides that an unpackaged Win32 process is a game.
- No engine-vendor statement was found that Unreal Engine sets EcoQoS or CPU Sets for hybrid CPUs; the search returned only 2021–2022 forum threads.

## 2. Topology: Intel hybrid and Thread Director, AMD dual-CCD X3D, SMT siblings, placing an 8-core console title

### Takeaway

Windows already places long-running hot threads on P-cores and fills physical cores before SMT siblings, but its heuristics react over a sliding window, which hurts spikes. On dual-CCD X3D parts the OS and AMD's driver decide by game detection, which a compatibility layer's executable is unlikely to trigger.

### Cited Findings

- Intel measured Hitman 3 with no affinity applied: the Game thread spent 96.72% of its 96.98% CPU share on P-cores and the Render thread 96.30% of 96.61%, while five task threads split roughly evenly between P- and E-cores (Intel's measurement; the CPU model is not stated in the extract) — [Intel, "Optimizing Threading for Gaming Performance"](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html)
- Intel: size pools from the processors in the high-performance group plus the lower group, minus an allowance for middleware and the OS; "if the workload doesn't need full concurrency, remove SMT siblings" from the critical group; using E-cores instead of both SMT siblings of a P-core "may give significant benefits"; pools that are not kept busy cause the OS to park cores — [Intel, "Optimizing Threading for Gaming Performance"](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html)
- Intel reports that in Atlas Fallen reducing the number of background threads removed a performance inversion in which systems with E-cores enabled were slower — [Intel, "Optimizing Threading for Gaming Performance"](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html)
- GDK guide: with three or more performance cores a title can restrict frame-critical threads to them but should let them float across all of them; two frame-critical threads can be kept apart with exclusive masks only if each can still float over three to four cores; on SMT, Windows "schedules threads across physical cores first and uses more logical cores only when necessary", so locking to physical cores is generally not recommended — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- GDK guide: scheduler heuristics, including AMD's Workload Profile Scheduling and Intel's Thread Director, can be wrong or slow to react to spikes; do not rely on them alone for frame-critical threads. Suggested test: randomly add 25–35% to job times and watch the 1% frame time — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- GDK guide: all cores of a CPU expose the same instruction set under Windows, so feature detection does not need to be per core — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- Arrow Lake (Core Ultra 200S), December 2024: Intel attributed a 6–30% loss to a missing Windows PPM package and 2–14% to APO not working, and reports the PPM issue resolved in Windows 11 build 26100.2161 (KB5044384). These are Intel's figures as reported by the press; Intel's post was not read directly — [Tom's Hardware, December 2024](https://www.tomshardware.com/pc-components/cpus/intels-arrow-lake-performance-fix-is-now-available-another-update-coming-next-month); [Intel community post (HTTP 403 here)](https://community.intel.com/t5/Blogs/Tech-Innovation/Client/Field-Update-1-of-2-Intel-Core-Ultra-200S-Series-Performance/post/1650490)
- Panther Lake (Core Ultra Series 3, laptops from January 2026): secondary sources say Thread Director now covers P-, E- and LP E-cores; one deep-dive claims that in games it skips the LP E-core cluster. That claim has a single secondary source — [Pokde, Panther Lake deep dive](https://pokde.net/system/pc/cpu/intel-panther-lake-deep-dive)
- AMD dual-CCD X3D (7950X3D, 9950X3D, 9900X3D): the chipset package installs a 3D V-Cache Performance Optimizer and a PPM Provisioning File driver; when Windows Game Mode and the Xbox Game Bar's known-game list identify a game, the cores of the CCD without V-Cache are parked. Secondary sources only — [Beyond3D forum summary](https://forum.beyond3d.com/threads/amd-execution-thread-2024.63467/page-27); [Igor's Lab on the 7000X3D chipset driver](https://www.igorslab.de/en/amd-chipset-drivers-offer-special-games-optimizations-for-ryzen-9-7000x3d-cpus/)
- Chipset driver 7.02.13.148 (with the 9950X3D and 9900X3D, early 2025) added an "AMD Application Compatibility Database" driver, version 1.0.0.3, for titles that do not behave with the parking scheme — [PC Games Hardware, 2025](https://www.pcgameshardware.de/Ryzen-9-9950X3D-CPU-281025/News/Chipsatztreiber-mit-neuen-Features-1467607/)
- Community reports describe games landing on the wrong CCD and cores leaving the parked state during play; these are anecdotes — [Steam discussion](https://steamcommunity.com/app/2479810/discussions/0/603034778380384912/)
- The Ryzen 9 9950X3D2 Dual Edition (reviewed April 2026) carries V-Cache on both CCDs; reviewers list 192 MB of L3 (96 MB per CCD) and say scheduling "becomes less of an issue" — [TechSpot review](https://www.techspot.com/review/3114-amd-ryzen-9-9950x3d2/); [PC Gamer review](https://pcgamer.com/hardware/processors/amd-ryzen-9-9950x3d2-dual-edition-review/)
- Windows 11 24H2 brought AMD branch-prediction optimisations; Hardware Unboxed measured the Ryzen 7 7700X and 9700X about 10% and 11% faster on average at 1080p on 24H2 than on 23H2 (their measurement), and Microsoft backported the change to 23H2 in KB5041587 — [Tom's Hardware](https://www.tomshardware.com/pc-components/cpus/ryzen-cpus-receive-a-performance-bump-with-the-windows-11-24h2-release-preview-version)

Jaxe status (grep-verified)

- Console model: 14 title processors on 7 cores; the five recording threads share console processors 8 to 12 (`crates/jaxe-hle/src/modules/placement.rs:3-10`, `:83`).
- `title` mode maps each console processor to one host core and lets the thread use both hardware threads of the cores named; the module records that the untranslated call put five recording threads on two and a half cores with the sibling busy 76–84% of the time (`placement.rs:47-55`).
- Automatic binding needs a uniform core class; "Mixed core classes, including mobile Zen 5 and 5c, never trigger the automatic split" and the fastest class needs at least 14 available logical processors (`docs/cpu.md:32-35`).
- Equal 96+96 MiB L3 pairs are already named as eligible for the automatic split (`docs/cpu.md:24-28`).
- The launcher keeps model-specific presets and a per-PC A/B that keeps balancing only if average FPS gains 2% and the 1% low holds (`docs/cpu.md:102-160`).

### Inferences

- A Jaxe executable is not on the Xbox Game Bar's known-game list, so on 7950X3D and 9950X3D hosts AMD's parking may not engage and title threads can spread over both CCDs. Two ways to test: the user marks the window as a game in Game Bar (user setting), or Jaxe selects the large-cache CCD itself with CPU Sets.
- For the console thread model, the documented guidance maps to: main and render (recording) threads on distinct physical cores of the best class or cache domain, floating over at least four cores; job workers on the remaining cores of that domain first; Jaxe's own compile, decompression and upload workers on E-cores or the other CCD by Process Default sets.
- On 6P+8E and 8P+16E Intel parts with fewer than 14 fast logical processors, Jaxe's automatic mode binds nothing. A CPU-Set preference does not need 14 processors, because it does not have to honour the title's masks one-to-one.
- Hard affinity on a core that the AMD driver has parked forces the thread to stay there; CPU Sets let the scheduler move it. That is a reason to prefer sets over masks on X3D parts.

### Gaps

- No AMD first-party developer guidance on thread placement for dual-CCD X3D parts was found; every description of the optimizer is secondary.
- No Intel or Microsoft release note describing Thread Director changes for games on Panther Lake or in Windows 11 25H2 was found.
- No public measurement of a console-port engine (RAGE or otherwise) comparing placement strategies on hybrid or X3D CPUs with p99 figures was found.
- Whether AMD's driver overrides application CPU Set selections, as one mod-site note claims for affinity masks, is unverified.

## 3. Timers and waits: timer resolution, high-resolution waitable timers, Sleep vs spin, WaitOnAddress, SRW and critical-section behaviour

### Takeaway

Jaxe already does what the documentation asks for timers: per-process 1 ms resolution with the Windows 11 occlusion opt-out, a high-resolution waitable timer plus a short spin for pacing, and an optional spin before title waits. The open questions are the spin length against C-state wake latency and the title's own `Sleep(1)` polls.

### Cited Findings

- "Starting with Windows 10, version 2004, this function no longer affects global timer resolution." Processes that did not call `timeBeginPeriod` are not guaranteed a resolution above the default — [timeBeginPeriod, Microsoft Learn, updated 2024-02-22](https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod)
- "Starting with Windows 11, if a window-owning process becomes fully occluded, minimized, or otherwise invisible or inaudible to the end user, Windows does not guarantee a higher resolution than the default system resolution." — [timeBeginPeriod](https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod)
- Turning `PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION` off explicitly makes the system always honour the process's request — [SetProcessInformation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setprocessinformation)
- Bruce Dawson's tests after the 2004 change: with another process at `timeBeginPeriod(2)`, a process that had not raised the resolution woke from `Sleep(1)` about 64 times a second instead of about 500; his advice is to raise the resolution yourself, prefer waiting on events over time-outs, and avoid busy waiting (Dawson's measurement, his own machine) — [Random ASCII, 2020-10-04](https://randomascii.wordpress.com/2020/10/04/windows-timer-resolution-the-great-rule-change/)
- `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION`: "Use this value for time-critical situations when short expiration delays on the order of a few milliseconds are unacceptable. This value is supported in Windows 10, version 1803, and later." — [CreateWaitableTimerExW, Microsoft Learn, updated 2024-11-20](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-createwaitabletimerexw)
- Waking a core costs more the deeper it sleeps: "The most common low-power C-state is C1, which can add an overhead from 2-7 μs." "The next C-state, C2, can add an overhead of approximately 40-100 μs." (values vary by vendor) — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- "If the title is using an object that requires WaitForSingleObject then it should be placed within a small spin loop." SRW locks, critical sections and `WaitOnAddress` "all include some form of spin internally, which can keep a thread from constantly suspending." Long spin loops should be avoided because the scheduler may preempt them. Jobs should be submitted in batches so workers do not suspend repeatedly — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- GDK guide job sizing: "the engine should aim for a job taking about two percent of the frame", "no more than about 333 μs for a game running at 60 fps" — [Xbox GDK docs](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance)
- Critical sections: a spin count lets a contended thread avoid the kernel wait; "the heap manager uses a spin count of roughly 4,000 for its per-heap critical sections"; "There is no guarantee about the order that threads obtain ownership" — [InitializeCriticalSectionAndSpinCount, Microsoft Learn, updated 2024-02-22](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-initializecriticalsectionandspincount)
- "SRW locks are neither fair nor FIFO"; the unfairness is deliberate to avoid lock convoys, a woken writer can lose the lock to an arriving thread, and persistent unfairness is unlikely — [Raymond Chen, The Old New Thing, 2017-07-05](https://devblogs.microsoft.com/oldnewthing/20170705-00/?p=96535)
- Before Vista, critical sections and mutexes handed the lock to the next waiter (strictly fair, convoy-prone); Vista changed them to be convoy-resistant (from a search excerpt of the post, not the full text) — [Joe Duffy, 2006-12-14](https://joeduffyblog.com/2006/12/14/anticonvoy-locks-in-windows-server-2003-sp1-and-windows-vista/)

Jaxe status (grep-verified)

- `timeBeginPeriod(1)` for the whole run: `crates/jaxe-hle/src/runtime.rs:300`, called from `apps/jaxe/src/run.rs:287`. Optional `NtSetTimerResolution` down to 0.5 ms with `JAXE_TIMER_RES_US`: `runtime.rs:263-272`, `:301-317`.
- Frame pacing uses a per-thread high-resolution waitable timer and a 350 µs spin tail: `crates/jaxe-gpu/src/frame.rs:339-383` (timer), `:389-414` (pacing sleep, spin tail at `:393`).
- The title's `Sleep` is passed to the host unchanged apart from test caps: `crates/jaxe-hle/src/modules/waits.rs:26-47`.
- Optional spin before the title's non-alertable `WaitForSingleObject(Ex)`, capped at 200 µs: `waits.rs:70-72`, `:118-146`, exported only when enabled (`waits.rs:343-348`). The launcher sets `JAXE_WAIT_SPIN_US=50` on hosts with 12 or more threads (`release/jaxe.ps1:1811`).
- GPU fences wait with `WaitOnAddress` / `WakeByAddressAll`: `crates/jaxe-gpu/src/fence.rs:69-95`.
- No shim for `EnterCriticalSection`, SRW locks or condition variables in `crates/jaxe-hle/src` or `crates/jaxe-loader/src`: the title's locks are the host's own.
- No use of `SetWaitableTimerEx` tolerances or coalescable timers (no hits).

### Inferences

- The 50 µs default spin sits at the low end of the documented C2 wake cost (40–100 µs). Values of 100 and 200 µs are worth one comparison each, since a spin shorter than the wake it is meant to avoid buys little.
- The title's `Sleep(1)` polls are quantised to the 1 ms tick; the existing 0.5 ms switch is the only OS lever, and its cost is more timer interrupts for the whole process.
- Lock unfairness is by design and not tunable from outside the title; the clamp on the title's raised priorities is the right place to address inversions it causes.

### Gaps

- Timer coalescing (`SetWaitableTimerEx` tolerable delay, `SetCoalescableTimer`) was not researched from a primary source. Jaxe's pacer passes no tolerance, so coalescing should not apply to it.
- No source was read on which lock primitive Rust's standard `Mutex` uses on Windows at Jaxe's toolchain version, so its spin and fairness behaviour for Jaxe's own locks is unverified.

## 4. Memory: large pages, fresh-commit cost, working-set trimming, standby pressure, prefetch, offer/reclaim, heap choice

### Takeaway

First-touch page faults and zeroing are a measurable per-megabyte cost that reuse avoids, and buffered file reads plus background cache writes are the plausible route to rare long freezes on 16 GB systems. Large pages need a privilege an administrator must grant, so they can only be an opt-in.

### Cited Findings

- Large pages: require `SeLockMemoryPrivilege`; memory is "always read/write and nonpageable"; it "must be reserved and committed as a single operation"; after long uptime they "may be difficult to obtain" and "allocating large pages under these conditions can significantly affect system performance", so applications should "allocate all large pages one time, at startup" — [Large-Page Support, Microsoft Learn, updated 2025-04-15](https://learn.microsoft.com/en-us/windows/win32/memory/large-page-support)
- Bruce Dawson measured, for large allocations, at least about 175 µs per MB to fault in fresh pages, about 75 µs per MB to free used memory and about 150 µs per MB of zeroing in the system's zero-page thread, about 400 µs per MB in total; an 8 MB buffer allocated every frame can cost about 3.2 ms a frame. If the zero-page thread cannot keep up, zeroing happens in the faulting thread (his measurement: Core i7-2720QM, 8 GB, Windows 7 SP1) — [Random ASCII, 2014-12-10](https://randomascii.wordpress.com/2014/12/10/hidden-costs-of-memory-allocation/)
- "Only the zero-page thread can have a priority of zero" and it zeroes free pages "when there are no other threads that need to run" — [Scheduling Priorities](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities)
- `PrefetchVirtualMemory` brings ranges in "using large, concurrent I/O requests where possible"; it is "purely a performance optimization", does not add pages to the working set, can fail under low memory and "can also create memory pressure if called with large address ranges" (Windows 8 and later) — [PrefetchVirtualMemory, Microsoft Learn, updated 2025-07-01](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-prefetchvirtualmemory)
- Memory priority: "When the memory manager trims the working set, it trims lower priority pages before higher priority pages"; Microsoft recommends lowering it for threads that do background work or touch data "not expected to be accessed again soon" — [SetThreadInformation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadinformation)
- Working-set limits: by default the system can trim below the minimum; `QUOTA_LIMITS_HARDWS_MIN_ENABLE` makes the minimum hard; raising limits needs `SE_INC_WORKING_SET_NAME`, which "all users generally have"; a larger working set takes "physical memory from the rest of the system" and can cause failures elsewhere — [SetProcessWorkingSetSizeEx, Microsoft Learn, updated 2025-07-01](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-setprocessworkingsetsizeex)
- `OfferVirtualMemory` marks pages inaccessible, removes them from the working set and never writes them to the paging file; reclaimed contents may be gone. Microsoft describes it as similar to the `MEM_RESET` and `MEM_RESET_UNDO` flags of `VirtualAlloc`, except that it also removes the pages from the working set — [OfferVirtualMemory, Microsoft Learn, updated 2025-07-01](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-offervirtualmemory)
- `FILE_FLAG_NO_BUFFERING` disables system caching of file data; access sizes and offsets must be multiples of the volume sector size and buffers should be aligned to the physical sector size; page-aligned memory normally satisfies that — [File Buffering, Microsoft Learn, updated 2025-07-10](https://learn.microsoft.com/en-us/windows/win32/fileio/file-buffering)
- mimalloc options (documentation for versions 3.7 / 2.5 / 1.15): `MIMALLOC_ALLOW_LARGE_OS_PAGES=1` uses 2 or 4 MiB pages and "for some workloads this can significantly improve performance", but on Windows "usually one needs to explicitly give permissions" and "sometimes the OS is very slow to reserve contiguous physical memory"; `MIMALLOC_PURGE_DELAY` is the delay "(by default 1000 in v3) after which mimalloc will purge OS pages that are not in use"; purging decommits by default — [mimalloc environment options](https://microsoft.github.io/mimalloc/environment.html)
- The `heapType` manifest element with value `SegmentHeap` switches the Win32 heap APIs to the segment heap, which "will generally reduce your overall memory usage" (Windows 10 version 2004 and later). The page makes no speed claim — [Application manifests, Microsoft Learn, updated 2026-04-15](https://learn.microsoft.com/en-us/windows/win32/sbscs/application-manifests)

Jaxe status (grep-verified)

- Rust-side allocations use mimalloc; the title's CRT `malloc`, `XMemVirtualAlloc`, the graphics runtime and the driver keep the system heaps (`apps/jaxe/src/main.rs:33-42`). Versions: `mimalloc 0.1.52`, `libmimalloc-sys 0.1.49` (`Cargo.lock:445-446`, `:488-489`). No `mi_option` call or `MIMALLOC_*` setting anywhere in `crates/`, `apps/` or `release/`.
- The console's 2 MiB page flag equals the host's large-page flag and is stripped before the host call ("which need a privilege"): `crates/jaxe-hle/src/modules/xmem.rs:41-46`, `:120`. No `MEM_LARGE_PAGES`, `SeLockMemoryPrivilege` or `GetLargePageMinimum` hits.
- Released ranges are discarded with `DiscardVirtualMemory`, falling back to `MEM_RESET`: `crates/jaxe-gpu/src/streamed.rs:166-192`.
- No hits for `PrefetchVirtualMemory`, `OfferVirtualMemory`, `SetProcessWorkingSetSize(Ex)`, `ThreadMemoryPriority` or `ProcessMemoryPriority`.
- Storage files are opened buffered (flags argument 0): `crates/jaxe-hle/src/modules/dstorage.rs:139-147`. `FILE_FLAG_NO_BUFFERING` and `FILE_FLAG_SEQUENTIAL_SCAN` have no hits in storage code.
- No application manifest or resource script exists in the repository, and `apps/jaxe/build.rs:31-45` passes no manifest argument.

### Inferences

- Buffered reads of a very large archive set fill the system file cache. On a 16 GB host that competes with the title's own working set, and trimmed pages come back as hard faults, which are the kind of event that produces 100 ms and 500 ms freezes. Unbuffered reads for the streaming path, plus low memory priority on cache-writer threads, is the conservative test.
- If the bundled mimalloc purges after a short delay, buffers freed in one frame and reused a few frames later are decommitted and faulted in again. A longer purge delay trades resident memory for fewer soft faults on frame threads. This needs the bundled version's default checked first.
- Large pages for the title's big heaps would restore the TLB reach the console code was laid out for. The single-call reserve-and-commit rule conflicts with the placeholder and commit-on-demand logic in `xmem.rs`, so it is a large change with an administrator prerequisite. The mimalloc switch is the cheap way to learn whether TLB reach matters on the Rust side at all.
- A hard working-set minimum protects against trimming while the window is in the background, at a documented risk to the rest of the system. It only matters under memory pressure.
- `PrefetchVirtualMemory` only helps for pages that left memory or for mapped files; it does not remove first-touch cost of fresh commits.

### Gaps

- No primary source on memory compression or standby-list behaviour under game workloads was read; those parts of the question are answered only by inference.
- Which mimalloc major version `libmimalloc-sys 0.1.49` bundles, and therefore its default purge delay, was not verified.
- No current measurement of soft-fault cost on Windows 11 with modern CPUs was found; Dawson's figures are from 2014 hardware.
- No evidence on how much the title uses the process heap (as opposed to its own allocators over `XMemVirtualAlloc`), so the value of a segment-heap manifest is unknown.

## 5. Graphics stack: HAGS, flip model and independent flip, multiplane overlays, DWM and VRR, waitable swap chain, overlays and capture

### Takeaway

Jaxe's presentation setup matches Microsoft's guidance (flip-discard, tearing flag where supported, waitable object). What it does not do is check whether the swap chain actually reaches independent flip, which depends on buffer size relative to the display and on what is drawn over the window.

### Cited Findings

- Hardware-accelerated GPU scheduling moves "most of GPU scheduling to a dedicated GPU-based scheduling processor"; Microsoft published no performance figures, stated "We do not expect customers to experience performance regressions" and that users "should not notice any significant changes"; it needs a WDDM 2.7 driver and arrived with the Windows 10 May 2020 update — [DirectX Developer Blog, Steve Pronovost, 2020-06-30](https://devblogs.microsoft.com/directx/hardware-accelerated-gpu-scheduling/)
- DLSS Frame Generation requires HAGS to be enabled (a studio support page; no NVIDIA first-party page was read) — [Nixxes support](https://support.nixxes.com/hc/en-us/articles/48432027293971-How-to-use-DLSS-Frame-Generation)
- Flip-model presents make windowed mode "effectively equivalent or better when compared to the classic 'fullscreen exclusive' mode" — [For best performance, use DXGI flip model, Microsoft Learn, updated 2026-04-15](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model)
- Direct flip engages when (1) buffers match the screen and the window covers it, (2) the window covers the screen and buffers are within a hardware scaling factor (panel fitters), or (3) a multiplane overlay plane is available and buffers are within a hardware scaling factor of the window size. `IDXGIOutput6::CheckHardwareCompositionSupport` reports what the hardware supports — [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model)
- Once direct-flipped, "the DWM can go to sleep" (independent flip). "If other desktop contents come on top, the DWM can either seamlessly transition back to composed mode, efficiently 'reverse compose' the contents on top of the application before flipping it, or leverage MPO to maintain the independent flip mode." Microsoft points to PresentMon to see which mode was used — [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model)
- With the waitable object, independent flip reaches one frame of latency; `DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING` "can enable even lower latency than the waitable object, even in a window on systems with multi-plane overlay support" — [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model)
- "The first time you ask the GPU to write to the swapchain back buffer is the time that the GPU will stall waiting for the buffer to become available. When possible, delay this point as far into the frame as possible." — [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model)
- Waitable swap chains default to a frame latency of 1; "if the CPU and GPU each spend less than 16.7 ms a frame processing rendering work, but their combined sum is greater than 16.7 ms — set the frame latency to 2". The loop should wait on the object before rendering every frame, including the first. The flag cannot be added or removed at `ResizeBuffers` — [Reduce latency with DXGI 1.3 swap chains, Microsoft Learn, updated 2025-06-10](https://learn.microsoft.com/en-us/windows/uwp/gaming/reduce-latency-with-dxgi-1-3-swap-chains)
- The Windows 11 "Optimizations for windowed games" setting concerns DirectX 10 and 11 games in windowed modes (from a search summary of the Microsoft support page) — [Microsoft Support](https://support.microsoft.com/en-us/topic/3f006843-2c7e-4ed0-9a5e-f9389e535952)
- Auto SR left preview on the ROG Xbox Ally X and X20 and expanded to Copilot+ PCs with Ryzen AI, Core Ultra Series 3 with Arc B390, and Snapdragon X2; it is an OS-level upscaler — [Windows Experience Blog, Ian LeGrow, 2026-12-09](https://blogs.windows.com/windowsexperience/2026/12/09/windows-pc-gaming-in-2026-more-playing-less-waiting/)

Jaxe status (grep-verified)

- `DXGI_SWAP_EFFECT_FLIP_DISCARD` with three buffers: `crates/jaxe-gpu/src/host.rs:18219`, `:19857`.
- Tearing is used when `DXGI_FEATURE_PRESENT_ALLOW_TEARING` is reported and `JAXE_NO_TEARING` is unset: `host.rs:19829-19846`; presents use interval 0 with the tearing flag unless `JAXE_VSYNC=1`: `host.rs:18240-18270`.
- Native chains are created waitable by default (`JAXE_WAITABLE_PRESENT=0` disables) with `SetMaximumFrameLatency` from `JAXE_FRAMES_IN_FLIGHT`, default 2: `host.rs:18271-18306`, `:19889-19896`. Frame-generation proxy chains (XeSS, FSR) take a different path: `host.rs:19861-19875`.
- A code comment records that an earlier build turned tearing off whenever the swap chain was larger than the monitor (the title's 4K picture on 1080p or 1440p screens) and that this gave "composed presents, less smooth at the same fps": `host.rs:19839-19842`.
- `CheckHardwareCompositionSupport` has no hits; nothing logs the present mode. No DWM API is used (`DwmFlush` and related have no hits).

### Inferences

- A 4K swap chain on a 1080p or 1440p display relies on hardware scaling (panel fitter or overlay plane) to stay in direct flip. Where the hardware reports no such support, presents are composed by DWM. Querying `CheckHardwareCompositionSupport` once and logging it would tell which users are affected; resizing the final image to the display in Jaxe's own last pass would be the fix, and it changes only where the downscale happens, not the rendered picture.
- Overlays and capture tools draw over the window; whether that costs independent flip depends on overlay-plane support. A one-line log of the present mode per run would let hitch reports be sorted by this factor.
- HAGS is a user setting that Jaxe cannot change; DLSS Frame Generation users need it on.
- Auto SR is outside the quality floor unless it can be shown to hold the console picture; it should stay untouched.

### Gaps

- No first-party measurement of the frame-time effect of overlays, Game Bar capture or multiplane overlays was found; forum reports are anecdotal and contradictory.
- No 2025–2026 first-party statement on HAGS frame-time effects was found.
- How Auto SR obtains its lower-resolution input was not verified from a Microsoft source.
- No documented user-mode API was confirmed for reading the HAGS state.

## 6. Process-level: priority class, power throttling, antivirus scanning of caches, CFG and CET, working set, memory and I/O priority hints

### Takeaway

The process-level opt-outs that matter are already in place. The remaining levers are small and mostly for cold runs and busy desktops: I/O and memory priority for background writers, cache placement on a Dev Drive, and leaving control-flow mitigations as they are.

### Cited Findings

- Process power throttling and timer handling: see sections 1 and 3 — [SetProcessInformation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setprocessinformation)
- I/O priority can be hinted per handle with `FILE_IO_PRIORITY_HINT_INFO` (very low, low, normal); "Whether these priorities are supported and honored by the underlying drivers depends on their implementation (which is why they are called hints)" — [FILE_IO_PRIORITY_HINT_INFO, Microsoft Learn, updated 2024-02-22](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_io_priority_hint_info)
- Background mode per thread lowers I/O and memory scheduling priority as well as CPU priority, with the lock-sharing caveat quoted in section 1 — [SetThreadPriority](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadpriority)
- Microsoft Defender performance mode exists only for Dev Drive volumes: with it on, a file open is scanned asynchronously ("the file opens now and is scanned later"); Microsoft says it "provides significantly better protection than folder exclusions"; it is on by default for a newly created trusted Dev Drive and does not address "high CPU or high memory usage scenarios" of the antivirus service — [Protect Dev Drive using performance mode, Microsoft Learn](https://learn.microsoft.com/en-us/defender-endpoint/microsoft-defender-endpoint-antivirus-performance-mode)
- Control Flow Guard is opt-in at build time (`/guard:cf` for compiler and linker); "a mixture of CFG enabled and non-CFG enabled code will execute fine"; by default `VirtualAlloc` and `VirtualProtect` treat committed executable pages as valid indirect-call targets; a failed check terminates the process — [Control Flow Guard, Microsoft Learn, updated 2024-12-17](https://learn.microsoft.com/en-us/windows/win32/secbp/control-flow-guard)
- CET shadow-stack compatibility is a linker marking (`/CETCOMPAT`, x64 only); `/CETCOMPAT:NO` marks an image as not compatible — [/CETCOMPAT, Microsoft Learn, updated 2026-03-27](https://learn.microsoft.com/en-us/cpp/build/reference/cetcompat)
- Secondary sources say a Microsoft support article advises that turning off Memory integrity and Virtual Machine Platform can favour gaming performance, and to turn them back on afterwards; the Microsoft page itself is script-rendered and was not read — [Pureinfotech summary](https://pureinfotech.com/optimize-gaming-performance-windows-11/); [Microsoft Support article (not read directly)](https://support.microsoft.com/en-us/windows/options-to-optimize-gaming-performance-in-windows-11-a255f612-2949-4373-a566-ff6f3f474613)
- Working-set and memory-priority facts: see section 4 — [SetProcessWorkingSetSizeEx](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-setprocessworkingsetsizeex)

Jaxe status (grep-verified)

- `SetPriorityClass`: no hits. Process power throttling: `crates/jaxe-hle/src/runtime.rs:283-299`.
- `SetFileInformationByHandle`, `FileIoPriorityHintInfo`, `THREAD_MODE_BACKGROUND_BEGIN` as a host call: no hits. The title's own background-mode calls (0x10000, 0x20000) pass through the clamp unchanged: `crates/jaxe-hle/src/modules/placement.rs:1072-1077`.
- `SetProcessMitigationPolicy`, `control-flow-guard`, `/guard:cf`, `CETCOMPAT`: no hits in `crates/`, `apps/`, `Cargo.toml`, `.cargo/config.toml` or `apps/jaxe/build.rs`. The release profile is fat LTO with one codegen unit (`Cargo.toml:80-85`).
- Caches default to `%LOCALAPPDATA%/jaxe/cache` and can be moved with `JAXE_CACHE_DIR`: `crates/jaxe-core/src/config.rs:31`, `:58-59`. Shader, pipeline and decoded-storage caches all sit under it: `apps/jaxe/src/run.rs:45-53`, `crates/jaxe-hle/src/modules/d3d12x.rs:50-52`. The decoded-storage cache limit defaults to 256 GiB (`docs/cpu.md:189`).
- The launcher and engine never add Defender exclusions; antivirus is mentioned only for file-lock retries: `crates/jaxe-hle/src/settings.rs:614`, `release/jaxe.ps1:2439`.
- The log writer is a plain thread with no priority or QoS change: `crates/jaxe-core/src/logging.rs:142-159`.

### Inferences

- Jaxe is built without CFG instrumentation and without a CET marking, so neither adds per-call cost to its own code or to the title code it loads and patches. Enabling either would add checks and, for CET, risk on patched return paths, for no frame-time gain. Recommendation: leave as is.
- Cache writers and the log thread do real disk I/O at normal I/O priority while the storage workers read for the frame. A very-low I/O hint on write-only cache handles is the narrow form of background mode that avoids the documented lock-sharing risk, because it touches only the handle.
- Placing `JAXE_CACHE_DIR` on a Dev Drive is the Microsoft-supported way to reduce synchronous scanning of many cache files without excluding them. It needs the user to create the volume (administrator, Windows 11) and helps only where files are opened or created during play, mainly cold runs.
- Memory integrity and Virtual Machine Platform are user security settings with a security cost; they are outside what the application should change or recommend by default.

### Gaps

- The Microsoft support article on Memory integrity and Virtual Machine Platform could not be read; its exact wording and any figures are unverified.
- No measurement was found of Defender's effect on a game writing a shader or pipeline cache during play.
- No primary statement was read on whether user-mode shadow stacks are enforced for images without the CET marking; the inference above rests on the linker documentation only.
- No source was read on run-time cost of Windows exploit-protection policies for a process that patches foreign code.

## 7. Windows 11 24H2 and 25H2 changes relevant to games

### Takeaway

The scheduler-relevant changes with evidence are in 24H2: the AMD branch-prediction work and the Arrow Lake power-management package. Through December 2026 Microsoft's gaming announcements are about shader delivery, a console-style shell and upscaling; no documented scheduler change for desktop games in 25H2 was found.

### Cited Findings

- 24H2: AMD branch-prediction optimisations, about 10–11% average at 1080p on two Ryzen 7 models in Hardware Unboxed's test, also backported to 23H2 (KB5041587) — [Tom's Hardware](https://www.tomshardware.com/pc-components/cpus/ryzen-cpus-receive-a-performance-bump-with-the-windows-11-24h2-release-preview-version)
- 24H2: Arrow Lake needed a PPM package delivered in build 26100.2161 (KB5044384); Intel's stated loss without it was 6–30% (as reported; Intel's post not read directly) — [Tom's Hardware](https://www.tomshardware.com/pc-components/cpus/intels-arrow-lake-performance-fix-is-now-available-another-update-coming-next-month)
- 25H2 itself "doesn't claim any performance improvements" (from a search summary of the article) — [TechSpot, Windows 11 25H2 vs Windows 10](https://www.techspot.com/news/111078-windows-11-25h2-vs-windows-10-which-faster.html)
- December 2025, Microsoft: the Xbox full screen experience on handhelds "cuts background activity and postpones non-essential tasks"; Advanced Shader Delivery cut first-run load time by "over 80%" in Avowed and over 95% in Call of Duty: Black Ops 7 on the ROG Xbox Ally (Microsoft's figures); for 2026 it committed to "background workload management, power and scheduling improvements, graphics stack optimizations, and updated drivers" — [Windows Experience Blog, Ian LeGrow, 2025-12-09](https://blogs.windows.com/windowsexperience/2025/12/09/windows-pc-gaming-in-2025-handheld-innovation-arm-progress-and-directx-advances/)
- June 2026 update KB5094126 (builds 26100.8655 and 26200.8655) added what the press calls a "Low Latency Profile": a CPU boost of one to three seconds for app launches and shell surfaces such as Start, Search and Action Center, rolled out gradually and without a Settings toggle. Coverage attributes the details to Windows Latest, not to a Microsoft statement, and says nothing about games — [KitGuru, 2026-06-12](https://www.kitguru.net/gaming/operating-systems/joao-silva/microsoft-rolls-out-windows-11-update-with-cpu-boosting-low-latency-profile/)
- December 2026, Microsoft: Xbox mode expanded to laptops, desktops and tablets in select markets; Advanced Shader Delivery now covers AMD, Intel, NVIDIA and Qualcomm graphics, with Gears of War: E-Day and Forza Horizon 6 said to "load up to 10x faster on first launch", and is coming to Steam and the Epic Games Store; DirectStorage 1.4 adds Zstd decompression on CPU and GPU. The post names no scheduler, power-policy, Game Mode or memory change — [Windows Experience Blog, Ian LeGrow, 2026-12-09](https://blogs.windows.com/windowsexperience/2026/12/09/windows-pc-gaming-in-2026-more-playing-less-waiting/)
- Same post: combined Windows, driver and firmware work gave "approximately 9% on average" in Microsoft's internal test on the ROG Xbox Ally X (July 2026, 16 games, 1920×1080, low preset, 20 W; build 26200.9168 against 26200.7462 with matching AMD drivers) — [Windows Experience Blog, 2026-12-09](https://blogs.windows.com/windowsexperience/2026/12/09/windows-pc-gaming-in-2026-more-playing-less-waiting/)
- Advanced Shader Delivery's first PC expansion required Windows 11 24H2 or later and AMD graphics — [DirectX Developer Blog, 2026-05-15](https://devblogs.microsoft.com/directx/advanced-shader-delivery-expands-public-preview-with-amd/)
- The foreground inactivity QoS feature is dated 2025.05 in Microsoft's table (see section 1) — [Quality of Service](https://learn.microsoft.com/en-us/windows/win32/procthread/quality-of-service)

### Inferences

- Advanced Shader Delivery distributes precompiled shaders per store title and hardware. Jaxe's shaders are translated on the user's machine, so store-delivered databases cannot cover them; the feature does not remove Jaxe's own compile hitches.
- Xbox mode is the only shipped OS feature aimed at background activity. It is a user choice, and Microsoft has published no desktop frame-time figures for it.
- Users on Arrow Lake or Zen 4/5 should be on current 24H2 or 25H2 builds before any Jaxe-side placement test, or the baseline carries known OS-side losses.
- The "Low Latency Profile" does not apply to an already running game and offers no API; it is not a lever.

### Gaps

- The December 2026 Microsoft post links an update described as covering 25H2 and a newer release (KB5132057); no Microsoft statement of scheduler changes in any release after 25H2 was found.
- WDDM 3.2 and 24H2 driver-model details were not read from a primary source.
- Whether the 2026 "power and scheduling improvements" reached desktop PCs, as opposed to the handhelds Microsoft measured, is not stated anywhere I could read.

## Candidates

Ranked by expected effect on p99 / p99.9 frame time and hitch counts. All effects are hypotheses. "Protocol" means `.agents/skills/jaxe-performance/references/protocol.md`: ABBA blocks (A1 B1 B2 A2, A3 B3 B4 A4), built-in drive, `python -B .agents/skills/jaxe-performance/scripts/compare.py <root> --variable <NAME>`, at least 60 scored seconds and 1,000 intervals, limits p99 +12%, p99.9 +15%, 50 ms and 100 ms hitches per minute, no extra 500 ms freeze, a gain only if both blocks agree and it exceeds the baseline range. Warm and cold runs are scored separately.

| # | Candidate | Tail effect (confidence) | Risk | Effort | Already in Jaxe |
|---|---|---|---|---|---|
| 1 | Soft placement of critical threads with CPU Sets on hybrid and unequal-L3 hosts | Medium to large on those hosts (medium); none on uniform 8-core | Medium | Medium | Partly: hard masks only, manual `fast` |
| 2 | Per-thread QoS: HighQoS for waited-on work, EcoQoS for offline helpers and driver background threads | Small to medium on hybrid, mostly cold runs (low to medium) | Medium | Small | No |
| 3 | Storage path: unbuffered streaming reads; low I/O and memory priority for cache writers | Medium for rare long freezes on 16 GB hosts (low to medium) | Medium | Medium | No |
| 4 | Allocator retention: longer mimalloc purge delay, reuse instead of fresh commits | Small to medium if soft-fault bursts exist (low) | Low | Small | Partly: slab and arena reuse switches |
| 5 | Spin length before title waits, tuned to C-state wake cost | Small (medium) | Low | None (switch exists) | Yes, 50 µs default on 12+ threads |
| 6 | Keep independent flip: query hardware composition support, log present mode, match output size where scaling is unsupported | Small to medium pacing gain on sub-4K displays (low) | Low to medium | Medium | No |
| 7 | Dual-CCD X3D: have the OS treat the window as a game (user setting) | Medium on 7950X3D / 9950X3D if parking is not engaging (low) | Low | None | No (documentation only) |
| 8 | Cache folder on a Dev Drive with Defender performance mode (user setting) | Small, cold runs only (low) | Low | None | Switch exists (`JAXE_CACHE_DIR`) |
| 9 | Large pages: mimalloc first, title heaps later (administrator-granted privilege) | Small on tails, some average CPU gain (low) | Medium to high | Small, then large | No |
| 10 | Sub-millisecond timer for the title's `Sleep(1)` polls | Small (low) | Low | None (switch exists) | Yes, opt-in |
| 11 | Hard working-set minimum and normal-or-higher memory priority for the process | Small, only under memory pressure (low) | Medium | Small | No |
| 12 | Process priority class above normal | Very small in the foreground (low) | Low | Small | No |
| 13 | MMCSS "Games" for the present or pacer thread only | Unclear (low) | High for CPU-bound threads | Small | No (Pro Audio for sound only) |

Details per candidate

1. CPU Set placement of critical threads
   - Mechanism: `GetSystemCpuSetInformation` for `EfficiencyClass`, `CoreIndex`, `LastLevelCacheIndex`; `SetThreadSelectedCpuSets` for the title's main, render and recording threads and Jaxe's frame threads onto the fastest class or the larger-L3 domain, floating across at least four cores; `SetProcessDefaultCpuSets` to keep other threads off those cores' SMT siblings.
   - Source: [Xbox GDK hybrid guide](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance); [CPU Sets](https://learn.microsoft.com/en-us/windows/win32/procthread/cpu-sets); [CPUSets for game development](https://learn.microsoft.com/en-us/previous-versions/windows/uwp/xbox-apps/cpusets-games).
   - Lands in: `crates/jaxe-hle/src/modules/placement.rs` (`bind`, `title_thread`, `frame_thread`, the `CreateThread` shim at `:517`) and its `topology` submodule; documentation in `docs/cpu.md`.
   - Expected effect: lower p99 and p99.9 and fewer 50 ms hitches on hybrid Intel and 96+32 MiB Ryzen hosts; medium confidence there, none expected on uniform CPUs.
   - Risk: conflicts with AMD's parking driver or Thread Director; multi-group hosts; over-constraining on 6-P-core parts.
   - Effort: medium. Already present: hard-mask modes only (`placement.rs:12-56`, `:378`, `:731`).
   - Smallest test: no code. On one hybrid Intel host and one 7950X3D or 9950X3D, compare `JAXE_CORES` unset against `JAXE_CORES=fast` with `--variable JAXE_CORES`, warm drive, both blocks. If `fast` lowers p99 and hitch rate, build the CPU-Set variant behind a new `JAXE_CORES` value and repeat against both.

2. Per-thread QoS
   - Mechanism: `SetThreadInformation(ThreadPowerThrottling)`; HighQoS on title and frame threads and on a pipeline worker while a draw waits for it; EcoQoS on threads nothing waits for (log writer, statistics, cache store) and, as an alternative to idle priority, on the D3D12 runtime's background threads.
   - Source: [SetThreadInformation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadinformation); [Quality of Service](https://learn.microsoft.com/en-us/windows/win32/procthread/quality-of-service).
   - Lands in: `crates/jaxe-gpu/src/pipeline/make.rs:2641-2667` (beside the priority raise), `crates/jaxe-core/src/logging.rs:142-159`, `crates/jaxe-gpu/src/bgidle.rs`, `crates/jaxe-hle/src/modules/placement.rs` (`title_thread`, `frame_thread`).
   - Expected effect: fewer compile-related hitches on hybrid CPUs during cold runs; low to medium confidence; nothing on uniform CPUs except lower helper frequency.
   - Risk: an Eco-tagged thread that turns out to hold a lock a frame thread needs; frequency side effects on non-hybrid CPUs, so gate to hosts with more than one efficiency class.
   - Effort: small. Already present: no (process-level only, `crates/jaxe-hle/src/runtime.rs:283-299`).
   - Smallest test: one new `JAXE_*` switch, hybrid host, cold runs with fresh private cache seeds per run, `--variable` on that switch; score 50 ms and 100 ms hitches per minute and p99.

3. Storage and cache I/O
   - Mechanism: open streaming archives with `FILE_FLAG_NO_BUFFERING` (aligned reads) so they do not fill the system file cache; `SetFileInformationByHandle(FileIoPriorityHintInfo, very low)` on write-only cache handles; low `ThreadMemoryPriority` on cache-writer threads.
   - Source: [File Buffering](https://learn.microsoft.com/en-us/windows/win32/fileio/file-buffering); [FILE_IO_PRIORITY_HINT_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_io_priority_hint_info); [SetThreadInformation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadinformation).
   - Lands in: `crates/jaxe-hle/src/modules/dstorage.rs:139-147` (open), `:334-347` (reopened readers), the cache store paths in the same file, `crates/jaxe-gpu/src/pipeline/blobs.rs`.
   - Expected effect: fewer 100 ms and 500 ms freezes on first visits with 16 GB of RAM; low to medium confidence; little on 32 GB hosts.
   - Risk: alignment bugs; repeat reads lose the OS cache (Jaxe's decoded cache covers part of that); hints may be ignored by the storage stack.
   - Effort: medium. Already present: no.
   - Smallest test: 16 GB host, first-visit route at the 50 m/s stress speed, fresh seeds each run, one switch per change; count 100 ms and 500 ms events and late textures as `docs/cpu.md:162-169` describes.

4. Allocator retention
   - Mechanism: avoid decommit-then-refault of recently freed Rust-side memory; first-touch cost is per megabyte and paid on the faulting thread.
   - Source: [mimalloc options](https://microsoft.github.io/mimalloc/environment.html); [Dawson, Hidden Costs of Memory Allocation](https://randomascii.wordpress.com/2014/12/10/hidden-costs-of-memory-allocation/).
   - Lands in: `apps/jaxe/src/main.rs:33-48` (an option set at start) or the launcher environment in `release/jaxe.ps1`.
   - Expected effect: small to medium only if frame threads show soft-fault bursts; low confidence. Risk: higher resident memory. Effort: small.
   - Already present: reuse switches such as `JAXE_UPLOAD_ARENA_AHEAD` (`crates/jaxe-gpu/src/perf_flags.rs:153-158`); no mimalloc option is set.
   - Smallest test: no code. Set `MIMALLOC_PURGE_DELAY` to a larger value in the test profile and compare with `--variable MIMALLOC_PURGE_DELAY`; first confirm with mimalloc's verbose option that the bundled build reads the variable. Predeclare a private-memory limit.

5. Spin before title waits
   - Mechanism: poll briefly before a kernel wait so a short hand-off does not pay a C-state wake.
   - Source: [Xbox GDK hybrid guide](https://docs.xbox.com/build/gdk-and-engines/guides/hybrid-cpu-performance).
   - Lands in: `crates/jaxe-hle/src/modules/waits.rs:70-146`; default in `release/jaxe.ps1:1811`.
   - Expected effect: small; medium confidence. Risk: CPU time taken from workers at longer spins. Effort: none.
   - Already present: yes. Smallest test: `JAXE_WAIT_SPIN_US` 50 against 100, then 50 against 200, `--variable JAXE_WAIT_SPIN_US`, warm drive.

6. Independent-flip verification
   - Mechanism: `IDXGIOutput6::CheckHardwareCompositionSupport`, a logged present mode, and output sized to the display when hardware scaling is not reported.
   - Source: [For best performance, use DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model).
   - Lands in: `crates/jaxe-gpu/src/host.rs` near `:19824-19900`.
   - Expected effect: steadier pacing on 1080p and 1440p displays; low confidence. Risk: touches the final blit, so it needs the protocol's visual review (A, unchanged A, B). Effort: medium.
   - Already present: no. Smallest test: no code. Record the present mode with PresentMon outside scored runs on a 1440p display with the 4K picture, with and without an overlay, to see whether presents are composed at all before writing anything.

7. Dual-CCD X3D game detection (user setting)
   - Mechanism: Game Mode plus Game Bar detection triggers AMD's parking of the non-V-Cache CCD.
   - Source: secondary only, [Beyond3D summary](https://forum.beyond3d.com/threads/amd-execution-thread-2024.63467/page-27).
   - Lands in: documentation (`docs/cpu.md`). Expected effect: medium on those two CPU families if parking is currently not engaging; low confidence. Risk: low. Effort: none.
   - Smallest test: on a 7950X3D or 9950X3D, check in the run log's placement line and Task Manager whether CCD1 is parked during play; then compare a run with the window marked as a game against one without, as two conditions of the same build.

8. Cache on a Dev Drive (user setting, administrator to create the volume)
   - Source: [Defender performance mode](https://learn.microsoft.com/en-us/defender-endpoint/microsoft-defender-endpoint-antivirus-performance-mode).
   - Lands in: documentation; `JAXE_CACHE_DIR` already exists (`crates/jaxe-core/src/config.rs:31`).
   - Expected effect: small, cold runs only; low confidence. Smallest test: cold runs with equal fresh seeds, `--variable JAXE_CACHE_DIR`, same physical drive for both locations.

9. Large pages (administrator must grant "Lock pages in memory"; sign-out needed)
   - Source: [Large-Page Support](https://learn.microsoft.com/en-us/windows/win32/memory/large-page-support); [mimalloc options](https://microsoft.github.io/mimalloc/environment.html).
   - Lands in: launcher environment first; later `crates/jaxe-hle/src/modules/xmem.rs:41-46`, `:120`, where the console's 2 MiB flag is dropped.
   - Expected effect: small on tails; low confidence. Risk: non-pageable memory, slow or failing allocation on fragmented systems, conflict with commit-on-demand heaps. Effort: small for the allocator, large for title heaps.
   - Smallest test: with the privilege granted, `MIMALLOC_ALLOW_LARGE_OS_PAGES=1` against unset, warm drive, `--variable`; stop there unless p95 CPU-bound frame time moves.

10. Sub-millisecond timer
    - Source: [timeBeginPeriod](https://learn.microsoft.com/en-us/windows/win32/api/timeapi/nf-timeapi-timebeginperiod). Lands in: existing `crates/jaxe-hle/src/runtime.rs:263-317`.
    - Smallest test: `JAXE_TIMER_RES_US=500` against unset, `--variable JAXE_TIMER_RES_US`; also record audio gaps.

11. Working-set floor and memory priority
    - Source: [SetProcessWorkingSetSizeEx](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-setprocessworkingsetsizeex). Lands in: `crates/jaxe-hle/src/runtime.rs` beside the power-throttling call.
    - Risk: takes memory from the rest of the system. Smallest test: 16 GB host with a fixed background memory load, count 500 ms freezes after returning from a 60-second alt-tab; new switch, `--variable`.

12. Above-normal process class
    - Source: [Scheduling Priorities](https://learn.microsoft.com/en-us/windows/win32/procthread/scheduling-priorities); [Priority Boosts](https://learn.microsoft.com/en-us/windows/win32/procthread/priority-boosts).
    - Smallest test: no code. Start the same executable with `start /abovenormal` for the B runs under a fixed background load; treat as a condition, not a switch, and expect little.

13. MMCSS "Games"
    - Source: [Multimedia Class Scheduler Service](https://learn.microsoft.com/en-us/windows/win32/procthread/multimedia-class-scheduler-service).
    - Not recommended for CPU-bound threads because of quota demotion. If tried at all, only on `jaxe-frame-pacer` or `native-present`, behind a switch, watching for any new 100 ms event.

Not candidates (documented reasons)

- Control Flow Guard or CET marking for `jaxe.exe`: adds checks, no frame-time benefit (section 6).
- `HIGH_PRIORITY_CLASS` or real-time class: documented to starve the system (section 1).
- `THREAD_MODE_BACKGROUND_BEGIN` on any worker that shares locks or heaps with frame threads: documented inversion risk (section 1).
- Auto SR: touches resolution, outside the quality floor (section 5).
- "Low Latency Profile" and Advanced Shader Delivery: no API or coverage for a translated title (section 7).
- Turning off Memory integrity or Virtual Machine Platform: user security setting, primary source unread (section 6).
