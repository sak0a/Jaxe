# Frame-time tail risks in Jaxe's descriptor management, resource state/barrier tracking and root signature handling (static code audit)

Scope and method. Read-only audit of `crates/jaxe-gpu/src` at fork HEAD `ea616ed` (descriptor.rs, descriptor/host.rs, descriptor/slots.rs, descriptor/stage.rs, tablefill.rs, tableslots.rs, slotfree.rs, barriers.rs, resource.rs, root.rs, rootsize.rs, signature.rs, sampler.rs, readers.rs, perf_flags.rs, stream_work.rs, plus the call sites in draw.rs, host.rs and list.rs that these paths need), the docs under `docs/` and `release/`, `git log`, and the upstream clone (13 commits ahead). Nothing was built or run: the container has no GPU and no game. **Every performance statement below is a hypothesis.** Numbers are quoted only where a file, doc or commit states them, and are attributed to that source. File references are repository-relative and are `file:line` at `ea616ed`.

Legend for prior-art labels: **new** / **already default** / **opt-in switch** (name, default) / **tried and rejected** (cited).

---

## 1. How many descriptor writes/copies happen per draw and per frame, and by which API? Is there a staging heap copied into a shader-visible heap, and can tables be reused or written once instead?

### Takeaway

There is no per-draw `CopyDescriptors*` and no staging-heap-to-visible-heap copy. A title table reaches the shader as a list of slot numbers (one 32-bit word per slot) written to scratch memory, and the translated shaders index one large shader-visible heap. Host views are created in place (`CreateShaderResourceView` and friends) once per record and reused; a hit is lock-free. Transient table lists are rebuilt per fill but carry unchanged entries from the previous fill. The remaining per-frame cost is concentrated in misses (new or changed views), in global invalidation (`MOVED`), in the title's own `CopyDescriptorsSimple` rewrites, and in periodic maintenance; exact per-frame counts exist only as diagnostics-build counters.

### Cited Findings

- **Title heaps are plain memory; a slot holds a record.** A title view slot is 32 bytes with `[VIEW_TAG, index, generation, carried[5]]`; samplers 16 bytes (`descriptor.rs:1311-1332`, `write_words`). The title's device calls (`create_cbv` `descriptor.rs:1755`, `create_srv` `:1764`, `create_uav` `:1775`, `create_placed_srv` `:1790`, `create_placed_uav` `:1880`, `create_sampler` `:1923`, `create_sampler_x` `:1930`) write a record and then mirror it (`record()` `descriptor.rs:1291-1295`).
- **One fixed shader-visible host heap per title view heap.** `PORTABLE_VIEWS = 1_000_000` slots (`descriptor/host.rs:361`), or `UNCAPPED_VIEWS = 1 << 21` with `JAXE_VIEW_HEAP=uncapped` (`:368`); inside it `SINGLES = 1 << 17` dynamic slots (`:433`) and `STAGED = 1 << 18` staged-view slots (`:437`). Created lazily at the first draw that needs it (`Heap::host`, `descriptor.rs:86-107`; the comment gives the reason: "a host view heap the size of the title's costs over 100 MB of commit").
- **`CopyDescriptorsSimple` is used only to null-fill the host heap once** (`fill_null`, `descriptor/host.rs:727-759`). No `CopyDescriptors` call exists in the crate (grep). In-place creates are in `make()` (`descriptor/host.rs:3742`: CBV `:3761`, SRV `:3810`, UAV `:3877`, samplers `:3895/:3901`).
- **Tables are passed as slot-word lists, not descriptor copies.** `Built` (`draw.rs:1483-1530`) holds "a word per slot"; `SetGraphicsRootDescriptorTable`/`SetComputeRootDescriptorTable` are sent through `Sent::set` (`draw.rs:2987-3025`) and only when the handle differs from what the host list already has.
- **Table description.** A transient table is described by the title's fill hook (`tablefill::filled` `tablefill.rs:76-99`, thread-local note taken at the bind, `noted` `:104-110`); persistent tables of the title's global blocks are read once from the title's table objects (`persistent` `tablefill.rs:237-295`). A draw that reads a table nothing described is dropped (`tablefill.rs:24-27`).
- **Reuse that already exists.**
  - Staged views: a record's host view is made once and found again lock-free (`quick` `descriptor/stage.rs:1240`, `kept_answering` `:1620`, `take_kept` `:1650`); let go after `IDLE_FRAMES = 4` unused frames (`:143`).
  - Carry between fills: a transient list is built from the list of the previous fill at the same root slot; an entry whose 32-byte record is unchanged keeps its word (`draw.rs:1470-1479`, `:7696-7739`, `:7768-7800`; counters `Carries/Carried/CarriesInPlace` `tablefill.rs:365-372`).
  - Standing lists: a bind that finds its list standing does no work (`Found`/`Skipped`, `tablefill.rs:347-351`; condition `draw.rs:7686-7689`).
  - Root arguments are compared before they are sent (`Sent`, `draw.rs:2935-3055`; counters `RootTablesSame`, `RootViewsSame`, `RootConstantsSame`). The comment notes vkd3d-proton does not compare them itself.
  - `SetDescriptorHeaps` and `Set*RootSignature` only when changed (`draw.rs:4396-4432`).
