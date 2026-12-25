# Texture/geometry streaming, upload and GPU memory management as a source of hitches in Jaxe (static code audit)

Scope and method. Read-only audit of the fork at HEAD `ea616ed` (paths below are repository-relative; links resolve from this notes folder). Nothing was built, run or measured: the container is Linux with no GPU and no game, so **every expected effect below is a hypothesis**. Numbers are quoted only from the cited doc or code comment and are the measurements of that doc's or comment's authors, not mine. The 13 newer upstream commits (`ea616ed..origin/main` in the upstream clone) were checked by subject and `--stat` file filter: none touches `texevents.rs`, `mips.rs`, `cardmem*`, `pager.rs`, `copyheaps*`, `heaps*`, paging or residency (they are launcher, bench, HUD, Polaris support and docs changes).

Terms used: "placed view" = a texture the title creates at an address of its own memory (`texevents`); "mip handle" = a streamed mip range the layer holds under a handle instead of title memory (`mips`); "piece" = a streamed geometry buffer on the card (`pieces`); "drain" = the per-submission step that takes all queued texture work (`Host::texture_send`); "kept store" = the layer's second-chance cache of released streamed mip textures.

---

## Key Question 1: How many copies does a streamed mip or buffer take from title memory to its final GPU resource, on which threads, and which can direct GPU upload heaps / ReBAR remove?

### Takeaway

A streamed texture takes two CPU passes (source bytes into a CPU buffer, then detile into a mapped upload arena) plus one GPU `CopyTextureRegion`; BC7 uploads of 64 KiB to 4 MiB add a BLAKE3 pass and, on a cache miss, a third CPU copy through a freshly zeroed `Vec`, and every mip level-set change also creates a new placed texture and copies the kept levels on the card. Direct GPU upload heaps already remove the GPU copy for the fed graphics heap (default), buffer objects (launcher-on for RDNA) and streamed geometry (opt-in), but textures still need the detile pass and the GPU copy; the removable texture-side work is the zero-fill and the extra BC7 miss copy.

### Cited Findings

**Path A: placed views (`texevents`).**
- The title's call `placed(view)` runs on a title thread, takes a global mutex ("One event at a time"), the registry lock, queues a `Pending` upload and hands the read to a worker. The code comment says: "(Thousands a second while the title streams: the profile's long frames are runs of these.)" [texevents.rs:1968, 2175-2324](../../crates/jaxe-gpu/src/texevents.rs).
- Four fixed worker threads `jaxe-textures-{i}` (`for i in 0..4`) run `read_late(…, false)`; one runnable read per address [texevents.rs:1608-1663](../../crates/jaxe-gpu/src/texevents.rs).
- CPU copy 1: `with_runs` resizes a thread-local `READ` `Vec` (zero-filled growth) and copies title memory into it with `host::read_title` per run [texevents.rs:1970-2030](../../crates/jaxe-gpu/src/texevents.rs).
- CPU copy 2: `ready_rows` detiles from that buffer into mapped upload memory (`texture::detile_into`) [texevents.rs:1387-1430](../../crates/jaxe-gpu/src/texevents.rs). Comment at line 1386: "Never read back from mapped write-combined memory."
- BC7 (formats 97..=99) uploads of 64 KiB to 4 MiB go through a content-hash row cache: BLAKE3 over the tiled bytes; on a miss `let mut b = vec![0; total as usize]`, detile into the `Vec`, insert in the cache, then `copy_nonoverlapping` into upload memory, i.e. a hash pass, a zero-fill pass and a third copy [texevents.rs:1520-1559 (alloc at 1548)](../../crates/jaxe-gpu/src/texevents.rs). The cache is "up to 64 MiB or 512 upload-ready entries" and `JAXE_BC7_ROWS=0` skips it [docs/scene-diagnostics.md:72](../../docs/scene-diagnostics.md).
- GPU copy: `CopyTextureRegion` from the upload buffer into the placed texture, recorded in `Host::texture_send` on the submitting thread, on the dedicated COPY queue when admitted or on the graphics queue otherwise [host.rs:10332-10937](../../crates/jaxe-gpu/src/host.rs).
- When the workers have not reached an upload by the drain, the same read and detile run on the submission thread (see Key Question 2) [texevents.rs:5048-5133](../../crates/jaxe-gpu/src/texevents.rs).

**Path B: mip handles (`mips`).**
- The replaced title mip functions run "on the stream tick's thread under `g_tex_mip_lock`" [apps/jaxe/src/mips.rs:1-22](../../apps/jaxe/src/mips.rs).
- Each read gets a new zeroed transient buffer: `Memory::zeroed(len)` is `vec![0u8; len]`, called from `read_into`; a comment there notes "Storage workers can finish earlier reads while this allocation is being zeroed" [mips.rs:447-452, 784-871](../../crates/jaxe-gpu/src/mips.rs). Git history has `6fdffd1 fix(gpu): allocate mip read buffers before locking the registry`.
- When the last bytes land (on a storage worker thread), `landed` calls `detile` with no lock: it creates the host texture on that worker ("so `Host::texture_send` doesn't stall the submission thread on `CreatePlacedResource`"), takes upload memory and runs `streamed_rows` (same BC7 row-cache path) into the upload arena [mips.rs:1118-1336, 1911-2061 (comment 1983-1985)](../../crates/jaxe-gpu/src/mips.rs), [texevents.rs:1434-1477](../../crates/jaxe-gpu/src/texevents.rs).
- GPU copy: `Op::Upload` becomes `CopyTextureRegion` at the next submission, on the graphics queue: `Hosted::copy_queue()` is `self.kind != MIP_HANDLE && !self.ready() && stream_copy::enabled()`, so mip-handle textures never use the dedicated COPY queue [texevents.rs:669-671](../../crates/jaxe-gpu/src/texevents.rs), [host.rs:10496-10518](../../crates/jaxe-gpu/src/host.rs). docs/frame-work.md says the same: "Existing textures and mip operations stay on graphics" [docs/frame-work.md](../../docs/frame-work.md).
- "A texture per change": each level-set change makes a new texture; levels kept from the old one are copied texture-to-texture on the card (`Op::Copy`) and the view is exchanged (`Op::Shows`) [mips.rs:2101-2231](../../crates/jaxe-gpu/src/mips.rs), [host.rs:10519-10543](../../crates/jaxe-gpu/src/host.rs).
- A kept-store hit skips all of it: the doc comment on `find` says a hit means no buffer, no read, no detiling, no upload and no card copy [mips.rs:2350-2387](../../crates/jaxe-gpu/src/mips.rs).
- The module doc states the design choice: "The bytes are detiled on the CPU: detiling on the card would save the CPU's second pass over them, not the buffer" [mips.rs module doc, 1-227](../../crates/jaxe-gpu/src/mips.rs).

