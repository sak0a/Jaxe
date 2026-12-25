# Frame-time tail risks in Jaxe's GPU call translation and submission hot path (static code audit)

Scope: `crates/jaxe-gpu/src` at fork HEAD `ea616ed` (host.rs, list.rs, list/noted.rs, draw.rs, queue.rs, queues.rs, submitahead.rs, submitzones.rs, host/sendprep.rs, host/refill.rs, host/frame_schedule.rs, allocators.rs, staging.rs, fence.rs, readers.rs, prof.rs, perf_flags.rs, cullfirst.rs, indirect.rs) plus `crates/jaxe-hle/src/modules/placement.rs`, `release/jaxe.ps1` and `docs/*.md` for defaults and prior art. Descriptors/barriers, pipelines, streaming, ray tracing and present/pacing are owned by other notes and appear here only where this path waits on them.

Evidence status: this is a read-only audit in a Linux container with no GPU and no game. **Nothing below was measured here. Every expected effect is a hypothesis.** Numbers are quoted only from the project's own code comments and docs and are attributed as such. Links are repository-relative; line numbers are for `ea616ed`. The 13 newer upstream commits (`origin/main`) touch `list/noted.rs` (a mesh-pair call table), `queues.rs` (legacy-barrier mode forces DIRECT lists) and `host.rs` device creation (Polaris); none changes the submission flow described here.