- **The title's own descriptor copies are mirrored slot by slot.** `copy_simple` (`descriptor.rs:1937-1975`) copies the records, then calls `mirror(dst + i*step, By::Write)` for every copied slot (`:1967-1969`), then `tablefill::written` (`:1971-1973`). These are "the only writes into the title's persistent tables" (`descriptor.rs:1970`, `tablefill.rs:19-22`).
- **A write-path mirror always takes the heap lock.** The lock-free early return in `make_from` exists only for draws (`for_draw && !again`, `descriptor/host.rs:1999-2009`); every `By::Write` and `By::Drain` making locks `self.made` (`:2011`) even when the slot is already made from the same record.
- **Measured numbers that exist in the repository (all the project's own, none reproduced here).**
  - Commit `67f9bec` message (author's run): "None of 88 million binds of a full lap met a rewrite".
  - `slotfree.rs:68-69` (code comment): "The pool holds 327,680; a driven run frees up to some 2,800 a frame."
  - `docs/vodka-077.md` (project's measurement, RX 9070 XT): 477,793 guarded root binds needed 1,055 scratch allocations across two launches.
  - `docs/rendering-cache-ab.md:38` (one untrimmed A/B observation, RX 9070 XT, 21 Dec 2026): "B recorded 1,741,087 narrowed barriers and 902 persistent table reuses over the session."
  - `draw.rs:1231` `Scratch` comment (project's profile note): heap allocation was 6% of the recording threads' samples before bind temporaries were kept.

### Inferences

- The design is already "write once, reuse": the per-draw steady-state cost is building a word list, not creating descriptors. Tail cost should therefore come from **miss bursts** (streaming, camera cuts, settings changes), **global invalidation**, and **periodic maintenance**, not from the average bind. (Hypothesis; not measured.)
- The per-slot `mirror` in `copy_simple` is the one place where the title's per-frame global-table rewrite pays a heap-wide lock per descriptor even when nothing changed. If the title rewrites its two per-frame global tables with mostly identical records (commit `67f9bec` says it "keeps a global table for each half of the frame and writes it before the draws that read it"), most of those lock round-trips are avoidable. (Hypothesis.)

### Gaps

- No per-frame counts of binds, list builds, carries, view makes, or `copy_simple` slots are available from static reading. The diagnostics build has them (`drawstat` in `descriptor/host.rs:796+`; `tablefill::N`; stage counters `descriptor/stage.rs:2659`), but no log was available.
- The split of binds between the staged path (lock-free hit) and the title-slot mirror path (`make_from`) is not known statically.
- How many records a typical `copy_simple` call copies, and how many are unchanged, is unknown.

---

## 2. When are descriptor heaps switched or grown, and what happens when a heap or the draw-record pool runs out mid-frame? Is there a stall, flush or reallocation?

### Takeaway

Host heaps are never grown or swapped: one fixed-size heap per title heap, bound once per list state. Exhaustion never stalls, flushes or reallocates; it **drops** the view or draw and logs once. The record-pool guard likewise gives the worker a private destination instead of waiting. So exhaustion is a picture risk (missing textures), not a hitch risk. The hitch risks in this area are the one-time lazy heap creation and the bursts when many slots are returned at once.

### Cited Findings

- **No heap switching.** `SetDescriptorHeaps` is sent only when `self.host_heaps != self.heaps` (`draw.rs:4396-4419`). The heap size is fixed at creation (`HostHeap::new`, `descriptor/host.rs:459-662`); all hosts get `PORTABLE_VIEWS` "because replacement shaders have slot numbers built in" (`probe_view_limit`, `descriptor/host.rs:383`).
- **Dynamic-slot exhaustion: refuse and drop.** `HostHeap::dynamic` returns `None` and warns once: "dynamic descriptor slots: no free run, what asked for it is not made" (`descriptor/host.rs:1153-1190`). No wait, no flush.
- **Staged-region exhaustion: fall back to single dynamic slots**, warned once ("staged views: the staged region is full; views are made at single slots of their lists", `Mine::slot`, `descriptor/stage.rs:2295+`).
- **Slot allocator.** Next-fit two-level bitmap under the heap's `next` mutex (`descriptor/slots.rs`, `descriptor/host.rs:57`); with `JAXE_DESCRIPTOR_RANGES` (default on, `stream_work.rs`, `docs/stream-work.md`) requests up to 32 slots come from 32 independently locked lanes of 64-slot ranges (`worker_ranges`, `descriptor/host.rs:4395-4410`).
- **Draw-record pool.** `docs/record-pool.md`: Jaxe requests 40,000 48-byte records by default (`apps/jaxe/src/heap_events/records.rs:12`); when a worker loses the race for the last record the guard gives it its own 48-byte destination and "the affected draw can temporarily lack textures until the set is rebuilt". `JAXE_RECORD_POOL=20000|30000|0`. The file contains no sleep or wait (grep: 0).
- **Freed title slots are held back, then returned in bulk.** `slotfree::defer` queues each `desc_view_pool_free` (`slotfree.rs:198-240`); slots return after `FRAMES = 3` frames and once submissions started by then finished (`:64-66`, `take_ready` `:108-145`); more than `LIMIT = 65_536` waiting pushes the oldest early, except on AMD where early pushing is disabled (`allow_early = !host_is_amd_vendor()`, `:225-230`, `:259-264`).
- **Each returned slot is processed singly.** `finish_send` loops `view_slot_returning(slot); push(slot)` (`slotfree.rs:299-304`); on AMD `view_slot_returning` always calls `host.mirror_by(index, handle, By::Drain)` (`descriptor.rs:285-297`), i.e. one heap-wide `made` lock per slot. It runs on the submitting thread before every submission (`host.rs:13447`) and on the title thread inside its free call (`slotfree.rs:237-239`). The bench build already times it: `slots_us` in the "slow submission begin" line, logged when the begin section takes >= 5 ms (`host.rs:13523-13539`).
- **One-time creation cost.** `HostHeap::new` creates the 1M-slot heap, null-fills it with `CopyDescriptorsSimple` in 65,536-slot blocks, and allocates per-slot bookkeeping including a `Vec<Mutex<Option<ID3D12Resource>>>` for every slot (`descriptor/host.rs:43-57`, `:651-662`, `:727-759`), at the first draw that uses the heap (`descriptor.rs:86-107`).
- **Bounded growth.** Ownerless view entries are capped by `JAXE_OWNERLESS_VIEWS` (default `1 << 20`, `descriptor.rs:933`); the comment records the project's earlier observation without a cap: "they took 16.7 GB after 70 minutes and the frame time doubled".

### Inferences

- Because exhaustion drops instead of waiting, heap sizing does not itself create frame-time tails. It does create a quality exposure the quality floor cares about (dropped views/draws); the diagnostics counters `drawstat::free_left`/`FEWEST_FREE` are the way to confirm headroom on long sessions. (Inference.)
- Slot returns arrive in clumps (three frames after a clump of frees). A level/area change or a settings change ("the title releases every render-size target at a change of its settings", `descriptor.rs:282-284`) could put thousands of per-slot lock round-trips, null-view creates and resource releases into one submission's begin section. (Hypothesis; `slots_us` would show it.)
- On AMD the hold-back queue has no upper bound in effect (no early push), so the worst case clump is limited only by the title's pool (327,680 per the code comment).

### Gaps

- Whether dynamic or staged exhaustion ever occurs in normal play on the target cards (no logs).
- Size and frequency of slot-return clumps in real play; the `slots_us` values of bench runs were not available.
- Cost of the one-time heap creation (the code logs it at debug level; no log available).

---

## 3. How are console resource states turned into host barriers: per-call or batched, redundant transitions removed, split begin/end barriers, legacy vs Enhanced Barriers? Where is the tracking lock and who contends for it?

### Takeaway

Title barriers are translated call by call into one host Enhanced-Barriers `Barrier` call each. Buffer barriers become **global** barriers; texture barriers map to the host texture; the title's legacy texture transitions are converted to Enhanced texture barriers. A family of dedup passes exists and is default-on in the engine, but the launcher turns the whole family off on RX 6000/7000 (`JAXE_BARRIER_DEDUP=0`) after device-removed crashes, so those cards send the title's barriers almost as given. Title `SYNC_NONE` on texture barriers is widened to `SYNC_ALL`. State tracking has **no global lock**: it is a per-host-list entry log applied to per-texture layout state at submission, so CPU contention is low; the tail exposure of barriers is GPU-side (full-pipeline syncs) plus some O(n^2) CPU work inside barrier-heavy lists.

### Cited Findings

- **One host call per title call.** `title_groups` (`barriers.rs:2095-2232`) parses the title's groups into a thread-local `Read` (no allocation for the main vectors, `:2097-2100`), post-processes, and calls `record` once (`:2200-2208`; `record` `:1706`). Caps: `MOST_GROUPS = 256`, `MOST_RECORDS = 1024` (`:170-171`).
- **Buffers become global barriers**; entries with `SyncBefore` or `SyncAfter` NONE are dropped (`Read::take`, `barriers.rs:1464-1473`); unknown values become a `FULL` global barrier (`:1465-1468`).
- **Texture entries** name the host texture through `crate::resource::host_side` (`barriers.rs:1349-1358`), which takes the texture's own `made` mutex and **creates the host texture on first use** on the calling thread (`hosted_for`, `resource.rs:1578-1653`).
- **Title `SYNC_NONE` is replaced by `SYNC_ALL` on texture barriers** (`barriers.rs:1399-1421`). The comment gives the reason: the host sends several title lists in one `ExecuteCommandLists` call, so the title's "not accessed before/after in this scope" is false there (D3D12 debug error 1417, "hundreds of thousands a session"). Opt-out `JAXE_BARRIERS_TITLE_SYNC_NONE=1` (default off, `barriers.rs:3892-3903`).
- **No-op texture restates** (same layout both sides, no discard) are not sent as texture barriers; their sync/access go out as a global barrier or are dropped (`barriers.rs:1422-1443`). This requires `barrier_dedup()` (`noop_tex_drop`, `barriers.rs:3908-3927`). With `JAXE_BARRIER_ORDER_FIX` off (the default, `:3940-3955`) the already-widened sync is passed on, so such an entry becomes a `SYNC_ALL`/`ACCESS_COMMON` global barrier (`take_noop_texture`, `:1160-1195`); the switch's own doc says turning it on avoids "spurious `SYNC_ALL` / `ACCESS_COMMON` global flushes" (`:3929-3939`).
- **Dedup family** (`perf_flags.rs:40-145`), all gated on `JAXE_BARRIER_DEDUP`: within-call global coalescing (`coalesce_globals` `barriers.rs:935`), sync narrowing (`narrow_sync` `:1049`), chain collapse, within-call texture dedup (`coalesce_textures` `:1215`), cross-call texture dedup (`cross_dedup_textures` `:1775`), range dedup (`range_dedup_textures` `:1821`).
- **The launcher turns the family off on RDNA2/RDNA3/RDNA3.5.** `release/jaxe.ps1:1744-1746`: "RX 6000 / 7000: every barrier sent as the game asks (the merging of duplicate global barriers was taken back to off by the fork it came from, for "device removed" 0x887A0005 crashes); RX 9000 keeps it." A related in-code note: dropping a narrower barrier after a whole-texture one was removed because "a device removal was observed with that rule" (`barriers.rs:1208-1211`).
- **`JAXE_BARRIER_ORDER_FIX=1` is set only by the Radeon lighting profile** (`release/jaxe.ps1:902`, `Set-RadeonLighting`; `release/AMD-lighting.md:57`).
- **Producer-scope narrowing** (`JAXE_STAGE_BARRIERS`, default on): `producer_scope` narrows a shading producer scope to draw or compute given known history (`barriers.rs:1972-2004+`, called `:2197-2199`); counter `stage_narrowed` (`work.rs:344,387`); described in `docs/frame-work.md` and `docs/shader-cache-and-frame-analysis.md:9`.
- **Barrier-only list folding** (`JAXE_BARRIER_BATCHES` default on in the stream-work group; `JAXE_FOLD_BARRIER_LISTS=1` for full folding, `0` off; `docs/stream-work.md`, `docs/rdna4-rendering.md`): `HostList::note_barriers` captures a `Batch` per title barrier call while the list has no other GPU work (`host.rs:14900-14920`); `should_fold_barriers` excludes calls with depth twins or alias-pool zeroing (`barriers.rs:3990-3992`).
- **No host split barriers.** A title legacy split barrier's BEGIN_ONLY half is dropped and its second half transitions (`list.rs:1421-1426`); no `SYNC_SPLIT` use exists in the crate (grep).
- **Legacy vs Enhanced.** Title textures are "driven by enhanced barriers alone" (`title_transition`, `barriers.rs:2234-2240`; `list.rs:1406-1437`). The layer's own textures keep legacy states and `ResourceBarrier` (104 call sites in the crate, 37 in `host.rs`, 12 in `rt.rs`). Upstream commit `34e0790` adds a fully legacy path (`barriers/legacy.rs`) for Polaris only; it does not change the path on RX 6000/7000/9000.
- **Where the tracking state lives.**
  - Per host list: `HostList::stated` pushes `(texture, range, layout)` to the list's `entries` and marks the texture in the list's `named` map; two mutex acquisitions per texture entry, both list-local (`host.rs:15237-15256`).
  - Per texture: `HostTexture::layouts: Mutex<Layouts>` (`resource.rs:1145`), read by `layout_of` (`:2041-2053`) and written by `HostTexture::stated` (`:2057-2089`) from `HostList::layouts_submitted` (`host.rs:15261-15270`), which the comment says runs "under the submission lock" (`resource.rs:1139-1144`).
  - Cross-call dedup asks `list.layout_of_now(copy, sub)` (`barriers.rs:1787`), which locks the texture's layouts, then the list's entries, and **scans every entry of the list** filtering by texture pointer (`host.rs:15290-15302`).
- **Per-call allocations on the barrier path.** `vec![false; n]` in `cross_dedup_textures` and `range_dedup_textures` (`barriers.rs:1780`, `:1827`); `Batch::new(globals, textures)` clones both slices per captured call (`host.rs:14916-14919`).
- **Measurement aid that exists.** `JAXE_EXP_NO_GLOBAL=1|2` drops the title's global barriers "experiment switch only (wrong results), measures what the title's global barriers cost" (`barriers.rs:2185-2196`).
- **External reference (spec text, not a measurement).** The DirectX Enhanced Barriers spec says a `SYNC_NONE` `SyncBefore` "implies that the corresponding subresources are not accessed before the barrier in the same `ExecuteCommandLists` scope", that global barriers "control cache flush and synchronization for all indicated resource access types in a single command queue", and that "unnecessary cache flushes and cache invalidation can be costly" (https://microsoft.github.io/DirectX-Specs/d3d/D3D12EnhancedBarriers.html). This matches the reason the code gives for widening and supports treating avoidable `SYNC_ALL` global barriers as a GPU-side cost.

### Inferences

- CPU-side, barrier tracking is not a contended serial section: the locks are per list and per texture, and recording threads own their lists. The submitting thread touches texture layouts only in `layouts_submitted`. (Inference from the lock placement.)
- GPU-side, RX 6000/7000 pay for every distinct title global barrier (only exact duplicates inside one call are dropped, `Read::keep`, `barriers.rs:1456-1461`) and for every no-op restate as a host texture barrier (with `SYNC_ALL` where the title gave `SYNC_NONE`), because the whole dedup family is off there. How much that costs in frame-time tails is unknown; the project's own crash history makes this a stability-first area. (Hypothesis.)
- On RX 9000, the default (`ORDER_FIX` off) turns title no-op restates that carried `SYNC_NONE` into full global flushes; the project already documents this as a defect that the opt-in fixes. (Inference from `barriers.rs:1160-1195`, `:3929-3939`.)
- `layout_of_now` is linear in the number of barrier entries already recorded in the list, per subresource asked, so a list with many texture barriers pays quadratic CPU in cross-call dedup. It only runs where dedup is on (RX 9000). (Inference.)

### Gaps

- No count of global barriers, `SYNC_ALL` barriers or no-op restates per frame (diagnostics `stats::*` and `work::BARRIERS` exist; no log available).
- No evidence which dedup sub-pass caused the device removals on RDNA2/3; the launcher comment names "merging of duplicate global barriers" only.
- AMD driver cost of a `SYNC_ALL` global barrier versus a narrowed one is not documented in any source read; it cannot be estimated statically.
- `JAXE_FSR_BATCH_BARRIERS`, `JAXE_RT_BUILD_BARRIERS`, `JAXE_WINDOW_BARRIER`, `JAXE_CABLE_BARRIER` and the layer's own `Wait` barriers (`barriers.rs:1599-1702`) were not audited in detail (owned by the upscaling, ray-tracing and lighting agents).

---

## 4. Which global tables are rewritten under a gate ("light gate between noted draws and global table rewrites", commits cb489ba, 964d80a) and what serial sections remain?

### Takeaway

**The gate no longer exists at HEAD.** Commit `cb489ba` added it; commit `67f9bec` (same day, later) removed it entirely after the author found no bind meeting a rewrite. The "global tables" are the title's persistent descriptor tables of its global blocks, rewritten through `CopyDescriptorsSimple`; today a rewrite only bumps a lock-free per-table write counter. Commit `964d80a` is about returning view slots, not the gate. What remains serial are a heap-wide lock held across view creation, the global `VIEWS` registry lock, the staged-view order/range locks, a global "moved" epoch, and two submit-thread maintenance passes.

### Cited Findings

- **History.** `cb489ba` "perf(gpu): a light gate between noted draws and global table rewrites" added `readers::Gate` (author's numbers: 60.9 and 61.2 fps against 56.4 and 56.0, "busy stretch at native 1080p"). `67f9bec` "perf(gpu): written-down list calls by default, without a gate" removed it: "The title keeps a global table for each half of the frame and writes it before the draws that read it are written down. None of 88 million binds of a full lap met a rewrite, so nothing has to wait." (author's run: "66.5 fps", full route, native 1080p). Current `readers.rs` has only `Table`, `Tally`, `Latch`. `964d80a` "avoid redundant descriptor work when returning view slots": "End registry holds once before pool reuse. Skip the retained-resource probe on AMD and reuse the published heap lookup."
- **What a rewrite does now.** `copy_simple` -> per-slot `mirror` -> `tablefill::written(dst, len)` increments `writes[table]` atomically (`tablefill.rs:305-325`); a list built from a persistent table stands only while `built.writes == writes` (`draw.rs:7689`).
- **Serial sections that remain on these paths** (lock, where, who takes it):
  1. **Heap-wide `made` mutex** (`descriptor/host.rs:43`, taken `:2011`), "held by every making from the read of the record to the end of its judgement" (`:1957-1971`). Under it: `read_record`, `view_at` (which may take `VIEWS`), on AMD `slotfree::waits` (global `WAITING` mutex, `descriptor/host.rs:2032-2037`, `slotfree.rs:173-187`), texture-registry holds, and the D3D12 create itself. Takers: title threads at every view write and every copied slot; replay workers at draw-side misses; the submitting thread (`make_waiting` `host.rs:13443`, drains, `slotfree::send` `:13447`); texture events through `apart()` (`descriptor/host.rs:1384`). The diagnostics build times draw-side waits on it (`LOCK_WAITS`/`LOCK_T`, `descriptor/host.rs:2014-2027`).
  2. **Global `VIEWS` mutex** (`descriptor.rs:616`): `words_for` for object SRVs/UAVs/samplers with a `BTreeMap<View, u32>` lookup/insert and a `View` clone (`:1018-1072`); `view_at` for kind-0 records (`:1618-1624`), including on the **draw fast path** (`descriptor/host.rs:2005`); `forget(resource)` holds it while walking the resource's views and calling `stage::forgot` (`descriptor.rs:1577+`). Constant and placed views avoid it through inline records and the lock-free `SHAPE_INDEX` (`descriptor.rs:677`, `:742`).
  3. **Staged-view locks** (`descriptor/stage.rs`): `ORDER` (`:453`, taken by `Live::begin` `:573`, `end` `:590`, `end_batch` `:609`, `retire` `:521`), `RANGED`/`RANGED_ENTRIES`/`RANGED_PLACED` (`:1081`, `:1083`, `:1184`; taken on every miss and in `changed`), `NAMED` (`:1098`), `CHANGES` (`:635`), `OPEN_SETS` (`:333`), 64 `SHARED` shards (`:1178`; one shard lock on every bind of a placed-by-words record, `take_placed`), `MINES` (`:2175`). `changed(start,end)` takes several of these in sequence (`:643-760`).
  4. **Global `MOVED` epoch** (`descriptor/stage.rs:767-776`): bumped whenever any staged key changes (`:672`, `:692`, `:714`, `:748`, `:1644`, `:1709`, `:1727`, `:2420`, others). Every standing list whose `counts.moved` differs is walked entry by entry again at its next bind (`draw.rs:7908-7940`, counter `Retaken`), and null-owned entries are not carried into the next fill (`draw.rs:7706`, `:7777`).
  5. **Record seqlock stripes** (`descriptor.rs:1355-1400`): 4,096 stripes of 8 slots; a reader that meets a write retries, spins `DEFAULT_READ_SPINS = 32` times, then **sleeps 1 ms** (`:1406`, `:1431-1463`). Timer resolution is 1 ms (`timeBeginPeriod(1)`, `crates/jaxe-hle/src/runtime.rs:300`; `JAXE_TIMER_RES_US` is an opt-in for 0.5 to 1 ms, `:264-272`). `docs/cpu.md:196-201` records the earlier widening to 4,096 stripes.
  6. **Submit-thread maintenance before a submission** (`host.rs:13408-13447`): `sweep()` -> `stage::sweep()` (`host.rs:1341-1344`), `reclaim_pool_views()`, `make_waiting()`, `slotfree::send()`.
  7. **Slot allocator**: heap `next` mutex (`descriptor/host.rs:57`), 32 lane mutexes with `JAXE_DESCRIPTOR_RANGES`; `release_dynamic` takes `SHADER_HEAPS.read()` plus the allocator lock per range (`descriptor.rs:376-384`, called per range from `tables_done`, `draw.rs:1396-1398`).
- **A stripe write guard is held across a global mutex on AMD.** `writing()` documents "Holds no lock; nothing is to be waited for while a guard is held" (`descriptor.rs:1391-1394`). `slotfree::defer` takes the guard and, when `host_is_amd_vendor()`, locks the global `WAITING` set and inserts into a `HashSet` before clearing the record word and dropping the guard (`slotfree.rs:201-214`). The same `WAITING` mutex is held by `finish_send` while it removes every returned slot (`slotfree.rs:290-294`) and is taken by every AMD making that reads a no-view record (`descriptor/host.rs:2032-2037`).
- **`stage::sweep()`** runs every `SWEEP_FRAMES = 4` frames (`descriptor/stage.rs:144`, `:2389-2399`) and walks **every entry of every made page** of `TABLE` and `PLACED_TABLE` (pages of 4,096 entries, up to 1,024 pages each, `:920-946`), taking the range lock and the `ORDER` lock once per view let go (`:2433-2440`), then all 64 shards (`:2444-2472`). It runs only when the submission is not behind flights, or after a forced settle whose interval is 60 s with plentiful RAM (`host.rs:13417-13436`, `sweep_settle_ms` `host.rs:6855-6861`).
- **Outside this audit's scope but on the same path:** each title list's draw state is behind a `readers::Latch` whose contended wait spins 200 times and then sleeps 500 microseconds per look (`readers.rs:148-166`, `list.rs:119`).

### Inferences

- With the gate gone, the dominant serial sections for descriptor work are (1) and (2): one mutex per heap that covers D3D12 view creation, with the registry mutex nested inside it. They matter when many views are written or re-made in the same frame from several threads, which is what streaming bursts and area changes do. (Hypothesis.)
- (4) amplifies bursts: one changed key anywhere makes every recording thread redo its standing lists and lose carries during exactly the frames in which streaming is active. (Hypothesis; `Retaken` would show it.)
- (5) plus the AMD-only guard-across-mutex can turn a short contention on `WAITING` into a 1 ms sleep on a recording or submitting thread: the reader exhausts 32 spin hints in well under the time a blocked mutex acquisition takes. With thousands of frees per frame in the project's own driven run, there are many such windows. (Hypothesis; `READS_RETRIED` exists in diagnostics, there is no counter for sleeps.)
- (6): `stage::sweep` is O(table) on the submitting thread roughly every fourth frame, a candidate source of a periodic frame-time ripple whose size grows with the number of live view entries. (Hypothesis.)

### Gaps

- No contention data: `LOCK_WAITS`/`LOCK_T`, `READS_RETRIED`, `Retaken`, and submit-zone timings were not available.
- The number of made pages in `TABLE`/`PLACED_TABLE` during play (the size of the sweep) is unknown.
- Whether the title's streaming threads and the recording threads actually overlap in time on `VIEWS`/`made` was not established (needs a contention profile).
- `stage::changed` callers and their per-frame rate were not traced into the streaming code (owned by the streaming agent).

---

## 5. What allocation, hashing or locking happens on these paths per draw?

### Takeaway

On a hit, a bind costs atomic loads and no allocation. Per-draw locks and allocations appear on specific sub-paths: kind-0 title-slot mirrors (global `VIEWS` mutex plus a `View` clone), placed-by-words records (one of 64 shard mutexes plus a hash lookup), the per-thread `Mine` mutex, per-barrier-call scratch vectors, and per-range slot release. Root signatures, command signatures and samplers have no per-draw cost beyond a pointer compare; root views are sized from a thread-local with no lock.

### Cited Findings

- **Hit path, no lock:** `quick`/`kept_answering` (atomic key load plus `AtomicPtr`, `descriptor/stage.rs:1240`, `:1620`), `touch` writes `used` once per frame (`:1598`); title-slot fast path compares `made_fast` (`descriptor/host.rs:1999-2004`).
- **But the title-slot draw fast path still calls `view_at`** (`descriptor/host.rs:2005`), which for kind-0 records locks `VIEWS` and clones the `View` (`descriptor.rs:1618-1624`). The sampler path was already special-cased to avoid exactly this: `mirror_sampler` "avoids `view_at` (`VIEWS.lock()` + 108B `View::ConsoleSampler` clone)" (`descriptor/host.rs:1940-1955`).
- **Placed-by-words records:** `take_placed` locks `shard(key)` and does a `HashMap` lookup on every bind that is not answered by the thread's own `Mine` (`descriptor/stage.rs:1836+`, `:1176-1178`); `with_mine` locks the thread's `Arc<Mutex<Mine>>` on each call (`:2195`).
- **Miss path:** per-entry `kept` mutex, `view_at`, `make_kept` (`descriptor/stage.rs:1946`: slot from `Mine`, D3D12 create, `Arc::new(Kept)`), then a global range-index mutex and `ORDER` on retire (`:1700-1730`).
- **Heap lookups:** `shader_slot` reads a lock-free published copy of the heap list and does a linear `find` (`descriptor.rs:181-207`); `release_dynamic*` take the `SHADER_HEAPS` read lock (`descriptor.rs:348-384`).
- **Record reads:** seqlock stripe, lock-free unless a write is under way (`descriptor.rs:1431-1463`).
- **Table description:** thread-local note, no lock (`tablefill.rs:58-110`); persistent tables found by binary search in a `OnceLock` (`:222-231`); counters are thread-local and flushed every 256 additions (`:398-420`). An earlier commit, `b374187`, is titled "recording threads stop writing shared counts at every draw".
- **Root arguments:** `Sent` keeps the last value per root parameter and skips equal sets (`draw.rs:2951-3055`); constants up to 16 dwords are kept inline (`SmallWords`, `draw.rs:2931-2932`). Root view sizes come from a thread-local set by the title's setters (`rootsize.rs:81-86`, `bound` `:180-202`); the global mutexes in `rootsize.rs` are diagnostics-only (`:58-79`).
- **Root signatures:** created by passing the blob through and keeping a copy (`root.rs:172-191`); serialization goes to the host's `d3d12.dll` (`root.rs:89-137`). Nothing per draw. Command signatures likewise (`signature.rs:39-81`).
- **Samplers:** `sampler.rs` only converts descriptions (`console`, `:119-137`); sampler tables bind through `mirror_sampler`. No lock or allocation of its own.
- **Barrier calls:** thread-local `Read` reused; two `vec![false; n]` per call when dedup is on (`barriers.rs:1780`, `:1827`); two list-local mutex acquisitions per texture entry in `HostList::stated` (`host.rs:15244-15255`); a `Batch` with two cloned vectors per captured barrier-only call (`host.rs:14916-14919`).
- **Slot free on AMD:** global `WAITING` mutex plus `HashSet` insert and global `QUEUE` mutex per `desc_view_pool_free` (`slotfree.rs:201-236`); `take_ready` allocates a `Vec` per call (`:127`).
- **Diagnostics-only cost, not in release builds:** `tableslots::table` is only called under `#[cfg(feature = "diagnostics")]` (`apps/jaxe/src/heap_events.rs:1202-1203`, `:1232-1255`); `barriers.rs` `Marks`/`stats`; `rootsize` tallies; `uploadjournal::note` returns at once unless `JAXE_UPLOAD_JOURNAL` is set (`uploadjournal.rs:11-21`).
- **A documented switch with no consumer:** `perf_flags::fast_heap_tables()` (`JAXE_FAST_HEAP_TABLES`, `perf_flags.rs:36-39`, listed in `docs/runtime-switches.md:196`) is not called anywhere in the workspace (grep).

### Inferences

- The remaining per-draw global lock is `VIEWS` on kind-0 mirrors. The project already removed it for samplers and for placed/constant views, which suggests it showed up in their profiles; object SRV/UAV records are the unconverted remainder. (Inference.)
- The shard mutex on placed-by-words binds is uncontended most of the time (64 shards) but is still a lock and a hash per bind on that sub-path. (Inference.)

### Gaps

- Share of binds per frame that take each sub-path (kind-0 mirror, placed-by-words, per-frame set) is unknown without diagnostics output.
- `draw.rs` `HEAP_PICKS` (`draw.rs:2524`, the heap pass over buffer views shaders pick by index) and `planes.rs`, `regions.rs`, `heaps.rs`, `heaps/copies.rs`, `nullviews.rs`, `titleviews.rs`, `formatviews.rs`, `byteviews.rs`, `constcheck.rs` were only scanned for sleeps, waits and global locks (none of them sleeps on a non-test path; `heaps/copies.rs:662` is inside a test), not read line by line.

---

## Candidate details

All expected effects are hypotheses with the stated confidence. "Test" names the smallest matched test under `.agents/skills/jaxe-performance/references/protocol.md`: bench build (`cargo build --locked --release -p jaxe --features bench`), ABBA blocks (A1 B1 B2 A2, then A3 B3 B4 A4), `compare.py` on `present_us` (p50/p95/p99/p99.9, hitches at >= 50/100/500 ms), `--variable JAXE_X` when only one switch differs on the same binary, plus the separate visual review. Quality impact is stated against the Series X picture.

### C1. Keep the record stripe guard free of the `WAITING` mutex; back off before the 1 ms sleep
- **Mechanism.** In `slotfree::defer` do the `WAITING` insert *before* taking `writing(slot)`, so the guard covers only the one-word store (the insert must stay ahead of the word clear, because `make_from` treats "no view and in `WAITING`" as "keep what the slot shows", `descriptor/host.rs:2032-2037`). Independently, make `read_record` yield (`SwitchToThread`/`Sleep(0)`-class) for a bounded number of rounds after the spins and before `sleep(1 ms)`, or raise the default spin budget.
- **Location.** `slotfree.rs:201-214`; `descriptor.rs:1391-1394` (rule), `:1406` (`DEFAULT_READ_SPINS = 32`), `:1457-1462` (sleep); `crates/jaxe-hle/src/runtime.rs:300` (1 ms timer).
- **Expected tail effect.** Removes a class of >= 1 ms stalls of recording/replay/submitting threads that read a record in a stripe being freed. Confidence: medium that the window exists on AMD (static fact), low-medium on how often it is hit and on the size of the p99.9 effect.
- **Quality.** None (ordering of two bookkeeping steps; no rendering change).
- **Risk.** Low for the reorder (invariant stated above); low-medium for the back-off (a preempted low-priority writer still needs a CPU: the existing comment at `descriptor.rs:1455-1456` explains why a plain yield loop is not enough, so the 1 ms sleep must remain as the last resort).
- **Effort.** S.
- **Prior art.** Spin budget: **opt-in switch** `JAXE_READ_RECORD_SPINS` (default 32; doc comment suggests 2048). Guard-across-mutex: **new**. Stripe widening to 4,096: **already default** (`docs/cpu.md:196-201`).
- **Test.** First, no code change: ABBA with `--variable JAXE_READ_RECORD_SPINS` (unset vs 2048) on the warm drive; a diagnostics run to read `READS_RETRIED`. Then base vs patched engine ABBA. Refuted if p99/p99.9 and the 50 ms hitch rate do not move in both blocks.

### C2. Shorten or split the heap-wide `made` lock
- **Mechanism.** Three steps of increasing reach: (a) give write-path makings the same lock-free early return draws have when `made_fast[index]` already equals the record key, subject to the hold logic that the locked path applies; (b) let `copy_simple` and `finish_send` take the lock once for a run of slots instead of once per slot; (c) stripe the lock by slot range (each making touches only its own `made[index]`), with `apart()` taking all stripes, and move the D3D12 create outside the nested `VIEWS`/`WAITING` acquisitions.
- **Location.** `descriptor/host.rs:43`, `:1957-1971`, `:1999-2011`, `:2028-2045`, `:3742-3901`; `descriptor.rs:1967-1969`; `slotfree.rs:299-304`.
- **Expected tail effect.** Less serialization between title view writes, replay-worker misses and the submitting thread during view bursts (streaming, area change). Confidence: medium that the lock is contended in bursts (the project instruments it), low on magnitude.
- **Quality.** None intended. A mistake shows a stale or wrong texture, so this needs the visual review.
- **Risk.** Medium for (a)/(b), high for (c): the lock's ordering contract with texture-registry holds is documented at `descriptor/host.rs:1957-1971`.
- **Effort.** (a)(b) S-M, (c) L.
- **Prior art.** `964d80a` trimmed work on the slot-return path (**already default**); `1f42bfa` "drop idle descriptor resources after unlocking the heap" (**already default**); splitting/batching the lock: **new**.
- **Test.** Diagnostics run for `LOCK_WAITS`/`LOCK_T` in a streaming-heavy stretch to decide whether to proceed; then base vs candidate ABBA on the warm drive and on a streaming-burst scene, with the visual review.

### C3. Take `VIEWS` off the draw path for kind-0 records
- **Mechanism.** Where the caller only needs "slot is current" (the `made_fast` hit), return without `view_at`, as `mirror_sampler` does; where the `View` is needed, serve `view_at` from a paged, generation-checked, lock-free table (the pattern `SHAPE_INDEX` already uses) or hand out an `Arc`/index instead of cloning a large enum under the mutex. Replace the `BTreeMap<View, u32>` index by a hash of the view's words.
- **Location.** `descriptor.rs:616`, `:1018-1072`, `:1618-1624`; `descriptor/host.rs:1999-2008`, `:1940-1955`.
- **Expected tail effect.** Removes the last global mutex on a per-draw sub-path and shortens the time title streaming threads hold `VIEWS` (creation, `forget`). Confidence: medium for CPU serialization, low-medium for tails.
- **Quality.** None.
- **Risk.** Low-medium (generation checks already define validity).
- **Effort.** M.
- **Prior art.** Done for samplers and for constant/placed views (**already default**); object SRV/UAV records: **new**.
- **Test.** Base vs candidate ABBA; the existing Tracy zone "views: mirror a title slot" (`descriptor/host.rs:1973`) and the thread CPU columns of the perf log to confirm the mechanism.

### C4. Narrow the global `MOVED` invalidation
- **Mechanism.** Replace the single epoch by per-region epochs (for example by staged-slot block or by table-entry page), so a changed key forces a retake only in lists that hold a word from that region; or let lists validate by their recorded 32-byte records plus a per-entry generation.
- **Location.** `descriptor/stage.rs:767-776` and its `moved_now` sites; `draw.rs:7192`, `:7706`, `:7777`, `:7908-7940`.
- **Expected tail effect.** Avoids redoing every standing list on every recording thread, and losing carries, in frames where streaming changes a few views. Confidence: low-medium (depends on how often keys change per frame; `Retaken` measures it).
- **Quality.** None intended; a missed invalidation would bind a wrong view, so exactness is the bar.
- **Risk.** Medium.
- **Effort.** M.
- **Prior art.** **New.** (The list carry itself is **already default**.)
- **Test.** Diagnostics run to read `Retaken` and `Carries` per frame in a streaming stretch; proceed only if retakes cluster in slow frames. Then base vs candidate ABBA plus visual review.

### C5. Amortize `stage::sweep`
- **Mechanism.** Walk a quarter of the made pages per frame instead of all pages every fourth frame; collect let-go views and call `retire_all` once; take the range lock once per page; skip pages with no live entry via a per-page live count.
- **Location.** `descriptor/stage.rs:2389-2483`; called from `host.rs:1341-1344`, `:13417-13433`.
- **Expected tail effect.** Flattens a periodic ripple on the submitting thread. Confidence: medium that the work is periodic and O(table), low on its size.
- **Quality.** None (same idle rule).
- **Risk.** Low.
- **Effort.** S-M.
- **Prior art.** **New.** The 60 s settle interval for sweeps behind flights is **already default** (`host.rs:6855-6861`).
- **Test.** Check the submit-zone `Sweep` share (`host.rs:13408`) in a bench/Tracy run and whether every fourth frame is longer in `present_us`; then base vs candidate ABBA.

### C6. Batch and cap slot returns
- **Mechanism.** In `finish_send`, process the ready slots as a batch (one `made` acquisition, one `WAITING` acquisition, releases after unlock), and cap the number returned per submission so a clump of frees is spread over several submissions. Holding a slot longer is always permitted by the module's own rule.
- **Location.** `slotfree.rs:246-305`; `descriptor.rs:285-297`; `host.rs:13447`, `:13532`.
- **Expected tail effect.** Smooths the submission begin section after area or settings changes. Confidence: medium.
- **Quality.** None.
- **Risk.** Low-medium (the title's pool must not starve: 327,680 slots per the code comment, and AMD already has no early push).
- **Effort.** S-M.
- **Prior art.** `964d80a` (**already default**) reduced per-slot work; batching/capping: **new**.
- **Test.** Bench build: collect "slow submission begin" lines and `slots_us` on a route with an area change; then base vs candidate ABBA.

### C7. Re-qualify parts of the barrier dedup family on RX 6000/7000
- **Mechanism.** With `JAXE_BARRIER_DEDUP=1`, switch sub-passes off one at a time (`JAXE_BARRIER_CROSS_DEDUP`, `JAXE_BARRIER_RANGE_DEDUP`, `JAXE_BARRIER_TEX_DEDUP`, `JAXE_BARRIER_NARROW_SYNC`, `JAXE_BARRIER_CHAIN_COLLAPSE`, `JAXE_NOOP_TEX_DROP`) to find a subset that is stable on RDNA2/3 and removes redundant barriers; the passes that only drop exact restates are the first to try.
- **Location.** `release/jaxe.ps1:1744-1746`; `perf_flags.rs:40-145`; `barriers.rs:935`, `:1049`, `:1215`, `:1775`, `:1821`, `:3908`.
- **Expected tail effect.** Fewer full-pipeline syncs on the GPU on RX 6000/7000. Confidence: low (GPU cost unknown; the CPU side is small).
- **Quality.** None intended.
- **Risk.** **High**: the family was turned off on these cards for device-removed crashes. Any device removal fails the candidate.
- **Effort.** S to test, M to qualify.
- **Prior art.** **Tried and rejected** on RDNA2/RDNA3/RDNA3.5 (`release/jaxe.ps1:1744-1746`); **already default** on RX 9000.
- **Test.** On an RX 7000 and an RX 6000: ABBA with `--variable JAXE_BARRIER_DEDUP`, then per sub-switch; a long soak for stability; `JAXE_EXP_NO_GLOBAL` only as an upper-bound probe of what global barriers cost (it renders wrongly and is not a candidate).

### C8. Promote `JAXE_BARRIER_ORDER_FIX` where dedup is on
- **Mechanism.** Honour the title's original `SYNC_NONE` on no-op texture restates so they are dropped instead of becoming `SYNC_ALL`/`ACCESS_COMMON` global barriers, and run texture dedup before global finalization.
- **Location.** `barriers.rs:1160-1195`, `:2102-2111`, `:3929-3955`; `release/jaxe.ps1:902`.
- **Expected tail effect.** Fewer global flushes on RX 9000. Confidence: low-medium.
- **Quality.** None intended.
- **Risk.** Medium (changes which orderings reach the driver).
- **Effort.** S (switch exists).
- **Prior art.** **Opt-in switch** `JAXE_BARRIER_ORDER_FIX` (default off; on in the Radeon lighting profile).
- **Test.** ABBA with `--variable JAXE_BARRIER_ORDER_FIX` on RX 9070 XT, barrier counters from the activity check (`compare.py --activity ... --require barrier_*`, `docs/scene-diagnostics.md:59-65`), visual review.

### C9. Narrow, rather than widen, title `SYNC_NONE` on texture barriers
- **Mechanism.** Replace the blanket `SYNC_NONE -> SYNC_ALL` by the narrowest sync the list's known history allows (the way `producer_scope` narrows global barriers), keeping `SYNC_ALL` when history is unknown.
- **Location.** `barriers.rs:1399-1421`, `:1972-2004`.
- **Expected tail effect.** Fewer full syncs on every card. Confidence: low.
- **Quality.** None intended.
- **Risk.** Medium-high (a too-narrow sync is a rendering race; the blunt opt-in already produced debug error 1417).
- **Effort.** M-L.
- **Prior art.** Passing the title's NONE through: **opt-in switch** `JAXE_BARRIERS_TITLE_SYNC_NONE` (default off; it was the behaviour "up to 14.0.7" and was replaced, `barriers.rs:1399-1410`). History-based narrowing of texture barriers: **new**.
- **Test.** Debug-layer run for errors 1417/1334 first; then base vs candidate ABBA and visual review.

### C10. Small CPU items on the barrier and slot paths
- **Mechanism.** Reuse thread-local scratch for the two `vec![false; n]`; index a list's barrier entries by texture so `layout_of_now` is not a full scan; one lock for `named` and `entries`; batch `release_dynamic` in `tables_done` with the existing `release_dynamic_batch`.
- **Location.** `barriers.rs:1780`, `:1827`; `host.rs:15237-15256`, `:15290-15302`; `draw.rs:1396-1398`; `descriptor.rs:348-384`.
- **Expected tail effect.** Small; mainly average CPU on recording threads. Confidence: medium for the mechanism, low for tails.
- **Quality.** None. **Risk.** Low. **Effort.** S.
- **Prior art.** **New** (batch release exists and is used elsewhere, `draw.rs:3280`, `list.rs:795`).
- **Test.** Base vs candidate ABBA; treat as neutral unless both blocks agree.

### C11. Create the host view heap ahead of the first draw
- **Mechanism.** Create and null-fill the host heap of the title's main view heap during loading (or on a helper thread) instead of at the first draw that binds it.
- **Location.** `descriptor.rs:86-107`; `descriptor/host.rs:459-662`, `:727-759`.
- **Expected tail effect.** Removes a one-time hitch at first use; no steady-state effect. Confidence: medium that the cost exists, low relevance to route p99.
- **Quality.** None. **Risk.** Low (commit cost for heaps that are never drawn from was the reason for laziness). **Effort.** S.
- **Prior art.** Laziness is deliberate (**already default**, comment at `descriptor.rs:86+`); eager creation for the main heap only: **new**.
- **Test.** Launch-to-first-scene timing and the first seconds of the lap in the perf log, cold and warm, base vs candidate.

### C12. Housekeeping: remove or wire the dead `JAXE_FAST_HEAP_TABLES` switch
- **Location.** `perf_flags.rs:36-39`; `docs/runtime-switches.md:196`. No performance effect; it avoids testing a switch that does nothing. **Prior art:** documented switch with no consumer. **Effort.** S.

---

## Excluded: quality trade-off

- **`JAXE_EXP_NO_GLOBAL=1|2`** (dropping the title's global barriers): the code itself says "wrong results" (`barriers.rs:2185-2196`). Usable only as a measurement probe.
- **Showing a null or stale view for a frame to cap per-frame view-making cost** (deferring makes on a miss burst): would cause visible texture pop-in or missing surfaces below the console picture.
- **Shrinking the staged region, the dynamic region, the record pool (`JAXE_RECORD_POOL=20000|0`) or the ownerless cap to save memory or sweep time:** exhaustion drops views or draws (`descriptor/host.rs:1188`, `docs/record-pool.md`), i.e. missing textures.
- **Dropping draws that read undescribed or contended tables instead of making them** (extending the existing drop rule in `tablefill.rs:24-27`): lowers geometry/material completeness.
- **Lowering sampler quality** (anisotropy below the title's, LOD bias changes in `sampler.rs`): below the console picture. (`JAXE_ANISOTROPY`/`JAXE_ANISOTROPY_ALL` raise quality and are not performance candidates.)
- **Removing depth-twin copies or the alias-pool zeroing on discard** to save barrier/copy work: these exist for correct depth/UAV content.

---

## Candidates

Ranked by expected effect on frame-time tails (p99/p99.9, hitches). All effects are unmeasured hypotheses; "confidence" is confidence that the effect on tails is real and worth a test.

| Rank | Candidate | Where | Expected tail effect (confidence) | Quality impact | Risk | Effort | Prior art | Smallest matched test |
|---|---|---|---|---|---|---|---|---|
| 1 | C1 Stripe guard without the `WAITING` mutex; back-off before the 1 ms sleep | `slotfree.rs:201-214`; `descriptor.rs:1406,1457-1462` | Removes >= 1 ms stalls of recording/submit threads on AMD (low-medium) | None | Low | S | Spins: opt-in `JAXE_READ_RECORD_SPINS` (default 32); reorder: new | ABBA `--variable JAXE_READ_RECORD_SPINS` (unset vs 2048); diagnostics `READS_RETRIED`; then base vs patch ABBA |
| 2 | C2 Shorten/split the heap-wide `made` lock (early return for writes, batch per call, then stripes) | `descriptor/host.rs:43,1999-2045`; `descriptor.rs:1967-1969` | Less serialization in view bursts (low-medium) | None intended; needs visual review | Medium to high | S-M (a,b), L (c) | Partly trimmed by `964d80a`, `1f42bfa`; rest new | Diagnostics `LOCK_WAITS`/`LOCK_T`; base vs candidate ABBA on warm drive and a streaming-burst scene |
| 3 | C6 Batch and cap slot returns | `slotfree.rs:246-305`; `host.rs:13447` | Smooths submission begin after area/settings changes (medium) | None | Low-medium | S-M | `964d80a` default; batching new | Bench "slow submission begin" `slots_us`; base vs candidate ABBA |
| 4 | C4 Per-region `MOVED` epochs | `descriptor/stage.rs:767-776`; `draw.rs:7706,7908-7940` | Avoids all-thread list retakes in streaming frames (low-medium) | None intended; exactness required | Medium | M | New | Diagnostics `Retaken`/`Carries` per frame; base vs candidate ABBA + visual review |
| 5 | C5 Amortize `stage::sweep` | `descriptor/stage.rs:2389-2483` | Flattens an every-4th-frame submit-thread ripple (low-medium) | None | Low | S-M | New | Submit-zone `Sweep` share; base vs candidate ABBA |
| 6 | C3 `VIEWS` off the draw path for kind-0 records | `descriptor.rs:616,1618-1624`; `descriptor/host.rs:2005` | Removes the last per-draw global mutex on that sub-path (low-medium) | None | Low-medium | M | Done for samplers/placed/constant; object views new | Base vs candidate ABBA; Tracy zone "views: mirror a title slot" |
| 7 | C8 `JAXE_BARRIER_ORDER_FIX` where dedup is on | `barriers.rs:1160-1195,3929-3955` | Fewer global flushes on RX 9000 (low-medium) | None intended | Medium | S | Opt-in, default off (on in Radeon lighting profile) | ABBA `--variable JAXE_BARRIER_ORDER_FIX`; barrier counters; visual review |
| 8 | C7 Re-qualify dedup sub-passes on RX 6000/7000 | `release/jaxe.ps1:1744-1746`; `perf_flags.rs:40-145` | Fewer full syncs on RDNA2/3 (low) | None intended | High (device removed) | S test, M qualify | Tried and rejected on RDNA2/3; default on RX 9000 | ABBA `--variable JAXE_BARRIER_DEDUP` and per sub-switch on RX 6000/7000; stability soak |
| 9 | C9 History-based narrowing of title `SYNC_NONE` | `barriers.rs:1399-1421` | Fewer `SYNC_ALL` texture barriers (low) | None intended | Medium-high | M-L | Blunt opt-in `JAXE_BARRIERS_TITLE_SYNC_NONE` (default off, replaced after 14.0.7); narrowing new | Debug-layer run (1417/1334); base vs candidate ABBA + visual review |
| 10 | C10 Barrier/slot path scratch reuse, indexed `layout_of_now`, batched release | `barriers.rs:1780,1827`; `host.rs:15237-15302`; `draw.rs:1396-1398` | Small CPU saving; tails unlikely (low) | None | Low | S | New | Base vs candidate ABBA; neutral unless both blocks agree |
| 11 | C11 Eager host heap for the main view heap | `descriptor.rs:86-107`; `descriptor/host.rs:459-759` | One-time first-use hitch only (low for route tails) | None | Low | S | Laziness deliberate; eager main heap new | First-scene time and first lap seconds, cold and warm |
| 12 | C12 Dead switch `JAXE_FAST_HEAP_TABLES` | `perf_flags.rs:36-39` | None (housekeeping) | None | None | S | Documented, no consumer | None needed |
