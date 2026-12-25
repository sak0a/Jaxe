# Presentation, frame pacing, frame limiting, upscaler and frame-generation integration in Jaxe as sources of uneven frame times (static code audit)

Audited revision: `ea616ed` (working tree). Upstream `origin/main` (13 newer commits, head `484367d`) was diffed for the pacing files: only `frame.rs` (+9 lines, a read-only `pacing_interval()` for the HUD), `host.rs` (device creation / Polaris support, no present-path hunk), `overlay/perf.rs`, `overlay/threads.rs` and `release/jaxe.ps1` changed; `host/frame_schedule.rs`, `dlssfg.rs`, `fsrfg.rs`, `xefg.rs`, `antilag.rs`, `reflex.rs`, `framewarp.rs`, `frame_lab.rs`, `frame_trace.rs`, `hdr.rs` and `frame_rate.rs` are identical. None of the candidates below is already upstream.

Method and limits: static reading only, on Linux, no GPU, no game. Nothing was built or measured. Every expected effect is a hypothesis. Measured numbers appear only as quotations from code or launcher comments and are attributed to their author. Citations are repo-relative `path:line` at the audited revision; external sources are links.

Scope note: `crates/jaxe-gpu/src/dxgi.rs` is the title-facing DXGI emulation (fixed mode list). The real host swap chain and present are in `crates/jaxe-gpu/src/host.rs` and `crates/jaxe-gpu/src/host/frame_schedule.rs`; the frame limiter is `crates/jaxe-gpu/src/frame.rs` (+ `frame/adaptive.rs`).

## 1. Swap chain: flip model, buffer count, tearing flag, waitable object and maximum frame latency, fullscreen handling, HDR path. Is the frame started on the waitable signal or does it block inside Present?

### Takeaway
The host chain is FLIP_DISCARD with 3 buffers, tearing allowed by default (`Present(0, ALLOW_TEARING)`), a frame-latency waitable object with maximum latency 2, borderless only, HDR10 as an R10G10B10A2/PQ chain. The frame is not started on the waitable signal: the waitable is waited at the end of the frame inside `Host::present` (50 ms timeout, dropped permanently after one timeout), and `Present` itself is by default run on a worker thread and joined at the next present.