Vocabulary used below (the project's own terms): *late* submission = the title's submission is prepared and sent without waiting for the card; a sent group is a *flight*; the `jaxe-relay` thread *lands* flights (copy-back to title memory, fence signals); a *settle* is a wait until every flight in the air has landed, i.e. a full GPU drain on the waiting thread; *noted lists* are the "written-down list calls" replayed on `jaxe-noted-N` threads; *submit-ahead* is the `jaxe-submit-ahead` FIFO worker that runs `Host::submit` for the title.

## Which locks, fence waits, event waits, synchronous flushes or thread joins sit on the per-frame or per-draw path, and which can be held across a driver call or contended by worker threads?

### Takeaway

The per-draw path is nearly lock-free by design (per-list `Latch`, thread-local caches, per-thread `Tally` counters). The tail risk is concentrated in a small number of **global serial points on the per-submission path**: (1) one process-wide submission lock held from preparation through `ExecuteCommandLists`/`Signal`/cross-queue `Wait` and through card waits; (2) settles (full GPU drains) that the submitting thread performs while holding that lock, including one forced periodically for housekeeping; (3) the title thread's join on noted-list workers at every `ExecuteCommandLists` and on the submit-ahead worker at every present; (4) a second global lock (`RELEASING`) held across whole submissions of held work. Several of the threads those joins wait for run at inherited/normal priority while title threads are raised, which is a priority-inversion exposure on CPUs with few cores.

### Cited Findings

**The submission lock (`Host.submitted`)**

- `Host` holds `submitted: Mutex<[u64; 2]>`, documented as the submission lock, next to `waited: Mutex<[u64; 2]>`, `copy_waited`, `presenter: Mutex<..>` and one shared `event: HANDLE` [host.rs:241-296](../../crates/jaxe-gpu/src/host.rs#L241).
- `Host::submit` takes it with the comment "One submission at a time from preparation to copy-back: snapshots and the ranges shaders write are per host copy, not per submission" [host.rs:13373-13375](../../crates/jaxe-gpu/src/host.rs#L13373). Only two non-test sites take it: `submit` and `settle_now` [host.rs:7958](../../crates/jaxe-gpu/src/host.rs#L7958), [host.rs:13375](../../crates/jaxe-gpu/src/host.rs#L13375).
- Held across CPU preparation: card-order planning, `late_blocked`, `tick`, the sweep, `descriptor::make_waiting`, `slotfree::send`, the write-watch asking (`watch::ask_once`), every list's deferred steps (`run_deferred`), refresh flushes, snapshots, upload sends, preludes and closes [host.rs:13384-13640](../../crates/jaxe-gpu/src/host.rs#L13384), [host.rs:16811-17067](../../crates/jaxe-gpu/src/host.rs#L16811).
- Held across driver calls: `ExecuteCommandLists` + `Signal` per group in `send_groups` [host.rs:12681-12713](../../crates/jaxe-gpu/src/host.rs#L12681); cross-queue `ID3D12CommandQueue::Wait` in `Host::order`, which additionally holds the `waited` mutex across `GetCompletedValue` and `Wait` [host.rs:12577-12612](../../crates/jaxe-gpu/src/host.rs#L12577); copy-queue `Signal` and queue `Wait` in `behind_copies` under `copy_waited` [host.rs:10251-10286](../../crates/jaxe-gpu/src/host.rs#L10251); `copies_behind_queues` (a `Signal` on each host queue plus `copy_queue.Wait` per upload send, under a static `STATE` mutex) [host.rs:12932-12999](../../crates/jaxe-gpu/src/host.rs#L12932).
- Held across card waits: `relay_wait(WHY_READ, ..)` and `settle(.., why)` at the head of `submit` [host.rs:13388-13404](../../crates/jaxe-gpu/src/host.rs#L13388); the forced sweep settle [host.rs:13421-13433](../../crates/jaxe-gpu/src/host.rs#L13421); the re-check wait and the stale settle after the write-watch asking [host.rs:13603-13626](../../crates/jaxe-gpu/src/host.rs#L13603); and the back-pressure wait `relay_wait(WHY_MOST, |line| line.lists < LATE_MOST)` in `execute_late`, which runs before `drop(submitted)` [host.rs:13218-13231](../../crates/jaxe-gpu/src/host.rs#L13218) with `LATE_MOST = 256` host lists [host.rs:5971](../../crates/jaxe-gpu/src/host.rs#L5971).
- The non-late path (`JAXE_GPU_TIMING`, synchronous `host.execute`) waits `WaitForSingleObject(self.event, INFINITE)` under the lock; `late()` is on unless that switch is set [host.rs:5807](../../crates/jaxe-gpu/src/host.rs#L5807).

**Settles (full GPU drains on a frame thread)**

- Reasons: `WHY_SYNC=2`, `WHY_VALUE=4`, `WHY_STALE=5`, `WHY_READ=6`, `WHY_RUN=7`, `WHY_MOST=8`, `WHY_FENCE=10` [host.rs:6718-6724](../../crates/jaxe-gpu/src/host.rs#L6718). `relay_wait` is a condvar wait on `LINE_LANDED` with a predicate and per-reason time counters [host.rs:8066-8096](../../crates/jaxe-gpu/src/host.rs#L8066).
- Periodic forced settle: when a submission finds flights in the air and the last sweep is older than `sweep_settle_ms()`, it calls `self.settle(&mut submitted, WHY_SYNC)` then `sweep()` [host.rs:13421-13433](../../crates/jaxe-gpu/src/host.rs#L13421). The interval is 60 s normally, 15 s under 4 GiB free RAM, 5 s under 2 GiB [host.rs:6855-6861](../../crates/jaxe-gpu/src/host.rs#L6855), [host.rs:1258-1267](../../crates/jaxe-gpu/src/host.rs#L1258). The project's own comment gives the reason for the long interval: "on plenty of RAM, settle far less often so periodic full GPU drains do not cause frame-time spikes" [host.rs:6855-6858](../../crates/jaxe-gpu/src/host.rs#L6855).
- What that sweep does: `descriptor::stage::sweep()` every call and, at most once per 1000 ms, `pipeline::save_lists_soon`, `shadow::let_go_idle`, `shadow::reclaim_pressure`, `trim_idle_scratch`, `trim_empty_heaps_over_budget` [host.rs:1341-1360](../../crates/jaxe-gpu/src/host.rs#L1341).
- `WHY_READ` is already a partial wait ("Only until the flights that may write what is read have landed") [host.rs:13391-13399](../../crates/jaxe-gpu/src/host.rs#L13391); `WHY_STALE` is a full settle [host.rs:13617-13626](../../crates/jaxe-gpu/src/host.rs#L13617), reached when `merge_under_writes` cannot place the title's bytes beside the flights' writes within `runs_left = 512` changed runs [host.rs:7814-7859](../../crates/jaxe-gpu/src/host.rs#L7814).
- Title value waits that cannot be proven met settle through `late_met` -> `settle_now(WHY_VALUE)`, which takes the submission lock first [host.rs:7950-7961](../../crates/jaxe-gpu/src/host.rs#L7950). A blocking `SetEventOnCompletion` with a null event drains the submit-ahead worker and then settles (`settle_for_fence`, `WHY_FENCE`) [fence.rs:150-300](../../crates/jaxe-gpu/src/fence.rs#L150), [host.rs:7964](../../crates/jaxe-gpu/src/host.rs#L7964).
- Project measurements quoted in the `late()` documentation (older states of the code, the project's own runs): "in one run a frame of 446 ms is 134 ms of preparing, 194 ms of waiting and 78 ms of copying back"; settling for stale refreshes "settled the flights five times a frame of twelve in one run"; card-side fills/copies/refreshes were added because settles for title memory read began at such steps [host.rs:5709-5810](../../crates/jaxe-gpu/src/host.rs#L5709), [host.rs:6949-7050](../../crates/jaxe-gpu/src/host.rs#L6949).

**Joins the title's threads make**

- `ExecuteCommandLists` (`queue::execute`) first calls `noted::submitted(lists)` [queue.rs:1097-1106](../../crates/jaxe-gpu/src/queue.rs#L1097): the submitting title thread runs every un-begun stream itself, from the back, then drains every list, blocking on the `ended` condvar of streams a worker is still running; the wait is counted as "ms in submissions until all were made" [list/noted.rs:219-229](../../crates/jaxe-gpu/src/list/noted.rs#L219), [list/noted.rs:94-96](../../crates/jaxe-gpu/src/list/noted.rs#L94).
- `Reset`/`ResetX`/`Release` on a title list drain its stream synchronously [list/noted.rs:712-723](../../crates/jaxe-gpu/src/list/noted.rs#L712); so does a barrier call with more than `MOST_GROUPS` groups [list/noted.rs:416-419](../../crates/jaxe-gpu/src/list/noted.rs#L416).
- Present: `submitahead::drain(Drain::Present)` blocks the title's present thread until the worker has run everything queued, then `flush_all_pending`, `release_held(false, ..)`, `release_held(true, Releaser::Present)` ("a wait is not kept across frames") and only then `host.present` [queue.rs:1448-1586](../../crates/jaxe-gpu/src/queue.rs#L1448). Other drain points are the final queue `Release`, a blocking null-event `SetEventOnCompletion` and a null-queue `Execute` [submitahead.rs:209-230](../../crates/jaxe-gpu/src/submitahead.rs#L209).
- The submit-ahead line is bounded at `MOST_QUEUED = 64`; a title thread blocks on the `RAN` condvar when it is full (counted) [submitahead.rs:50](../../crates/jaxe-gpu/src/submitahead.rs#L50).
- With `JAXE_PARALLEL_SUBMIT`, the worker blocks on `rx.recv()` for the tail groups the caller is still detaching (`sync_channel(1)`) [queue.rs:448-566](../../crates/jaxe-gpu/src/queue.rs#L448).
- The frame gate runs before the submission lock: `frame_schedule::first_submission()` takes the `GATE` mutex and may wait up to 100 ms on the admission fence event [host.rs:13353-13355](../../crates/jaxe-gpu/src/host.rs#L13353), [host/frame_schedule.rs:233-247](../../crates/jaxe-gpu/src/host/frame_schedule.rs#L233) (owned by the pacing notes).

**Other global locks on the per-frame path**

- `RELEASING: Mutex<()>`: "held for the whole pass, waits for the card included, and is not narrowed"; wait time is counted per releaser (Queue, Present, Fence, Helper, Watcher) [queue.rs:271-302](../../crates/jaxe-gpu/src/queue.rs#L271). Inside `release_held`, each queue's `held` mutex stays locked across `host.execute_late`/`host.execute`, and items are taken with `held.remove(0)` on a `Vec` [queue.rs:769-923](../../crates/jaxe-gpu/src/queue.rs#L769).
- Without submit-ahead the merge path keeps the queue's `pending` lock across the send [queue.rs:663-678](../../crates/jaxe-gpu/src/queue.rs#L663).
- `LINE: Mutex<Line>` (flights) is taken by every submission (join), by the relay (landing), by `flying()`, `late_blocked` and `flights()` [host.rs:6698](../../crates/jaxe-gpu/src/host.rs#L6698), [host.rs:7678-7709](../../crates/jaxe-gpu/src/host.rs#L7678), [host.rs:12720-12750](../../crates/jaxe-gpu/src/host.rs#L12720). `IN_AIR: RwLock` is written under `LINE` at each join/landing; recording threads read it through a generation-cached thread-local with an `IN_AIR_EMPTY` fast path [host.rs:6868-6903](../../crates/jaxe-gpu/src/host.rs#L6868).
- `QUEUE_ORDER`, `RELAY_FETCH`, `CARD_WORK`, `RETIRED`, `SMALL_LISTS`, `COPY_LISTS`, the scratch pool `SPARE` are further per-submission mutexes [host.rs:310-371](../../crates/jaxe-gpu/src/host.rs#L310), [host.rs:5828-5841](../../crates/jaxe-gpu/src/host.rs#L5828).
- Host list pool: one global `IDLE: Mutex<(Vec<Idle>, u64)>` searched with `rposition` by kind, and `SPARE_STATES: Mutex<Vec<State>>`, both taken per list in `detach` on the title thread [list.rs:323-359](../../crates/jaxe-gpu/src/list.rs#L323), [list.rs:1059-1219](../../crates/jaxe-gpu/src/list.rs#L1059).
- Noted lists: global `JOBS: Mutex<VecDeque<Job>>` (one push per list's first chunk) and `SPARE: Mutex<Vec<Vec<u64>>>` (popped per new chunk, pushed per finished chunk) plus the per-stream `line` mutex per chunk of 512 words, about sixty calls [list/noted.rs:36](../../crates/jaxe-gpu/src/list/noted.rs#L36), [list/noted.rs:90-93](../../crates/jaxe-gpu/src/list/noted.rs#L90), [list/noted.rs:112-131](../../crates/jaxe-gpu/src/list/noted.rs#L112).
- Allocators: per-allocator `state` mutex at claim/close/lease drop; global `FREE` and `TO_RESET` mutexes only when a thread takes a new allocator for the frame; `Reset()` runs on the `jaxe-alloc-reset` thread except when fewer than two are free or a pending one is taken directly [allocators.rs:112-212](../../crates/jaxe-gpu/src/allocators.rs#L112), [allocators.rs:335-386](../../crates/jaxe-gpu/src/allocators.rs#L335).
- `HostList` carries about twenty small mutexes (`deferred`, `scratch`, `named`, `entries`, `leases`, `card_*`, `notes`, ...) [host.rs:9010-9056](../../crates/jaxe-gpu/src/host.rs#L9010); they are per list and taken by the one thread recording or submitting that list.

**Per-draw locks**

- `with_state` takes the list's `Latch<draw::State>` [list.rs:178-198](../../crates/jaxe-gpu/src/list.rs#L178). A contended `Latch` spins 200 times and then loops on `std::thread::sleep(500 us)` [readers.rs:148-166](../../crates/jaxe-gpu/src/readers.rs#L148).
- `heap_buffers` (shaders that index the heap) runs one pass per heap per frame under the global `HEAP_PICKS` mutex and a static `WHOLE` mutex; other recording threads needing the same heap in that frame block on it. The project's comments: per list "it ran up to 51 times a frame over 81,000 views and 4,100 host copies, 18 s of every frame" before it was made once per frame, and for unwatched memory "The pass costs some 30 ms a frame this way" [draw.rs:5050-5100](../../crates/jaxe-gpu/src/draw.rs#L5050), [draw.rs:5339-5351](../../crates/jaxe-gpu/src/draw.rs#L5339) (owned by the descriptor notes; listed because recording waits on it).

**Thread priorities of the threads those joins wait for**

- `jaxe-submit-ahead`: `perf_flags::submit_priority()`, default highest; its "urgent" boost only raises a priority below above-normal, so it is a no-op at the default [submitahead.rs:245-312](../../crates/jaxe-gpu/src/submitahead.rs#L245), [perf_flags.rs:186-192](../../crates/jaxe-gpu/src/perf_flags.rs#L186).
- `jaxe-relay`, `jaxe-noted-N`: only `host::frame_thread()` (placement); no priority call [host.rs:8044-8060](../../crates/jaxe-gpu/src/host.rs#L8044), [list/noted.rs:242-262](../../crates/jaxe-gpu/src/list/noted.rs#L242). `jaxe-land`, `jaxe-late-wait`, `jaxe-wide-N`: `helper_priority()`, inherited unless `JAXE_HELPER_PRIORITY` is set [host.rs:7985-8040](../../crates/jaxe-gpu/src/host.rs#L7985), [shadow.rs:996-1006](../../crates/jaxe-gpu/src/shadow.rs#L996). `jaxe-recycle-0/1`: `JAXE_RECYCLE_PRIORITY`, unset by default [list.rs:469-489](../../crates/jaxe-gpu/src/list.rs#L469).
- `frame_thread()` raises layer frame threads to highest only with `JAXE_RECORD_PRIORITY=1`, "off by default"; the module comment states the hazard: on a PC recording threads and task workers "share cores and highest-priority task workers preempt normal-priority recording threads" [placement.rs:458-470](../../crates/jaxe-hle/src/modules/placement.rs#L458), [placement.rs:904-927](../../crates/jaxe-hle/src/modules/placement.rs#L904).
- The launcher sets `JAXE_HELPER_PRIORITY=above` only for the i5-12400F and lowers the submit thread to `above` only for the i5-12600K; both are described as "candidate settings for local comparison, with no guaranteed frame-rate gain" [docs/cpu.md "Model-specific scheduling"](../../docs/cpu.md).

### Inferences

- With the launcher defaults (submit-ahead on), the submission lock is taken almost only by the `jaxe-submit-ahead` worker, by `release_held` callers and by `settle_now` callers. The title's render thread therefore rarely contends on the lock itself; it pays for the serial section at **present** (`Drain::Present`) and at **value/fence waits**. The time the lock is held matters mainly as serial latency before present, not as lock contention.
- The back-pressure wait under the lock (`WHY_MOST`) looks benign: anything else that wants the lock at that moment (a settle or a synchronous submission) must wait for the same flights to land anyway.
- The periodic sweep settle is the one wait on this path that is unrelated to frame content: in a card-limited scene (always something in the air) it is expected to fire once per interval, and each firing costs the submitting thread roughly the card's current backlog. The project already treats it as a spike source (the quoted comment), so the remaining 60 s cadence is a plausible contributor to the worst 0.1 % of frames. Confidence: medium (mechanism certain, magnitude unmeasured).
- A join on a normal-priority worker (noted workers at `ExecuteCommandLists`, wide refresh workers inside `Batch::flush`, the relay for every settle and fence) while title task workers run above normal is a priority-inversion pattern; it would show as occasional long joins on CPUs with 6 to 8 cores and not on 16+ threads. Confidence: medium-low; the project's two per-CPU priority presets pointing in opposite directions show the effect is CPU-specific.
- `RELEASING` plus the `held` lock held across whole `execute_late` calls means a present can wait behind a helper thread that is preparing a held submission. The per-releaser wait counters exist precisely to see this.

### Gaps

- No trace was available: how often each settle reason fires per frame on the current build, the `RELEASING` wait per releaser, noted-submission wait ms, submit-ahead "begin delay"/"runs >8 ms late" and line-full counts are all logged by the engine but unknown to this audit.
- Whether `std::thread::sleep(500 us)` in the `Latch` fallback is ever reached in play (no contention counter was found in `readers.rs`).
- `settle_now(WHY_SYNC)` call sites in the presenter area (host.rs around 19307 and 19348) were not inspected (present/pacing notes).
- The exact level `JAXE_TITLE_PRIO_CLAMP=1` clamps to was taken from the `perf_flags.rs` comment ("capped at above normal by the title priority clamp") and not traced into `jaxe-hle`.

## What is the per-draw CPU cost (redundant state sets, hash lookups, allocations, copies, bounds work, logging, timestamp reads), and which parts are avoidable with caching, arenas or dirty flags?

### Takeaway

The draw path has already been through several rounds of de-duplication: dirty-flag caches for heaps, root signature, PSO, depth bias and root arguments, a keyed root-view cache, reused scratch vectors, thread-local counters and profile counters that compile to a single relaxed load. With noted lists on (the default from 8 logical processors), the cost is also moved off the title's recording threads. What remains per draw is a fixed set of small lookups and thread-local touches plus the descriptor-table list build on cache misses. The audit found no per-draw heap allocation, format or clock read in the default (non-diagnostics, DRED off) configuration. Per-draw work is therefore a throughput matter more than a tail matter; the tail-relevant per-draw items are the three places where a draw can block (pipeline not ready, the per-frame heap pass, a `Latch` collision) and the DRED marker path when crash data is on.

### Cited Findings

- Entry: `State::draw` / `draw_indexed` call `masked_out()`, `hudless::wanted()`, `prepare()`, `note_program`, `note_gpu_work`, the host draw, `DRAWN.add(1)` (a per-thread `Tally`), then `queried()` [draw.rs:8956-9020](../../crates/jaxe-gpu/src/draw.rs#L8956), [draw.rs:9161-9227](../../crates/jaxe-gpu/src/draw.rs#L9161). `draw_indexed` additionally calls `vrs::begin` and `RSSetShadingRate`.
- `note_gpu_work` is one relaxed load and a conditional store [host.rs:14891-14896](../../crates/jaxe-gpu/src/host.rs#L14891).
- `note_program` (non-diagnostics) only acts when `dred_on()`; then every draw builds a `String`, a UTF-16 `Vec`, records `SetMarker` and pushes under the list's `notes` mutex [host.rs:15638-15667](../../crates/jaxe-gpu/src/host.rs#L15638). `dred_on()` is true when `JAXE_D3D12_DRED` is set at all [host.rs:4442-4445](../../crates/jaxe-gpu/src/host.rs#L4442); the launcher sets it for Crash data On / Next game, Debug mode, and a one-time first AMD launch [release/jaxe.ps1:1818-1826](../../release/jaxe.ps1#L1818); the default is `CrashData = 'Off'` [release/jaxe.ps1:445](../../release/jaxe.ps1#L445).
- `prepare_for`: stage-barrier hook, `pipeline::is_skipped` (one atomic load once `JAXE_SKIP_PIPELINES` is known unset) and `pipeline::host_pipeline` (pointer deref plus a `make::ready` check, no map lookup), then `bind`, `input_buffers`, `targets_used` [draw.rs:4143-4194](../../crates/jaxe-gpu/src/draw.rs#L4143), [pipeline.rs:712-717](../../crates/jaxe-gpu/src/pipeline.rs#L712), [pipeline.rs:817-831](../../crates/jaxe-gpu/src/pipeline.rs#L817).
- `input_buffers` is keyed on `(list.refresh_key(), descriptor::stage::seq(), frame::current(), slots)`; when the key stands only `shadow.used_by` runs per input copy [draw.rs:4203-4300](../../crates/jaxe-gpu/src/draw.rs#L4203). `targets_used` is skipped when `targets_noted` matches [draw.rs:4306-4328](../../crates/jaxe-gpu/src/draw.rs#L4306).
- `bind` caches host heaps, root signature, PSO, depth bias and root arguments (`Sent`/`Had`), keeps a `root_cache` keyed by `(list.id(), list.refresh_key(), stage::seq(), frame::current(), upload_blocks.len())`, and reuses scratch vectors with `mem::take` [draw.rs:4373-4841](../../crates/jaxe-gpu/src/draw.rs#L4373). Still executed per draw: `cardzones::mark`, two thread-local sets, `stage.translated()` per stage, `table_lists` or `sampler_tables`, user-data resolution, and ray-tracing hooks per stage.
- `cardzones::mark` returns after one `on()` check and one relaxed load when zones are off or the list was marked `SKIPPED` for an unsampled frame [cardzones.rs:329-346](../../crates/jaxe-gpu/src/cardzones.rs#L329).
- `table_lists` reuses three scratch vectors and reads `rec_tsc()` twice into `REC_PARTS`/`SC_STATS` [draw.rs:7091-7125](../../crates/jaxe-gpu/src/draw.rs#L7091), [draw.rs:7143-7170](../../crates/jaxe-gpu/src/draw.rs#L7143); `prof::tsc()`/`prof::Counter` are no-ops unless `JAXE_CPU_PROFILE=1`, and the doc records why: with it on, "about 7 million contended adds a second on the RX 9070 XT spin bench" (project statement) [prof.rs](../../crates/jaxe-gpu/src/prof.rs).
- A scan of the draw path ranges (lines 4100-5400, 7085-8100, 8900-9500) for `lock()`, `Instant::now`, `format!`, `Vec::new`, `to_vec`, `Box::new` finds allocations and formats only in diagnostics blocks, in drop/"said once" paths, in the rectangle-list conversion (`vec![0u8; n * 3 * stride]`, [draw.rs:9136](../../crates/jaxe-gpu/src/draw.rs#L9136)) and in the once-per-frame heap pass [draw.rs:5081-5122](../../crates/jaxe-gpu/src/draw.rs#L5081).
- `draw_fast()` (default on, `JAXE_DRAW_FAST=0` turns it off) uses the cached `list7` interface instead of a per-draw `QueryInterface`, pairs pipeline and root keeps under one lock and reuses a per-submission set [host.rs:2733-2745](../../crates/jaxe-gpu/src/host.rs#L2733).
- Recent intent in `git log`: `b374187` "recording threads stop writing shared counts at every draw", `67f9bec` "written-down list calls by default, without a gate", `cb489ba` "a light gate between noted draws and global table rewrites", `ff72c82` "write list calls down and make them on threads of ours".
- Noted-list overhead per title call: two pushes plus the argument words into a thread-owned `Vec<u64>`; the global `SPARE` mutex once per 512-word chunk; a hand-over (per-stream mutex, and the global `JOBS` mutex for a list's first chunk) once per chunk [list/noted.rs:112-150](../../crates/jaxe-gpu/src/list/noted.rs#L112). The module documents the motivation: "where a frame has nine thousand draws the title falls behind the card" [list/noted.rs:4-6](../../crates/jaxe-gpu/src/list/noted.rs#L4).
- Indirect execution: failed argument validation takes a static `SEEN` mutex, only on the drop path [list.rs:3181-3196](../../crates/jaxe-gpu/src/list.rs#L3181). `WAITED` (a `HashMap` under a mutex) is taken per value wait, not per draw [list.rs:915-925](../../crates/jaxe-gpu/src/list.rs#L915).

### Inferences

- No cheap, clearly avoidable per-draw cost stands out in the default configuration; the remaining per-draw items are single loads, thread-local accesses and cache-key compares. A further per-draw micro-optimization would change average recording throughput by a small amount and is unlikely to move p99/p99.9 on its own. Confidence: medium (static reading only; `stage_lists` internals at draw.rs:7200-7667 were only skimmed).
- Where draws can *block* rather than merely cost: (a) `cable_wait`/pipeline-not-ready paths (pipelines notes), (b) the once-per-frame heap pass under `HEAP_PICKS` (first list of the frame pays, concurrent lists wait), (c) a `Latch` collision (0.5 ms sleeps). These, not the steady per-draw cost, are the tail-relevant parts of recording.
- Crash data On / Debug mode put a `String` + `Vec<u16>` + mutex push + `SetMarker` on every draw; any benchmark or player complaint about tails should first confirm `JAXE_D3D12_DRED` is unset. This is documented user-facing behaviour ("This can lower FPS"), not a defect.
- Because noted workers replay calls, the `(processors / 2).clamp(2, 8)` worker count and their scheduling decide recording latency more than the per-draw instruction count does.

### Gaps

- `stage_lists`/`stand`/`list_entry*` (draw.rs:7143-8061) were not read line by line; a miss-path cost (list built "at the first bind that reads it") could be significant in streaming bursts. Owned by the descriptor notes.
- `masked_out()`, `hudless::wanted()`, `lighting::trace_frame()`, `corona.factor`, `vrs::begin` were not opened; assumed cheap from call-site shape only.
- No per-draw CPU time figure exists in this audit. The engine can produce one with `JAXE_CPU_PROFILE=1` (`REC_PARTS`, `SC_STATS`), at the cost the `prof.rs` comment describes, so it must be a separate trace run, never a scored run.

## How are command lists and allocators recorded, reused, closed and executed (written-down list calls on Jaxe's own threads, staged submission, submit-ahead), and where does batching or parallel recording stop or an early ExecuteCommandLists get forced?

### Takeaway

Recording is parallel per list (title threads write words; up to eight `jaxe-noted-N` workers replay one list each). Everything after that is a pipeline of single threads: the title thread detaches lists at `ExecuteCommandLists` (after joining the noted workers), one `jaxe-submit-ahead` worker prepares submissions strictly one at a time under the global submission lock, one `jaxe-relay` thread lands flights in order, one `jaxe-land` thread (helped by two recyclers) returns lists to the pool. Batching exists at several levels (send-as-prepared groups, coalesced layer sends, copy ECL batching, folded barrier lists) but **title submissions are never merged with each other when submit-ahead is on**, and each group of a submission still costs its own `ExecuteCommandLists` + `Signal` unless `JAXE_BATCH_SIGNALS=1`.

### Cited Findings

**Recording**

- A title `List` owns `host: Option<HostList>`, `state: Latch<draw::State>`, `uploads: Mutex<Vec<Vec<u8>>>` and `noted: Arc<noted::Stream>` [list.rs:98-136](../../crates/jaxe-gpu/src/list.rs#L98). `new_list` installs the noted function tables when `noted::on()` [list.rs:1276-1324](../../crates/jaxe-gpu/src/list.rs#L1276).
- Noted lists are on by default with 8 or more logical processors (`JAXE_NOTED_LISTS`), with `(processors / 2).clamp(2, 8)` workers unless `JAXE_NOTED_THREADS` (1 to 32) [list/noted.rs:38-64](../../crates/jaxe-gpu/src/list/noted.rs#L38). One worker runs a list at a time (`line.running`); workers take lists from one FIFO [list/noted.rs:82-93](../../crates/jaxe-gpu/src/list/noted.rs#L82), [list/noted.rs:242-262](../../crates/jaxe-gpu/src/list/noted.rs#L242). Fifty-odd methods are written down; `Close` is noted and handed over at once [list/noted.rs:700-710](../../crates/jaxe-gpu/src/list/noted.rs#L700), [list/noted.rs:725-790](../../crates/jaxe-gpu/src/list/noted.rs#L725).
- Recording workers on the title side: the launcher sets `JAXE_SUBRENDER_WORKERS=5` [release/jaxe.ps1:895](../../release/jaxe.ps1#L895); the F10 Quick panel cycles "Recording workers" 5 to 8 [docs/frame-work.md](../../docs/frame-work.md).

**Allocators and list reuse**

- The title's `allocator_reset` is a no-op; host allocators are taken per thread per frame, a list holds a `Lease` until its flight has landed, and an allocator is reset when the frame moved on and every lease is back [allocators.rs:1-21](../../crates/jaxe-gpu/src/allocators.rs#L1), [allocators.rs:277-331](../../crates/jaxe-gpu/src/allocators.rs#L277). A thread that finds no free allocator resets a pending one itself or calls `CreateCommandAllocator` [allocators.rs:344-382](../../crates/jaxe-gpu/src/allocators.rs#L344).
- Host lists are pooled in `IDLE`, at most 1024 lists / 256 MiB. Project measurements in the comment (one run each): "104 host lists made 21.2 ms" a frame; at a cap of 128, "45 host lists made a frame, 250 allocations a second" [list.rs:319-335](../../crates/jaxe-gpu/src/list.rs#L323).
- On a pool miss `spare_list` requests a background refill and then creates the list **synchronously** with `new_closed_list_for(kind)` [list.rs:385-390](../../crates/jaxe-gpu/src/list.rs#L385); the refill (`list-pool` thread, `JAXE_POOL_REFILL`, default on) keeps at most four per kind and is triggered only by a miss, with one outstanding request per class [list.rs:392-420](../../crates/jaxe-gpu/src/list.rs#L392), [host/refill.rs:1-68](../../crates/jaxe-gpu/src/host/refill.rs#L1). `make_list` creates the D3D12 list, casts two interfaces and builds a `HostList` with about twenty mutexes [host.rs:8996-9056](../../crates/jaxe-gpu/src/host.rs#L8996).
- Recycling after landing: `jaxe-land` calls `recycle_many`; with four or more lists it forks to two `jaxe-recycle-N` threads under `RECYCLE_PAR_LOCK` and waits for them; results are pushed back into `SPARE_STATES` and `IDLE` in batches [list.rs:435-838](../../crates/jaxe-gpu/src/list.rs#L435). `HostList::clear_inner` clears only what the `dirty` bits name [host.rs:15035-15112](../../crates/jaxe-gpu/src/host.rs#L15035).

**Close**

- `close_title` runs `prepare_close` (query close, budget out, fills held for the close, `own_back`) and `close_native` (`cardzones::close`, `list.Close()`) on the thread that replays the list [host.rs:14812-14887](../../crates/jaxe-gpu/src/host.rs#L14812).
- With `JAXE_FOLD_BARRIER_LISTS=1` (Full folding) up to `MOST_PENDING_CLOSES = 64` command-bearing lists stay open until submission so folded barrier lists and preludes can be appended; their `Close()` then runs in `finish_pending_close` inside the serial submission [host.rs:14808-14843](../../crates/jaxe-gpu/src/host.rs#L14808), [host.rs:3765](../../crates/jaxe-gpu/src/host.rs#L3765). Default folding is Compatible when barrier batches are on, Full only with `=1` [host.rs:534-554](../../crates/jaxe-gpu/src/host.rs#L534).

**Execute**

- `queue::execute` -> `noted::submitted` -> `submit_cut`. With submit-ahead on, the merge path is bypassed entirely: `Ahead::push(this, lists, began); return;` [queue.rs:583-590](../../crates/jaxe-gpu/src/queue.rs#L583). The merge feature itself (30 us window, default on) therefore only applies without submit-ahead [queue.rs:69-79](../../crates/jaxe-gpu/src/queue.rs#L69).
- `Ahead::push` runs on the title thread: `sendprep::split_points`, then `list::detach` per group (spare host list, spare state, uploads taken), then pushes the first group; with `JAXE_PARALLEL_SUBMIT` and more than two bounds the remaining groups are detached while the worker already prepares the first [queue.rs:448-517](../../crates/jaxe-gpu/src/queue.rs#L448), [list.rs:1170-1219](../../crates/jaxe-gpu/src/list.rs#L1170).
- Send-as-prepared splits one title call into up to three groups by weight (quarter, quarter, half), `MIN_WEIGHT = 256`, `MAX_TRIES = 4`; a cut is refused when a later list has a `Step::Run`, a title write over an earlier read, a read of an earlier write, or a list named twice. The module quotes the project's measurement behind it: "card time per list about 0.16 ms against about 0.06 ms of preparation" [host/sendprep.rs:1-115](../../crates/jaxe-gpu/src/host/sendprep.rs#L1). `JAXE_SEND_AS_PREPARED_PARTS` accepts 2 to 8, default 3.
- The worker runs `host.execute_late` per group and then `release_held(false, Releaser::Queue)` [queue.rs:523-566](../../crates/jaxe-gpu/src/queue.rs#L523). `signal`/`wait` calls arriving while the worker is busy are boxed and queued behind it [queue.rs:1218-1329](../../crates/jaxe-gpu/src/queue.rs#L1218).
- `execute_late` -> `Host::submit` -> join the flight into `LINE`, wake the relay [host.rs:13144-13231](../../crates/jaxe-gpu/src/host.rs#L13144).
- Inside `submit`, a submission's lists are divided into groups that end at lists ending in a bottom-of-pipe write another queue may wait for; `send_groups` issues one `ExecuteCommandLists` and one `Signal` per group by default and a single pair with `JAXE_BATCH_SIGNALS=1` ("Every group mark then names the final signal value, which is conservative for `late_met`") [host.rs:440-458](../../crates/jaxe-gpu/src/host.rs#L440), [host.rs:12681-12713](../../crates/jaxe-gpu/src/host.rs#L12681).
- Layer-owned sends before the lists (pieces, textures, small lists, heap feed, sparse mappings, copy-slab clears) are coalesced by `JAXE_COALESCE_LAYER`, `JAXE_COPY_ECL_BATCH`, `JAXE_HOST_BATCH`, `JAXE_FOLD_SENDS` (all default on) [host.rs:476-620](../../crates/jaxe-gpu/src/host.rs#L476).
- Cross-queue ordering uses `Wait` on the other queue's fence only "where something asks"; the reasons are enumerated in the module doc [queues.rs:25-66](../../crates/jaxe-gpu/src/queues.rs#L25). The compute host queue is a hardware compute queue unless `JAXE_ASYNC_COMPUTE=0`; the comment records the project's result "+3.0% fps, 1% lows +1.4% (RX 7900 XTX, 2026-12-08)" [queues.rs:90-109](../../crates/jaxe-gpu/src/queues.rs#L90).
- Refresh work inside a submission is spread over the `jaxe-wide-N` pool (`available_parallelism / 4`, clamped 2 to 6) when a flush holds four or more copies and at least 256 KiB or 16 copies; the submitting thread works too and then waits for the pool. The project's comment on the serial version: "the frame line's 'copies', 45-50 ms a frame" [host.rs:17070-17082](../../crates/jaxe-gpu/src/host.rs#L17070), [host.rs:17395-17425](../../crates/jaxe-gpu/src/host.rs#L17395), [shadow.rs:989-1098](../../crates/jaxe-gpu/src/shadow.rs#L989).
- Landing: one relay thread waits for each flight's fence with `SetEventOnCompletion` + `wait_card` and lands in order; after waking waiters it calls `bury(last)` [host.rs:8118-8183](../../crates/jaxe-gpu/src/host.rs#L8118), [host.rs:12421-12431](../../crates/jaxe-gpu/src/host.rs#L12421).
- `JAXE_SKIP_EMPTY_LISTS` omits closed title lists with no work from the submission; default on for RDNA 4 only [host.rs:20355-20376](../../crates/jaxe-gpu/src/host.rs#L20355), [docs/rdna4-rendering.md](../../docs/rdna4-rendering.md).

### Inferences

- Serial sections, in frame order: (1) `noted::submitted` join on the title thread; (2) `list::detach` on the title thread; (3) the whole of `Host::submit` per group on one worker; (4) in-order landing on one relay thread; (5) present's drain of (3). Parallelism ends at (1). In a CPU-limited frame the length of (3) summed over the frame's submissions is on the critical path to present.
- Because merging is bypassed under submit-ahead, the fixed per-submission overhead of `submit` (lock, plan, `late_blocked` snapshot, tick, sweep check, `make_waiting`, `slotfree::send`, write-watch asking, snapshots, layer sends, queue ordering, at least one ECL + Signal, flight join) is paid once per title `ExecuteCommandLists` group. When the worker is behind (the situation in a slow frame) nothing lets it catch up by combining queued calls.
- Early `ExecuteCommandLists` calls are forced by design at bottom-of-pipe write marks and by send-as-prepared cuts; those are the points where the project chose earlier card start over fewer kernel submissions. `JAXE_BATCH_SIGNALS` reverses that choice for write marks; whether that helps or hurts tails depends on how often the other queue waits on an intermediate mark.
- Full barrier folding moves `Close()` calls from parallel replay threads into the serial submission. Any evaluation of `JAXE_FOLD_BARRIER_LISTS=1` should look at submission "preludes" stage time as well as list counts.
- A pool miss creates a list on the title thread inside `ExecuteCommandLists`; with the project's own figure of about 0.2 ms per created list (21.2 ms / 104 lists), a burst that needs tens of new lists would add milliseconds exactly in a heavy frame. Whether misses still occur after warm-up is unknown.

### Gaps

- How many title submissions, groups, ECL calls and host lists per frame the current build produces on the benchmark drive (the "submit stats per frame", "layer sends per frame" and allocator debug lines report them).
- Whether the relay's in-order landing ever delays an early fence that a title thread waits on behind a long flight (would need the "fence signals set behind flights" counters).
- `plan_card_order` (host.rs:7243) and `relay_land` (host.rs:12259) were read only at their boundaries.

## What happens in the worst-case frame (many lists, many draws, a burst of uploads): what grows without bound, what retries, and what falls back to a slow path?

### Takeaway

Most queues on this path are bounded and degrade by **blocking the producer** (submit-ahead line of 64, 256 lists in the air, a release channel of 2) or by **doing the work synchronously on the calling thread** (list creation on a pool miss, allocator creation/reset, object release when the release queue is full, serial refreshes below the wide thresholds). Two fallbacks escalate to a full GPU drain: more than 512 changed runs under flights' writes (`WHY_STALE`) and any value/fence wait that cannot be proven met. Nothing was found that grows without any bound within a frame except per-list call streams and the `RETIRED` vector, both of which are bounded by the frame's own content.

### Cited Findings

| Mechanism | Bound | Behaviour at the bound | Where |
|---|---|---|---|
| Submit-ahead line | 64 queued calls | Title thread blocks on `RAN` (counted `FULL`, `FULL_US`) | [submitahead.rs:50](../../crates/jaxe-gpu/src/submitahead.rs#L50) |
| Lists in the air | 256 host lists | Submitter waits under the submission lock until fewer (`WHY_MOST`) | [host.rs:5971](../../crates/jaxe-gpu/src/host.rs#L5971), [host.rs:13218-13231](../../crates/jaxe-gpu/src/host.rs#L13218) |
| Host list pool `IDLE` | 1024 lists / 256 MiB kept | Miss: synchronous `new_closed_list_for` on the detaching (title) thread; refill adds up to 4 per kind afterwards | [list.rs:335](../../crates/jaxe-gpu/src/list.rs#L335), [list.rs:385-420](../../crates/jaxe-gpu/src/list.rs#L385) |
| Scratch chunks | pool `SPARE`; refill makes up to two 4 MiB chunks while under 16 MiB | Miss: `make_chunk` on the recording thread (refill requested) | [host/refill.rs:25-52](../../crates/jaxe-gpu/src/host/refill.rs#L25) |
| Command allocators | per thread per frame; `FREE`, `TO_RESET` | No free one: `Reset()` of a pending one or `CreateCommandAllocator` on the recording thread | [allocators.rs:344-382](../../crates/jaxe-gpu/src/allocators.rs#L344) |
| Retired objects `RETIRED` | unbounded `Vec` while submissions run | `bury` partitions it under the mutex; batch goes to `gpu-release` through `sync_channel(2)`; if full, dropped synchronously on the caller (the relay or the submitter), counted `sync_fallback` | [host.rs:1780-1840](../../crates/jaxe-gpu/src/host.rs#L1780) |
| Pending closes (Full folding) | 64 | Further lists close immediately | [host.rs:14818-14831](../../crates/jaxe-gpu/src/host.rs#L14818) |
| Noted stream chunks | per list unbounded `VecDeque`; spare chunk pool capped at 1024 | Title keeps writing; submission runs or waits for the remainder | [list/noted.rs:82-93](../../crates/jaxe-gpu/src/list/noted.rs#L82) |
| Stale ranges under flights | 512 changed runs per submission | Above it: full settle `WHY_STALE`, then a second write-watch asking | [host.rs:7848-7856](../../crates/jaxe-gpu/src/host.rs#L7848), [host.rs:13617-13626](../../crates/jaxe-gpu/src/host.rs#L13617) |
| Wide refresh | flush of at least 4 copies and (256 KiB or 16 copies) | Below: serial on the submitting thread; above: boxed job per copy, submitter waits for the pool | [host.rs:17395-17449](../../crates/jaxe-gpu/src/host.rs#L17395) |
| Send-as-prepared cut planning | `MAX_TRIES = 4`, `MIN_WEIGHT = 256` | Cut refused: the call goes as one group (card idle during the whole preparation) | [host/sendprep.rs:1-115](../../crates/jaxe-gpu/src/host/sendprep.rs#L1) |
| Relay fence registration | - | On `SetEventOnCompletion` error: `sleep(1 ms)` and retry | [host.rs:8118-8183](../../crates/jaxe-gpu/src/host.rs#L8118) |
| `release_held` | loops until nothing moved | Holds `RELEASING` for the whole pass including card waits | [queue.rs:769-923](../../crates/jaxe-gpu/src/queue.rs#L769) |
| Value watcher `jaxe-value-wait` | polls every 100 us while a queue stands at a memory value | Busy polling thread | [queue.rs:331-361](../../crates/jaxe-gpu/src/queue.rs#L331) |
| Heap pass | once per heap per frame | First list pays the whole pass; a first pass or overflowed change logs look at every slot ("to look at all 83,000 slots takes 0.1 s at best") | [draw.rs:5081-5100](../../crates/jaxe-gpu/src/draw.rs#L5081) |

- Per-submission allocations that scale with the frame: `sendprep::plan` builds `Vec<Vec<&HostList>>` and clones `line.written`/`line.by_copy` under the `LINE` lock [host/sendprep.rs:335-394](../../crates/jaxe-gpu/src/host/sendprep.rs#L335); `late_blocked` copies the same vectors into a thread-local snapshot [host.rs:7692-7709](../../crates/jaxe-gpu/src/host.rs#L7692); `flights` allocates a `Vec` per call [host.rs:12720-12750](../../crates/jaxe-gpu/src/host.rs#L12720); `finish_uploads` allocates a `HashSet` and a `Vec` per call [host.rs:585-605](../../crates/jaxe-gpu/src/host.rs#L585); the wide flush boxes one closure per copy and allocates an `Arc` [host.rs:17406-17424](../../crates/jaxe-gpu/src/host.rs#L17406). The process allocator is mimalloc [apps/jaxe/src/main.rs:33-42](../../apps/jaxe/src/main.rs#L33).
- A `Batch` can hold thousands of copies: "the list that makes the heap's buffers ready adds some 4,100 copies" [host.rs:17100-17105](../../crates/jaxe-gpu/src/host.rs#L17100); `run_deferred` documents "most steps are refreshes and shader-write declarations, 14,000 a frame" and that a clock read per step "was part of a run's 2.3% of the submitting thread in the clock" before it was limited to counted step kinds [host.rs:16871-16879](../../crates/jaxe-gpu/src/host.rs#L16871) (project statements).
- Upload bursts are budgeted elsewhere (`JAXE_UPLOAD_BUDGET`: 32 MiB per frame, 64 MiB outstanding on the copy queue) [docs/stream-work.md](../../docs/stream-work.md); on this path each upload send orders queues with `copies_behind_queues`/`behind_copies` (Signal + Wait kernel calls) [host.rs:9848-9866](../../crates/jaxe-gpu/src/host.rs#L9848), [host.rs:10251-10286](../../crates/jaxe-gpu/src/host.rs#L10251).
- Slow-path configurations: fewer than 8 logical processors turns noted lists off (the title's threads do the whole host side of each draw) [list/noted.rs:38-45](../../crates/jaxe-gpu/src/list/noted.rs#L38); `JAXE_GPU_TIMING` turns late submission off; `JAXE_D3D12_DRED` adds a marker per draw and disables barrier folding, parked closes and empty-list skipping [host.rs:13638-13640](../../crates/jaxe-gpu/src/host.rs#L13638), [host.rs:14818](../../crates/jaxe-gpu/src/host.rs#L14818), [host.rs:20354-20366](../../crates/jaxe-gpu/src/host.rs#L20354); `JAXE_CARD_CLOCK=1` "adds work to submissions" [docs/scene-diagnostics.md](../../docs/scene-diagnostics.md).

### Inferences

- The worst-case frame compounds: a heavy frame produces more lists, the card falls behind, more lists stay in flight so fewer are in `IDLE`, pool misses create lists synchronously on the title thread, and `WHY_MOST` throttles the submitter. Each step is individually bounded; together they lengthen exactly the frames that are already long. Confidence in the mechanism: medium; in its frequency: unknown.
- The `gpu-release` channel capacity of 2 is small relative to a burst of landings (one batch per landing); the fallback releases D3D12 objects on the relay thread, which delays the next landing and therefore every thread waiting on a settle or fence. The project counts this (`sync_fallback`), so its frequency is one log line away.
- The 512-run cap converts an unusually large amount of title rewriting under flights into a full drain: a content-dependent hitch that would correlate with streaming bursts and scene transitions.
- The 100 us polling thread is not a blocking risk, but on a 6-core CPU a thread waking ten thousand times a second competes with frame threads while it is active.

### Gaps

- Frequencies of every fallback above on the benchmark drive (pool misses per frame after warm-up, `sync_fallback`, `FULL`, `WHY_MOST` ms, `WHY_STALE` count, refused cuts).
- How long the `jaxe-value-wait` poller is active per frame.
- Behaviour at more than 1024 idle lists or 256 MiB (lists dropped on the recycler) was not traced.

## Which existing switches (JAXE_*) gate faster paths that are off by default, and why?

### Takeaway

Almost every fast path on this route is already on by default or enabled by the launcher (submit-ahead, send-as-prepared, parallel submit, fold sends, coalesced layer sends, copy ECL batching, pool refill, async release, noted lists, card-side fills/copies/refreshes, draw fast paths). The switches that remain off or unset by default are few, and each has a stated or evident reason: either it is still being measured, it is known to be CPU- or GPU-specific, or it trades ordering safety for speed.

### Cited Findings

| Switch | Default | What it gates | Stated or evident reason it is off | Source |
|---|---|---|---|---|
| `JAXE_BATCH_SIGNALS=1` | off | One `ExecuteCommandLists` + one `Signal` for all groups of a submission | Launcher catalog: "Off by default while measured"; code: marks become conservative for `late_met` | [host.rs:440-458](../../crates/jaxe-gpu/src/host.rs#L440), [release/jaxe.ps1:9257](../../release/jaxe.ps1#L9257) |
| `JAXE_SKIP_EMPTY_LISTS` | on for RDNA 4, off elsewhere | Omit closed title lists with no work | Doc: "default to on for RDNA 4 adapters and off elsewhere"; no measurement for other families is cited | [host.rs:20355-20376](../../crates/jaxe-gpu/src/host.rs#L20355), [docs/rdna4-rendering.md](../../docs/rdna4-rendering.md) |
| `JAXE_FOLD_BARRIER_LISTS=1` | Compatible (Full only with `=1`) | Fold barrier-only lists and preludes into neighbours, with deferred closes | Doc keeps Full as a comparison setting ("Keep barrier folding fixed") | [host.rs:534-554](../../crates/jaxe-gpu/src/host.rs#L534), [docs/stream-work.md](../../docs/stream-work.md) |
| `JAXE_HELPER_PRIORITY=above` | unset (inherited); auto only on i5-12400F | Priority of wide refresh pool, lander, late helper | Per-CPU candidate, "no guaranteed frame-rate gain" | [perf_flags.rs:186-192](../../crates/jaxe-gpu/src/perf_flags.rs#L186), [docs/cpu.md](../../docs/cpu.md) |
| `JAXE_SUBMIT_AHEAD_PRIORITY` | highest; `above` auto only on i5-12600K | Priority of the submit-ahead worker | Same | [docs/cpu.md](../../docs/cpu.md) |
| `JAXE_RECORD_PRIORITY=1` | off | Raise title recording threads and all layer frame threads (relay, helper, lander, value watcher, refresh workers, texture thread, pacer) to highest | "Opt-in priority boost ... off by default"; overrides the two automatic choices above | [placement.rs:458-470](../../crates/jaxe-hle/src/modules/placement.rs#L458), [placement.rs:904-920](../../crates/jaxe-hle/src/modules/placement.rs#L904) |
| `JAXE_RECYCLE_PRIORITY` | unset (as spawned) | Priority of the two list recyclers | none stated | [list.rs:469-489](../../crates/jaxe-gpu/src/list.rs#L469) |
| `JAXE_NOTED_THREADS` | half the processors, 2 to 8 | Number of replay workers | none stated | [list/noted.rs:62-64](../../crates/jaxe-gpu/src/list/noted.rs#L62) |
| `JAXE_SEND_AS_PREPARED_PARTS` | 3 (2 to 8) | Number of groups a title call is split into | none stated | [host/sendprep.rs:79-115](../../crates/jaxe-gpu/src/host/sendprep.rs#L79) |
| `JAXE_DIRECT_UPLOADS=1` (AMD) | off | Uploads on the graphics queue's timeline, no separate copy queue; `behind_copies` returns at once | Not in the launcher; no doc entry beyond the switch index | [host.rs:3254-3262](../../crates/jaxe-gpu/src/host.rs#L3254), [host.rs:10251-10254](../../crates/jaxe-gpu/src/host.rs#L10251) |
| `JAXE_COPY_ON_GRAPHICS=1` | off | Buffer/piece uploads on the graphics queue | Self-disabling: "not once the title has sent work to its compute queue ... the two queues took turns" | [host.rs:460-474](../../crates/jaxe-gpu/src/host.rs#L460), [host.rs:9821-9828](../../crates/jaxe-gpu/src/host.rs#L9821) |
| `JAXE_ONE_QUEUE=1` | off | Compute submissions on the graphics queue | Diagnostic: "to tell whether a fault needs the two queues" | [queues.rs:130-142](../../crates/jaxe-gpu/src/queues.rs#L130) |
| `JAXE_PIECES_COPY_UNORDERED=1` | off | Pieces' uploads are not put behind the host queues' work ("as up to 14.0.7") | Ordering safety (see Excluded list) | [host.rs:12931-12938](../../crates/jaxe-gpu/src/host.rs#L12931) |
| `JAXE_MERGE_SUBMISSIONS`, `JAXE_MERGE_WINDOW_US`, `JAXE_MERGE_CUT_FIRST` | on, 30 us, on | Merge consecutive title submissions | Effective only without submit-ahead (bypassed otherwise) | [queue.rs:69-79](../../crates/jaxe-gpu/src/queue.rs#L69), [queue.rs:583-590](../../crates/jaxe-gpu/src/queue.rs#L583) |

- Already default or launcher-enabled (label: already default): `JAXE_SUBMIT_AHEAD`, `JAXE_SEND_AS_PREPARED`, `JAXE_FOLD_SENDS` (launcher sets all three to 1, [release/jaxe.ps1:1753-1755](../../release/jaxe.ps1#L1753)); `JAXE_PARALLEL_SUBMIT`, `JAXE_POOL_REFILL`, `JAXE_FRAME_WORK` group ([docs/frame-work.md](../../docs/frame-work.md)); `JAXE_HOST_BATCH`, `JAXE_COALESCE_LAYER`, `JAXE_COPY_ECL_BATCH`, `JAXE_COALESCE_SENDS`; `JAXE_NOTED_LISTS` (8+ processors); `JAXE_DRAW_FAST`; `JAXE_ASYNC_COMPUTE` (launcher: on for RDNA, forced 0 with the irradiance guard); `JAXE_SUBRENDER_WORKERS=5`; the eleven `JAXE_STREAM_WORK` experiments ([docs/stream-work.md](../../docs/stream-work.md)).
- Switches that put a slower path on this route and must be off for scored runs: `JAXE_GPU_TIMING` (late off), `JAXE_D3D12_DRED`, `JAXE_CPU_PROFILE=1`, `JAXE_CARD_CLOCK=1`, `JAXE_CARD_TIMES`, debug log levels, Tracy builds.
- Tried and rejected, recorded in code comments: refreshing unwatched heap buffers only every 120 frames ("streamed geometry then drew from stale buffers, and the garbage ended runs") [draw.rs:5341-5347](../../crates/jaxe-gpu/src/draw.rs#L5341); holding whole submissions at waits (the title reached present "only after waiting about 2.5 s, every frame") [queue.rs:415-430](../../crates/jaxe-gpu/src/queue.rs#L415); a 5 s sweep settle on all machines (relaxed to 60 s) [host.rs:6855-6861](../../crates/jaxe-gpu/src/host.rs#L6855); comparison switches for "fewer sends and hidden copies back" were added in `ababefe` and removed in `3b4cbcc` ("remove comparison switches"); the commit messages do not state the measured outcome.
- Related prior measurement of the project on Linux (RX 9070 XT, Ryzen 7 9800X3D, card-limited laps, "Nothing here has been measured on Windows yet"): "A dispatch cost about 0.76 us on a compute queue and 0.18 us on the graphics queue ... One pass alone sends 358 dispatches of a single group", suggested Windows follow-up "move the runs of small dispatches to the graphics queue" [docs/linux-findings.md](../../docs/linux-findings.md).

### Inferences

- The untested-by-default set that could plausibly move frame-time tails on this path is small: `JAXE_BATCH_SIGNALS`, `JAXE_SKIP_EMPTY_LISTS` on RDNA 2/3, the priority switches, `JAXE_NOTED_THREADS` and `JAXE_SEND_AS_PREPARED_PARTS`. Each is a same-binary single-variable comparison, which is the cheapest class of test under the protocol.
- `JAXE_COPY_ON_GRAPHICS` cannot help the launcher's default configuration, because that configuration makes the title use its compute queues (five recording workers) and the switch then turns itself off.
- `JAXE_RECORD_PRIORITY=1` is a blunt instrument (it raises recording threads and every frame thread to highest). A narrower raise of only the threads other threads join on (relay, noted workers) does not exist as a switch.

### Gaps

- Why `JAXE_DIRECT_UPLOADS` and `JAXE_RECYCLE_PRIORITY` are off: no doc or comment states a result. `git log -S` shows `JAXE_DIRECT_UPLOADS` and `JAXE_BATCH_SIGNALS` arriving with the `b6d55ea` release import, without a measurement note.
- `docs/runtime-switches.md` is a generated name-to-file index without defaults, so defaults above come from reading each `OnceLock` initializer; switches read outside the files in scope may exist.
- No `release/*.md` file discusses this path (`AMD-lighting.md`, `MemoryManagement.md`, `RX6000.md` cover other areas).

## Candidate details

Common test frame (protocol: `.agents/skills/jaxe-performance/references/protocol.md`). T0 for every candidate: matched release builds with `--features bench`; same save, route, settings, driver, warm caches; ABBA blocks A1 B1 B2 A2 then A3 B3 B4 A4 on the built-in drive (`JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`); score with `python -B .agents/skills/jaxe-performance/scripts/compare.py <root>` (add `--variable JAXE_NAME` for a same-binary switch); the default 20 m/s drive and the 50 m/s stress drive are separate comparisons; p50/p95/p99/p99.9, maximum and counts of intervals at or above 50/100/500 ms from `present_us`; a gain counts only if both blocks agree and exceed the baseline range; the submission/wait breakdown comes from a **separate** trace run (debug log lines, `hitch attribution`, `stages_us`), never from the scored runs; visual review A / unchanged A / B. All "expected effect" entries are hypotheses.

**C1. Stop forcing a full settle for the periodic sweep (or move it to a free moment).** Label: new (extends an existing relaxation, 5 s to 60 s, already default).
- Mechanism: when the card is never idle, a submission older than `sweep_settle_ms()` since the last sweep drains every flight under the submission lock, only so that housekeeping finds nothing in the air. Options, cheapest first: (a) a switch that lengthens or disables the timer while RAM and VRAM pressure are low (the sweep still runs at any submission that finds nothing flying, at pause/loading, and under pressure); (b) trigger it only from a natural drain (present's drain, phase changes) rather than mid-frame; (c) make the sweep's releases submission-numbered through the existing `retire`/`bury` path so no drain is needed.
- Location: [host.rs:13414-13436](../../crates/jaxe-gpu/src/host.rs#L13414), [host.rs:6855-6861](../../crates/jaxe-gpu/src/host.rs#L6855), [host.rs:1341-1360](../../crates/jaxe-gpu/src/host.rs#L1341).
- Expected effect: removes one content-independent stall per 60 s in card-limited play; would show as fewer intervals at or above 50 ms and a lower p99.9/maximum, no change to p50. Confidence: medium that the stall exists (the project's comment names it), low on its size.
- Quality impact: none (no rendering change).
- Risk: idle host copies, scratch and empty heaps are let go later (memory growth); (c) risks releasing something a flight still reads (device removal) and needs the pressure path kept intact.
- Effort: S for (a), M for (b), L for (c).
- Smallest test: first a trace run of at least 5 minutes on the 20 m/s drive: do long intervals recur at the sweep period, and what do the "settles ... a synchronous submission or present" ms and the `READ_SETTLES[6]/[7]` diagnostics line say? If yes, T0 with the new switch as the variable on a lap long enough to contain several sweep periods; also record private bytes and VRAM use at lap end as a guard.

**C2. Remove priority inversion on the threads other frame threads join on.** Label: partly exists as opt-in (`JAXE_HELPER_PRIORITY`, unset; `JAXE_RECORD_PRIORITY`, off); a targeted raise of `jaxe-relay` and `jaxe-noted-N` is new.
- Mechanism: the relay (lands flights, sets the fences the title waits on), the noted workers (joined at every `ExecuteCommandLists`), the wide refresh workers (joined inside every large flush) and the lander run at normal priority unless a switch is set, while title task workers run above normal and the submit worker at highest. A preempted helper stretches the join.
- Location: [host.rs:8044-8060](../../crates/jaxe-gpu/src/host.rs#L8044), [list/noted.rs:242-244](../../crates/jaxe-gpu/src/list/noted.rs#L242), [shadow.rs:1003-1006](../../crates/jaxe-gpu/src/shadow.rs#L1003), [perf_flags.rs:186-192](../../crates/jaxe-gpu/src/perf_flags.rs#L186), [placement.rs:458-470](../../crates/jaxe-hle/src/modules/placement.rs#L458).
- Expected effect: shorter and less variable joins on 6 to 8 core CPUs, so lower p99/p99.9 in CPU-limited scenes; little or nothing on 16+ threads. Confidence: medium-low; the project's own presets show opposite signs on two Intel CPUs.
- Quality impact: none.
- Risk: starving title threads, audio or streaming workers; a regression on some CPUs is likely, so any default must stay per-topology.
- Effort: S (existing switches), S-M (new relay/noted-only level).
- Smallest test: same binary, T0 with `--variable JAXE_HELPER_PRIORITY` (`above` vs unset) on a 6c/12t and an 8c/16t CPU, both drives; then the same for the new relay/noted level; trace run compares "ms in submissions until all were made" (noted), wide pool wait (`WIDE_POOL`), and settle ms per reason. Audio gaps and late textures are recorded as guards.

**C3. Make the stale-refresh settle partial.** Label: new.
- Mechanism: `WHY_STALE` drains every flight, whereas `WHY_READ` waits only until the flights that write the ranges in question have landed. Waiting only for the flights whose shaders write the stale spans (then asking again, as now) would shorten the stall when later flights are unrelated; raising or adapting the 512-run cap would avoid some settles entirely.
- Location: [host.rs:13617-13626](../../crates/jaxe-gpu/src/host.rs#L13617), [host.rs:7814-7859](../../crates/jaxe-gpu/src/host.rs#L7814), contrast [host.rs:13391-13399](../../crates/jaxe-gpu/src/host.rs#L13391).
- Expected effect: shorter stalls in frames with heavy title rewriting under flights (streaming bursts). Confidence: low-medium; if the newest flight is usually the writer, the partial wait equals the full one.
- Quality impact: none if the copy-back ordering is preserved; a wrong predicate would show stale geometry or lighting inputs, which is a correctness failure, not an accepted trade.
- Risk: medium-high (title-memory consistency); needs the existing "must be zero" style counters and a visual pass.
- Effort: M.
- Smallest test: trace run first: the frame line already splits settle wait per frame by reason; if the stale share is near zero on both drives, drop the idea. Otherwise T0 plus a count of `WHY_STALE` settles and their ms per frame before and after.

**C4. Let the submit-ahead worker combine queued title submissions when it is behind.** Label: new (the 30 us merge exists but is bypassed under submit-ahead).
- Mechanism: when two or more `Execute` jobs for the same host queue are already waiting in the line, prepare them as one `Host::submit` with group marks at the original boundaries (the group/mark machinery of `send_groups` and the rules of `merge_cut_first` already exist), paying the fixed per-submission overhead once and catching up.
- Location: [queue.rs:583-590](../../crates/jaxe-gpu/src/queue.rs#L583), [queue.rs:523-566](../../crates/jaxe-gpu/src/queue.rs#L523), [submitahead.rs:245-312](../../crates/jaxe-gpu/src/submitahead.rs#L245), [host.rs:12681-12713](../../crates/jaxe-gpu/src/host.rs#L12681).
- Expected effect: shorter present drain in frames where the worker has a backlog; no change when the line never holds more than one call. Confidence: low-medium (depends on unmeasured backlog and fixed overhead).
- Quality impact: none.
- Risk: medium; cross-queue waits, value waits and signals between the merged calls must keep their order; larger submissions delay the first ECL unless send-as-prepared still cuts them.
- Effort: M-L.
- Smallest test: trace run first: the submit-ahead telemetry reports begin delay average/maximum, "runs >8 ms late" and maximum calls waiting; if maximum waiting stays at 1, drop. Otherwise T0 with a new switch as the variable, 50 m/s drive emphasised.

**C5. Keep the host list pool ahead of demand.** Label: new (extends `JAXE_POOL_REFILL`, already default).
- Mechanism: pre-create lists during loading and let the refill target follow the recent high-water mark of lists in use instead of a fixed four per kind, so a burst does not create lists on the title thread inside `ExecuteCommandLists`. The same applies to the first allocators of a thread.
- Location: [list.rs:385-420](../../crates/jaxe-gpu/src/list.rs#L385), [host/refill.rs:14-68](../../crates/jaxe-gpu/src/host/refill.rs#L14), [allocators.rs:344-382](../../crates/jaxe-gpu/src/allocators.rs#L344).
- Expected effect: removes list-creation time from heavy frames; by the project's figure about 0.2 ms per created list. Confidence: medium that misses cost that much, low that they still occur after warm-up.
- Quality impact: none.
- Risk: low; more idle D3D12 objects (the pool cap of 256 MiB still applies).
- Effort: S.
- Smallest test: trace run: host lists made per frame on the allocator debug line across the drive (and in the first minute after a load). Only if non-zero in steady state, T0 with a switch for the new target.

**C6. `JAXE_BATCH_SIGNALS=1`.** Label: exists as opt-in switch, default off ("while measured").
- Mechanism: one ECL + Signal per submission instead of one per group; fewer kernel submissions under the lock.
- Location: [host.rs:440-458](../../crates/jaxe-gpu/src/host.rs#L440), [host.rs:12681-12713](../../crates/jaxe-gpu/src/host.rs#L12681).
- Expected effect: slightly shorter serial section per submission; could go either way for tails, because intermediate marks resolve later and a compute queue waiting on one starts later. Confidence: low.
- Quality impact: none.
- Risk: lower queue overlap (async compute benefit reduced); correctness is argued conservative in the comment.
- Effort: S (test only).
- Smallest test: T0 with `--variable JAXE_BATCH_SIGNALS`, both drives, async compute on as in the launcher default; trace run compares ECL calls per frame and value-wait/`WHY_VALUE` settle ms.

**C7. `JAXE_SKIP_EMPTY_LISTS=1` on RDNA 2 and RDNA 3.** Label: exists as opt-in switch; default on only for RDNA 4.
- Mechanism: fewer lists per submission (less per-list preparation, fewer lists counted toward `LATE_MOST`, smaller ECL arrays).
- Location: [host.rs:20355-20376](../../crates/jaxe-gpu/src/host.rs#L20355).
- Expected effect: small reduction of serial preparation; tail effect small. Confidence: low-medium.
- Quality impact: none (the doc lists what is always kept: internal lists, barriers, waits, repeats, deferred work, HUD copies, value writes).
- Risk: fence advancement when every list of a submission is omitted (a device test exists for it).
- Effort: S.
- Smallest test: the doc's device checks (`empty_title_submission_on_device`, `time_empty_title_batch_on_device`) on the target card, then T0 with `--variable JAXE_SKIP_EMPTY_LISTS` on an RX 6000 and an RX 7000 card; the allocator debug line gives empty lists skipped per frame.

**C8. Noted-list scheduling.** Label: new, plus an existing knob (`JAXE_NOTED_THREADS`).
- Mechanism: (a) compare worker counts (for example 4, 6, 8 on a 12-thread CPU) since title recording threads now only write words; (b) give streams of lists that are being submitted precedence over streams of later lists in the single FIFO; (c) per-worker spare-chunk caches so the global `SPARE` mutex is not taken twice per 60 calls.
- Location: [list/noted.rs:62-64](../../crates/jaxe-gpu/src/list/noted.rs#L62), [list/noted.rs:90-93](../../crates/jaxe-gpu/src/list/noted.rs#L90), [list/noted.rs:112-150](../../crates/jaxe-gpu/src/list/noted.rs#L112), [list/noted.rs:219-229](../../crates/jaxe-gpu/src/list/noted.rs#L219).
- Expected effect: shorter and steadier `ExecuteCommandLists` joins in draw-heavy frames. Confidence: low-medium.
- Quality impact: none.
- Risk: low for (a) and (c); (b) must keep per-list call order (it does not change it) and not starve early lists.
- Effort: S for (a), S-M for (b) and (c).
- Smallest test: T0 with `--variable JAXE_NOTED_THREADS`; trace run reads the noted counters (calls made, streams a submission ran itself, ms in submissions until all were made).

**C9. A deeper retire queue so object release never falls back to the relay or submitter.** Label: new (async release is already default; this changes its bound).
- Mechanism: `sync_channel(2)` with `try_send`; when full, a batch of D3D12 objects is released on the calling frame thread.
- Location: [host.rs:1802-1840](../../crates/jaxe-gpu/src/host.rs#L1802), [host.rs:12421-12431](../../crates/jaxe-gpu/src/host.rs#L12421).
- Expected effect: removes occasional release work from the landing path in bursts. Confidence: low until the `sync_fallback` count is known.
- Quality impact: none.
- Risk: low; objects live slightly longer (bounded by bytes or count).
- Effort: S.
- Smallest test: read `sync_fallback` on the frame-work log line over both drives; if it is zero, drop. Otherwise T0 with the larger bound.

**C10. `JAXE_SEND_AS_PREPARED_PARTS` 4 or 5.** Label: exists as opt-in value; default 3.
- Mechanism: earlier first ECL of each title call at the cost of more ECL + Signal pairs.
- Location: [host/sendprep.rs:79-115](../../crates/jaxe-gpu/src/host/sendprep.rs#L79).
- Expected effect: unclear sign; relevant when the card idles during preparation. Confidence: low.
- Quality impact: none. Risk: more kernel submissions. Effort: S.
- Smallest test: T0 with `--variable JAXE_SEND_AS_PREPARED_PARTS` (3 vs 4), reading the send-as-prepared report line and the three must-be-zero counters (`order_violations`, `fence_before_last_group`, `sent_with_unsent_dependency`).

**C11. Narrow `RELEASING` and stop holding a queue's `held` lock across a whole submission.** Label: new.
- Mechanism: take one held item under the lock, release the lock, submit, re-take; use a `VecDeque` instead of `Vec::remove(0)`.
- Location: [queue.rs:271-302](../../crates/jaxe-gpu/src/queue.rs#L271), [queue.rs:769-923](../../crates/jaxe-gpu/src/queue.rs#L769).
- Expected effect: present no longer waits behind a helper's release pass. Confidence: low until the per-releaser wait line is read.
- Quality impact: none. Risk: medium (ordering of held submissions per queue must stay FIFO). Effort: M.
- Smallest test: trace run: "landed lists ... waiting for the release lock" per releaser; only if the Present share is material, T0 on the change.

**C12. Replace the `Latch` contention fallback's 500 us sleeps.** Label: new.
- Mechanism: spin, then yield or wait on the address, instead of sleeping in 0.5 ms steps (longer if the OS timer is coarse).
- Location: [readers.rs:148-166](../../crates/jaxe-gpu/src/readers.rs#L148).
- Expected effect: none unless collisions occur; then it removes sub-millisecond to multi-millisecond stalls on a recording thread. Confidence: low.
- Quality impact: none. Risk: low. Effort: S.
- Smallest test: add a contended-acquire counter in a bench build and read it over a lap; act only if non-zero.

**C13. Remove per-submission heap allocations.** Label: new (same family as the existing thread-local scratch work).
- Mechanism: thread-local or arena storage for `sendprep::plan`, the `LINE` snapshot clones, `flights()`, `finish_uploads`, the per-copy boxed refresh jobs.
- Location: [host/sendprep.rs:335-394](../../crates/jaxe-gpu/src/host/sendprep.rs#L335), [host.rs:12720-12750](../../crates/jaxe-gpu/src/host.rs#L12720), [host.rs:585-605](../../crates/jaxe-gpu/src/host.rs#L585), [host.rs:17406-17424](../../crates/jaxe-gpu/src/host.rs#L17406).
- Expected effect: small; mimalloc already keeps these cheap. Shortening the `LINE` lock hold (clones under it) is the more useful part. Confidence: low.
- Quality impact: none. Risk: low. Effort: S-M.
- Smallest test: `stages_us` for "plan"/"blocked"/"flush" in a trace run before and after; T0 only if those stages are material.

**C14. Event-driven wake instead of the 100 us value poller.** Label: new.
- Mechanism: wake the watcher from the relay's landing of the bottom-of-pipe write rather than polling.
- Location: [queue.rs:331-361](../../crates/jaxe-gpu/src/queue.rs#L331).
- Expected effect: frees part of a core on small CPUs while a queue stands at a value. Confidence: low.
- Quality impact: none. Risk: a missed wake would stall a queue (needs a timeout backstop). Effort: M.
- Smallest test: trace how long the poller is active per frame; T0 on a 6-core CPU only if it is active for a meaningful share.

**C15. Upload queue placement (`JAXE_DIRECT_UPLOADS=1`).** Label: exists as opt-in switch, default off; owned by the streaming notes.
- Mechanism: removes the copy queue and with it `behind_copies`/`copies_behind_queues` Signal + Wait pairs on this path.
- Location: [host.rs:3254-3262](../../crates/jaxe-gpu/src/host.rs#L3254), [host.rs:9848-9866](../../crates/jaxe-gpu/src/host.rs#L9848), [host.rs:10251-10286](../../crates/jaxe-gpu/src/host.rs#L10251).
- Expected effect: fewer cross-queue waits during upload bursts; uploads then compete with rendering on one queue. Confidence: low. Quality impact: none. Risk: medium (ordering on RDNA cards; the code notes a debug-layer error and card stops in this area). Effort: S (test).
- Smallest test: T0 with `--variable JAXE_DIRECT_UPLOADS` on first-visit (cold) and repeat-visit (warm) drives separately, with late-texture counts.

## Excluded: quality trade-off

These would shorten frames by lowering or risking the picture and are out of bounds under the quality floor.

- Dropping or deferring draws, dispatches or whole lists when the submit line or the card is behind (the path has drop counters such as `lost_draw`; using them as a throttle would remove geometry or effects).
- Skipping the stale-range settle and accepting the title's bytes "a submission late" ([host.rs:7806-7813](../../crates/jaxe-gpu/src/host.rs#L7806)): one-frame-stale constants or geometry inputs, visible as flicker or pop.
- Refreshing unwatched buffers less than every frame: tried by the project and rejected because "streamed geometry then drew from stale buffers" ([draw.rs:5341-5347](../../crates/jaxe-gpu/src/draw.rs#L5341)).
- `JAXE_PIECES_COPY_UNORDERED=1` (copies not ordered behind the queues): a list may read texture pieces before their bytes arrive.
- Skipping or delaying copy-backs of shader writes to title memory (the title reads culling and exposure-style results back; late values change visibility or exposure).
- Lowering shading rate (the `RSSetShadingRate` path), render scale (`JAXE_UPSCALER_SCALE`) or ray-tracing work to relieve the queue; and replacing a tail fix with a lower frame cap.
- Running with `JAXE_ONE_QUEUE=1` or `JAXE_ASYNC_COMPUTE=0` is not a quality change, but neither is a tail fix: the project's own figure favours the compute queue, so they are listed here only as not recommended.

## Candidates

Ranked by expected effect on p99/p99.9 and hitch counts, weighted by confidence. Every row is an unverified hypothesis; "first check" is the cheapest observation that can drop the row before any A/B run.

| Rank | ID | Change | Prior-art label | Expected tail effect (confidence) | Quality | Risk | Effort | First check |
|---|---|---|---|---|---|---|---|---|
| 1 | C1 | No forced full settle for the periodic sweep, or move it to a free moment | new (extends the default 60 s relaxation) | Fewer 50 ms+ intervals, lower p99.9/max in card-limited play (medium / size unknown) | none | memory growth; L variant risks device removal | S-L | Do long frames recur at the sweep period in a 5 min trace? |
| 2 | C2 | Raise the threads others join on (relay, noted, wide, lander) | opt-in exists: `JAXE_HELPER_PRIORITY` unset, `JAXE_RECORD_PRIORITY` off; relay/noted-only level is new | Lower p99/p99.9 on 6-8 core CPUs (medium-low; CPU-specific) | none | starvation of title, audio, streaming threads | S-M | Noted join ms, wide wait ms, settle ms per reason |
| 3 | C3 | Partial wait instead of full settle for stale refreshes; adaptive 512-run cap | new | Shorter stalls in streaming-heavy frames (low-medium) | none if ordering holds | title-memory consistency | M | Stale share of settle ms per frame |
| 4 | C4 | Combine queued title submissions when the submit worker is behind | new (merge exists, bypassed under submit-ahead) | Shorter present drain in backlog frames (low-medium) | none | cross-queue and value-wait ordering | M-L | Submit-ahead max calls waiting, runs >8 ms late |
| 5 | C5 | Pre-warm and adaptively refill the host list pool | new (extends default `JAXE_POOL_REFILL`) | Removes list creation from heavy frames (medium if misses persist) | none | low | S | Host lists made per frame after warm-up |
| 6 | C8 | Noted-list worker count, submission-aware order, per-worker chunk cache | `JAXE_NOTED_THREADS` exists (default half the processors, 2-8); rest new | Steadier `ExecuteCommandLists` joins (low-medium) | none | low | S-M | "ms in submissions until all were made" |
| 7 | C6 | `JAXE_BATCH_SIGNALS=1` | opt-in exists, default off ("while measured") | Unclear sign (low) | none | less queue overlap | S | ECL calls per frame, value-wait ms |
| 8 | C9 | Deeper retire queue (no synchronous release on the relay) | new (async release already default) | Fewer landing delays in bursts (low) | none | low | S | `sync_fallback` count |
| 9 | C7 | `JAXE_SKIP_EMPTY_LISTS=1` on RDNA 2/3 | opt-in exists; default on for RDNA 4 only | Small (low-medium) | none | fence advance with all lists omitted | S | Empty lists skipped per frame; device tests |
| 10 | C11 | Narrow `RELEASING`; do not hold `held` across a submission | new | Present not blocked by a helper's release pass (low) | none | held-order regressions | M | Release-lock wait per releaser |
| 11 | C10 | `JAXE_SEND_AS_PREPARED_PARTS` 4-5 | opt-in value exists; default 3 | Unclear sign (low) | none | more kernel submissions | S | Send-as-prepared report line |
| 12 | C15 | `JAXE_DIRECT_UPLOADS=1` (streaming notes own it) | opt-in exists, default off | Fewer cross-queue waits in upload bursts (low) | none | ordering on RDNA | S | Copy waits per frame (`COPY_WAITS`) |
| 13 | C12 | `Latch` fallback without 500 us sleeps | new | Only if collisions occur (low) | none | low | S | Contended-acquire counter |
| 14 | C14 | Event-driven value watcher instead of 100 us polling | new | Frees CPU on small CPUs (low) | none | missed wake | M | Poller active time per frame |
| 15 | C13 | Thread-local/arena storage for per-submission vectors | new | Small (low) | none | low | S-M | `stages_us` plan/blocked/flush |