**Path C: streamed geometry (`pieces`).**
- "At the making the system copy's bytes are read into upload memory on the making thread" (the title's `gbuf_create_resource`), then "the copies go to the copy queue ahead of the next host submission, which runs behind them". Upload bytes waiting are bounded (`MOST = 256 << 20`): "a making past the bound waits for a submission to take them, at most a second" [pieces.rs module doc and 143, 1041-1066](../../crates/jaxe-gpu/src/pieces.rs). So: one CPU copy (arena to upload memory) and one GPU copy.
- The copy queue is ordered behind everything sent to the host queues (a `Signal` on each host queue and a `Wait` on the copy queue), added after a D3D12 debug-layer error 1047 on an RX 7900 XT [host.rs:12921-13015](../../crates/jaxe-gpu/src/host.rs).
- `JAXE_COPY_ON_GRAPHICS=1` routes host buffer and piece uploads onto the graphics queue instead [host.rs:460-470](../../crates/jaxe-gpu/src/host.rs); the launcher sets it on RDNA 2/3/3.5/4 [release/jaxe.ps1:885-900, 1775-1792](../../release/jaxe.ps1).
- `JAXE_PIECES_DIRECT=1` (off by default, engine and launcher): the pieces' buffers are made in a GPU upload heap and "a making's bytes are written there at once, with no copy queue"; fills still go by the copy queue [pieces.rs:751-770, 955-995](../../crates/jaxe-gpu/src/pieces.rs). The launcher's switch list describes it as "Off by default while measured" [release/jaxe.ps1:9258, 9313](../../release/jaxe.ps1).

**Path D: the title's graphics heap (`heapfeed`) and small host copies.**
- The fed heap: on each announced write "the bytes are taken from title memory into upload memory at once, on the caller's thread, and a copy of them into the card buffer is queued"; before every host submission those copies go to the copy queue "and the submission's queue waits for them" [heapfeed.rs:1-17](../../crates/jaxe-gpu/src/heapfeed.rs).
- GPU uploads modes: Auto (`JAXE_FEED_DIRECT` unset/auto/1) feeds directly on supported hardware, Staged (`=0`), Off (`JAXE_GPU_UPLOAD=0`); experimental opt-ins `JAXE_OBJECT_DIRECT=1` (buffer objects) and `JAXE_PIECES_DIRECT=1` (streamed geometry) [docs/rebar.md](../../docs/rebar.md).
- Small host copies are packed four to a 256 KiB heap on short-of-memory cards; with `JAXE_OBJECT_DIRECT=1` direct buffer objects are packed in 256 KiB `GPU_UPLOAD` heaps, with a background stock of up to 64 fresh heaps (16 MiB) kept while 256 MiB of local budget remains [copyheaps.rs:1-30, 94-155](../../crates/jaxe-gpu/src/copyheaps.rs), [copyheaps/reserve.rs:9-11, 22-35, 54-75](../../crates/jaxe-gpu/src/copyheaps/reserve.rs).
- Large stores into write-combined GPU upload mappings use non-temporal AVX2 stores from 64 KiB (`JAXE_WC_AVX2`, default on) [docs/stream-work.md](../../docs/stream-work.md).
- A warning from the Linux build (its authors' measurement): "With the whole buffer pool on the card the title ran at 7 fps, because it reads some of those buffers back while it culls." and "Find out who reads it" before moving a buffer to video memory; "This also applies to the experimental direct switches" [docs/linux-findings.md:14-16](../../docs/linux-findings.md).
- GPU-side BC1 reconstruction exists for 256 KiB to 2 MiB outputs (`JAXE_GPU_BCPACK`, default on) [docs/scene-diagnostics.md:79](../../docs/scene-diagnostics.md).

### Inferences

- Copy count, placed view: title memory -> thread-local buffer (CPU) -> upload arena (CPU, detile) -> texture (GPU). BC7 64 KiB to 4 MiB on a cache miss: title memory -> buffer -> hash -> zeroed `Vec` (detile) -> upload arena (memcpy) -> texture.
- Copy count, mip handle: storage output -> zeroed transient buffer (CPU, after a zero-fill pass) -> upload arena (CPU, detile) -> new texture (GPU), plus GPU copies of every kept level from the old texture.
- Copy count, geometry: arena -> upload memory (CPU) -> piece (GPU copy); with `JAXE_PIECES_DIRECT=1` a making is a single CPU write into card memory.
- What ReBAR / GPU upload heaps can still remove: the geometry GPU copy (opt-in exists). For textures, the detile pass cannot be removed by a different heap type because the console's tiled layout must be converted; what can be removed is CPU-side overhead around it: the zero-fill of the per-read buffer, the zero-fill plus extra memcpy on a BC7 cache miss, and possibly the snapshot copy into the thread-local buffer.
- Frame-critical threads involved: the title's stream-tick thread (zeroed allocation in `read_into`), title threads calling `placed` (global mutex), the making thread for geometry (CPU copy plus a possible wait of up to a second), and the submission thread (drain reads and all GPU copy recording).

### Gaps

- `host::read_title` and `safecopy` were not read; whether the snapshot copy into the thread-local buffer exists for fault safety (title memory released during a worker's read) or could be replaced by a guarded direct detile is not established.
- The DirectStorage layer (`crates/jaxe-hle/src/modules/dstorage.rs`) was not audited, so copies between file, staging, decompression and the mip handle's transient buffer are not counted here.
- Whether D3D12 GPU upload heaps can hold textures written by the CPU without a staging copy on the target AMD drivers is not answered by anything in the repository and was not researched externally.
- `streamed.rs`, `finals.rs`, `bufobj.rs`, `shadow/objdirect.rs`, `wcheap.rs`, `wcdemand.rs`, `rebar.rs`, `copyback*`, `copystat.rs`, `texture.rs`, `texlevels.rs`, `cardzones.rs`, `sparse.rs`, `poolheap.rs`, `ownedslab.rs`, `hostmem*`, `allocators.rs` were read only at header level or not at all; no claim is made about their per-frame cost.
- Which title thread calls `gbuf_create_resource` during play (render, streaming or loader thread) was not traced.

---

## Key Question 2: Is there a per-frame upload budget, and what happens in a burst: wait, defer, or stall on a fence?

### Takeaway

There is no throttle on how many upload bytes a submission takes. The only budget (32 MiB per frame, 64 MiB outstanding) decides whether fresh uploads use the dedicated COPY queue or the graphics queue; in a burst the submission thread itself reads and detiles whatever the four workers have not finished and then sends everything, so the frame waits rather than showing a lower mip for longer (console-equal timing of texture appearance, paid for in frame time).

### Cited Findings

- `FRAME_BYTES = 32 << 20`, `BUSY_BYTES = 64 << 20`; `admits(bytes)` comment: "A refused batch stays on graphics, so exhausting the speculative COPY budget never drops work" [host/stream_copy.rs:119-165](../../crates/jaxe-gpu/src/host/stream_copy.rs). The doc: "Fresh texture events share a 32 MiB per-frame and 64 MiB outstanding COPY limit... An over-limit drain uses graphics so required uploads still run" (`JAXE_UPLOAD_BUDGET`, default on) [docs/stream-work.md](../../docs/stream-work.md). The fallback is logged once ("first COPY budget fallback to graphics") [host.rs:10679-10693](../../crates/jaxe-gpu/src/host.rs).
- `texevents::take()` loops until no queued upload is `Waiting` or `Reading`: unread ones are read on the submission thread (`read_late(late, true)`; two or more are fanned out with `shadow::wide_run`, grouped by address), then **all** queued uploads are taken. Comment: "Every upload that waits has its bytes before it leaves the queue" [texevents.rs:5048-5133](../../crates/jaxe-gpu/src/texevents.rs).
- If the drain finds an upload a worker is still reading, it waits on a condvar; after 2 s it warns "texture drain waiting over two seconds for a worker" and keeps waiting [texevents.rs:1102-1115](../../crates/jaxe-gpu/src/texevents.rs).
- `BOUND = 256 << 20`: "The most upload bytes that wait for a submission; past it an event's bytes are read and detiled at the drain instead" [texevents.rs:107](../../crates/jaxe-gpu/src/texevents.rs).
- Upload memory: 32 MiB arenas, `SPARES = 2`, a background thread `jaxe-upload-arenas` starts the next arena once a quarter of the current one is cut (`JAXE_UPLOAD_ARENA_AHEAD`, default on); when short, a reader either takes a spare, waits in 100 ms slices (`Short::Wait`, `ARENA_WAIT = 2 s`) or creates a 32 MiB upload buffer inline on its own thread (`Short::Make`) [texevents.rs:110, 1770-1773, 1800-1805, 1835-1953](../../crates/jaxe-gpu/src/texevents.rs), defaults [perf_flags.rs:10-33, 147-158](../../crates/jaxe-gpu/src/perf_flags.rs).
- Mip-handle work: `take_into` moves every queued `Op` into the submission; nothing is held back [mips.rs:565-569](../../crates/jaxe-gpu/src/mips.rs).
- GPU side: a dedicated-COPY batch signals a fence and, unless deferred, makes the graphics queue `Wait` on it; `JAXE_COPY_FIRST_USE` parks batches and resolves them when a reader needs them, the lists intersect, after 2 frames or at 32 parked batches (`due`) [host/stream_copy.rs:71-116, 176-294](../../crates/jaxe-gpu/src/host/stream_copy.rs).
- `JAXE_UPLOAD_AHEAD` (default on): "Send up to eight ready first-use uploads totaling at most 8 MiB while later CPU reads finish... Mip work stays in the combined send" [docs/shader-cache-and-frame-analysis.md:11](../../docs/shader-cache-and-frame-analysis.md), [texevents.rs:4884-4973](../../crates/jaxe-gpu/src/texevents.rs), [host.rs:10899-10904](../../crates/jaxe-gpu/src/host.rs).
- Read ordering: shorter jobs are preferred within the first eight waiting reads of a frame; "The GPU submission order and drain fallback stay intact" [docs/scene-diagnostics.md:73](../../docs/scene-diagnostics.md), [texevents.rs:1561-1569](../../crates/jaxe-gpu/src/texevents.rs).
- Geometry: a making waits up to one second when more than 256 MiB of piece uploads are pending (counted `WAITS`, `WAIT_TIMEOUTS`) [pieces.rs:1041-1066](../../crates/jaxe-gpu/src/pieces.rs).
- Diagnostics that already expose this: the default hitch trace includes inline buffer copy ops/bytes, texture copies, bytes read at drain and pending upload bytes [docs/radeon-streaming.md](../../docs/radeon-streaming.md); `hitch attribution` reports time in locks, blocking, texture submission, synchronization, queue and frame waits and residency [docs/frame-lab.md:11](../../docs/frame-lab.md).
- In the one rendering A/B recorded in the docs (its authors' run), "No page refresh deferrals or ahead-of-demand upload bytes were observed. Those paths need a scene with pending shadow copies and concurrent first-use uploads." [docs/rendering-cache-ab.md:38](../../docs/rendering-cache-ab.md).

### Inferences

- The design choice is correctness and console-equal texture timing first: required uploads are never deferred past the submission that publishes them. A burst (fast driving, a camera cut, a shootout that changes many views) therefore converts directly into submission-thread CPU time (read plus detile of the backlog, single lock-serialized `placed` calls) and into graphics-queue work (uploads over the 32/64 MiB COPY budget and all mip-handle uploads run on the graphics queue).
- Because a per-frame cap would show a lower mip for longer than the console does, the quality-neutral remedies are capacity ones: get more of the read/detile done before the drain (more or better-scheduled workers, earlier start), make each upload cheaper (fewer passes over the bytes), and reduce the number of uploads at all (keep more resident, Key Question 4).
- The 2 s warn-and-wait at the drain and the 100 ms arena wait are potential multi-frame stalls, but how often they fire in play is unknown.

### Gaps

- No recorded data on how many bytes are read at the drain per hitch, how often the COPY budget falls back to graphics, or how often `Short::Wait` / `Short::Make` / the pieces' one-second wait fire. The counters exist (hitch trace fields, `ahead_upload_bytes`, `WAITS`, `WAIT_TIMEOUTS`), so one traced stress drive would answer this.
- `shadow::wide_run` (how wide the drain's fan-out is) was not read.
- docs/cpu.md has worker-count guidance for late textures (lines 164-167) that was seen only through a grep and not read in context.

---

## Key Question 3: Where are resources created or destroyed during play, on which thread, and can those be pooled, pre-created or made not-zeroed?

### Takeaway

Texture resources are created lazily, mostly on texture or storage workers, as placed resources in D3D12MA pool blocks that are already not-zeroed, so the worst historical cost (committed textures on the render thread) is gone. What remains on frame-critical threads is fallback creation at the drain or at a bind, inline creation of a new texture block (64 MiB, or 8 to 32 MiB compact) with no spare kept, inline creation of 128 MiB placed-buffer heaps that are created zeroed, and inline creation of a 32 MiB upload arena when the two spares run out.

### Cited Findings

- Why textures are placed: committed textures cost "171,774 of them in 150 s at 0.31 ms each on the title's render thread, 72% of the time of its long frames" (the module authors' capture) [texheap.rs module doc](../../crates/jaxe-gpu/src/texheap.rs).
- Why creation is deferred: "Placing a texture in a heap in the title's call took 3.5 ms of a 20 ms stretch of the title's serial thread where many views were written (a kernel trace)" (authors' trace) [texevents.rs:479-481](../../crates/jaxe-gpu/src/texevents.rs).
- `Hosted::texture(by: Maker)` creates once (`OnceLock`), by `Maker::Thread` (texture worker or storage worker), `Maker::Drain` (submission thread) or `Maker::Slot` (a bind or copy on the title's render thread); it calls `GetResourceAllocationInfo` after creation [texevents.rs:676-727](../../crates/jaxe-gpu/src/texevents.rs). The drain creates when nobody did before it [host.rs:10447, 10697](../../crates/jaxe-gpu/src/host.rs).
- Placement: `place()` in the D3D12MA shim uses `ALLOCATION_FLAG_NEVER_ALLOCATE` unless growth is allowed, falls back to creating a heap anyway, then `device->CreatePlacedResource` [d3d12ma/shim.cpp:210-268](../../crates/jaxe-gpu/d3d12ma/shim.cpp). Pools are not zeroed: `desc.Flags = ALLOCATOR_FLAG_DEFAULT_POOLS_NOT_ZEROED` and custom pools take `D3D12MA_RECOMMENDED_HEAP_FLAGS` [d3d12ma/shim.cpp:91, 102](../../crates/jaxe-gpu/d3d12ma/shim.cpp).
- Block size: `BLOCK = 64 << 20` (three pools) by default; with `JAXE_COMPACT_HEAPS=1` five size-segregated pools of 8/16/16/32/32 MiB; `JAXE_TEX_BLOCK_MB=<8..=256>` overrides [texheap.rs](../../crates/jaxe-gpu/src/texheap.rs), [heaps.rs:75-102](../../crates/jaxe-gpu/src/heaps.rs). Growth is gated by `cardmem::may_grow` (use plus growth under the target and pressure level 0) [cardmem.rs:356-372](../../crates/jaxe-gpu/src/cardmem.rs).
- A reserve of free texture-heap space is only maintained "while the use is near the target": a sixteenth of the budget between 256 and 512 MiB, "what the textures of the next frames take with no heap made" [cardmem.rs:144-158](../../crates/jaxe-gpu/src/cardmem.rs).
- Own-heap (committed) path for textures larger than a pool block: `own.Flags = ALLOCATION_FLAG_COMMITTED; own.ExtraHeapFlags = holds(target)`, with no not-zeroed flag [d3d12ma/shim.cpp:227-231](../../crates/jaxe-gpu/d3d12ma/shim.cpp).
- Placed-buffer heaps (`heaps.rs`): `HEAP = 128 << 20`, largest piece 32 MiB; kinds Card, CardTilesFixed, Upload, ReadBack, Shared and the copy pools. The heap is made "with no lock held" on the thread that asked, with `Flags: D3D12_HEAP_FLAG_ALLOW_ONLY_BUFFERS` only [heaps.rs:61-66, 320-357](../../crates/jaxe-gpu/src/heaps.rs). The module contract: "only buffers whose taker writes every byte it reads later are cut here"; only the dedicated copy pools accept title-memory copies and those rely on "Fresh heaps are created zeroed" [heaps.rs:17-29](../../crates/jaxe-gpu/src/heaps.rs), [heaps/copies.rs:1-10](../../crates/jaxe-gpu/src/heaps/copies.rs).
- A grep of the crate finds `CREATE_NOT_ZEROED` nowhere outside the D3D12MA shim: `heaps.rs:354`, `host.rs:20767, 20808, 20943` (`buffer_heap`, `gpu_upload_buffer_heap`, `uav_buffer_in_heap_of`), `ownedslab.rs:209` and `host/mip_tiles/arena.rs:120` all create zeroed heaps [heaps.rs:354](../../crates/jaxe-gpu/src/heaps.rs), [host.rs:20756-20950](../../crates/jaxe-gpu/src/host.rs). `ownedslab.rs` and `copyheaps.rs` state that they depend on the zeroing [ownedslab.rs:13-14](../../crates/jaxe-gpu/src/ownedslab.rs), [copyheaps.rs:14-18](../../crates/jaxe-gpu/src/copyheaps.rs).
- Heap lifetime: an empty heap is released except one spare per kind, kept up to 60 s (shorter under low RAM or with memory saver); a released slot later refilled is counted `RECREATED` [heaps.rs:31-45, 432-466, 612-640](../../crates/jaxe-gpu/src/heaps.rs).
- `JAXE_HEAP_RELEASE_THREAD=1` releases an emptied heap on a below-normal-priority thread "so the driver's teardown of 128 MiB does not stall the thread that gave the last piece back", capped at 256 MiB waiting and only under the target. The comment says "Off by default; the launcher turns it on per card series", but a grep of `release/jaxe.ps1` finds no line setting it [heaps.rs:470-560](../../crates/jaxe-gpu/src/heaps.rs).
- Upload arenas come from `host.upload_buffer(Pool::Upload, len)`: a piece of a 128 MiB Upload-kind heap, else a committed upload buffer [host.rs:18127-18180](../../crates/jaxe-gpu/src/host.rs), [texevents.rs:1713-1730](../../crates/jaxe-gpu/src/texevents.rs).
- Things already pooled or moved off-thread (all default on): command lists and 4 MiB scratch chunks refilled by a `list-pool` thread on a miss (`JAXE_POOL_REFILL`) [host/refill.rs](../../crates/jaxe-gpu/src/host/refill.rs); placed-object reclamation swept 32 per frame (`JAXE_RECLAIM_TEXTURES`) [docs/stream-work.md](../../docs/stream-work.md); an asynchronous release worker (`JAXE_FRAME_WORK`) [docs/frame-work.md](../../docs/frame-work.md); 256 KiB GPU upload heaps stocked ahead (`JAXE_AIM_STREAMING`) [docs/stream-bursts.md](../../docs/stream-bursts.md); reuse of retired copy slots with a clear before reuse (`JAXE_COPY_SLAB_REUSE`) [docs/vodka-077.md](../../docs/vodka-077.md).
- Committed read-only textures can be created not-resident and paged in asynchronously (`JAXE_ASYNC_RESIDENT`, on unless `0`); "A descriptor rewritten in place may already be visible to an earlier list, so its writer waits on the CPU" [paging.rs:1-13, 55-70](../../crates/jaxe-gpu/src/paging.rs). The user doc: "A CPU wait of 50 ms for texture residency signals the next submission" [release/MemoryManagement.md](../../release/MemoryManagement.md).
- Geometry: pieces live in reserved 256 MiB buffers whose memory is mapped in 4 MiB chunks as pieces need them and unmapped after an idle time [pieces.rs module doc, 123-137](../../crates/jaxe-gpu/src/pieces.rs).
- Mip churn: a retiring mip texture lingers `GOING_FRAMES = 3`, an exchanged view `LINGER_FRAMES = 2` [mips.rs:2293](../../crates/jaxe-gpu/src/mips.rs), [texevents.rs:3216](../../crates/jaxe-gpu/src/texevents.rs).

### Inferences

- The per-texture cost is now a `CreatePlacedResource` on a worker in the common case. The residual tail risks are the rare-but-large events: a new 64 MiB texture block or 128 MiB buffer heap made inline by whichever thread hits the miss (a storage worker, a texture worker, the drain or a bind), and for buffer heaps the OS zeroing of the whole heap.
- Texture blocks have no "one spare ahead" mechanism comparable to upload arenas (two spares, refill at a quarter) or the 256 KiB upload-heap stock; a spare texture block made by a background thread is the natural gap to close.
- For Upload, ReadBack, Card and CardTilesFixed kinds the module's own contract (every byte written by the taker) suggests `D3D12_HEAP_FLAG_CREATE_NOT_ZEROED` would be safe; it is clearly not safe for the copy pools, `ownedslab` and the 256 KiB copy heaps, which rely on zeroing.
- `JAXE_HEAP_RELEASE_THREAD` looks like an existing fix for a known destroy-side stall that is not actually enabled anywhere by default.

### Gaps

- No timing in the repository for `CreateHeap` of 64 or 128 MiB (zeroed versus not) on the target AMD drivers, nor counts of heap creations per minute in play; `crate::made::at` and the `RECREATED` / `OWN_HEAP` / `PAST_TARGET` counters could supply them.
- The individual creation sites in `host.rs` (around lines 20489-20989), `resource.rs` (2465-2509), `poolheap.rs`, `sparse.rs` and `rt.rs` were located but not traced to their calling threads.
- Whether any `Card`-kind taker reads bytes it did not write (which would make not-zeroed unsafe) was taken from the module comment, not verified call by call.
- `sparse.rs` (tile mapping calls, their queue and thread) was not read.

---

## Key Question 4: How is the VRAM budget chosen per card, how do eviction and residency work, and can a PC with more VRAM/RAM than the console keep more resident?

### Takeaway

The layer follows the DXGI process budget, aims at a target of 88 to 92% of it by capacity tier, never lets the title's own streaming pool exceed its console value, and treats its kept-mip store as the first thing to drop. That kept store is capped at 128 to 512 MiB whatever the card, and with view residency (on by default) the two finest mip levels age out after 60 unseen frames regardless of free VRAM, so a 16 to 24 GB card re-reads, re-detiles and re-uploads content it had seconds earlier; scaling both with real headroom is the main quality-neutral (or quality-positive) lever found.

### Cited Findings

**Budget and target.**
- The system "does not refuse what goes past it: it moves the excess to the PC's memory, the card then reads it from there, and frames take seconds until the device is removed (two release runs on a card with a budget of 7.1 GB, as a Series S: 11.8 and 13.6 GB in use at the removal)" (authors' runs). "Nothing of the title's sizes itself by the host's card (its budgets are constants by console), so the bound is the layer's to keep." Figures are sampled once a frame; `--card-budget` can lower the budget [cardmem.rs:1-41, 92-105](../../crates/jaxe-gpu/src/cardmem.rs).
- Target: budget minus max(budget/16, 256 MiB), further capped by `JAXE_VRAM_TARGET_PCT` (50 to 95) or the automatic percentage; the comment cites 94% on 8 GB cards as close enough to the edge "to hang the device and drop textures in bulk" (attributed there to another fork's version) [cardmem.rs:119-144](../../crates/jaxe-gpu/src/cardmem.rs).
- Automatic profile by dedicated capacity in whole GiB (with 256 MiB tolerance): 1 to 9 GiB 88%, 10 to 11 GiB 90%, 12 GiB and up 92%; `JAXE_MEMORY_AUTO=0` disables; `JAXE_TEST_VRAM_GB` changes policy only [cardmem/auto.rs:21-53, 82-92](../../crates/jaxe-gpu/src/cardmem/auto.rs). The user-facing tier table matches and adds pool caps for small cards [release/MemoryManagement.md](../../release/MemoryManagement.md).
- Pressure levels drive trim cadence (`trim_ms`: 1 to 8 s by level and size) and are sampled about once a second [cardmem/auto.rs:1-4, 107-116](../../crates/jaxe-gpu/src/cardmem/auto.rs). `release/MemoryManagement.md` states: "The thresholds are initial tuning values pending measurements on the target cards".

**Order of giving memory back.**
- Classes: a cache is dropped first ("the kept mip textures... free space of the layer's heaps"); placeable copies go to PC memory (`may_place`: under nine tenths of the budget, four fifths on small budgets); the title's streaming demand is left to the title because "that budget stepped down while the world ran had the title retry refused loads tens of thousands of times a frame and shed slowly"; the rest is required [cardmem.rs:26-39, 73-90, 374-396](../../crates/jaxe-gpu/src/cardmem.rs).
- Residency priorities (default on): targets and card buffer heaps HIGH, shader-written resources elevated, streamed read-only textures NORMAL "so the system trims cold textures before hot targets", upload/read-back LOW. Motivation (authors' runs, with the cause marked as inferred): "runs on a 16 GB and an 8 GB card at or over the budget fell from about 25 to 5 and from 20 to 10 frames a second... That the system moved the targets is inferred, not measured." [residency.rs:1-50](../../crates/jaxe-gpu/src/residency.rs).

**The title's streaming pool.**
- `lower_budget` only lowers: "Only lower: one at or above the title's leaves the title's." On a card of 14 GiB or more with automatic memory on and no `JAXE_STREAM_FLOOR_MB`, the pool starts at the title's native size ("Preserve native detail on roomy cards until pressure actually occurs"); otherwise at the floor (3,600 MiB Series X, 2,000 MiB Series S), and a card under 10 GiB starts at a third of its memory [pager.rs:296-345, 427-441, 482-492, 593-606](../../crates/jaxe-gpu/src/pager.rs). The floor's rationale: "3600 for Series X, where 2000 left ground and trees missing" [pager.rs:593-594](../../crates/jaxe-gpu/src/pager.rs).
- With `JAXE_STREAM_AUTO` (on with automatic memory) the lowered pool moves in 256 MiB steps every 2 s, up "toward the title's own" while 2 GiB is spare under the target, never above the ceiling (`own` at 14 GiB or more, else a third of the card bounded by floor and `own`). Rationale in the comment: "A size fixed at launch was either too small for a card with room (fewer textures, more streaming work each frame) or too large for one shared with other programs." [pager.rs:435-441, 569-590](../../crates/jaxe-gpu/src/pager.rs). Unit tests use 6,236 MiB as the native pool in the Series X examples [pager.rs:2151-2159](../../crates/jaxe-gpu/src/pager.rs).

**The kept store and view residency.**
- `kept_limit(target, cap) = cap.unwrap_or((target / 24).clamp(128 << 20, 512 << 20))`; `JAXE_KEPT_MIPS_MB=<n>` overrides ("0: no ceiling") [mips.rs:3727-3747](../../crates/jaxe-gpu/src/mips.rs).
- `Store::trim` recomputes the limit and, with no explicit cap, halves it per pressure level above 1. The comment gives the history: "A ceiling on the kept side by the target, as a fork of this layer...: kept up to the card's target, a session's kept textures filled a 16 GB card where the fork's held near 6 GB" (the comment authors' observation) [mips.rs:2491-2539](../../crates/jaxe-gpu/src/mips.rs).
- View residency: `parse_view_residency` enables it when the variable is unset (`enabled.is_none() || …`), and the unit test is named `view_residency_defaults_on_and_clamps_tunables`; a doc comment nearby still says "Off by default" (stale). Defaults: `DEFAULT_VIEW_UNSEEN_FRAMES = 60` ("~1.33 s at 45 fps / 1.0 s at 60 fps"), maximum 36,000; `DEFAULT_VIEW_KEEP_LEVELS = 2`, i.e. levels with `first >= 2` are kept while `first = 0, 1` ("which hold 93.75% of mip-chain bytes") are evicted by age; reuse doubles the deadline up to twice [mips.rs:3792-3955](../../crates/jaxe-gpu/src/mips.rs). docs/frame-work.md confirms "With view residency enabled (default, disable via `JAXE_VIEW_RESIDENCY=0`)" and that `JAXE_SAMPLER_FEEDBACK` extends the deadline for recently bound fine textures [docs/frame-work.md](../../docs/frame-work.md).
- `evict_unseen` runs from the store's per-submission pass and is driven by frame age, not by pressure level or headroom [mips.rs:2543-2568, 2607-2618](../../crates/jaxe-gpu/src/mips.rs).
- `JAXE_SMART_TRIM` (off in the engine unless set; the launcher sets it on RDNA) trims toward a goal with a 256 MiB floor [mips.rs:3750-3790](../../crates/jaxe-gpu/src/mips.rs), [release/jaxe.ps1:885-900](../../release/jaxe.ps1).

**Host RAM.**
- `JAXE_MEMORY_SAVER` is automatically on at 24 GiB of RAM or less; the comment records that "on 32 GiB its short lifetimes evicted copies the card then had no room to take back" [memory_saver.rs](../../crates/jaxe-gpu/src/memory_saver.rs).

**Recorded observations that bound the idea.**
- Launcher comment (its authors' observation): "2026-12-16: alias sharing + managed stream pool + capped trim measured +8% fps on RX 9000, but the user saw textures stay blurry (streaming starved): the frames came from textures not loading. Not a default." [release/jaxe.ps1:885-900, 1775-1792](../../release/jaxe.ps1).
- One recorded A/B (its authors' run) reports a minimum sampled VRAM headroom of 3,511 and 3,431 MiB in its two arms [docs/rendering-cache-ab.md:26](../../docs/rendering-cache-ab.md).

### Inferences

- On a 16 GB card the target is about 92% of the budget, so `target / 24` is above 512 MiB and the kept store sits at its 512 MiB clamp; on a 24 GB card it is the same 512 MiB. The cap is a fixed constant in practice for every card from about 12 GB up, however many GiB are free.
- The age-based eviction of the two finest levels after about one second unseen is a memory-saving policy with a streaming cost: looking away and back, a camera cut and return, a U-turn or a second lap re-streams the same fine mips. On a card with several GiB of headroom that work is avoidable, and avoiding it also shows full-resolution mips sooner (a quality gain, never a loss).
- The headroom figure in docs/rendering-cache-ab.md (about 3.4 GiB minimum in that run) suggests there are configurations where several GiB sit unused while the kept store is held to 512 MiB; this is one run of unknown generality.
- Guard rails are already in the design: the kept store is class `Cache` and is the first thing trimmed, and the limit halves per pressure level, so a larger limit conditioned on pressure level 0 and a headroom margin would give memory back in the existing order. The recorded "filled a 16 GB card" history says an uncapped store is unsafe; a headroom-proportional cap is the middle ground.
- The title's own pool cannot be raised above its console value by any existing code path. Raising it would be a way to "keep more resident than the console" at the title level, but the title's structures and arena window are sized by console constants, so this is a high-risk research item, not a tuning knob.

### Gaps

- No recorded counts of kept-store hits versus re-streams (`FROM_KEPT`, `NOT_FOUND`, `VIEW_EVICTED`) on a repeated traversal, so the share of streaming work that is avoidable re-streaming is unknown.
- VRAM actually used at Series X detail on 12, 16 and 24 GB cards over a long session is not documented beyond the single headroom figure above.
- `cardmem/radeon.rs`, `cardmem/rx6000.rs`, `residency.rs` beyond its header, `memory.rs`, `pager.rs` beyond the budget code, and `apps/jaxe/src/heap_events.rs` beyond its header were not read; card-specific budget quirks in those files are not covered.
- Whether heap fragmentation (kept textures pinning 64 MiB blocks) grows with a larger kept store was not analyzed.

---

## Key Question 5: What do the documented experiments say is still unsolved?

### Takeaway

Every streaming and memory experiment in the docs is either default-on without recorded Jaxe frame-time evidence, or opt-in pending evidence; the two that were measured (copy slot reuse and tight copy placement) were inconclusive or negative for p99, and the automatic memory thresholds are explicitly unvalidated on physical 6 and 8 GiB cards.

### Cited Findings

- docs/stream-bursts.md (`JAXE_AIM_STREAMING`, default on; targets aiming and shootouts): "Upstream measurements do not establish an FPS improvement in Jaxe." [docs/stream-bursts.md](../../docs/stream-bursts.md).
- docs/stream-work.md (eleven experiments, default on, group switch `JAXE_STREAM_WORK=0`): its validation section still requires matched evidence; "An enabled switch alone does not establish that its workload ran" [docs/stream-work.md](../../docs/stream-work.md).
- docs/frame-work.md (`JAXE_FRAME_WORK` group and independent switches, default on): "Performance needs separate measurements on Jaxe." [docs/frame-work.md](../../docs/frame-work.md).
- docs/hybrid-mip-allocation.md (`JAXE_MIP_TILES`, off): on an RX 9070 XT all six native 2048x2048 BC7 test cases used ordinary placements, i.e. the pool was bypassed (the doc authors' test); "Keep the experiment opt-in until matched gameplay evidence supports a change." [docs/hybrid-mip-allocation.md](../../docs/hybrid-mip-allocation.md).
- docs/vodka-077.md (the doc authors' measurements; RX 9070 XT 16 GB, driver 26.12.1, Series S 1080p FSR Quality, built-in 4,698.6 m route, `JAXE_DRIVE_SPEED=60`): copy slot reuse under an 8 GB policy gave FPS 44.89/46.78/47.39/47.34 and p99 39.31/35.06/34.21/32.9 ms for off/on/on/off, with the two controls differing by 2.45 FPS against a 0.97 FPS effect, so inconclusive. Tight placement cut mean copy memory from 664.6 to 346.3 MiB and local VRAM from 6,986 to 6,683 MiB at 88%, but "Mean lap p99 worsened from 34.3 to 37.2 ms. The faster tight lap included a 468 ms hitch... The cause remains unclear. These runs show memory savings without a demonstrated frame-time improvement." Outstanding: physical 8 GB tests, long sessions, visual comparisons [docs/vodka-077.md](../../docs/vodka-077.md).
- docs/rebar.md: `JAXE_STAGED_UPLOAD_BATCH=1` is enabled by the launcher on supported discrete RX 6000/7000, yet "One cold staged run showed two additional long frames"; the direct object and geometry switches are experimental [docs/rebar.md](../../docs/rebar.md).
- docs/radeon-streaming.md: texture preparation is "One background read at a time per address"; the page describes diagnostics rather than results [docs/radeon-streaming.md](../../docs/radeon-streaming.md).
- release/MemoryManagement.md: "The thresholds are initial tuning values pending measurements on the target cards" and the feature "needs validation across GPU capacities, especially on physical 6 and 8 GiB cards" [release/MemoryManagement.md](../../release/MemoryManagement.md).
- release/RX6000.md is mostly shader and crash guards; its memory content is that automatic memory management uses the dedicated capacity and that `-Rx6700Test` applies the 12 GB policy with a 10,240 MiB test budget [release/RX6000.md](../../release/RX6000.md).
- docs/rendering-cache-ab.md (its authors' run): "Average route FPS rose 1.67%... The cause of the difference remains open." and "The release builds omitted the optional `bench` feature, so the requested perf CSV was unavailable", so full-lap p95/p99/p99.9 were not available for that comparison [docs/rendering-cache-ab.md:30-32](../../docs/rendering-cache-ab.md).
- docs/linux-findings.md: "Nothing here has been measured on Windows yet." It also gives a method for small effects: toggling a change every 24 frames within one lap brought the error down to 0.015 to 0.045 ms (its authors' figure) [docs/linux-findings.md](../../docs/linux-findings.md).

### Inferences

- The open problem is evidence, not mechanisms: a large stack of streaming changes is on by default with no matched tail measurement per switch, so it is not known which of them help p99/p99.9, which are neutral and which (like tight placement) may hurt. A per-switch ABBA sweep with `compare.py --variable` on the stress drive is a prerequisite for ranking new work.
- The unexplained 468 ms hitch under tight placement and the "two additional long frames" under staged batching are the only recorded tail regressions in this area; both are on paths that are active by default on some cards, so they deserve a repeat before new work is layered on top.
- Aiming and shootouts (the target of `JAXE_AIM_STREAMING`) have no recorded benchmark scenario; the drive benchmark exercises traversal, not combat.

### Gaps

- I did not read the upstream issue tracker or PR discussions; "unsolved" here means unsolved according to the docs in the tree.
- docs/cpu.md, docs/record-pool.md and docs/rdna4-rendering.md were seen only through greps; anything they record about streaming tails beyond the quoted lines is not covered.

---

## Key Question 6: Which related switches are opt-in or card-specific, and why?

### Takeaway

The streaming and upload scheduling switches are on by default for everyone; what is opt-in or card-specific is almost entirely memory shape (heap sizes, trim, sharing, copy packing), direct uploads over ReBAR, and the experimental tiled mip allocator, each held back either for missing evidence or because it trades memory against something else on particular cards.

### Cited Findings

Default semantics: `frame_feature` and `env_bool` treat an unset variable as on, and `0`/`off` as off [crates/jaxe-core/src/config.rs:103, 127](../../crates/jaxe-core/src/config.rs), [perf_flags.rs:10-33](../../crates/jaxe-gpu/src/perf_flags.rs).

| Switch | Default | Scope | Why (as documented) | Source |
|---|---|---|---|---|
| `JAXE_STREAM_WORK` group (`JAXE_RECLAIM_TEXTURES`, `JAXE_COPY_FIRST_USE`, `JAXE_UPLOAD_BUDGET`, `JAXE_WC_AVX2`, `JAXE_BC7_PACKED`, …) | on | all cards | default-on experiments, group off with `=0` | [docs/stream-work.md](../../docs/stream-work.md) |
| `JAXE_AIM_STREAMING` | on | heap stock only on devices with GPU upload heaps | aiming/shootout bursts | [docs/stream-bursts.md](../../docs/stream-bursts.md) |
| `JAXE_TEXTURE_QUEUE`, `JAXE_POOL_REFILL`, `JAXE_SAMPLER_FEEDBACK`, `JAXE_FRAME_WORK` | on | all | frame scheduling experiments | [docs/frame-work.md](../../docs/frame-work.md) |
| `JAXE_UPLOAD_AHEAD`, `JAXE_UPLOAD_ARENA_AHEAD`, `JAXE_UPLOAD_ARENA_SHARED` | on | all | early send of ready uploads; arena refill | [perf_flags.rs:147-158, 260-263](../../crates/jaxe-gpu/src/perf_flags.rs) |
| `JAXE_VIEW_RESIDENCY` (+ `JAXE_VIEW_UNSEEN_FRAMES`=60, `JAXE_VIEW_KEEP_LEVELS`=2) | on in the engine; launcher also sets it on RDNA | all | age eviction of fine mips to save VRAM | [mips.rs:3792-3899](../../crates/jaxe-gpu/src/mips.rs) |
| `JAXE_KEPT_MIPS_MB` | unset: 128 to 512 MiB by target | all | cap after a session "filled a 16 GB card" | [mips.rs:2508-2515, 3727-3747](../../crates/jaxe-gpu/src/mips.rs) |
| `JAXE_SMART_TRIM` | off; launcher on for RDNA 2/3/3.5/4 | Radeon via launcher | launcher comment credits the RDNA set with "more frames and about 1.2 GB less video memory, textures load as before" (its authors' RX 9070 XT bench) | [release/jaxe.ps1:885-900, 1775-1792](../../release/jaxe.ps1) |
| `JAXE_COMPACT_HEAPS` (`JAXE_CARD_HEAP_MB`, `JAXE_TEX_BLOCK_MB`) | off; launcher on for RDNA | Radeon via launcher | less unused heap slack; "With all unset, behaviour is byte-identical to upstream" | [heaps.rs:75-141](../../crates/jaxe-gpu/src/heaps.rs) |
| `JAXE_OBJECT_DIRECT` | off; launcher on for RDNA | ReBAR devices | direct buffer objects in GPU upload heaps; experimental | [docs/rebar.md](../../docs/rebar.md) |
| `JAXE_PIECES_DIRECT` | off (launcher setting "DirectPieces") | ReBAR devices | "Off by default while measured" | [release/jaxe.ps1:960, 9258](../../release/jaxe.ps1) |
| `JAXE_COPY_ON_GRAPHICS` | off; launcher on for RDNA | Radeon via launcher | host buffer/piece copies on the graphics queue | [host.rs:460-470](../../crates/jaxe-gpu/src/host.rs) |
| `JAXE_FEED_DIRECT` | auto; launcher sets `1` | ReBAR devices | direct feed of the graphics heap | [docs/rebar.md](../../docs/rebar.md) |
| `JAXE_STAGED_UPLOAD_BATCH` | launcher on for supported discrete RX 6000/7000 | RX 6000/7000 | joint copy submission for staged transfers; "One cold staged run showed two additional long frames" | [docs/rebar.md](../../docs/rebar.md), [docs/scene-diagnostics.md:9-19](../../docs/scene-diagnostics.md) |
| `JAXE_UPLOAD_RESERVE_MB` | 0 (off) | ReBAR devices | headroom check for new GPU upload allocations | [docs/rebar.md](../../docs/rebar.md) |
| `JAXE_ALIAS_SHARE` | launcher: `0` at 16 GB or more, else `1` on RDNA | by VRAM | saves memory on smaller cards; kept off on large cards | [release/jaxe.ps1:885-900](../../release/jaxe.ps1) |
| `JAXE_PACK_COPIES` | automatic on AMD cards under the share line | short-of-memory AMD | "Packing saves memory and nothing else" | [copyheaps.rs:26-28](../../crates/jaxe-gpu/src/copyheaps.rs) |
| `JAXE_COPY_SLAB_REUSE`, `JAXE_COPY_TIGHT` | on / automatic where the device supports tight alignment | all / capable devices | memory savings; no demonstrated frame-time gain | [docs/vodka-077.md](../../docs/vodka-077.md), [heaps/copies.rs:70-90](../../crates/jaxe-gpu/src/heaps/copies.rs) |
| `JAXE_MIP_TILES` | off | tiled-resource tier 2+, single 2D BC textures | experimental; keep opt-in until gameplay evidence | [docs/hybrid-mip-allocation.md](../../docs/hybrid-mip-allocation.md) |
| `JAXE_HEAP_RELEASE_THREAD` | off; not set by the launcher (grep) | all | background release of emptied heaps | [heaps.rs:470-485](../../crates/jaxe-gpu/src/heaps.rs) |
| `JAXE_MEMORY_SAVER` | automatic at 24 GiB RAM or less | by RAM | faster return of idle CPU-side allocations; hurt on 32 GiB | [memory_saver.rs](../../crates/jaxe-gpu/src/memory_saver.rs) |
| `JAXE_MEMORY_AUTO`, `JAXE_VRAM_TARGET_PCT`, `JAXE_STREAM_AUTO`, `JAXE_STREAM_FLOOR_MB`, `JAXE_STREAM_PRESSURE_MB`, `JAXE_STREAM_KEEP_TOTAL`, `JAXE_STREAM_LOAN` | automatic by capacity tier | by VRAM | budget policy | [release/MemoryManagement.md](../../release/MemoryManagement.md), [pager.rs:296-345, 396-407, 569-606](../../crates/jaxe-gpu/src/pager.rs) |
| `JAXE_RESIDENCY_PRIORITY`, `JAXE_RESIDENCY_TUNE`, `JAXE_ASYNC_RESIDENT` | on | all (matter only under eviction) | keep targets resident; async paging of committed textures | [residency.rs:1-50](../../crates/jaxe-gpu/src/residency.rs), [paging.rs:55-70](../../crates/jaxe-gpu/src/paging.rs) |
| `JAXE_DSTORAGE_WORKERS` | auto: a quarter of the processors | by CPU | unpack workers | [crates/jaxe-hle/src/modules/dstorage.rs:849-864](../../crates/jaxe-hle/src/modules/dstorage.rs) |
| `JAXE_UPLOAD_JOURNAL`, `JAXE_VRAM_TRACE`, `JAXE_FRAME_TRACE` | off | diagnostics | add work; keep off in timed runs | [uploadjournal.rs](../../crates/jaxe-gpu/src/uploadjournal.rs), [docs/frame-lab.md](../../docs/frame-lab.md) |

The launcher's lighting-capture mode removes `JAXE_SMART_TRIM`, `JAXE_COMPACT_HEAPS`, `JAXE_VIEW_RESIDENCY`, `JAXE_OBJECT_DIRECT` and `JAXE_COPY_ON_GRAPHICS` again [release/jaxe.ps1:1775-1792](../../release/jaxe.ps1).

### Inferences

- A benchmark started without the launcher (bare `jaxe run`) and one started through it differ in at least five memory and upload switches on RDNA cards; any matched test must fix which environment both arms use, or its result does not transfer to what players run.
- The pattern "opt-in in the engine, on in the launcher for RDNA" means the engine default and the shipped default differ; candidate changes should be compared against the launcher-effective configuration for the card.

### Gaps

- docs/runtime-switches.md lists names and consumers without defaults; defaults above come from the code or docs cited, and switches whose getter I did not read (`JAXE_TEXTURE_ALLOC_INFO_CACHE`, `JAXE_DIRECT_UPLOADS`, `JAXE_RESOLVE_UPLOADS`, `JAXE_HEAPFEED_BATCH`, `JAXE_OWNED_SLAB`, `JAXE_OVERBUDGET_RECLAIM`, `JAXE_VRAM_RECLAIM`, `JAXE_RECYCLE_PRIORITY`, `JAXE_TILES_AFTER_COPIES`, `JAXE_RT_WHOLE`, `JAXE_DSTORAGE_STAGING_MB`, `JAXE_DSTORAGE_CACHE_GB`, `JAXE_DSTORAGE_PARALLEL_READS`) are left out of the table rather than guessed.
- The exact launcher conditions per card series beyond the cited line ranges were not re-read.

### Candidate changes (all hypotheses; nothing measured here)

Shared test frame from `.agents/skills/jaxe-performance/references/protocol.md`: release build with `--features bench`, `JAXE_DRIVE_BENCH=1`, `JAXE_PERF_LOG=1`, two ABBA blocks (A1 B1 B2 A2 / A3 B3 B4 A4), scored with `compare.py` on p50/p95/p99/p99.9 and hitches at 50/100/500 ms; streaming and memory claims additionally need a physical pressure case plus a roomy control, a repeated traversal, a soak (`JAXE_DRIVE_LAPS=5` or more with `tools/drive_soak.py`), the default 20 m/s drive and the 50 m/s stress drive as separate comparisons, and a separate visual review (A, unchanged A, B). "Smallest test" below names only what is specific to the candidate.

**C1. Scale the kept-mip store and the view-residency age with real VRAM headroom.**
- Prior art: exists as opt-in knobs (`JAXE_KEPT_MIPS_MB`, unset means 128 to 512 MiB; `JAXE_VIEW_UNSEEN_FRAMES`, default 60; `JAXE_VIEW_KEEP_LEVELS`, default 2; `JAXE_VIEW_RESIDENCY`, default on). A headroom-adaptive default is new. An uncapped store was tried and rejected (comment at mips.rs:2508-2509).
- Mechanism: while pressure level is 0 and the room under the target exceeds a margin (for example 2 GiB, the same figure the pool worker uses), let the kept limit be a share of that room instead of the 512 MiB clamp, and lengthen or suspend the 60-frame age eviction of fine levels; fall back to today's values as soon as room shrinks. The store is already class `Cache` and trimmed first.
- Location: mips.rs:2491-2539, 2543-2568, 3727-3747, 3792-3899; cardmem.rs:119-158.
- Expected tail effect: fewer storage reads, detiles, texture creations, uploads and card copies on look-back, camera cuts, U-turns and repeat routes, so fewer burst submissions. Confidence: medium for repeated traversal, low for first visits (no effect expected there).
- Quality: equal or better (fine mips are available sooner on return).
- Risk: VRAM growth pushing the card to its target and triggering pressure reductions, block fragmentation from long-lived kept textures, interaction with frame generation reserves. The history of filling a 16 GB card applies.
- Effort: S to test with existing switches; M for an adaptive default.
- Smallest test: same binary, `compare.py --variable JAXE_KEPT_MIPS_MB` (A unset, B for example 2048) and separately `--variable JAXE_VIEW_UNSEEN_FRAMES` (60 versus for example 600) on a two-lap route (`JAXE_DRIVE_LAPS=2` or more) on a 16 GB card; control arm under pressure with `JAXE_TEST_VRAM_GB=8 --card-budget 7168`; record kept-store hits versus misses, view evictions, over-target samples and peak local VRAM; soak for growth.

**C2. Keep read and detile off the submission thread during bursts.**
- Prior art: new for worker capacity (the pool is a fixed four threads). Related default-on work: `JAXE_UPLOAD_AHEAD`, shortest-first ordering in the first eight reads.
- Mechanism: size the `jaxe-textures` pool by logical processors (or let idle storage or shadow workers take reads) so that the drain rarely has to read and detile inline; optionally raise worker priority only while a drain is blocked on them.
- Location: texevents.rs:1608-1663 (pool), 5048-5133 (drain), 1102-1115 (drain wait).
- Expected tail effect: lower p99.9 on bursts if drain-side reads are a material share of long submissions. Confidence: low to medium; the share is unknown.
- Quality: neutral.
- Risk: more workers compete with the title's threads, storage unpack workers and shader compilation; could worsen tails on 6 to 8 core CPUs.
- Effort: S.
- Smallest test: first one traced 50 m/s stress drive on the unchanged build reading the hitch trace's "bytes read at drain" and `hitch attribution` texture-submission time; only if those are material, two builds (four workers versus scaled) in ABBA on both drive speeds, on an 8-core and a 16-core CPU.

**C3. Pre-create texture blocks and buffer heaps off-thread.**
- Prior art: new for texture blocks and 128 MiB buffer heaps. The pattern exists for upload arenas (two spares, refill at a quarter), scratch chunks and command lists (`JAXE_POOL_REFILL`) and 256 KiB upload heaps (`JAXE_AIM_STREAMING`).
- Mechanism: when a texture pool's current block passes a fill threshold and `may_grow` would allow another, have a background thread create the next block so the allocation that crosses the boundary finds room; same for the Upload and Card kinds beyond the single idle spare.
- Location: d3d12ma/shim.cpp:210-268; texheap.rs (`texture()`); heaps.rs:320-420; cardmem.rs:144-158, 356-372.
- Expected tail effect: removes an occasional multi-millisecond heap creation from a worker, the drain or a bind. Confidence: low; frequency and cost are unmeasured, and not-zeroed texture blocks may already be cheap.
- Quality: neutral.
- Risk: one extra block of VRAM per pool; must respect the target and pressure level; allocator API constraints.
- Effort: M.
- Smallest test: count heap creations per minute by thread on a stress drive (existing `made::at`, `RECREATED`, `OWN_HEAP`, `PAST_TARGET`); if any land on the drain or a title thread inside hitch windows, ABBA with the spare on and off.

**C4. Not-zeroed heaps where every byte is written by the taker.**
- Prior art: already the case for D3D12MA texture pools; new for `heaps.rs` kinds and the own-heap texture path.
- Mechanism: add `D3D12_HEAP_FLAG_CREATE_NOT_ZEROED` for Upload, ReadBack, Card and CardTilesFixed heaps and for own-heap textures that are fully uploaded; keep zeroing for the copy pools, `ownedslab`, the 256 KiB copy heaps and anything read before it is written.
- Location: heaps.rs:320-357 (flags at 354); d3d12ma/shim.cpp:227-231.
- Expected tail effect: cheaper creation of 128 MiB (or 32 MiB compact) heaps when they are made or re-made during play. Confidence: low to medium; depends on how often heaps are re-created and on what the driver does with the flag.
- Quality: neutral if the write-every-byte contract holds; a violation would show stale data, so it needs the visual review.
- Risk: correctness on any taker that relies on zeroes (render targets or shader-written buffers must be excluded); OS and device interface support.
- Effort: S.
- Smallest test: ABBA with the flag behind a temporary switch, plus the heap-recreation counters; a diagnostics run to confirm no taker reads unwritten bytes.

**C5. Remove zero-fill and allocation churn from transient upload buffers.**
- Prior art: new. (`6fdffd1` moved the allocation out of the registry lock but kept it zeroed.)
- Mechanism: recycle mip read buffers by size class or allocate them uninitialized where the storage read overwrites every byte; do the same for the thread-local read buffer growth and the BC7 miss `Vec`.
- Location: mips.rs:447-452, 784-871; texevents.rs:1548, 1994-2030.
- Expected tail effect: one fewer pass over each streamed mip's bytes on the title's stream-tick thread and less large-allocation traffic in the global allocator during bursts. Confidence: low to medium.
- Quality: neutral.
- Risk: a short or failed read must not expose stale bytes as texture data; failure paths need explicit zeroing.
- Effort: S to M.
- Smallest test: ABBA on the 50 m/s stress drive; look at stream-tick thread time and at `hitch attribution` blocking time.

**C6. `JAXE_HEAP_RELEASE_THREAD=1` (existing opt-in, not enabled anywhere).**
- Prior art: exists as an opt-in switch, default off; the code comment says the launcher enables it per card series, but no launcher line sets it.
- Mechanism: emptied heaps are destroyed on a below-normal-priority thread, at most 256 MiB waiting and only under the target.
- Location: heaps.rs:470-560.
- Expected tail effect: removes heap teardown from the thread that returned the last piece. Confidence: low to medium; teardown cost on the target drivers is unrecorded.
- Quality: neutral.
- Risk: up to 256 MiB of VRAM returned later.
- Effort: S (test only).
- Smallest test: `compare.py --variable JAXE_HEAP_RELEASE_THREAD` on the stress drive and under the 8 GB pressure policy.

**C7. BC7 row-cache admission.**
- Prior art: the cache is default on (`JAXE_BC7_ROWS=0` disables); an admission policy is new.
- Mechanism: on a first sighting of a hash, detile straight into upload memory and remember only the hash; allocate and store the rows on the second sighting, so one-off textures pay two passes instead of four.
- Location: texevents.rs:1520-1559.
- Expected tail effect: lower CPU cost per first-visit burst if the miss rate is high. Confidence: low; depends on the hit rate.
- Quality: neutral (byte-identical output).
- Risk: lower hit rate for content seen exactly twice.
- Effort: S.
- Smallest test: `compare.py --activity $run --require mip_hits` on existing runs to read hit and miss counts; then ABBA of `JAXE_BC7_ROWS` on and off as a bound on what the cache is worth, before changing it.

**C8. `JAXE_PIECES_DIRECT=1` for streamed geometry on ReBAR cards.**
- Prior art: exists as an opt-in switch, default off, "Off by default while measured".
- Mechanism: a geometry making writes its bytes into card memory at once; no copy, no ordering of the copy queue behind the host queues, no room wait.
- Location: pieces.rs:751-770, 955-995, 1041-1066; host.rs:12921-13015.
- Expected tail effect: fewer cross-queue waits and less upload traffic when many geometry buffers arrive at once. Confidence: low to medium; on RDNA the launcher already routes these copies to the graphics queue.
- Quality: neutral.
- Risk: any CPU read-back from write-combined memory is catastrophic (the Linux "7 fps" lesson); GPU upload heap budget; driver maturity.
- Effort: S (test only).
- Smallest test: `compare.py --variable JAXE_PIECES_DIRECT` with the launcher-effective environment for the card, both drive speeds, checking the pieces' counters for reads of written pieces.

**C9. Larger or earlier upload-arena supply.**
- Prior art: default-on refill at a quarter with two spares; scaling is new.
- Mechanism: more spares or an earlier refill threshold on systems with ample RAM, so no reader ever waits 100 ms or creates a 32 MiB arena inline.
- Location: texevents.rs:1770-1773, 1800-1805, 1835-1953.
- Expected tail effect: removes a possible 100 ms stall. Confidence: low; it may never fire.
- Quality: neutral. Risk: 64 MiB or more extra system memory. Effort: S.
- Smallest test: count `Short::Wait` and `Short::Make` occurrences on a stress drive; change only if non-zero.

**C10. Mip promotions without a texture per change on roomy cards.**
- Prior art: `JAXE_MIP_TILES` is the existing opt-in (off; bypassed on the RX 9070 XT in its doc's test; doc says keep opt-in). A full-chain-allocation variant is new.
- Mechanism: allocate the full chain once for textures that are being promoted and only upload new levels and retarget the view, removing the new placed resource, the card copies of kept levels and one descriptor exchange per promotion.
- Location: mips.rs:2101-2231; host.rs:10496-10543; host/mip_tiles.rs.
- Expected tail effect: less work per promotion burst. Confidence: low.
- Quality: neutral.
- Risk: VRAM (a texture held at a coarse level would reserve its fine levels), ordering, large change surface.
- Effort: L.
- Smallest test: measure how much of texture-submission time in hitch windows is `Op::Copy` and drain-side creation before designing anything.

**C11. Dedicated COPY queue for mip-handle uploads.**
- Prior art: new; today only fresh event textures use it (`copy_queue()` excludes mip handles).
- Location: texevents.rs:669-671; host/stream_copy.rs.
- Expected tail effect: takes mip uploads off the graphics queue. Confidence: low; on RDNA the launcher deliberately routes buffer copies to the graphics queue, which hints that a second queue is not a win there.
- Quality: neutral. Risk: ordering against card copies and views; cross-queue waits. Effort: M.
- Smallest test: none until C2's trace shows graphics-queue upload time in hitch windows.

**C12. Shard or shorten the global `placed` event lock.**
- Prior art: new (`JAXE_PAGE_SHARDS` shards a different structure).
- Location: texevents.rs:1968, 2175-2324.
- Expected tail effect: less serialization of title threads when thousands of views arrive per second. Confidence: low; contention is unmeasured.
- Quality: neutral. Risk: registry consistency. Effort: M.
- Smallest test: lock time from `hitch attribution` on a stress drive.

**C13. Let the title's streaming pool exceed its console size on large cards.**
- Prior art: new; the code only ever lowers it ("Only lower").
- Location: pager.rs:296-345, 435-441.
- Expected tail effect: the title would evict less and re-request less. Confidence: very low.
- Quality: equal or better if it works.
- Risk: high; the title's structures, categories and arena window are console constants, and a stepped budget once made the title retry refused loads "tens of thousands of times a frame".
- Effort: L (reverse-engineering).
- Smallest test: none proposed; research item only.

### Excluded: quality trade-off

These would or could show less than the Series X picture and are excluded from the ranking:

- A per-frame cap or deferral of required texture uploads past the submission that publishes them (a lower mip shown for longer than on the console).
- Lowering the title's streaming pool or its floor below the console value on cards that have room (`JAXE_STREAM_FLOOR_MB` lower; the floor of 2,000 MiB on Series X "left ground and trees missing").
- The pressure-driven texture-detail reductions and the player's texture detail setting (streamed textures one or two levels below the title's choice) used as a performance measure rather than as an emergency response.
- Lowering `JAXE_VRAM_TARGET_PCT` as a tuning step (earlier pressure, hence earlier detail reductions).
- The combination "alias sharing + managed stream pool + capped trim" on RX 9000 that measured +8% FPS in the launcher authors' test because "the frames came from textures not loading".
- Forcing `JAXE_ALIAS_SHARE=1` on cards of 16 GB or more, which the launcher deliberately leaves off there.
- Shorter view-residency deadlines, fewer kept levels (`JAXE_VIEW_KEEP_LEVELS` below its default) or a smaller kept store on cards that are not under pressure (more re-streaming, fine mips arrive later).
- Dropping `Short::Wait` / drain waits by showing a texture before its bytes arrive.

### Candidates

Ranked by expected effect on frame-time tails (p99/p99.9, hitches); every entry is an untested hypothesis and the order reflects judgement from code reading only.

| Rank | Candidate | Prior-art label | Expected tail effect (confidence) | Quality | Risk | Effort | Smallest confirming test |
|---|---|---|---|---|---|---|---|
| 1 | C1 Headroom-scaled kept-mip store and view-residency age | Opt-in knobs exist (`JAXE_KEPT_MIPS_MB` unset = 128 to 512 MiB; `JAXE_VIEW_UNSEEN_FRAMES` = 60); adaptive default new; uncapped store tried and rejected | Fewer re-stream bursts on look-back, cuts, repeat routes (medium on repeats, low on first visits) | Equal or better | VRAM growth to target, fragmentation | S test / M default | `--variable JAXE_KEPT_MIPS_MB` and `--variable JAXE_VIEW_UNSEEN_FRAMES`, 2+ laps, roomy card plus 8 GB policy control, soak |
| 2 | C2 Keep read/detile off the submission thread (scaled workers) | New (pool fixed at 4) | Lower p99.9 in bursts if drain reads are material (low to medium) | Neutral | CPU contention on small CPUs | S | Trace "bytes read at drain" on 50 m/s drive, then ABBA 4 vs scaled |
| 3 | C3 Background spare texture block / buffer heap | New (pattern exists for arenas, lists, 256 KiB heaps) | Removes inline heap creation from drain/bind/worker (low) | Neutral | Extra block of VRAM per pool | M | Heap creations per minute by thread, then ABBA |
| 4 | C4 Not-zeroed heaps for fully written kinds | New outside D3D12MA pools | Cheaper 128 MiB heap creation (low to medium) | Neutral if contract holds | Stale data if a taker reads unwritten bytes | S | Switch-gated ABBA plus recreation counters and visual review |
| 5 | C5 No zero-fill / pooled transient read buffers | New | One fewer pass per streamed mip on the stream-tick thread (low to medium) | Neutral | Failure paths must still zero | S to M | ABBA on stress drive, stream-tick time |
| 6 | C6 `JAXE_HEAP_RELEASE_THREAD=1` | Opt-in exists, default off, not set by launcher | Removes heap teardown from frame threads (low to medium) | Neutral | Up to 256 MiB returned later | S | `--variable JAXE_HEAP_RELEASE_THREAD`, roomy and 8 GB policy |
| 7 | C8 `JAXE_PIECES_DIRECT=1` | Opt-in exists, default off ("while measured") | Fewer geometry copies and cross-queue waits (low to medium) | Neutral | Read-back from write-combined memory, driver | S | `--variable JAXE_PIECES_DIRECT` with launcher-effective environment |
| 8 | C7 BC7 row-cache admission | Cache default on; admission new | Lower CPU per first-visit burst if misses dominate (low) | Neutral | Lower hit rate for twice-seen content | S | Read hit/miss counters, bound with `JAXE_BC7_ROWS` ABBA |
| 9 | C9 More/earlier upload arenas | Default-on refill; scaling new | Removes a possible 100 ms stall (low; may never fire) | Neutral | Extra RAM | S | Count arena waits and inline makes |
| 10 | C12 Shard the `placed` event lock | New | Less title-thread serialization (low) | Neutral | Registry consistency | M | Lock time in `hitch attribution` |
| 11 | C10 No texture-per-change on roomy cards | `JAXE_MIP_TILES` opt-in off (keep opt-in per doc); full-chain variant new | Less work per promotion burst (low) | Neutral | VRAM, ordering, large change | L | Share of `Op::Copy` and drain creation in hitch windows |
| 12 | C11 COPY queue for mip-handle uploads | New | Mip uploads off the graphics queue (low) | Neutral | Ordering, cross-queue waits | M | Only after C2's trace |
| 13 | C13 Title pool above console size | New ("Only lower" today) | Less title-side eviction (very low) | Equal or better if it works | High (console-sized title structures) | L | Research only |