### Cited Findings
- Title-facing DXGI reports one output with one mode: size from `JAXE_RESOLUTION`/settings (default 3840x2160) and 60 Hz unless `JAXE_GAME_HZ` (`auto`: 120 if the screen is 119 Hz or more; off by default). The code calls this a shortcut: "fixed mode, not the host display's" — `crates/jaxe-gpu/src/dxgi.rs:244-265`, `crates/jaxe-gpu/src/dxgi.rs:305-344`.
- Host chain: `const BUFFERS: u32 = 3` — `crates/jaxe-gpu/src/host.rs:18219`; `SwapEffect: DXGI_SWAP_EFFECT_FLIP_DISCARD` — `crates/jaxe-gpu/src/host.rs:19857`.
- Tearing: the factory is asked for `DXGI_FEATURE_PRESENT_ALLOW_TEARING`; only `JAXE_NO_TEARING=1` turns it off. The comment records that turning tearing off automatically when the chain was larger than the monitor "(07.1) did so for nearly everyone ... composed presents, less smooth at the same fps" (author's observation) — `crates/jaxe-gpu/src/host.rs:19837-19842`. `present_interval()` is 0 unless `JAXE_VSYNC` (off by default) and `present_flags()` is `ALLOW_TEARING` when tearing is supported and VSync is off — `crates/jaxe-gpu/src/host.rs:18243-18269`.
- `JAXE_PRESENT_CAP=1` (swap chain no bigger than the monitor) is set by the launcher for every card; the launcher comment quotes a bench pair on an RX 9000 card, "42.0 / 41.8 against 40.4 / 41.9 without it" (launcher author's measurement) — `crates/jaxe-gpu/src/host.rs:20046-20056`, `release/jaxe.ps1:1801-1807`.
- Waitable object: the native chain is created with `DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT` unless `JAXE_WAITABLE_PRESENT=0`, with a fallback to a plain chain on error — `crates/jaxe-gpu/src/host.rs:19888-19905`. `SetMaximumFrameLatency(depth)` then `GetFrameLatencyWaitableObject()` — `crates/jaxe-gpu/src/host.rs:18293-18306`; depth is `JAXE_FRAMES_IN_FLIGHT`, default 2, range 1 to 3 — `crates/jaxe-gpu/src/host.rs:18271`. The docs state the same: "The native DXGI chain attempts waitable presentation with a queue depth of 2 ... Frame generation proxies own their pacing. These settings do not set an FPS limit." — `docs/scene-diagnostics.md:81`.
- Where the waitable is waited: on the presenting (title submit) thread inside `Host::present`, after `dlssfg::present` declined the frame and before the back-buffer copy is recorded: `WaitForSingleObject(event.0, 50)`; on any non-success "frame latency wait did not complete, resuming ordinary present" and `p.latency = None` (never re-armed on that presenter) — `crates/jaxe-gpu/src/host.rs:19405-19418`.
- `Present` call: after the copy list is executed the frame fence is signalled and, when the frame was sent ahead and there is no VSync, frame warp or synchronous capture, the call is handed to a worker (`p.schedule.defer`), and the function returns; otherwise `Present(present_interval(), present_flags())` runs inline — `crates/jaxe-gpu/src/host.rs:19780-19805`. The worker is a thread named "native-present" that calls `job.chain.Present(0, job.flags)` — `crates/jaxe-gpu/src/host/frame_schedule.rs:45-61`. `defer()` refuses when `flown == 0 || present_interval() != 0` and builds a new `sync_channel(1)` and a chain clone per present — `crates/jaxe-gpu/src/host/frame_schedule.rs:131-160`. The pending Present is joined at the start of the next present (`pending.result.recv()`) — `crates/jaxe-gpu/src/host/frame_schedule.rs:81-95`, `crates/jaxe-gpu/src/host.rs:19304`.
- The "native-present" thread body does not call `crate::host::frame_thread()` (the hook that places layer frame threads and, with `JAXE_RECORD_PRIORITY=1`, raises them) — `crates/jaxe-gpu/src/host/frame_schedule.rs:48-57`; the frame-generation pacer does call it — `crates/jaxe-gpu/src/dlssfg.rs:2424-2425`; hook and priority policy — `crates/jaxe-gpu/src/host.rs:2796`, `crates/jaxe-hle/src/modules/placement.rs:452-490`.
- Order of chain creation: Intel XeSS FG proxy, then AMD FSR FG proxy (`JAXE_FSR_FG_SWAPCHAIN`), then the native chain; frame scheduling (`Schedule::new(self, native)`) and the latency object exist only on the native chain — `crates/jaxe-gpu/src/host.rs:19813-19985`.
- Fullscreen: `MakeWindowAssociation(hwnd, DXGI_MWA_NO_ALT_ENTER)`; `JAXE_DISPLAY_MODE` values all lead to a borderless window (no exclusive fullscreen) — `crates/jaxe-gpu/src/host.rs:19917-19955`. The launcher's "Borderless (No Signal fix)" sets `JAXE_NO_TEARING=1` and describes it as "a little less smooth" — `release/jaxe.ps1:1701`.
- HDR: `JAXE_HDR=1` configures an HDR10 chain (`DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020`); the title's SDR interface and HDR scene are composed in linear light; "A single PQ 10-bit plane is copied untouched" — `crates/jaxe-gpu/src/hdr.rs:1-15`. The display follow check runs each present but does real work only every `FOLLOW_EVERY` presents and only when the window's monitor changed; the comment records a fixed regression: "making a factory and walking every output on the present thread each time was a regular frame-time spike (HDR on, 07.1)" — `crates/jaxe-gpu/src/hdr.rs:288-303`.
- Microsoft's guidance for waitable chains: "Your rendering loop should wait for the swap chain to signal via the waitable object before it begins rendering every frame"; "By default, the frame latency for waitable swap chains is set to 1, which results in the least possible latency but also reduces CPU-GPU parallelism ... set the frame latency to 2" when CPU and GPU each fit a frame but their sum does not — [Microsoft Learn: Reduce latency with DXGI 1.3 swap chains](https://learn.microsoft.com/en-us/windows/uwp/gaming/reduce-latency-with-dxgi-1-3-swap-chains).
- Both scheduling features default on and their docs say "Performance needs separate measurements on Jaxe" — `docs/frame-work.md` (rows `JAXE_FRAME_FENCES`, `JAXE_DEFER_PRESENT`); default-on resolution — `crates/jaxe-core/src/config.rs:103-112`.

### Inferences
- With interval 0 and tearing, DXGI retires presents without waiting for vertical blank, so the waitable is expected to be signalled almost always at the default settings; it becomes a real wait only with `JAXE_VSYNC=1` or when DWM composes (for example `JAXE_NO_TEARING=1`). In that case the wait sits at the end of the frame, which is the placement Microsoft's page describes as the one to avoid (the frame is rendered, then waits). This is mainly an input-latency issue; its effect on base frame-time tails is uncertain.
- The tear-free path (`JAXE_VSYNC=1`) is the least optimised one: no deferred Present, waitable waited right before an inline `Present(1)`. A player who wants the console's tear-free picture without a VRR display gets this path.
- One timeout of 50 ms on the waitable turns it off for the rest of the presenter's life. Any GPU stall of that length (a hitch, an occluded window) changes the pacing regime for the rest of the session and can make two bench laps differ in regime.
- The interval the meter records for a deferred present is taken when the title thread hands the frame over (`p.meter.frame` before the worker's Present), not when Present ran. A late worker Present is visible only in the "presents ahead" figures (`present_ahead(flown, air, finished - called)`), not in `present_us` — `crates/jaxe-gpu/src/host.rs:19785-19790`, `crates/jaxe-gpu/src/host/frame_schedule.rs:86-91`.
- Tearing-allowed presentation shows tear lines on a display without VRR. That is a presentation artifact outside the enumerated quality floor (shaders, lighting, RT, textures, LOD, resolution), flagged here for the report writer.

### Gaps
- Whether the waitable ever blocks at default settings (tearing, interval 0) cannot be told without the `WAITABLE` counter from a real run (`crate::work::WAITABLE`, `crates/jaxe-gpu/src/host.rs:19412`).
- How often "frame latency wait did not complete" / "frame fence wait unavailable" appear in real logs is unknown; no logs are in the repository (and private logs must stay out of it).
- The share of players on VRR displays versus fixed-refresh displays is unknown, so the weight of the tear-free path is unknown.

## 2. Frame limiter: where and how does it wait (Sleep, waitable timer, spin), with what precision, does it interact badly with VRR or with the title's own 30/60 Hz timing (frame_rate.rs)? How is the console's fixed frame cap unlocked and does the game's time step stay stable?

### Takeaway
The limiter is the emulated console frame-event clock: an absolute tick grid waited with a high-resolution waitable timer plus a 350 µs spin, not tied to the display. The cap is unlocked by writing the title's own frame-rate setting and overriding its frame interval; the simulation step is the real frame delta clamped to [1/rate, 1/15 s], so the step is fixed only while frames are faster than the cap and follows every slow frame otherwise.

### Cited Findings
- Mechanism: the title calls `SetFrameIntervalX` / `ScheduleFrameEventX` / `WaitFrameEventX`; the layer keeps a clock (`start`, `interval`, tick number) and hands out ticks on an absolute grid — `crates/jaxe-gpu/src/frame.rs:68-121`, `crates/jaxe-gpu/src/frame.rs:321-337`. Module note: "shortcut: event offsets are ignored (every event is at the tick); tie the clock to presentation if a title paces by them" — `crates/jaxe-gpu/src/frame.rs:9`.
- Interval choice: no cap leaves the title's interval; `Uncapped` (cap 0) uses 1 ms; a cap replaces the title's interval when the title asked for 1/60 s or shorter, otherwise the longer of the two — `crates/jaxe-gpu/src/frame.rs:92-107`, `crates/jaxe-gpu/src/frame.rs:123-164`.
- Wait primitive: `pace_sleep` waits on a thread-local `CREATE_WAITABLE_TIMER_HIGH_RESOLUTION` timer for `duration - 350 µs`, falls back to `thread::sleep(duration - 1 ms)`, then spins with `spin_loop` to the deadline. The comment gives the reason: with `std::thread::sleep` "a 4.67 ms wait can become 5-15 ms, so up to 10 ms of dead time lands on every frame" (author's statement) — `crates/jaxe-gpu/src/frame.rs:339-414`.
- Timer resolution: the process always calls `timeBeginPeriod(1)` and opts out of power throttling of timer resolution; `JAXE_TIMER_RES_US` (500 to 1000 µs) is opt-in, off by default — `crates/jaxe-hle/src/runtime.rs:257-319`.
- `wait()`: a late blocking wait ends at once on the tick that passed (the comment says sleeping on to the next one "cost 17 ms of every 730 ms frame", author's figure); `JAXE_EVEN_PACING=1` makes a frame begin at least one interval after the last and never sooner to catch up; an adaptive hold applies to blocking flip waits; on the origin event `host::tick()`, `stall::start()` and `reflex::submit_begin()` run — `crates/jaxe-gpu/src/frame.rs:420-537`, `crates/jaxe-gpu/src/frame.rs:35-66`.
- `JAXE_EVEN_PACING=1` is set by the launcher only when frame generation is on and is not XeSS; the launcher comment: "Not with XeSS: Intel's swap chain paces its own frames (XeLL sleep); our pacing on top of it cut fps for some players" (launcher author's report) — `release/jaxe.ps1:1848`.
- Adaptive flip pacing (`JAXE_ADAPTIVE_PACING`, default on, `=0` disables): after 30 blocking flip gaps with at least 16 alternating short/long pairs and a median of at least 0.95 of the interval, short flips are held up to 2 ms toward 0.85 of the median; only when capped, on AMD, without even pacing, frame generation or frame warp — `crates/jaxe-gpu/src/frame/adaptive.rs:60-97`; documented in `docs/radeon-streaming.md` (Flip pacing row) and `README.md:333`.
- Phase and background caps: pause and loading are capped at 60 FPS when unset (`JAXE_PAUSE_FPS`, `JAXE_LOADING_FPS`), `JAXE_BACKGROUND_FPS` when unfocused — `crates/jaxe-gpu/src/frame.rs:230-287`, `README.md:156`, `release/jaxe.ps1:1842-1844`.
- `JAXE_FRAME_SKIP_ZERO_SLEEP` is an opt-in switch, but `pace_sleep` already returns at once for a zero duration — `crates/jaxe-gpu/src/frame.rs:31`, `crates/jaxe-gpu/src/frame.rs:389-392`.
- How the cap is unlocked, layer side: the "Frame-rate cap" setting writes the title's own `video.frameRateLimit` field (settings object +0x660); its description is "Frames a second the title aims for: the frame interval it asks for and the least step of its game clock"; the layer's cap (`ask_cap`) follows the same line "so the rates that are no whole fraction of the display (40, 45, 70, 75) hold too"; choices 0, 30, 40, 45, 60, 70, 75, 90, 120, 240 — `crates/jaxe-game/src/settings.rs:447-473`. The launcher's default for `JAXE_FRAME_RATE` is 60 and the bench preset sets 0 — `release/jaxe.ps1:9240`, `release/jaxe.ps1:4623`.
- Title timing (title 1.0.2.1): the setting is 30 on Series X; the frame interval is a whole fraction of the reported display rate from a table (`[16667, 16667, 33333, 50000, 66667]` at 60 Hz, `[8333, 8333, 16667, 25000, 33333]` at 120 Hz); the title has a limiter of its own on `QueryPerformanceCounter`; the simulation step is the real time since the last frame, "at most 1/15 s and at least 1 / rate ... a fixed 30 Hz step for fast frames, delta time for slow ones" — `crates/jaxe-loader/src/frame_rate.rs:5-33`.
- A second, loader-side unlock exists and is off unless set: `JAXE_FRAME_INTERVAL_MS` (with `JAXE_TITLE_FPS`) patches the title's two reads of the setting and its least-step read — `crates/jaxe-loader/src/frame_rate.rs:35-77`. No launcher line sets it (grep of `release/jaxe.ps1`).

### Inferences
- Precision of the limiter itself looks adequate (high-resolution timer plus spin, 1 ms global resolution). The remaining unevenness comes from its policy: after a late frame the grid lets the next frame begin early (catch-up), which produces the short-long alternation the adaptive controller was added for. `JAXE_EVEN_PACING=1` removes catch-up but is only enabled with frame generation.
- Time-step stability: with a cap the machine holds, every frame is at least as fast as 1/rate, so the step is the fixed 1/rate. With cap 0 (the bench preset) or a cap the machine cannot hold, the step is the measured delta, so every uneven frame is also an uneven simulation step up to 66.7 ms, beyond which game time slows. Choosing a cap at or below the sustained rate keeps the game in the fixed-step regime; that is a pacing choice, not an image-quality change.
- VRR: the limiter knows nothing about the display's refresh rate or VRR window. A cap above the refresh with tearing allowed leaves the VRR window. A cap a few FPS below the refresh is a common recommendation for VRR displays, but no source was fetched for it in this pass, so it stays an untested idea.
- The reported display rate is 60 Hz unless `JAXE_GAME_HZ` is set; the layer's override (`asked <= SIXTIETH => cap`) makes caps above 60 work anyway, so `JAXE_GAME_HZ` should matter only for title-internal 120 Hz tables.

### Gaps
- Whether the title's own QPC limiter (+0x120530) is active in play and stacks with the layer's wait was not determined from the comments read.
- No measurement of limiter jitter (deadline miss distribution) exists in the repository docs read.
- No source was fetched for VRR cap guidance.

## 3. Where does the CPU frame wait for the GPU (fences per frame, frame queue depth)? Is Anti-Lag 2 / Reflex style just-in-time sleep used, and by default?

### Takeaway
The CPU is bounded by the title's own frame fence, by a layer frame fence of depth 2 at each present, by an admission gate at the first submission of the next frame, and by the waitable object; all layer throttles turn themselves off permanently after one timeout. Just-in-time sleep is not on by default for Radeon: Anti-Lag 2 is opt-in, Reflex is default-on but NVAPI only, XeLL runs only with XeSS frame generation.

### Cited Findings
- Title side: the update thread waits for the render thread, which waits for the submit thread's present and for the fence of the previous frame; the render thread spins `Sleep(0)` on fence memory at frame end; `Sleep(1)` loops where pools run out. Timing these is diagnostics only (`JAXE_CARD_TIMES`) — `crates/jaxe-gpu/src/framewaits.rs:1-22`.
- Layer frame fence: `begin()` waits for fence value `submitted - (depth - 1)` with `SetEventOnCompletion` and `WaitForSingleObject(event, 100)`; on failure or timeout it logs "frame fence wait unavailable, resuming ordinary scheduling" and sets `self.fence = None` — `crates/jaxe-gpu/src/host/frame_schedule.rs:26-29`, `crates/jaxe-gpu/src/host/frame_schedule.rs:96-110`. The fence is signalled after each native present copy — `crates/jaxe-gpu/src/host/frame_schedule.rs:113-129`.
- Admission gate (`JAXE_FRAME_GATE`): the first non-empty title submission after a frame signal waits up to 100 ms, under a global mutex, for the oldest allowed frame — `crates/jaxe-gpu/src/host/frame_schedule.rs:179-247`, `docs/stream-work.md:16`.
- Presents are sent ahead by default (`late()` is true unless `JAXE_GPU_TIMING` is set): "the queue's call returns, and the card finishes the frame while the title records the next one" — `crates/jaxe-gpu/src/host.rs:5792-5810`.
- Periodic full settle: with presents sent ahead a settle of all flights is forced for the idle-object sweep every `sweep_settle_ms()`: 60 s, 15 s or 5 s by free physical RAM ("Keep 5 s only under low physical RAM (< 4 GiB free); on plenty of RAM, settle far less often so periodic full GPU drains do not cause frame-time spikes") — `crates/jaxe-gpu/src/host.rs:6855-6861`, `crates/jaxe-gpu/src/host.rs:13417-13431`. The module comment still says "Once every second and a half" (stale) — `crates/jaxe-gpu/src/host.rs:5799-5801`.
- At the title's present the queue also drains submit-ahead work, flushes pending lists and releases held submissions before `host.present` — `crates/jaxe-gpu/src/queue.rs:1448-1586`.
- Anti-Lag 2: on only with the settings line or `JAXE_ANTILAG2=1`; the launcher sets it only when Anti-Lag is On and frame generation is Off or FSR 2x — `crates/jaxe-gpu/src/antilag.rs:56-99`, `release/jaxe.ps1:1717`. `frame_start()` is called before the title's in-game tick — `apps/jaxe/src/hooks.rs:1643-1649`, `crates/jaxe-gpu/src/antilag.rs:271`. A guard (`JAXE_AL2_GUARD`, default on) turns it off for the run after 3 frame-start updates longer than 100 ms within 300 calls — `crates/jaxe-gpu/src/antilag.rs:1-7`, `crates/jaxe-gpu/src/antilag.rs:267`. Frame-generation signals default to `end` only because "The frame type signal from our pacer held every present for 100-200 ms on an RX 9070 XT (driver 26.11)" (code author's observation) — `crates/jaxe-gpu/src/antilag.rs:169-175`. Related fix commit: `23db6df fix(antilag): stop updates after repeated driver stalls (#378)` (git log).
- AMD's own guidance: call `Update` "at the point just before the game polls for input"; with FSR 3 frame generation `MarkEndOfFrameRendering` "should be called once the game's main rendering workload has been submitted, before the FSR 3 Present call is made", and the frame type "also needs to be called, but FSR 3.1.1 onwards calls this for you" — [AMD Anti-Lag 2 SDK README](https://github.com/GPUOpen-LibrariesAndSDKs/AntiLag2-SDK).
- Reflex: `WANTED` defaults to `Mode::On`, but the calls are NVAPI's and fail with "no nvapi64.dll: the card's driver is not NVIDIA's"; `tick_begin()` sleeps before the game tick; markers surround submit and present — `crates/jaxe-gpu/src/reflex.rs:42`, `crates/jaxe-gpu/src/reflex.rs:140`, `crates/jaxe-gpu/src/reflex.rs:244-252`, `crates/jaxe-gpu/src/reflex.rs:368`, `apps/jaxe/src/hooks.rs:1647`. The launcher sets `JAXE_REFLEX=off` for one frame-generation pick because through a substitute nvapi "its sleep held every frame ~200 ms (5 fps, tested 12-07)" (launcher author's observation) — `release/jaxe.ps1:1639-1640`.
- XeLL (Intel) is created only with XeSS frame generation; its sleep and its simulation and render-submit start markers are issued together in `tag()`, which runs on the list that copies the frame into the back buffer, at the present — `crates/jaxe-gpu/src/xefg.rs:333-349`, `crates/jaxe-gpu/src/xefg.rs:466-485`.
- Title thread priorities: the launcher sets `JAXE_TITLE_PRIO_CLAMP=1`; its comment says the priority inversion "cost the reference 13-28 % of its frames over 50 ms on a 6-core host (2 % with this)" (launcher author's measurement). `JAXE_WAIT_SPIN_US=50` and `JAXE_JOIN_WAKE=1` are set for 12 threads or more — `release/jaxe.ps1:1743`, `release/jaxe.ps1:1811`.

### Inferences
- With depth 2 the CPU may record roughly one frame ahead of the GPU. `JAXE_FRAMES_IN_FLIGHT=1` would couple CPU and GPU more tightly (less latency, less parallelism) and 3 more loosely. Which depth gives the best p99 on a given card is an open, cheap A/B.
- All three layer throttles (waitable 50 ms, fence 100 ms, gate 100 ms) fall back permanently after a single timeout. A session that contains one hitch of that size runs the rest of the time in a different regime than a session that does not. If the throttles help evenness, their benefit ends at the first big hitch; if they hurt, the default hides it in long sessions. Either way the current behaviour makes A/B results depend on whether a hitch occurred.
- On Radeon (the tuning target) no just-in-time frame-start sleep is active by default, so input latency follows the queue depth. Anti-Lag 2 is the available mechanism; its effect on frame-time tails is unknown and it has a documented driver-stall history in this code base, so it needs a matched test before any default change.
- The XeLL sleep sits at the present instead of before simulation and input, unlike Reflex and Anti-Lag 2 in the same code base; it probably delays the present instead of the frame start.
- The periodic settle for the sweep is a deliberate full GPU drain. At the 60 s tier it is at most one long frame per minute; at the 5 s tier (low RAM) it is one frame in about 300 at 60 FPS, which lies inside the 0.1 % band.

### Gaps
- No evidence on Anti-Lag 2's effect on p99/p99.9 in this title; the repository has only the stall incident and the guard.
- The size of the periodic settle hitch is not recorded outside diagnostics builds (`READ_SETTLES[6..7]`, `crates/jaxe-gpu/src/host.rs:13426-13429`).
- Submission-side waits (`release_held`, settles by reason) belong to the submission researcher's scope and were not traced here.

## 4. What does Jaxe add per frame after the title's final image: upscaler dispatch, sharpen, HDR conversion, overlay drawing (text layout, glass blur), screenshots/capture hooks? Which run even when hidden?

### Takeaway
After the title's final image Jaxe adds one back-buffer copy (a plain `CopyResource` in the common case), per-present bookkeeping and, once a second and every five seconds, a block of counter reports that runs on the presenting thread inside the presenter lock. Upscalers replace the title's own dispatch in the title's list instead of adding a pass at present; overlay, screenshot and capture work is recorded only when shown or requested.

### Cited Findings
- Upscalers are answers to the title's own FidelityFX dispatch and record into the title's list where that dispatch stands: FSR — `crates/jaxe-gpu/src/fsr.rs:1-25`; XeSS — `crates/jaxe-gpu/src/xess.rs:1-8`. FSR barrier handling has its own switch (`JAXE_FSR_BATCH_BARRIERS`) — `crates/jaxe-gpu/src/fsr.rs:642`.
- Sharpening is off by default "as on the console"; FSR sharpens inside its dispatch (RCAS); an extra NVIDIA Image Scaling pass with one extra copy runs only on DLSS output — `crates/jaxe-gpu/src/sharpen.rs:1-32`.
- Neural rendering (optional): a pass before or after the upscaler; "The original upscaler still runs on every frame" — `crates/jaxe-gpu/src/nr.rs:1-6`; the README says it "costs GPU time and can reduce FPS" — `README.md:233-246`.
- Back-buffer copy: a plain copy (`whole`) only when there is no frame warp, no composition, equal format and size, no exposure adjustment and no aspect viewport; otherwise the scene is drawn through `planes` — `crates/jaxe-gpu/src/host.rs:19419-19428`.
- HDR: composition pass when the title presents an SDR interface over an HDR scene; a single PQ plane is copied untouched — `crates/jaxe-gpu/src/hdr.rs:5-9`.
- HUD-less capture for frame generation: a copy of the presented target before the interface composite is recorded only while `wanted()` holds, that is when frame generation generates, XeSS FG is active, or frame warp is wanted — `crates/jaxe-gpu/src/hudless.rs:46-62`. `hudless::presented` runs at every present regardless (a mutex and a short scan) — `crates/jaxe-gpu/src/hudless.rs:364-378`, `crates/jaxe-gpu/src/host.rs:19381-19383`.
- Frame-generation inputs: depth and motion vectors are copied at the upscaler dispatch only when frame generation or XeSS FG is on — `crates/jaxe-gpu/src/dlssfg.rs:741-762`.
- Overlay: recorded into the present list only when `overlay::shown()` — `crates/jaxe-gpu/src/host.rs:19713-19722`. Panels are rasterised on a thread spawned per redraw ("jaxe overlay draw"; "the menu takes tens of milliseconds at 4K"), uploaded with a new upload buffer per changed panel, drawn with a frosted-glass pass unless `JAXE_OVERLAY_GLASS=0`, and bare text (FPS-only or strip) is "one copy per run of text pixels (a few hundred small copies)" — `crates/jaxe-gpu/src/overlay.rs:1385-2034`.
- HUD sampler: `overlay::perf::frame()` runs at every present; hidden, it is one atomic add and a mode check; shown, it takes a mutex, pushes the frame time into two deques and every 500 ms rebuilds the panels on the presenting thread — `crates/jaxe-gpu/src/overlay/perf.rs:332-409`. The rebuild copies and sorts the last minute of frame times for the lows and again for the stutter count — `crates/jaxe-gpu/src/overlay/perf.rs:1105-1115`, `crates/jaxe-gpu/src/overlay/perf.rs:1166-1167`.
- Hardware sampling: `overlay::threads::tick` sends at most one tick a second to a "jaxe-performance" thread at below-normal priority ("Never block a present on a driver, a slow counter provider or a backlog"); it runs whenever INFO logging is enabled, which is the release default — `crates/jaxe-gpu/src/overlay/threads.rs:56-76`, `crates/jaxe-gpu/src/overlay/threads.rs:104-147`, `crates/jaxe-core/src/logging.rs:60-65`.
- Screenshots: Shift+2 only; rolling capture only with `JAXE_FLICKER_DIR` — `crates/jaxe-gpu/src/screenshot.rs:1-5`, `crates/jaxe-gpu/src/screenshot.rs:98`.
- Per-present meter: `Meter::frame` runs reclaim, frame-lab advice, the hitch tracker, the frame trace sample, HUD sampler and card zones — `crates/jaxe-gpu/src/host.rs:18515-18555`. Once a second the same function swaps dozens of counters and emits report lines, calls `hostmem::second()` (which runs `work::report()`, `pipeline::idle_tick()` and two `QueryVideoMemoryInfo` calls) and `perflog::second`; every 5 s it sorts the interval history and formats the long profile lines — `crates/jaxe-gpu/src/host.rs:18555-19082`, `crates/jaxe-gpu/src/host.rs:18487-18512`, `crates/jaxe-gpu/src/hostmem.rs:480-507`, `crates/jaxe-gpu/src/host.rs:20382-20404`. All of this runs on the presenting thread while the presenter is locked (`p.meter.frame(p.hwnd)` inside `Host::present`) — `crates/jaxe-gpu/src/host.rs:19399`, `crates/jaxe-gpu/src/host.rs:19790`, `crates/jaxe-gpu/src/host.rs:19806`.
- Logging cost model: info lines are formatted on the caller and queued to a "jaxe-log" thread; warning and error lines are written on the calling thread after waiting for the queue ("A warning or error is on the file when its call returns"; "a write to the log's file now and then takes a tenth of a second", author's statement) — `crates/jaxe-core/src/logging.rs:127-159`, `crates/jaxe-core/src/logging.rs:176-192`.
- The window caption is rebuilt once a second and handed to a "jaxe-caption" thread — `crates/jaxe-gpu/src/host.rs:19083-19116`.

### Inferences
- Work that runs although nothing is shown: `hudless::presented` (mutex), HUD atomics, frame-trace sample (default Auto), hitch tracker, the 1 Hz and 5 s report block, the 1 Hz hardware sampler tick, the caption. Each is small; the periodic ones matter for tails because of their frequency, not their size: one affected frame per second is 1.7 % of frames at 60 FPS and 0.8 % at 120 FPS, exactly the band that defines the 1 % low, and the 5 s block falls in the 0.1 % band. Their cost is unmeasured.
- With the HUD shown, the 500 ms panel rebuild (two sorts of up to a minute of frames, string formatting, a thread spawn per changed panel) is a 2 Hz bump on the presenting thread. Benchmarks taken with the HUD on measure this too.
- The upscaler swap (FSR 4 or XeSS for the title's FidelityFX) changes GPU cost inside the title's frame, not at present; it is an equal-or-better quality choice and not a pacing mechanism.
- Any `tracing::warn!` on a frame thread is synchronous file output. Warnings tend to fire when a frame is already going wrong, so they lengthen the worst frames.

### Gaps
- No timing of the 1 Hz / 5 s block or of the HUD rebuild exists; a tracy zone or a bench-build timer around `Meter::frame`'s periodic branch would settle it.
- `overlay/sensors.rs` `gpu()` (clock and temperature source) was not read; whether its provider calls into the display driver while the game renders is unknown.
- GPU cost of FSR 4 versus the title's own upscaler, and of the glass blur, is not documented in the files read.

## 5. Frame generation and frame warp: who paces presents, what happens on a base-frame hitch, and what is known about its effect on base frame-time tails?

### Takeaway
Three pacers exist: Jaxe's own pacer thread (DLSS-G or FSR FG driven by hand), AMD's frame-generation swap chain (`JAXE_FSR_FG_SWAPCHAIN`, launcher Auto on RDNA 4) and Intel's XeSS FG swap chain. Jaxe's own pacer waits with a millisecond-granular condition-variable timeout and holds one global lock across recording and `Present`; on a late base frame it drops waiting generated frames and shows the kept real frame at once. The repository holds no measurement of frame generation's effect on base frame-time tails.

### Cited Findings
- Own pacing: "At a present the frames between the last picture and this one are generated on a list of ours and the first is shown at once; the others and the title's own picture ... are shown at even steps of the title's frame time by a thread of ours ... The title's present call never waits for any of it." — `crates/jaxe-gpu/src/dlssfg.rs:1-103` (module doc).
- One global `PRESENTING: Mutex` and a `WAITING: Condvar` are shared by the title's presenting thread and the pacer — `crates/jaxe-gpu/src/dlssfg.rs:1214-1217`, `crates/jaxe-gpu/src/dlssfg.rs:1968`, `crates/jaxe-gpu/src/dlssfg.rs:2429`. `show()` records, executes and calls `swap_chain.Present(...)` under that lock — `crates/jaxe-gpu/src/dlssfg.rs:1327-1446`.
- Pacer wait: `WAITING.wait_timeout(presenting, at - now)` — `crates/jaxe-gpu/src/dlssfg.rs:2424-2458`. Rust's Windows timeout conversion rounds up to whole milliseconds ("Nanosecond precision is rounded up"; "timeouts in windows APIs are typically u32 milliseconds") — [rust-lang/rust `dur2timeout`](https://raw.githubusercontent.com/rust-lang/rust/master/library/std/src/sys/pal/windows/mod.rs). The frame limiter in the same crate avoids this with a high-resolution timer plus spin — `crates/jaxe-gpu/src/frame.rs:385-414`.
- Interval estimate: the last step is clamped to 4..100 ms and averaged with the previous estimate ("one long frame does not double the next frame's steps") — `crates/jaxe-gpu/src/dlssfg.rs:1986-1994`.
- Base-frame hitch or early arrival: `catch_up()` at the next title present drops generated pictures that still wait (`DROPPED`) and shows a still-waiting kept picture immediately (`LATE`) — `crates/jaxe-gpu/src/dlssfg.rs:1448-1462`, `crates/jaxe-gpu/src/dlssfg.rs:1982-1983`. After 8 consecutive generation failures the generator gives up — `crates/jaxe-gpu/src/dlssfg.rs:125`, `crates/jaxe-gpu/src/dlssfg.rs:2368-2372`.
- Base versus generated accounting: only `Shown::Kept` presents are reported as base presents (`presented(result, shown == Shown::Kept, at)`) — `crates/jaxe-gpu/src/dlssfg.rs:1431-1446`; the meter counts one frame per title present — `crates/jaxe-gpu/src/host.rs:19385-19401`; the HUD strip states "OUT counts all presents, including generated frames. Milliseconds always refer to game frames" — `crates/jaxe-gpu/src/overlay/perf.rs:411-412`.
- With own frame generation the host waitable is never waited (the function returns before it) and the frame fence is never signalled — `crates/jaxe-gpu/src/host.rs:19385-19418`, `crates/jaxe-gpu/src/host.rs:19783`.
- FSR FG driven by hand runs "all recorded at the title's present on [`crate::dlssfg`]'s list, on the graphics queue (no asynchronous work)" — `crates/jaxe-gpu/src/fsrfg.rs:15-25`; the configuration passes `allow_async: false` on both paths — `crates/jaxe-gpu/src/fsrfg.rs:488-501`.
- AMD swap chain mode: "its Present generates and paces the frame (driver-assisted pacing on cards that have it)"; default presenter version 4.0, `JAXE_FSR_FG_SWAPCHAIN_VERSION=3.1` for the older one — `crates/jaxe-gpu/src/fsrfg.rs:460-461`, `crates/jaxe-gpu/src/fsrfg.rs:584-587`, `crates/jaxe-gpu/src/fsrfg.rs:631-661`. The launcher sets it when FSR FG pacing is "AMD driver" or Auto on RDNA 4 — `release/jaxe.ps1:1840`. The optional HUD-free scene on this path can wait for AMD's presents (`wait_for_presents`), and the README warns "Waiting for the presenter can affect frame times" — `crates/jaxe-gpu/src/fsrfg.rs:479-483`, `crates/jaxe-gpu/src/fsrfg.rs:717-725`, `README.md:210-212`.
- XeSS FG: Intel's proxy chain "generates and paces the frames itself at each present" and needs XeLL — `crates/jaxe-gpu/src/xefg.rs:1-10`; markers around the inline Present — `crates/jaxe-gpu/src/xefg.rs:654-677`.
- Anti-Lag 2 with frame generation: paused with XeSS FG; frame-type signal off by default after the 100-200 ms hold incident — `crates/jaxe-gpu/src/antilag.rs:169-175`.
- Frame warp (`JAXE_FRAME_WARP=1`, off by default, not in the bench preset): late rotation-only reprojection in the present pass; it forces the drawn (non-`whole`) copy, excludes the deferred Present and the adaptive hold, enables the HUD-less capture copy, and pauses while frame generation is active unless `JAXE_FRAME_WARP_WITH_FG=1` — `crates/jaxe-gpu/src/framewarp.rs` (module), `crates/jaxe-gpu/src/host.rs:19421-19428`, `crates/jaxe-gpu/src/host.rs:19785-19788`, `crates/jaxe-gpu/src/hudless.rs:59-61`, `crates/jaxe-gpu/src/frame/adaptive.rs:85-97`, `release/jaxe.ps1:1762-1772`.
- User-facing guidance: "Low FPS or intermittent pauses | Turn frame generation off and repeat the same route" — `README.md:461`; frame generation and frame warp descriptions — `README.md:134-136`.

### Inferences
- Displayed cadence with the own pacer: a 2x step at 120 displayed FPS is 8.3 ms; a wake that is rounded up to the next millisecond and then waits for the scheduler is an error of the order of 10 % of the step. The pacer could use the limiter's timer-plus-spin primitive.
- Lock scope: the title's present takes the same lock the pacer holds while it records and presents a picture, so a base present can wait for one `show()`. This is bounded and small, but it is a base-frame wait caused by generated frames.
- Recovery after a hitch: with the averaged estimate a single 100 ms frame leaves the step estimate at about 58 ms, then 37, 27, 22 ms (starting from 16.7 ms), so for several frames the kept picture is scheduled later than the next real frame arrives and is shown by `catch_up` instead (counted `LATE`), with generated pictures dropped. A median of recent steps, or bounding the estimate by the last normal step, would recover in one frame. This concerns displayed frames, not base 1 % lows.
- Base frames with frame generation on: generation uses the same graphics queue synchronously, so under GPU limit the base frame rate falls by the generation cost, and base frame-time variance turns into `LATE`/`DROPPED` events. No figure for this exists in the files read. Generated frames must not be counted toward 1 % lows; the meter already separates them.
- `allow_async: false` on the AMD swap chain path keeps generation off AMD's asynchronous path. Whether enabling asynchronous workloads on the proxy path would shorten the title's `Present` is an open question; AMD's document on that flag was not fetched.
- Frame warp removes three default optimisations (plain copy, deferred Present, adaptive hold) while it is on and adds a full-resolution capture copy; it trades base-frame cost for perceived camera latency.

### Gaps
- No matched measurement of base `present_us` with each frame-generation mode versus off is in the repository; the protocol requires separate base presents, generated frames and latency with FG off as control.
- AMD's guidance on `allowAsyncWorkloads` and on swap-chain frame pacing tuning was not fetched.
- `LATE`, `DROPPED`, `STEPPED_ASIDE` rates in real runs are unknown.

## 6. Which hitch detectors/recovery mechanisms exist (frame-lab, stall.rs, hitches.rs) and do any add steady overhead?

### Takeaway
All of them are diagnostic: they classify and report hitches but take no recovery action (the only automatic reactions are the Anti-Lag 2 guard and the permanent fallbacks of the frame throttles). Steady overhead is small per call, with two structural exceptions worth testing: `frame_lab::note` writes one shared atomic from every recording thread on every draw, dispatch and barrier, and the frame trace samples about 45 counters at every present in its default Auto mode.

### Cited Findings
- `hitches.rs`: totals of frames of 100 ms and 500 ms or more (one atomic add on a hitch), a 31-interval history, a median selection only for a frame of 50 ms or more that is a new worst with at least 12 samples, spike = more than twice the median, one report per 5 s — `crates/jaxe-gpu/src/host/hitches.rs` (269 lines).
- Hitch reports go to the below-normal "jaxe-performance" thread through a non-blocking `try_send` — `crates/jaxe-gpu/src/overlay/threads.rs:56-76`, `crates/jaxe-gpu/src/overlay/threads.rs:143-145`.
- `frame_trace.rs`: default mode Auto when INFO logging is enabled (`JAXE_FRAME_TRACE` unset or `auto`; `1` = all; other values off). At every present `Trace::record` reads 17 atomic counters, the 26 submit-stage totals and a few more, and stores a sample in an 8-entry ring; rows are sent to a "jaxe-frame-trace" writer thread with `try_send` only on a capture (mark, frame of 100 ms or more, spike, failed present; 5 s cooldown) — `crates/jaxe-gpu/src/frame_trace.rs` (499 lines), `docs/frame-lab.md`.
- `frame_lab.rs`: `note(op)` keeps the last operation for the watchdog in one process-wide `static LAST: AtomicU64`; each call loads it and stores when the value differs (thread id in the high half, operation in the low half) — `crates/jaxe-gpu/src/frame_lab.rs:8`, `crates/jaxe-gpu/src/frame_lab.rs:34-46`. Callers: every draw, dispatch and indirect call of the title's list, every barrier, list close and reset, ray-tracing builds and the present — `crates/jaxe-gpu/src/list.rs:3022`, `crates/jaxe-gpu/src/list.rs:3030`, `crates/jaxe-gpu/src/list.rs:3037`, `crates/jaxe-gpu/src/list.rs:3057`, `crates/jaxe-gpu/src/list.rs:3104`, `crates/jaxe-gpu/src/list.rs:3140`, `crates/jaxe-gpu/src/barriers.rs:2096`, `crates/jaxe-gpu/src/list.rs:1349`, `crates/jaxe-gpu/src/list.rs:1357`, `crates/jaxe-gpu/src/rt.rs:4781`, `crates/jaxe-gpu/src/host.rs:19784`. There is no switch for it.
- The same code base already met this pattern in the stall notes and fixed it with per-thread cache-line-aligned slots: "A cache line of its own: only its thread writes it, and a slot shared a line with two others before (each store of one thread took the line from the others)" — `crates/jaxe-gpu/src/stall.rs:84-96`.
- `frame_lab::frame(us)` also computes FSR scale advice against `JAXE_FSR_TARGET_FPS` (default 60); advice only, written to a recommendation file, skipped in the drive bench — `crates/jaxe-gpu/src/frame_lab.rs` (243 lines), `docs/frame-lab.md`.
- `stall.rs`: per-thread notes written only where a thread is about to block (plain stores into the thread's own line, coarse clock), a "jaxe-stall" watchdog thread that sleeps 100 ms (`JAXE_STALL_S`, default 20 s, 0 disables), a presentation watch ("no successful Present for N s"), at most 2 stack dumps per run. Its comment records the earlier cost that led to the coarse clock: "One run: 8,346 notes and 26,239 locks taken a frame, each with a read of the clock" (author's count) — `crates/jaxe-gpu/src/stall.rs` (580 lines).
- `framewaits.rs` measures the title's frame-chain waits only under `JAXE_CARD_TIMES` (launcher Debug mode) — `crates/jaxe-gpu/src/framewaits.rs:1-22`, `release/jaxe.ps1:1827`.
- `display_awake.rs` acts on window messages only ("No timer or polling loop"); `session.rs` is one atomic counter per present — `crates/jaxe-gpu/src/display_awake.rs`, `crates/jaxe-gpu/src/session.rs`.
- Automatic reactions that exist: Anti-Lag 2 guard (off for the run after repeated long updates) — `crates/jaxe-gpu/src/antilag.rs:1-7`; frame fence, admission gate and waitable fall back after one timeout — `crates/jaxe-gpu/src/host/frame_schedule.rs:102-109`, `crates/jaxe-gpu/src/host/frame_schedule.rs:238-246`, `crates/jaxe-gpu/src/host.rs:19414-19417`; frame generation gives up after 8 failures — `crates/jaxe-gpu/src/dlssfg.rs:2368-2372`.

### Inferences
- If the title records draws on more than one thread at a time, `frame_lab::note` makes those threads exchange one cache line on nearly every draw and barrier (each load misses after another thread's store). That is a steady CPU cost on the hottest path of the layer, with no off switch. If only one thread records at a time the cost is negligible. Which case holds needs a profile on real hardware.
- The Auto frame trace costs a few dozen relaxed loads and a ring write per present; it is unlikely to matter, and `JAXE_FRAME_TRACE=0` gives a free A/B.
- The detectors do not shorten any hitch. The attribution they produce (cpu_prepare, gpu_wait, compilation, streaming, present) is the right tool to rank the other researchers' candidates on real logs.

### Gaps
- Whether the title records on several threads concurrently (and how many) was not established in this scope.
- No recovery mechanism (for example dropping optional work in the frame after a hitch) exists to evaluate.

## 7. Ranked changes that make frame delivery more even and cut the worst frames

### Takeaway
Inside this scope the code is already careful (high-resolution limiter, deferred Present, fences, off-thread hitch reports), so no single present-path change is expected to transform base 1 % lows; the largest tails most likely come from compilation, streaming and settles covered by other researchers. The best candidates here are structural: keep periodic and blocking work off the presenting thread, give the deferred Present worker a frame-thread placement, keep the throttles alive after a hitch, and A/B the existing depth, timer and priority switches. Frame-generation pacing changes improve displayed cadence only and must be reported apart from base frames.

### Cited Findings
Every candidate below is a hypothesis. "Test" means the matched method of `.agents/skills/jaxe-performance/references/protocol.md`: bench build (`cargo build --locked --release -p jaxe --features bench`), isolated warm drive (`JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`, unique `JAXE_DRIVE_DIR`), order A1 B1 B2 A2 then A3 B3 B4 A4, `compare.py` (with `--variable <switch>` when only a switch differs), scored on individual `present_us`: FPS, p50, p95, p99, p99.9, maximum, hitches of 50, 100 and 500 ms or more; a gain needs the intended direction in both blocks and more than the baseline range; `JAXE_GPU_TIMING` unset — `.agents/skills/jaxe-performance/references/protocol.md:6-53`.

**C1. Place and prioritise the deferred Present worker; reuse its channel** (new)
- Mechanism: the "native-present" thread runs at default priority and placement while title threads are capped at above-normal (`JAXE_TITLE_PRIO_CLAMP=1`); on a saturated CPU it can be scheduled late, which shows the frame late and blocks the next `begin()`. Call the frame-thread hook (or set an explicit priority) at thread start; keep one result channel instead of a `sync_channel(1)` and chain clone per present.
- Location: `crates/jaxe-gpu/src/host/frame_schedule.rs:45-61`, `crates/jaxe-gpu/src/host/frame_schedule.rs:131-160`; hook `crates/jaxe-gpu/src/host.rs:2796`, policy `crates/jaxe-hle/src/modules/placement.rs:452-490`; priority context `release/jaxe.ps1:1743`.
- Expected tail effect: fewer late presents and fewer blocked `begin()` calls on hosts with few cores; none on idle-core hosts. Confidence low to medium (mechanism plausible, size unknown).
- Quality: none. Risk: low (priority of a thread that only blocks in Present). Effort: S.
- Test: engine-hash ABBA on a 6-core host; besides `present_us`, compare the "presents ahead" completion figures, because the meter records the hand-over time, not the Present time (`crates/jaxe-gpu/src/host.rs:19785-19790`). Control: a 12-thread-or-more host where no change is expected.

**C2. Move 1 Hz / 5 s reporting and the HUD rebuild off the presenting thread** (new)
- Mechanism: `Meter::frame` runs its once-a-second and five-second blocks (counter swaps, report formatting, `hostmem::second`, two `QueryVideoMemoryInfo`, interval sort, perf-log row) on the presenting thread inside the presenter lock; with the HUD shown, panels are rebuilt there every 500 ms with two sorts of the last minute of frames. Snapshot the counters and hand the formatting to the existing "jaxe-performance" thread; compute lows incrementally or on the worker.
- Location: `crates/jaxe-gpu/src/host.rs:18555-19082`, `crates/jaxe-gpu/src/host.rs:18487-18512`, `crates/jaxe-gpu/src/hostmem.rs:480-507`, `crates/jaxe-gpu/src/overlay/perf.rs:369-409`, `crates/jaxe-gpu/src/overlay/perf.rs:1105-1115`, `crates/jaxe-gpu/src/overlay/perf.rs:1166-1167`.
- Expected tail effect: removes a fixed bump from one frame per second (1.7 % of frames at 60 FPS, inside the 1 % low band) and one per five seconds (0.1 % band). Confidence medium for the mechanism, low for the size (may be well under 1 ms).
- Quality: none. Risk: low (report ordering; counters read slightly later). Effort: S to M.
- Test: first a bench-build timer or tracy zone around the periodic branch to size it (no A/B needed if it is negligible); then engine-hash ABBA, HUD off and HUD on as separate conditions.

**C3. Re-arm the waitable, frame fence and admission gate after a timeout instead of disabling them for the run** (new)
- Mechanism: one 50 ms (waitable) or 100 ms (fence, gate) timeout switches the throttle off permanently; a single large hitch therefore changes the pacing regime for the rest of the session. Re-arm after a number of good frames, and report the fallback count in the perf log so runs in different regimes are not compared.
- Location: `crates/jaxe-gpu/src/host.rs:19405-19418`, `crates/jaxe-gpu/src/host/frame_schedule.rs:96-110`, `crates/jaxe-gpu/src/host/frame_schedule.rs:232-247`.
- Expected tail effect: keeps whatever evenness the default-on throttles give for the whole session; also removes a source of run-to-run variance. Confidence low to medium; direction depends on whether the throttles help (docs say unmeasured: `docs/frame-work.md`).
- Quality: none. Risk: low to medium (a wait that keeps timing out must still back off; occluded windows). Effort: S.
- Test: no-code first step: count the three warning lines in existing bench and play logs. Then engine-hash ABBA on a route that contains a hitch of 100 ms or more, scoring the laps after the hitch.

**C4. A/B the existing scheduling and timing switches for tails** (exists as opt-in or rollback switches)
- `JAXE_FRAMES_IN_FLIGHT=1` and `=3` against the default 2 — `crates/jaxe-gpu/src/host.rs:18271`, `docs/scene-diagnostics.md:81`.
- `JAXE_TIMER_RES_US=500` (default off) — `crates/jaxe-hle/src/runtime.rs:263-319`.
- `JAXE_RECORD_PRIORITY=1` (default off) — `crates/jaxe-hle/src/modules/placement.rs:459-490`.
- `JAXE_EVEN_PACING=1` for capped play without frame generation (launcher sets it only with FG) — `crates/jaxe-gpu/src/frame.rs:35-45`, `release/jaxe.ps1:1848`.
- Rollback controls for the default-on features that the docs call unmeasured: `JAXE_DEFER_PRESENT=0`, `JAXE_FRAME_FENCES=0`, `JAXE_FRAME_GATE=0`, `JAXE_WAITABLE_PRESENT=0`, `JAXE_ADAPTIVE_PACING=0` — `docs/frame-work.md`, `docs/stream-work.md:16`, `docs/radeon-streaming.md`.
- Expected tail effect: unknown sign for each; this is the cheapest way to learn which regime has the best p99/p99.9 per card class. Confidence: not applicable (exploration).
- Quality: none. Risk: none (no code). Effort: S each.
- Test: `compare.py --variable <switch>` ABBA per switch, capped and uncapped as separate conditions; for even pacing also report the "change from one to the next" line (`crates/jaxe-gpu/src/host.rs:18487-18508`).

**C5. Cap policy: keep the game in its fixed-step regime** (setting exists; guidance and automation are new)
- Mechanism: the simulation step equals 1/rate only while frames are at least as fast as the cap; otherwise it follows the measured delta. A cap at or just below the sustained rate keeps the step fixed and leaves GPU headroom that absorbs short spikes.
- Location: `crates/jaxe-game/src/settings.rs:447-473`, `crates/jaxe-loader/src/frame_rate.rs:27-33`, `crates/jaxe-gpu/src/frame.rs:92-107`.
- Expected tail effect: more even delivery and steadier game time; the 1 % low approaches the cap. Absolute 1 % low may not rise. Confidence medium for evenness, low for absolute lows.
- Quality: none (the console runs 30). It lowers average FPS, which is a pacing trade and not an image trade. Risk: low. Effort: S (documentation or a launcher hint), M (automatic suggestion from the perf log).
- Test: `--variable JAXE_FRAME_RATE` ABBA, cap 0 against a cap near the route's p95 rate; report p99/p99.9 in ms and the step-change line.

**C6. Do not write warning lines synchronously from frame threads** (new)
- Mechanism: warning and error lines wait for the log queue and write on the caller; on a presenting or recording thread this adds file output to a frame that is already in trouble.
- Location: `crates/jaxe-core/src/logging.rs:127-159`, `crates/jaxe-core/src/logging.rs:176-192`; examples on the present path `crates/jaxe-gpu/src/host/frame_schedule.rs:107`, `crates/jaxe-gpu/src/host.rs:19415`.
- Expected tail effect: shortens the worst frames (p99.9 and maximum) when warnings fire; none in clean runs. Confidence low to medium.
- Quality: none. Risk: medium (the synchronous write exists so the last warning before a crash reaches the file; keep it for errors and non-frame threads). Effort: S to M.
- Test: count warnings per lap in existing logs first; ABBA only if they occur in play.

**C7. Per-thread slot for `frame_lab::note`** (new)
- Mechanism: one process-wide atomic is loaded and often stored on every draw, dispatch and barrier from every recording thread; give each thread a cache-line-aligned slot as `stall.rs` does, and let the watchdog read the newest.
- Location: `crates/jaxe-gpu/src/frame_lab.rs:8`, `crates/jaxe-gpu/src/frame_lab.rs:34-46`; callers listed in section 6; precedent `crates/jaxe-gpu/src/stall.rs:84-96`.
- Expected tail effect: small steady CPU saving on multi-threaded recording; tails only indirectly. Confidence low (depends on concurrent recording).
- Quality: none. Risk: low. Effort: S.
- Test: engine-hash ABBA on a draw-heavy route; compare the "cpu profile" recording figures (`crates/jaxe-gpu/src/host.rs:18959-18983`) as well as `present_us`.

**C8. Wait on the swap-chain waitable at frame start, and give the tear-free path the deferred Present** (new)
- Mechanism: move the waitable wait from the present to the origin event (or before the game tick) as Microsoft describes, and allow the worker Present with `JAXE_VSYNC=1`.
- Location: `crates/jaxe-gpu/src/host.rs:19405-19418`, `crates/jaxe-gpu/src/frame.rs:508-524`, `apps/jaxe/src/hooks.rs:1643-1649`, `crates/jaxe-gpu/src/host/frame_schedule.rs:135`; guidance [Microsoft Learn](https://learn.microsoft.com/en-us/windows/uwp/gaming/reduce-latency-with-dxgi-1-3-swap-chains).
- Expected tail effect: mainly input latency (up to about a frame in VSync or composed mode); small or none on tails; none at default tearing presents where the waitable is expected to be signalled. Confidence medium for latency, low for tails.
- Quality: none; makes the tear-free (console-like) presentation cheaper. Risk: medium (frame-start wait interacts with the tick clock, Anti-Lag 2 and Reflex). Effort: M.
- Test: `JAXE_VSYNC=1` condition, engine-hash ABBA, with a latency measure in addition to `present_us` (the protocol asks for latency on pacing changes).

**C9. Frame-generation pacer: precise waits, narrower lock, faster recovery** (new; frame generation only)
- Mechanism: (a) replace the condition-variable timeout with the limiter's high-resolution timer plus spin; (b) do not hold `PRESENTING` across `Present` so the title's present never waits for a generated picture; (c) estimate the step from a median or bound it by the last normal step so one long frame does not disturb the next several; (d) evaluate `allow_async` on the AMD swap chain path.
- Location: `crates/jaxe-gpu/src/dlssfg.rs:2424-2458`, `crates/jaxe-gpu/src/dlssfg.rs:1327-1446`, `crates/jaxe-gpu/src/dlssfg.rs:1986-1994`, `crates/jaxe-gpu/src/fsrfg.rs:488-501`; precedent `crates/jaxe-gpu/src/frame.rs:385-414`; rounding [rust-lang/rust](https://raw.githubusercontent.com/rust-lang/rust/master/library/std/src/sys/pal/windows/mod.rs).
- Expected tail effect: more even displayed cadence and fewer `LATE`/`DROPPED` after a hitch; base frames gain at most the removed lock wait. Confidence medium for cadence, low for base tails.
- Quality: none for (a) to (c); (d) unknown until AMD's document is checked. Risk: medium (the FSR context is not thread-safe and is used under this lock: `crates/jaxe-gpu/src/fsrfg.rs:25-27`). Effort: M.
- Test: FG on in both arms, FG off as control; report base `present_us` separately from displayed presents and from `LATE`/`DROPPED` counters; never count generated frames toward 1 % lows.

**C10. Remove the need for a full settle before the idle-object sweep** (partly mitigated already; adjacent scope)
- Mechanism: the sweep needs "nothing in the air", so a full GPU drain is forced every 60 s, 15 s or 5 s by free RAM; track per-object last use against a fence, or run the sweep at pause/loading.
- Location: `crates/jaxe-gpu/src/host.rs:6855-6861`, `crates/jaxe-gpu/src/host.rs:13417-13431`.
- Expected tail effect: removes one long frame per interval; matters most at the 5 s tier (0.1 % band). Confidence medium for the mechanism, low for the size.
- Quality: none. Risk: medium to high (object lifetime). Effort: M to L.
- Test: diagnostics counters `READ_SETTLES[6..7]` to size it; then engine-hash ABBA under the low-RAM condition.

**C11. Overlay cost when shown** (new; only with the HUD or menu visible)
- Mechanism: draw bare text with one blended draw instead of a few hundred copies; reuse upload buffers and one raster thread; sort the minute once.
- Location: `crates/jaxe-gpu/src/overlay.rs:1385-2034`, `crates/jaxe-gpu/src/overlay/perf.rs:1105-1115`, `crates/jaxe-gpu/src/overlay/perf.rs:1166-1167`.
- Expected tail effect: small; relevant because many players and many measurements run with the HUD on. Confidence low.
- Quality: none (the HUD is Jaxe's own). Risk: low. Effort: S to M.
- Test: `--variable JAXE_PERF_OVERLAY` ABBA to size the HUD's cost first.

**C12. Issue the XeLL sleep before the game tick** (new; XeSS frame generation only)
- Mechanism: the XeLL sleep and simulation markers are issued at the present; move the sleep and simulation-start marker to the tick hook where Reflex and Anti-Lag 2 sit.
- Location: `crates/jaxe-gpu/src/xefg.rs:466-485`, `apps/jaxe/src/hooks.rs:1643-1649`.
- Expected tail effect: latency with XeSS FG; tails unknown. Confidence low.
- Quality: none. Risk: medium (XeSS FG "generates nothing without" latency reduction: `crates/jaxe-gpu/src/xefg.rs:339-340`). Effort: S to M.
- Test: XeSS FG on in both arms, base presents and latency reported separately.

**C13. Anti-Lag 2 as a pacing aid on Radeon** (exists as opt-in: `JAXE_ANTILAG2=1`, default off)
- Mechanism: driver-held frame start keeps the render queue short.
- Location: `crates/jaxe-gpu/src/antilag.rs:56-99`, `crates/jaxe-gpu/src/antilag.rs:271`, `release/jaxe.ps1:1717`; guidance [AMD Anti-Lag 2 SDK](https://github.com/GPUOpen-LibrariesAndSDKs/AntiLag2-SDK).
- Expected tail effect: unknown sign; latency should fall. Known incidents of 100-200 ms holds with the frame-type signal (code author's observation, `crates/jaxe-gpu/src/antilag.rs:169-175`). Confidence low.
- Quality: none. Risk: medium (driver-dependent stalls; guard exists). Effort: S (test only).
- Test: `--variable JAXE_ANTILAG2` ABBA without frame generation; hold any default change on a single extra 500 ms freeze, as the protocol requires.

**C14. Frame trace off as a control** (exists: `JAXE_FRAME_TRACE=0`; default Auto)
- Location: `crates/jaxe-gpu/src/frame_trace.rs`, `docs/frame-lab.md`.
- Expected tail effect: none to very small. Confidence medium that it is negligible.
- Quality: none; loses hitch attribution, so not a default candidate. Effort: S.
- Test: `--variable JAXE_FRAME_TRACE` ABBA.

### Inferences
- Ranking logic: candidates that act on every session and on base frames come first (C1 to C5); candidates that act only on already-bad frames or only on CPU averages next (C6, C7); latency-first and frame-generation-only items after that (C8, C9, C12, C13); items with small expected size or high risk last.
- C2 and C3 start with zero-cost checks (a timer around one branch; a count of three log lines). They should be run before any code is written.
- C5 is the only item that changes what the player sees in motion without touching the image: it should be presented as a setting recommendation with the average-FPS cost stated.
- Nothing in this list touches shaders, lighting, ray tracing, textures, LOD or resolution.

**Excluded: quality trade-off** (not to be used to raise lows)
- Lowering the render scale or the upscaler quality mode, including acting on the FSR scale advice (`crates/jaxe-gpu/src/frame_lab.rs`, `docs/frame-lab.md`): lower internal resolution.
- Pinning an older or cheaper upscaler for speed where a better one is available (`JAXE_FSR_VERSION`, `crates/jaxe-gpu/src/fsr.rs:382-390`).
- Turning HDR output off to skip the composition pass (`crates/jaxe-gpu/src/hdr.rs:5-9`).
- Frame warp's bilinear filter instead of the 5-tap default (`JAXE_FRAME_WARP_FILTER=bilinear`, `crates/jaxe-gpu/src/framewarp.rs`): softer resampling.
- Turning the HUD-less capture off for frame generation (`JAXE_FG_HUDLESS=0`, `crates/jaxe-gpu/src/hudless.rs:46-58`): interface artifacts in generated frames.
- A present or output size below the display's native size.
- Counting generated frames as frame rate: frame generation does not raise base 1 % lows and costs GPU time on the same queue (`crates/jaxe-gpu/src/fsrfg.rs:15-18`).
- Not a trade-off but outside the floor: disabling optional above-console extras the player chose (neural rendering, sharpening) returns to the console picture; it is not a pacing fix and is left to the player.

### Gaps
- No candidate has evidence; each needs its matched test on real hardware (Radeon RX 6000/7000/9000 classes separately).
- The relative size of present-path effects against compilation, streaming and settle hitches is unknown from this scope; the frame trace's attribution on real logs should decide the overall order.
- External prior art on limiter design for VRR and on AMD's frame-generation swap-chain tuning was not fetched in this pass.

### Candidates

Ranked by expected impact on base frame-time tails (hypotheses; none measured).

| Rank | ID | Change | Prior art | Expected tail effect (confidence) | Quality | Risk | Effort | Location |
|---|---|---|---|---|---|---|---|---|
| 1 | C1 | Place/prioritise the deferred Present worker; reuse channel | new | Fewer late presents and blocked `begin()` on saturated CPUs (low-medium) | none | low | S | `host/frame_schedule.rs:45-61`, `:131-160` |
| 2 | C2 | Move 1 Hz / 5 s reports and HUD rebuild off the presenting thread | new | Removes a periodic bump in the 1 % and 0.1 % bands (medium mechanism, low size) | none | low | S-M | `host.rs:18555-19082`, `overlay/perf.rs:369-409` |
| 3 | C3 | Re-arm waitable, fence and gate after a timeout | new | Keeps one pacing regime after a hitch; less run-to-run variance (low-medium) | none | low-medium | S | `host.rs:19405-19418`, `host/frame_schedule.rs:96-110`, `:232-247` |
| 4 | C4 | A/B `JAXE_FRAMES_IN_FLIGHT`, `JAXE_TIMER_RES_US`, `JAXE_RECORD_PRIORITY`, `JAXE_EVEN_PACING` and the default-on rollbacks | opt-in / rollback switches exist | Unknown sign; finds the best regime per card (exploration) | none | none | S | `host.rs:18271`, `runtime.rs:263-319`, `placement.rs:459-490`, `frame.rs:35-45` |
| 5 | C5 | Cap at or below the sustained rate (fixed-step regime) | setting exists; guidance new | Evener delivery and game time; 1 % low nears the cap (medium evenness, low absolute) | none (lower average FPS) | low | S-M | `jaxe-game/src/settings.rs:447-473`, `frame_rate.rs:27-33` |
| 6 | C6 | No synchronous warning writes on frame threads | new | Shorter worst frames when warnings fire (low-medium) | none | medium | S-M | `jaxe-core/src/logging.rs:176-192` |
| 7 | C7 | Per-thread slot for `frame_lab::note` | new | Small steady CPU saving with concurrent recording (low) | none | low | S | `frame_lab.rs:8`, `:34-46` |
| 8 | C8 | Waitable at frame start; deferred Present with VSync | new | Latency first; tails only in VSync/composed mode (low for tails) | none | medium | M | `host.rs:19405-19418`, `frame.rs:508-524` |
| 9 | C9 | FG pacer: precise wait, narrower lock, faster recovery, `allow_async` check | new | Displayed cadence; base frames at most the lock wait (medium cadence, low base) | none (d unverified) | medium | M | `dlssfg.rs:2424-2458`, `:1327-1446`, `:1986-1994` |
| 10 | C10 | Sweep without a full settle | partly mitigated (60/15/5 s tiers) | One fewer long frame per interval, mostly low-RAM tier (medium mechanism, low size) | none | medium-high | M-L | `host.rs:6855-6861`, `:13417-13431` |
| 11 | C11 | Cheaper overlay when shown | new | Small; affects HUD-on play and measurements (low) | none | low | S-M | `overlay.rs:1385-2034`, `overlay/perf.rs:1105-1167` |
| 12 | C12 | XeLL sleep before the game tick | new | Latency with XeSS FG; tails unknown (low) | none | medium | S-M | `xefg.rs:466-485` |
| 13 | C13 | Anti-Lag 2 as pacing aid | opt-in `JAXE_ANTILAG2=1`, default off | Unknown sign; stall history (low) | none | medium | S (test) | `antilag.rs:56-99`, `:169-175` |
| 14 | C14 | Frame trace off as control | switch exists (`JAXE_FRAME_TRACE`, default Auto) | None to very small (medium that it is negligible) | none (loses attribution) | none | S | `frame_trace.rs` |
