# Asset IO and decompression as a source of streaming hitches (Jaxe HEAD ea616ed, notes of 2026-12-25)

Scope: read-only code audit of the DirectStorage/file layer plus external research. Nothing was built or measured here; every proposal is a hypothesis. Measured numbers are quoted only from the cited source, with whose measurement and hardware. Local sources are cited as `path:line` relative to the repository root. Crate sources were read from the published crates.io tarballs (linked through docs.rs source pages).

## 1. Internal: path from a title read request to decompressed bytes (threads, queues, priorities, copies, buffering, batching, cancellation, completion)

### Takeaway
Every DirectStorage request is served by one pool of 2-8 unpinned `dstorage N` threads at below-normal priority that each do a blocking buffered read, inflate and/or BCPack-decode straight into the (write-guarded) title destination, and publish completion by storing a status word that the title finds with a `Sleep(1)` poll. Nothing is decoded on a title thread, but the workers share user-mode locks with frame threads, run on any logical processor (including SMT siblings of frame threads), and the cache-writer thread runs at normal priority; cancellation is not implemented.

### Cited Findings

Opening and buffering mode
- `IDStorageFactoryX::OpenFile` is `open_file`: it opens through the layer's `CreateFileW` with `GENERIC_READ`, `FILE_SHARE_READ`, `OPEN_EXISTING` and **flags 0**: a buffered, synchronous handle with no `FILE_FLAG_NO_BUFFERING`, `FILE_FLAG_OVERLAPPED`, `SEQUENTIAL_SCAN` or `RANDOM_ACCESS` hint — `crates/jaxe-hle/src/modules/dstorage.rs:131-147`.
- Each worker gets its own handle per archive, created lazily on that worker's first read of the archive with `ReOpenFile(handle, GENERIC_READ, FILE_SHARE_READ, 0)` (again buffered, synchronous); on by default, `JAXE_DSTORAGE_PARALLEL_READS=0` shares one handle — `dstorage.rs:331-359`, `dstorage.rs:909-911`, `docs/cpu.md` ("DirectStorage while driving" table).
- Reads are `seek_read` loops (`read_exact_with`), i.e. one blocking positional read per request per worker; there is no overlapped IO, IOCP, IoRing or memory mapping anywhere in the path, and no read-ahead of the layer's own — `dstorage.rs:1938-1990`.
- The title's own Win32 file calls are passed to the host with the title's flags unchanged (`CreateFileW`), so their buffering mode is whatever the title asked for — `crates/jaxe-hle/src/modules/files.rs:256-275`.

Queues, batching and scheduling
- The title creates queues with a priority; the layer maps it to three classes (low, normal, high; real-time clamps to high) — `dstorage.rs:1180-1199` (`class: priority.clamp(-1, 1)...`).
- `EnqueueRequest` copies the 0x48-byte request, classifies the destination (`jaxe_gpu::mips::destination`, which takes the mips lock when transient buffers exist) and pushes into a per-queue `Stage` under that queue's own mutex (`JAXE_STORAGE_LANES`, default on); it blocks only when the queue is full — `dstorage.rs:1440-1449`, `dstorage.rs:1497-1531`, `crates/jaxe-gpu/src/mips.rs:1054-1065`, `docs/stream-work.md` (JAXE_STORAGE_LANES row).
- Requests start only at the title's `Submit`, which takes the single global scheduler mutex, moves the staged commands into the lane and wakes `min(new reads, sleeping workers)` workers through a condition variable — `dstorage.rs:1574-1585`, `dstorage.rs:679-718`, `dstorage.rs:1127-1176`. The code documents the title's batch shape: "a batch of up to 4,095 requests into a queue of 4,159" — `dstorage.rs:1476-1479`.
- Workers pick the next read by weighted round robin: class virtual time in bytes × cost `[100, 10, 1]`, then the lane that has started the fewest bytes, FIFO within a lane — `dstorage.rs:493-495`, `dstorage.rs:1017-1099`.
- "Staging" is an admission limit on compressed source bytes in flight, not a buffer: the title asks for 32 MiB and the layer uses `max(requested, 128 MiB)` on hosts with more than 20 GiB RAM, else 64 MiB; `JAXE_DSTORAGE_STAGING_MB` (16-512) overrides. A blocked head lets another lane of the same class run if it needs no staging (`JAXE_DSTORAGE_BYPASS`, default on) — `dstorage.rs:246-285`, `dstorage.rs:1054-1077`, `dstorage.rs:1236-1243`, `README.md:381`.

Worker threads: count, priority, affinity
- Workers are plain `std::thread`s named `dstorage {i}`, started on first use — `dstorage.rs:655-664`.
- Count: through 16 logical processors `clamp(processors / 4, 2, 8)` (so 2 on 6-8 threads, 3 on 12 threads, 4 on 16 threads); above 16 the count is `min(processors, RAM tier)` with tiers 4 (≤16 GiB), 6 (≤24), 12 (≤32), 16 (≤64), 24 (more), 8 if unknown; `JAXE_DSTORAGE_WORKERS` overrides (1-64 or `auto`) — `dstorage.rs:797-799`, `dstorage.rs:825-881`, `docs/cpu.md:16`. The Windows launcher additionally requests 8 workers above 16 threads (fewer on Intel hybrids by RAM) — `release/jaxe.ps1:1438-1443`, `release/jaxe.ps1:1812`.
- The in-tree rationale and the only in-tree measurement for the quarter rule: every worker takes "the write watch's lock for the pages it writes, as the threads a frame waits for do; with as many workers as processors one of them loses its processor with the lock held. A quarter of them measured 28 -> 20 % of the frames over 60 ms in their swings, at the cost of throughput while the camera turns" (upstream authors' measurement; hardware not stated) — `dstorage.rs:786-796`.
- Priority: base `THREAD_PRIORITY_BELOW_NORMAL`; with `JAXE_DSTORAGE_PRIORITY=auto` (default) one "leader" worker (two above 12 logical processors) raises itself per job to NORMAL when the lane backlog is ≥ 8 or the request waited ≥ 4 ms, and to ABOVE_NORMAL when it waited ≥ 30 ms (≥ 10 ms for the high class); a fixed value -2..2 disables boosts — `dstorage.rs:748-772`, `dstorage.rs:886-896`, `dstorage.rs:912-952`, `docs/cpu.md` (JAXE_DSTORAGE_PRIORITY row).
- Affinity: none. No CPU-set, affinity, ideal-processor, QoS or IO-priority call exists for storage threads (grep over `crates/` and `apps/` finds such calls only in `placement.rs` for title threads and one process-wide power-throttling opt-out) — `crates/jaxe-hle/src/modules/placement.rs:17-29` ("Every other thread runs on all the processors the process was started with ... the emulated console units (storage, XMA)"), `crates/jaxe-hle/src/runtime.rs:273-300`.
- Concurrency limit for texture decode: with ≥ 4 workers and `JAXE_ADAPTIVE_DECODE` not 0, at most `ceil(workers / 2)` BCPack decodes run while further BCPack requests of the low/normal classes are deferred, only if that class has 16 consecutive on-time texture batches, backlog < 32 and age < 4 ms; with 2-3 workers (6-core/12-thread and smaller) there is no limit — `dstorage.rs:632-638`, `dstorage.rs:998-1011`, `dstorage.rs:1026-1037`, `README.md:371`.

What a worker does per request (`execute`) and how many copies
- Uncompressed file request: read into a thread-local scratch buffer, then `memcpy` into the destination ("bounce"), because a kernel write into a write-guarded title page fails instead of faulting into the guard — `dstorage.rs:1638-1665`.
- Compressed request, cache hit: look up the decoded-result store (sharded `RwLock` index), read the whole record through a per-thread buffered handle into a thread-local scratch (kept up to 8 MiB), verify magic, key, path and a CRC-32 over all decoded bytes, then `memcpy` into the destination — `dstorage.rs:1671-1693`, `crates/jaxe-hle/src/modules/dstorage/store.rs:875-964`.
- Compressed request, miss: read the compressed source into scratch A; for zlib+BCPack, inflate into scratch B (`intermediate_size`); then decode **directly into the destination** (BCPack, or zlib for plain zlib); then copy the decoded bytes once more into a fresh `Vec` for the cache writer (bounded by 256 MiB of pending bytes) — `dstorage.rs:1694-1707`, `dstorage.rs:1808-1840`, `store.rs:967-1003`.
- The scratch buffers are zero-filled on every request: `Drop` clears the `Vec` and `take` does `buf.resize(len, 0)` — `dstorage.rs:1745-1757`, `dstorage.rs:1779-1787`.
- Destination writes: `kernel_write_begins` takes the global write-watch `guards()` mutex and opens (unprotects) the guarded blocks before the fill; `kernel_wrote` afterwards tells the texture-event consumers — `dstorage.rs:2020-2033`, `crates/jaxe-gpu/src/watch.rs:1168-1188`, `watch.rs:607-609`.
- Still on the worker, before completion is published: `jaxe_gpu::mips::landed` detiles a completed transient mip buffer and queues its uploads — `dstorage.rs:953-961`, `crates/jaxe-gpu/src/mips.rs:1112-1140`.
- Completion: the worker retakes the scheduler mutex, and `Lane::flush` stores the result into each status entry whose earlier reads have all finished (in-order completion, first failure wins) — `dstorage.rs:978-994`, `dstorage.rs:1101-1123`, `dstorage.rs:1207-1230`.

How completion wakes the title
- There is no wake. "The title polls this (entry 0, a `Sleep(1)` loop) and never reads the result itself"; the fence, event and error slots of the queue interface are unimplemented because the title does not call them — `dstorage.rs:453-457`, `dstorage.rs:2038-2051`.
- The process runs with 1 ms timers (`timeBeginPeriod(1)`, timer-throttling opt-out); `JAXE_TIMER_RES_US` (off by default) can request 0.5 ms — `crates/jaxe-hle/src/runtime.rs:256-318`.
- The first poll of each status entry is recorded (age, still pending or not) and logged every 5 s as `storage demand`, with `storage waits` (Submit-to-status average, max, over 100 ms, over 250 ms) and the maximum time the title's Submit waited for and held the scheduler lock — `dstorage.rs:415-438`, `crates/jaxe-hle/src/modules/dstorage/stats.rs:351-433`.

Cancellation
- Not implemented: the "cancel by tag" slot is `missing::<7>`, and the request's tag is "Matched by cancellation; the title leaves it 0". Only closing a queue drops unstarted reads (and waits for running ones) — `dstorage.rs:2046`, `dstorage.rs:1313-1314`, `dstorage.rs:1245-1293`.

Synchronous work on title threads
- DirectStorage: only staging and publishing happen on the calling title thread; a title thread blocks in the layer only if a queue is full ("never with the title's batches, which fit") or while it waits for the scheduler mutex in `Submit` — `dstorage.rs:1494-1496`, `dstorage.rs:1574-1585`.
- Win32: "the title's synchronous reads (title+0x313fc0) read straight into 4 KiB-aligned destinations and retry a failed `ReadFile` forever"; the layer's `ReadFile` wrapper opens the guards, holds a title-memory read span (which can wait for a mapping change) and calls the host synchronously on the calling thread; `fread` is bounced through a freshly allocated chunk of up to 1 MiB per call — `files.rs:517-572`, `files.rs:574-609`, `crates/jaxe-gpu/src/watch.rs:1544-1551`.

Decoded-data cache (the only cache in the path)
- File-backed BCPack results and plain zlib results with destinations ≥ 16 KiB are appended to `<cache>/dstorage/data.bin` + `index.bin` by one writer thread and reused across runs; hits skip both the source read and decompression; memory-source requests are never cached; defaults 256 GiB (BCPack) and 8 GiB (zlib), 4 GiB free-space floor; append-only (no eviction) — `store.rs:1-28`, `store.rs:65-68`, `store.rs:728-758`, `docs/cpu.md` ("DirectStorage while driving").
- The writer thread `dstorage store` is spawned with default (normal) priority and does CRC-32 plus buffered `seek_write` appends; no priority or IO-priority call follows — `store.rs:260-274`, `store.rs:503-585`, `store.rs:590-642`.
- The store is emptied whenever the decoder identity changes: the identity hashes the store format, `fast_bcpack::VERSION`, the text of `bcpack.rs` and `bcpack/avx2.rs`, the tables and two decoder switches — `store.rs:284-297`, `store.rs:389-399`, `crates/jaxe-formats/src/bcpack.rs:53-61`.
- "A cache hit reads more bytes from disk than the compressed source, so slower drives may benefit from disabling plain ZLIB caching" — `docs/cpu.md` ("DirectStorage while driving").
- The default cache root is `%LOCALAPPDATA%\jaxe\cache\`, i.e. normally the system drive, which need not be the drive the game is on; the engine logs both devices at start — `README.md:425`, `README.md:520`, `apps/jaxe/src/run.rs:48-53`.

### Inferences
- Can the workers preempt or starve main/render threads on 6- and 8-core CPUs? At below-normal priority they cannot preempt a normal-priority title thread on the same logical processor, but (a) the default `auto` policy raises one worker (6-core/12-thread) or two (8-core/16-thread) to NORMAL or ABOVE_NORMAL under backlog or age, and an ABOVE_NORMAL worker can preempt normal-priority title threads; (b) unpinned workers land on SMT siblings and share L2/L3 and memory bandwidth with frame threads, which no priority setting prevents; (c) workers take user-mode locks that frame threads also take (the write-watch `guards()` mutex, the mips registry, texture events, the scheduler mutex that the title's `Submit` takes). A below-normal worker descheduled while holding one stalls the higher-priority waiter until the worker runs again (no priority inheritance on a user-mode mutex). The in-tree comment at `dstorage.rs:786-796` describes exactly this failure and treats it by reducing the worker count rather than by protecting the lock holder.
- The normal-priority `dstorage store` writer is the one storage thread that competes with title threads at equal priority; it is busiest precisely on first visits, when every miss produces a decoded copy to CRC and append.
- On a miss the bytes are touched about 3 times beyond the decode itself (kernel cache → scratch, decoded destination → writer copy, writer → kernel cache); on a hit about 3 times (kernel cache → scratch, CRC pass, scratch → destination). The hit path is therefore memory-bandwidth work, the miss path decode-bound.
- IO queue depth equals the number of workers (2-8), and a worker that is reading is not decoding. With decode at a few hundred MB/s per thread (section 4) versus NVMe reads in GB/s, the miss path is CPU-bound, not IO-bound; the hit path is the only one where storage latency dominates.
- All file IO is buffered, so archive pages and the store's `data.bin` pages live in the Windows system cache in addition to the title's copy (double buffering), and the store's appends go through the cache manager's lazy writer.

### Gaps
- Which title thread runs the `Sleep(1)` status poll and which runs the synchronous `ReadFile` at title+0x313fc0 (main, render or a streaming thread) is not stated in the source; it decides whether those waits are on the frame's critical path.
- The mix of request kinds and sizes (plain / zlib / BCPack by format / zlib+BCPack) is only printed by diagnostics builds (`stats.rs:1-10`); no captured report is in the repository, so the share of time spent in each codec is unknown.
- No measurement exists in-tree of how long the `guards()` and scheduler mutexes are held by workers, or how often a worker is preempted while holding them.

## 2. Internal: codecs in the title's requests, GPU decompression, and prepared on-disk forms

### Takeaway
Requests carry zlib (RFC 1950), BCPack (BC1, BC3-BC7) or zlib-then-BCPack; zlib is inflated by zlib-rs 0.6.8 and BCPack by fast-bcpack 0.2.0 or the in-tree strip decoder, all on the CPU. GPU work is limited to a default-on reconstruction stage for 256 KiB-2 MiB BC1 outputs. The only prepared asset form is the lazily filled, uncompressed decoded-result store; there is no offline asset conversion command.

### Cited Findings
- Request options: bit 0 zlib; bits 1-4 BCPack with the BC format number; page destinations, further transforms (swizzle) and physical-page sources are rejected ("The title's packages need neither") — `dstorage.rs:1394-1406`, `dstorage.rs:1617-1632`.
- Order is zlib first, then BCPack, as on the console — `dstorage.rs:1806-1817`.
- zlib: a thread-local `zlib_rs::Inflate::new(true, 15)` reset per request, streaming API, output written directly to the final buffer — `dstorage.rs:1845-1892`; dependency `zlib-rs = { version = "0.6.8", default-features = false, features = ["std"] }` — `Cargo.toml:45-46`, `Cargo.lock:1042-1045`.
- BCPack dispatch (`jaxe_formats::bcpack::decode`): BC6/BC7 outputs ≥ 256 KiB go to the in-tree strip decoder when the wide path is enabled, and that requires AVX-512F; otherwise fast-bcpack's `decode_chunk` is tried for outputs ≤ 4 MiB; everything else (and any fast-path refusal) uses the in-tree reference decoder — `crates/jaxe-formats/src/bcpack.rs:617-643`, `bcpack.rs:650-675`, `crates/jaxe-formats/src/bcpack/avx2.rs:84-89`, `docs/cpu.md:13` (JAXE_BCPACK_FAST row), `docs/stream-work.md` (JAXE_BC7_PACKED row).
- The fast path allocates and copies: `fast_bcpack::decode_chunk` returns owned `blocks`, and the caller does `dst.copy_from_slice(&result.blocks)` after checking that everything after `consumed` is zero padding — `bcpack.rs:659-674`. In fast-bcpack 0.2.0, `decode_chunk` allocates a zero-filled output `Vec` and passes a new empty records `Vec` on each call, while the crate's `decode` "writes the blocks straight into that buffer" and "Each thread keeps its working buffer between calls, up to 8 MiB" but does not return the consumed count — [fast-bcpack 0.2.0 src/lib.rs](https://docs.rs/crate/fast-bcpack/0.2.0/source/src/lib.rs), [fast-bcpack 0.2.0 README](https://docs.rs/crate/fast-bcpack/0.2.0/source/README.md).
- Dependency pin: `fast-bcpack = "=0.2.0"` — `Cargo.toml:47`; licences and credits — `release/fast-bcpack-notices.md`.
- GPU decompression: `jaxe_gpu::gpu_decode::bc1` is tried first for BC1 outputs of 256 KiB to 2 MiB; enabled unless `JAXE_GPU_BCPACK` is set to a non-true value or `JAXE_BCPACK_SCALAR=1`. The rANS entropy stage stays on the CPU (`bc1_gpu_records`); a compute shader on a separate D3D12 compute queue follows the back-reference chains; the worker then blocks up to 250 ms on the fence and copies the result back from a readback buffer into the destination. One engine behind `try_lock`: a second concurrent BC1 request falls back to the CPU; any failure disables the engine — `crates/jaxe-gpu/src/gpu_decode.rs:41`, `gpu_decode.rs:93-161`, `gpu_decode.rs:164-208`, `dstorage.rs:1829-1834`, `crates/jaxe-core/src/config.rs:103-112`, `docs/scene-diagnostics.md:79`.
- Prepared/converted forms that exist: (1) the decoded-result store above (uncompressed decoded bytes, keyed by file path hash, size, mtime, offset, source size, intermediate size, destination size and decode bits) — `store.rs:697-719`; (2) the prepared copy of the title executable — `crates/jaxe-loader/src/prepare.rs:17-44`, `apps/jaxe/src/run.rs:30-45`; (3) shader packs and precompiled pipelines (`PackShaders`, `Precompile`) — `apps/jaxe/src/main.rs:64-71`, `apps/jaxe/src/main.rs:167-170`. The `Census` command aggregates PE imports and does not touch assets — `apps/jaxe/src/main.rs:84-95`, `apps/jaxe/src/census.rs:1-21`.
- Game-derived output is confined to the cache/data roots: `cache_subdir` checks the path is outside any tree containing `.jaxe-root` — `crates/jaxe-core/src/config.rs:40-45`, `crates/jaxe-core/src/policy.rs:10-44`, `.jaxe-root`.
- Trade-off of the store as documented: disk space (up to 256 + 8 GiB by default) and more bytes read per hit, against skipping read + decode on repeat visits; "The first visit to an area still reads and decodes new assets" — `docs/cpu.md` ("DirectStorage while driving").

### Inferences
- On AVX2-only CPUs (Zen 2/Zen 3, Intel without AVX-512) every BCPack request up to 4 MiB of output takes the allocate → zero-fill → decode → copy path; on AVX-512 CPUs only BC1/BC3/BC4/BC5 and small BC6/BC7 do. Each such request allocates up to 4 MiB of output plus a records buffer that the library would otherwise keep per thread.
- The GPU BC1 stage does not remove the expensive serial part (entropy decode) from the CPU, adds a GPU→CPU readback before the normal CPU→GPU upload, and can hold a worker for up to 250 ms when the GPU is saturated; its net effect on frame-time tails on GPU-bound Radeon settings is not established by anything in the repository.
- Because the store is filled lazily, the first traversal of the map always pays full decode cost; nothing ahead of time converts the title's packages.

### Gaps
- No in-tree number for BCPack or zlib throughput of the shipped build, hit rate of the store in play, or the fraction of BC1 requests that take the GPU path (`BC1_*` counters exist in `jaxe_gpu::work` but no captured values are in the repository).
- Whether the console applies swizzle to this title's data is moot here (requests with those bits fail), but it means a title update that starts using them would fail rather than degrade.

## 3. External: deflate/zlib decoders in 2025-2026

### Takeaway
For whole-buffer inflate, libdeflate is the fastest widely benchmarked deflate decoder (about 1.6x zlib-ng in lzbench); zlib-rs is roughly at or slightly ahead of zlib-ng, and its 0.6.9-0.6.10 releases contain no x86-64 inflate speedup. Deflate decoding is deterministic, so any conforming decoder is bit-exact.

### Cited Findings
- lzbench 2.4 (maintainers' measurement; single thread of an AMD EPYC 9555P at 3.20 GHz, turbo off, gcc 15.2.0, Ubuntu 26.04, `silesia.tar`): decompression 783-832 MB/s for libdeflate 1.26 (levels 1-12), 466-506 MB/s for zlib-ng 2.3.3, 297-318 MB/s for zlib 1.3.2, 1351 MB/s for zstd 1.5.7 -1 and 3832 MB/s for lz4 1.10.0 — [lzbench README](https://github.com/inikep/lzbench).
- zlib-rs 0.4.2 versus zlib-ng on `silesia-small.tar` (Trifecta Tech's own measurement, "x86_64 linux", CPU not stated, 2025-02-25): decompression time -6.9% to -13.3% for input chunks of 2^6 to 2^16 bytes, +1.4% at 2^4; versus Chromium's zlib -0.5% to -6.5% at 2^7 and above — [zlib-rs is faster than C](https://trifectatech.org/blog/zlib-rs-is-faster-than-c/).
- An earlier post (2024-08-08, unnamed x86-64 AVX2 machine) had zlib-rs 4.8% slower than zlib-ng on decompression (40.7 ms vs 38.9 ms) — [Current zlib-rs performance](https://trifectatech.org/blog/current-zlib-rs-performance/).
- Releases: zlib-rs 0.6.8 (2026-09-15, the pinned version), 0.6.9 (2026-11-24), 0.6.10 (2026-12-15), Zlib licence — [crates.io zlib-rs](https://crates.io/crates/zlib-rs/versions).
- Reading the published sources of 0.6.8 and 0.6.10 side by side: the inflate hot-path files differ only by PowerPC AltiVec dispatch, an inlining attribute for non-x86-64 targets, a window-struct refactor, a partially-initialised `z_stream` soundness change and a shift-direction fix in `start_sync_search` (inflateSync); nothing changes the x86-64 decode loop. The writer keeps AVX-512 disabled for match copies with the note "the dynamic check for avx512 makes avx2 slower" — [zlib-rs 0.6.8 source](https://docs.rs/crate/zlib-rs/0.6.8/source/src/inflate/), [zlib-rs 0.6.10 source](https://docs.rs/crate/zlib-rs/0.6.10/source/src/inflate/writer.rs).
- zlib-rs's VPCLMULQDQ CRC-32 is compiled only when the `vpclmulqdq` feature is on **and** the build targets `vpclmulqdq` + `avx512f` at compile time, so a portable binary does not get it — [zlib-rs 0.6.10 src/crc32/pclmulqdq.rs](https://docs.rs/crate/zlib-rs/0.6.10/source/src/crc32/pclmulqdq.rs).
- libdeflate: MIT, whole-buffer only ("There is currently no support for streaming"), supports the zlib wrapper, selects optimised code by runtime CPU detection, "significantly faster than the zlib library" — [libdeflate README](https://github.com/ebiggers/libdeflate).
- Rust bindings and licences: `libdeflater` 1.27.1 (2026-12-12, Apache-2.0, "non-streaming buffer operations", zlib/gzip/raw); `libz-ng-sys` 1.1.33 (2026-11-10, MIT OR Apache-2.0); `isal-rs` 0.5.3 (last release 2024-10-15, BSD-3-Clause); `zune-inflate` 0.2.56 (2026-12-23, MIT OR Apache-2.0 OR Zlib) — [libdeflater](https://crates.io/crates/libdeflater), [libz-ng-sys](https://crates.io/crates/libz-ng-sys), [isal-rs](https://crates.io/crates/isal-rs), [zune-inflate](https://crates.io/crates/zune-inflate).
- zune-inflate describes itself as pure safe Rust "based on Eric Biggers' libdeflate" with "similar speed"; its README gives no numbers — [zune-inflate README](https://docs.rs/crate/zune-inflate/latest/source/README.md).

### Inferences
- Combining two separate benchmarks (so only indicative): libdeflate ≈ 1.6x zlib-ng in lzbench and zlib-rs ≈ 1.07-1.15x zlib-ng in Trifecta's test suggest libdeflate could inflate about 1.4-1.5x faster than zlib-rs on generic data. Game data (geometry, already entropy-coded texture streams) may behave differently.
- Jaxe's requests are ideal for a whole-buffer decoder: the source is fully in memory and the output size is known (`dstorage.rs:1845-1892`).
- Thread scaling is a non-issue for all of these: each request is an independent stream decoded with per-thread state, so scaling is bounded by the worker count and memory bandwidth, not by the library.
- Upgrading zlib-rs 0.6.8 → 0.6.10 is not a performance change.

### Gaps
- No published benchmark was found that puts zlib-rs 0.6.x, libdeflate and ISA-L igzip in one table on current desktop CPUs; ISA-L numbers found were second-hand (a zlib-ng issue thread) and are not quoted.
- Whether `zune-inflate` can decode into a caller-provided buffer (needed to avoid an extra copy) was not verified.

## 4. External: BCPack format and software decoders

### Takeaway
BCPack is publicly documented at the level needed for an exact decoder (Microsoft's GDK overview, the MIT `silicon-rans` Verilog, the bcpack-rs spec), and fast-bcpack is the fastest published CPU decoder: about 200 MB/s per thread overall and 92 MB/s for BC7 on a Ryzen 5 3500X. A newer 0.2.1 release (2026-12-21) adds a BMI2 BC7 block packer; Jaxe pins 0.2.0.

### Cited Findings
- Microsoft: "`BCPack` is a custom entropy coder designed specifically for BCn data ... color endpoints are separated from palette indices (that is, weights) and compressed using a rANS algorithm"; modes apply in the order DEFLATE, BCPACK, Swizzle; `IntermediateSize` is the size between zlib and BCPack — [GDK DirectStorage overview](https://learn.microsoft.com/en-us/gaming/gdk/docs/features/console/storage/directstorage/directstorage-overview).
- fast-bcpack: "Fast decoder for Xbox Series BCPack (MDU rANS) BC1-BC5, BC6H and BC7 texture streams"; versions 0.1.0-0.1.2 (2026-12-08), 0.2.0 (2026-12-12), 0.2.1 (2026-12-21); MIT OR Apache-2.0 — [crates.io fast-bcpack](https://crates.io/crates/fast-bcpack/versions).
- Speed (author's measurement; 475 texture requests from a retail title, Ryzen 5 3500X, Rust 1.100, decoded bytes, median of three interleaved runs): fast-bcpack 203 MB/s on one thread overall, 231 MB/s BC1, 92 MB/s BC7, 529 MB/s on 6 threads; BC5 203 MB/s, BC6H 151 MB/s; bcpack-rs 95da8ca on the same sample 37 MB/s (1 thread) and 99 MB/s (6 threads) — [fast-bcpack 0.2.1 README](https://docs.rs/crate/fast-bcpack/0.2.1/source/README.md).
- Where the speed comes from: all 16 rANS lanes stepped in AVX2 vectors, symbols written into one record per block, blocks rebuilt a word at a time — [fast-bcpack 0.2.1 README](https://docs.rs/crate/fast-bcpack/0.2.1/source/README.md).
- Exactness: the entropy layer is "a clock-for-clock port" of Microsoft's `silicon-rans` lane decoder; 1,076 synthetic cases with GDK `BCPackDecompress` output "decode byte for byte" (author's local check); the design is described in patent US11234023B2 — [fast-bcpack 0.2.1 README](https://docs.rs/crate/fast-bcpack/0.2.1/source/README.md).
- 0.2.1 versus 0.2.0 (source comparison): a new `src/bc7/bmi2.rs` packs BC7 blocks with `pext`/`pdep`, used only where those run in hardware (not on AMD before family 19h, i.e. Zen 1/Zen 2); the record path now also runs without AVX2; a `force-scalar` feature was added. The README's speed table is unchanged from 0.2.0, so no number for the 0.2.1 gain is published — [fast-bcpack 0.2.1 src/bc7/bmi2.rs](https://docs.rs/crate/fast-bcpack/0.2.1/source/src/bc7/bmi2.rs), [fast-bcpack 0.2.1 src/lib.rs](https://docs.rs/crate/fast-bcpack/0.2.1/source/src/lib.rs).
- API in both versions: public `decode(bc, src, dst, tables)` (in place, thread-local records buffer, no consumed count) and `decode_chunk(...) -> DecodedChunk { blocks: Vec<u8>, consumed, ... }` (allocating); the function that decodes into a caller buffer and returns `consumed` (`decode_records`) is private — [fast-bcpack 0.2.1 src/lib.rs](https://docs.rs/crate/fast-bcpack/0.2.1/source/src/lib.rs).
- bcpack-rs (the decoder fast-bcpack forked): MIT OR Apache-2.0, written spec in `docs/BCPACK_SPEC.md`; author's speeds on an Apple M5 Max, one thread: BC1 113-146 MB/s, BC5 117-124, BC4 about 100, BC3 about 58, BC7 57-68 MB/s — [bcpack-rs](https://github.com/Ahmet-Dedeler/bcpack-rs).
- Console reference point: hardware decompression runs "at a higher speed than the NVMe subsystem can provide data", and the storage guarantee is "2.0 GB/s over a 250 ms window for raw data" — [GDK DirectStorage overview](https://learn.microsoft.com/en-us/gaming/gdk/docs/features/console/storage/directstorage/directstorage-overview).

### Inferences
- With 3 workers on a 6-core/12-thread CPU and roughly 100-230 MB/s per thread (figures above, on a Zen 2 class CPU), first-visit texture decode capacity is on the order of 0.3-0.6 GB/s of decoded bytes if the workers get whole cores, against a console pipeline that outruns a ≥ 2 GB/s drive. First-visit streaming on PC is therefore CPU-bound by a wide margin, which is why per-request CPU cost and where that CPU time is taken from both matter for tails.
- BC7 is the slowest format and the one 0.2.1 targets; on Zen 3 and later and on Intel the BMI2 packer should help small BC7 chunks (and, on AVX2-only CPUs, all BC7 chunks up to 4 MiB, since those do not take Jaxe's strip decoder).
- Any fast-bcpack version change (or any edit to `bcpack.rs`) changes the store identity and empties every user's decoded cache once.

### Gaps
- No public figure for BCPack's compression ratio on this title's data was found; it bounds the disk cost of any uncompressed or re-compressed prepared form.
- No independent (third-party) benchmark of fast-bcpack exists; all numbers are the author's.
- No public GPU implementation of the BCPack entropy stage was found.

## 5. External: DirectStorage on Windows (1.1-1.4), GPU decompression, BypassIO, and offline transcoding

### Takeaway
Windows DirectStorage cannot decode BCPack and only GPU-decompresses GDeflate (1.1+) or Zstd (1.4) when the destination is a D3D12 resource; requests into memory, which is what this title issues, are always CPU-decompressed. Transcoding the title's assets offline into GDeflate/Zstd therefore buys nothing over the decoded store Jaxe already has, while BypassIO needs unbuffered reads on NVMe+NTFS under Windows 11 and is suspended by any cached handle on the same file.

### Cited Findings
- GPU decompression applies only to D3D12-resource destinations: "DirectStorage will always use CPU decompression for DSTORAGE_REQUEST_DESTINATION_MEMORY requests" — [DirectStorage Developer Guidance](https://github.com/microsoft/DirectStorage/blob/main/Docs/DeveloperGuidance.md); 1.1: requests to system memory use the CPU, and "If the GPU/driver is unable to use the DirectCompute fallback, then DirectStorage will decompress on the CPU" — [DirectStorage 1.1 Now Available](https://devblogs.microsoft.com/directx/directstorage-1-1-now-available/).
- CPU fallback threads: built-in CPU decompression "uses a Windows threadpool", sized by `NumBuiltInCpuDecompressionThreads` (0 = "the system's best guess"); `DSTORAGE_DISABLE_BUILTIN_CPU_DECOMPRESSION` hands the work to the title through the custom decompression queue; one submission thread by default — [DirectStorage 1.1 Now Available](https://devblogs.microsoft.com/directx/directstorage-1-1-now-available/), [DirectStorage Developer Guidance](https://github.com/microsoft/DirectStorage/blob/main/Docs/DeveloperGuidance.md).
- Staging: "staging buffer sizes of around 128 MiB are required to fully saturate the IO stack" (Microsoft); "The current 32 MB default isn't sufficient to saturate modern GPU capabilities ... a 128-MB staging buffer size is a reasonable default" (NVIDIA); too large "may take away from your application's rendering budget" — [DirectStorage 1.1 Now Available](https://devblogs.microsoft.com/directx/directstorage-1-1-now-available/), [NVIDIA GDeflate blog](https://developer.nvidia.com/blog/accelerating-load-times-for-directx-games-and-apps-with-gdeflate-for-directstorage), [DirectStorage Developer Guidance](https://github.com/microsoft/DirectStorage/blob/main/Docs/DeveloperGuidance.md).
- GDeflate "splits each request into independent 64-KiB tiles"; NVIDIA on background streaming: if overlapped execution hurts application workloads, "we recommend throttling back DirectStorage reads" — [DirectStorage Developer Guidance](https://github.com/microsoft/DirectStorage/blob/main/Docs/DeveloperGuidance.md), [NVIDIA GDeflate blog](https://developer.nvidia.com/blog/accelerating-load-times-for-directx-games-and-apps-with-gdeflate-for-directstorage).
- Batching guidance: read at least 32 KiB per request, enqueue many requests and one status/fence at the end, requests auto-submit when the queue is half full, size queues about 2x the expected maximum because "There is a significant penalty when a read is enqueued and the queue is full" — [DirectStorage Developer Guidance](https://github.com/microsoft/DirectStorage/blob/main/Docs/DeveloperGuidance.md).
- 1.3 (2025-07-01): `EnqueueRequests` batches requests and synchronises them with a D3D12 fence; a multiple-subresource-range destination; built-in CPU decompression now fails corrupted GDeflate. No staging, BypassIO or throughput changes are described — [DirectStorage 1.3 is now available](https://devblogs.microsoft.com/directx/directstorage-1-3-is-now-available).
- 1.4 (public preview 2026-03-11): Zstandard "with support for CPU and GPU decompression"; the open-sourced GPU shader "is initially optimized for content chunked to 256KB or smaller"; the Game Asset Conditioning Library's shuffle transform is reversed for BC1, BC3, BC4 and BC5 (BC7 later); "up to a 50% improvement in Zstd compression ratios"; AMD's optimised driver is "planned for the second half of 2026"; replacing DLLs in an existing game enables nothing, the assets must be rebuilt. No throughput numbers are given — [DirectStorage 1.4 release adds support for Zstandard](https://devblogs.microsoft.com/directx/directstorage-1-4-release-adds-support-for-zstandard/).
- GACL's block- and component-level entropy reduction (BLER/CLER) "uses perceptual quality to guide entropy reduction", i.e. it changes the texture data — [DirectStorage 1.4 release adds support for Zstandard](https://devblogs.microsoft.com/directx/directstorage-1-4-release-adds-support-for-zstandard/).
- BypassIO: available from Windows 11, client only, "NVMe storage devices only", "NTFS file system only", "noncached reads only", per file handle; a second handle doing "cached or memory mapped IO" on the same file suspends it; a minifilter that has not opted in blocks it for the whole volume; with BitLocker it is "partially supported"; `fsutil bypassIo state /v <path>` names the driver that vetoes it — [BypassIO for filter drivers](https://learn.microsoft.com/en-us/windows-hardware/drivers/ifs/bypassio).
- Console design targets that the layer emulates in software: 50,000 requests per second at 5-10% of one core; decompression "in-place"; read performance "has a large jump starting with 32 KiB reads and starts to top out with 64 KiB"; "Above 512 KiB, if decompression is used, prefer smaller but more requests in parallel"; cancellation by tag is best-effort — [GDK DirectStorage overview](https://learn.microsoft.com/en-us/gaming/gdk/docs/features/console/storage/directstorage/directstorage-overview).

### Inferences
- Is offline transcoding into a GPU-decompressible form practical? Not for this layer today: (1) the title's requests name CPU-visible memory, so Windows DirectStorage would decompress on the CPU anyway unless the layer short-circuits title memory to a GPU resource, which the write-watch/texture-event design does not do; (2) GPU decompression takes GPU time from a renderer that is tuned to be GPU-bound on Radeon RX 6000/7000/9000; (3) the transcoded set is a full second copy of all streamed data, and GDeflate/Zstd on raw BCn is unlikely to match a codec designed for BCn, so it would probably be larger than the BCPack originals; (4) vendor-optimised Zstd GPU decompression for AMD was only announced for the second half of 2026.
- Transcoding into an **uncompressed** form is exactly what the decoded store is; its costs are disk space (decoded size of everything visited, default caps 256 + 8 GiB) and one extra memory pass per hit, with no extra RAM beyond the 256 MiB writer queue and the OS file cache. The missing piece is filling it before the first visit (section 8, candidate 2).
- Jaxe's staging floor of 64/128 MiB already follows the Windows guidance; since "staging" in the layer is only an admission counter, raising it further cannot speed a CPU-bound miss path.
- BypassIO cannot engage with the current buffered handles, and the title's own cached Win32 handles on the same archives would suspend it even if the layer's handles were unbuffered.

### Gaps
- No published GB/s figures for CPU GDeflate or Zstd fallback, or for GPU decompression on Radeon, were found in the primary sources read.
- Whether an application outside DirectStorage can request BypassIO on its own handles is not stated in the page read ("Future Windows releases include broader application uses beyond gaming").

## 6. External: Windows IO practice for streaming

### Takeaway
Unbuffered IO removes the system-cache copy and double buffering but demands sector-aligned offsets, sizes and buffers; IO priority is a per-handle hint; Defender's asynchronous "performance mode" exists only on Dev Drive volumes. No published evidence was found that IoRing beats overlapped IO at the request rates a game streams at.

### Cited Findings
- `FILE_FLAG_NO_BUFFERING` disables system caching; access sizes and file offsets must be multiples of the volume sector size and buffers "should be physical sector-aligned"; the physical sector size comes from `IOCTL_STORAGE_QUERY_PROPERTY`; page-aligned (`VirtualAlloc`) memory is normally sector-aligned — [File Buffering](https://learn.microsoft.com/en-us/windows/win32/fileio/file-buffering).
- IoRing: `BuildIoRingReadFile` "is similar to calling ReadFileEx", minimum client "Windows Build 22000" (Windows 11) — [BuildIoRingReadFile](https://learn.microsoft.com/en-us/windows/win32/api/ioringapi/nf-ioringapi-buildioringreadfile).
- IO priority: `SetFileInformationByHandle` with `FileIoPriorityHintInfo` attaches a hint (`IoPriorityHintVeryLow`, `Low`, `Normal`) to a file handle; whether drivers honour it depends on their implementation — [FILE_IO_PRIORITY_HINT_INFO](https://learn.microsoft.com/windows/win32/api/winbase/ns-winbase-file_io_priority_hint_info), [PRIORITY_HINT](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ne-winbase-priority_hint).
- Background mode: "it is not sufficient to adjust the CPU scheduling priority; even an idle CPU priority thread can easily interfere with system responsiveness when it uses the disk and memory. Threads that perform background work should use the THREAD_MODE_BACKGROUND_BEGIN and THREAD_MODE_BACKGROUND_END values"; such a thread "should minimize sharing resources such as critical sections, heaps, and handles with other threads in the process, otherwise priority inversions can occur" — [SetThreadPriority](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadpriority).
- Queue depth: the console guidance for NVMe is to submit everything ("There's no benefit to holding some requests back"), against 12-16 requests in flight for rotational drives — [GDK DirectStorage overview](https://learn.microsoft.com/en-us/gaming/gdk/docs/features/console/storage/directstorage/directstorage-overview).
- Antivirus: Defender performance mode "can run only on Dev Drive"; on a trusted Dev Drive file opens are scanned asynchronously; Microsoft describes exclusions as a protection gap to be used sparingly — [Protect Dev Drive using performance mode](https://learn.microsoft.com/en-us/defender-endpoint/microsoft-defender-endpoint-antivirus-performance-mode), [Defender exclusions overview](https://learn.microsoft.com/en-us/defender-endpoint/microsoft-defender-antivirus-exclusions-overview).
- A minifilter without BypassIO support makes all BypassIO on the volume fall back "resulting in degraded game performance" — [BypassIO for filter drivers](https://learn.microsoft.com/en-us/windows-hardware/drivers/ifs/bypassio).

### Inferences
- Jaxe already reads every file-backed source into a scratch buffer before using it, so unbuffered reads would add no copy: round the range out to the sector size and read into a page-aligned scratch. What is lost is the OS cache for data the decoded store does not cover (uncompressed requests, zlib results under 16 KiB), which matters on SATA and hard drives.
- The lazily created per-worker handles mean a `ReOpenFile` (a create through the filter stack, where antivirus minifilters attach) happens in the middle of streaming, once per worker per archive.
- At hundreds to a few thousand requests per second, syscall overhead per read is small against a decode of several milliseconds per MiB; IoRing's batching addresses a cost that is not the bottleneck here. Asynchronous IO would matter only as read-ahead for store hits and on slow drives.

### Gaps
- No Windows benchmark comparing IoRing with overlapped IO/IOCP for unbuffered NVMe reads was found.
- No Microsoft documentation was found on how much Defender's on-open scan costs for multi-gigabyte archive files; the cost of the in-play `ReOpenFile` is therefore unknown until measured.
- SATA-versus-NVMe queue-depth guidance for Windows specifically was not found beyond the console document.

## 7. Scheduling: keeping decompression and streaming work off the critical cores

### Takeaway
Published guidance is consistent: lower the priority of asynchronous and IO work, prefer soft affinity (CPU sets) over hard affinity, keep SMT siblings of critical threads free when full concurrency is not needed, and reduce the number of background threads rather than letting them spread. Windows priority orders who runs, not where, and a background thread that shares locks with foreground threads invites priority inversion.

### Cited Findings
- "Windows uses priority to sort which threads get executed, not necessarily where they get run"; hard affinity is "seldom advised"; background/asynchronous work should be soft-affinitised to lower-performance cores (Eco QoS or ideal processor) — [Intel, Optimizing Threading for Gaming Performance](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html).
- SMT: "When two hardware threads operate on the same physical core, they share the resources of that processor", which "results in a reduction of Instructions Per Clock (IPC) for each individual thread"; if a workload does not need full concurrency, remove SMT siblings from the critical-path set — [Intel, Optimizing Threading for Gaming Performance](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html).
- "Limit concurrency and thread pool size to what your workload really needs"; in one shipped game, reducing the number of background threads "fixed the performance inversion" seen with E-cores enabled (Intel's account) — [Intel, Optimizing Threading for Gaming Performance](https://www.intel.com/content/www/us/en/developer/articles/technical/optimizing-threading-for-gaming-performance.html).
- CPU Sets "declare application affinity in a 'soft' manner that is compatible with OS power management" and let an application "reaffinitize all background threads in the process to a subset of processors using the Process Default mechanism"; a restrictive affinity mask takes precedence over a CPU-set assignment — [CPU Sets](https://learn.microsoft.com/en-us/windows/win32/procthread/cpu-sets).
- "only when there are no executable threads at a higher level does scheduling of threads at a lower level take place"; background-mode threads sharing critical sections or heaps with other threads can cause priority inversions — [SetThreadPriority](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreadpriority).
- Console: `IDStorageFactoryX::SetCPUAffinity` "Restricts DirectStorage's out-of-calling-thread work to a title-defined set of CPU cores" (the layer leaves that slot unimplemented, `dstorage.rs:304`) — [GDK DirectStorage overview](https://learn.microsoft.com/en-us/gaming/gdk/docs/features/console/storage/directstorage/directstorage-overview).
- In-tree precedents: the quarter-of-processors worker rule and its measurement (`dstorage.rs:786-796`); priority applied while a draw waits for a pipeline, `JAXE_PIPELINE_INHERIT` (default on) — `README.md:380`; `JAXE_CORES` placement modes that deliberately leave storage threads unbound — `crates/jaxe-hle/src/modules/placement.rs:12-29`, `docs/cpu.md` ("CPU placement").

### Inferences
- Jaxe already follows the "lower priority, fewer threads" half of the guidance. The half it does not implement is placement (soft confinement of storage workers) and protection of lock holders: a below-normal worker holding the write-watch or scheduler mutex is exactly the shared-resource case the Windows documentation warns about.
- On a 6-core/12-thread CPU three roaming workers can occupy the SMT siblings of three of the six cores at once; confining them to both hardware threads of two cores would move that interference onto other workers at the cost of some decode throughput.

### Gaps
- No public engine talk was found (in the time available) that gives measured frame-time-tail effects of pinning or soft-affinitising decompression threads; the guidance above is qualitative.
- The other ports' repositories cited in Jaxe's code comments as origins of the storage scheduling ideas (queue-age boosts, parallel readers, zlib store policy) could not be read: the one fetch attempted returned HTTP 451, so their measurements are not available here.

## 8. Ranked changes: shorten streaming latency and stop decompression stealing CPU from the frame

### Takeaway
The highest-value steps are to protect the short shared-lock sections of the storage workers from lock-holder preemption, to fill the decoded store before the first visit, and to remove the allocate/zero/copy overhead of the fast BCPack path (taking fast-bcpack 0.2.1 in the same cache-invalidating step). IO-API changes (unbuffered, overlapped, IoRing, Windows DirectStorage, GDeflate/Zstd transcoding) rank low because the miss path is CPU-bound and the title's destinations are CPU memory.

### Cited Findings
- All measurements must follow the repository protocol: matched release `bench` builds, one switch or one code change per comparison, two balanced blocks A1 B1 B2 A2 / A3 B3 B4 A4 per condition, cold and warm scored separately with fresh private cache seeds for each cold run, scoring on `present_us` with p50/p95/p99/p99.9 and hitch rates at ≥ 50, ≥ 100 and ≥ 500 ms; limits: FPS loss > 3%, p95 > 8%, p99 > 12%, p99.9 > 15%, extra 50/100 ms hitches > 3 / > 0.5 per minute, any additional ≥ 500 ms freeze fails — `.agents/skills/jaxe-performance/references/protocol.md` ("Lock the experiment", "Scoring and limits").
- Required evidence for streaming or scheduling changes: matched scene, busy city and fast streaming run, a low-thread-count topology, physical memory-pressure case and roomy control, repeated traversal and a soak — `.agents/skills/jaxe-performance/SKILL.md` (table under "Before code or measurements").
- Existing consumer-side evidence that shows a path ran: `storage waits` (reads, avg_ms, max_ms, over_100ms, over_250ms, staging blocks/bypasses) and `storage demand` (`submit_wait_max_us`, `submit_hold_max_us`, pending at first poll, `bcpack_pending`) every 5 s in release builds — `crates/jaxe-hle/src/modules/dstorage/stats.rs:386-433`; the `dstorage store` hit/miss/dropped line in diagnostics builds — `store.rs:1050-1085`; hitch attribution with lock time and storage worker time — `docs/frame-lab.md:11`.
- Existing storage A/B recipe: "set `JAXE_CPU_BALANCED=0` and compare `JAXE_DSTORAGE_WORKERS=4` with `8` on 16 threads. On 12 threads compare `3` with `4` if textures arrive late. Keep storage priority fixed" — `docs/cpu.md` ("Checking the preset on your PC").
- No document under `docs/`, `release/` or `README.md` records a storage or decoder experiment as tried and rejected; `git log` for `dstorage.rs`, `dstorage/` and `bcpack.rs` shows only additive commits in this fork's history (for example `efe7c87 feat(storage): schedule independent reads under staging pressure`, `cccca04 fix(formats): keep small BC7 requests on the fast decoder`).

### Inferences

Candidate details. Labels: **new** / **already default** / **exists as opt-in** / **tried and rejected**. Quality impact is "none (bit-exact)" for every candidate; the excluded list follows.

1. **Priority ceiling for the storage workers' shared-lock sections** — new.
   - Mechanism: raise a worker to the title threads' level only while it is inside sections whose locks frame threads also take, so a below-normal lock holder cannot be descheduled behind normal-priority work: `kernel_write_begins` (global `guards()` mutex, block unprotect), `kernel_wrote` (texture events), `mips::landed`, and the scheduler mutex in `finish`/`start` that the title's `Submit` waits on. The decode itself stays below normal.
   - Location: `dstorage.rs:949-979` (`work`), `dstorage.rs:2020-2033` (`into_destination`); locks at `watch.rs:607-609`, `watch.rs:1168-1188`, `mips.rs:1112-1140`, `dstorage.rs:1574-1585`.
   - Expected effect: fewer rare long stalls (p99.9 and ≥ 50 / ≥ 100 ms hitch counts) during streaming bursts on 6- and 8-core CPUs; little effect on p50. Confidence: medium-low (the failure mode is documented in-tree at `dstorage.rs:786-796`; its residual frequency with 3-4 workers is unmeasured).
   - Risk: slightly more CPU taken at title priority if a section is longer than assumed; two to four extra `SetThreadPriority` calls per request; interaction with the existing `auto` boosts.
   - Effort: S.
   - Smallest test: first read `submit_wait_max_us` and the lock share of hitch attribution in existing bench logs; if either is material, add a `JAXE_*` switch and run two ABBA blocks of the fast (50 m/s) drive with cold stores plus the warm drive on a 6-core/12-thread host, `compare.py --variable`, scoring ≥ 50 / ≥ 100 ms hitch rates and p99.9; control: `storage waits` unchanged.

2. **Fill the decoded store before the first visit (prepared assets)** — new (the store itself is already default).
   - Mechanism: a hit skips read, inflate and BCPack decode. A `jaxe` subcommand (or a lowest-priority idle task in menus) would enumerate the title's package chunk tables and decode every BCPack/zlib chunk into `<cache>/dstorage` with the same decoder and the same key the runtime builds, so first traversals behave like repeat visits.
   - Location: new command beside `Precompile` in `apps/jaxe/src/main.rs:167-170`; key definition `store.rs:697-719`; writer `store.rs:503-585`; output only through `cfg.cache_subdir("dstorage")` (`apps/jaxe/src/run.rs:48-53`), which enforces the `.jaxe-root` rule (`crates/jaxe-core/src/config.rs:40-45`).
   - Expected effect: the largest available cut in first-visit decode CPU (decode at roughly 100-230 MB/s per thread versus memory-copy cost for a hit), hence fewer first-visit hitches and less late-texture pop-in; none on warm/repeat routes. Confidence: medium on the effect if keys match, low on feasibility (requires parsing the title's container well enough to reproduce offset, source size, intermediate size, destination size and option bits exactly).
   - Risk: disk space (decoded size of the whole game against the 256 GiB default cap and `JAXE_KEEP_MIN_FREE_MB`), hours of one-time CPU, wasted space on any key mismatch, invalidation on every decoder identity change. `JAXE_DSTORAGE_CACHE_CHECK=1` (diagnostics builds) can verify stored bytes against a live decode.
   - Effort: L.
   - Smallest test: prove feasibility offline first (keys generated by the tool equal keys recorded in an existing `index.bin` for the same files). Then cold versus prepared store on the same route, each cold run from a fresh private seed, two ABBA blocks; score hitches and p99/p99.9, and require the `dstorage store` line to show hits replacing misses.

3. **Decode BCPack fast-path requests in place, and take fast-bcpack 0.2.1 in the same step** — new.
   - Mechanism: replace `decode_chunk` + `copy_from_slice` with a decode into `dst` that still reports `consumed` for the padding check, removing a zero-filled output allocation of up to 4 MiB, a fresh records allocation and a copy per request; needs a small upstream API (the private `decode_records` already does it) or a vendored equivalent. 0.2.1 adds the BMI2 BC7 packer.
   - Location: `crates/jaxe-formats/src/bcpack.rs:650-675`; pin at `Cargo.toml:47`; upstream functions in [fast-bcpack 0.2.1 src/lib.rs](https://docs.rs/crate/fast-bcpack/0.2.1/source/src/lib.rs).
   - Expected effect: less allocator traffic, page-fault and cache pollution per request on the workers and a modest decode speedup, largest on AVX2-only CPUs and for BC7; tail effect small to moderate. Confidence: medium for CPU saved, low-medium for tails.
   - Risk: changes the store identity, so every user's decoded cache is rebuilt once (do both changes together); the fallback contract ("dst untouched on error", nonzero tail rejected) must be preserved; 0.2.1 has no published speed figure.
   - Effort: S with an upstream API, M if vendored.
   - Smallest test: offline, on a private sample of recorded requests: byte-identical output against the reference decoder for every request and MB/s per format (not a substitute for play); then two ABBA blocks of the cold fast drive, with `JAXE_BCPACK_FAST=0` as an additional control arm.

4. **Run the decoded-store writer below the title's priority, with a low IO-priority hint on its handles** — new.
   - Mechanism: `dstorage store` is the only storage thread at normal priority; on first visits it CRCs and appends every decoded result through buffered writes. Lower its CPU priority and set `FileIoPriorityHintInfo` on `data.bin`/`index.bin` (full background mode is the documented alternative but shares locks with workers).
   - Location: `store.rs:260-274` (spawn), `store.rs:590-642` (loop), `store.rs:370-380` (handles).
   - Expected effect: small reduction in first-visit contention; none when warm. Confidence: low-medium.
   - Risk: the 256 MiB queue fills and results are dropped ("writer's queue full"), leaving more cold decodes for later; a descheduled writer holding an index shard write lock delays workers' lookups.
   - Effort: S.
   - Smallest test: switch-controlled ABBA on the cold fast drive; score hitches and p99, and compare the store's `stored` and `writer's queue full` counts.

5. **Soft-confine storage workers with CPU sets** — new (opt-in for testing).
   - Mechanism: `SetThreadSelectedCpuSets` for `dstorage N` threads to both hardware threads of a few physical cores (or the efficiency class on hybrids), leaving title threads unrestricted, so SMT and private-cache interference falls on other workers.
   - Location: `dstorage.rs:908-918`; topology already parsed under `crates/jaxe-hle/src/modules/placement/`.
   - Expected effect: lower p99 during bursts on SMT CPUs; may raise late-texture counts. Confidence: low.
   - Risk: less decode throughput when the frame leaves cores idle; interaction with `JAXE_CORES` modes and asymmetric-cache CPUs.
   - Effort: S-M.
   - Smallest test: switch ABBA on 6-core/12-thread and 8-core/16-thread hosts, cold fast drive and busy city; score p99/p99.9 and hitches together with `storage waits` (avg, over_100ms) and `bcpack_pending`.

6. **Re-measure two defaults that can take time from the frame** — already default, switches exist.
   - `JAXE_GPU_BCPACK` (default on): A/B against `0` on GPU-bound Radeon settings; the worker can block up to 250 ms and the GPU stage shares the card with rendering (`gpu_decode.rs:139`, `gpu_decode.rs:164-183`).
   - `JAXE_DSTORAGE_PRIORITY=auto` (default) against `-1`: the ABOVE_NORMAL boost can preempt title threads on small CPUs (`dstorage.rs:886-896`).
   - Effort: S (measurement only). Confidence that either hurts tails: low; the test decides. Smallest test: `compare.py --variable` with two ABBA blocks each, cold and warm, scoring hitches plus late-read counters.

7. **Unbuffered reads for archives and the decoded store** — new (opt-in).
   - Mechanism: open with `FILE_FLAG_NO_BUFFERING`, round ranges to the physical sector size, read into page-aligned scratch; removes the system-cache copy and double buffering and is a precondition for BypassIO.
   - Location: `dstorage.rs:139-147`, `dstorage.rs:347-359`, `dstorage.rs:1919-1956`, `store.rs:774-785`.
   - Expected effect: lower kernel CPU per read and less file-cache churn; could be negative on SATA/HDD and for data the store does not cover. Confidence: low.
   - Risk: alignment and end-of-file handling; loss of OS caching.
   - Effort: M.
   - Smallest test: switch ABBA on NVMe and on SATA separately, warm and cold, plus a 16 GiB memory-pressure case.

8. **libdeflate for whole-buffer zlib** — new.
   - Mechanism: replace the streaming zlib-rs call in the storage path with `libdeflater`'s zlib decompress into the destination (keep zlib-rs elsewhere).
   - Location: `dstorage.rs:1845-1892`.
   - Expected effect: about 1.4-1.5x faster inflate by inference from two separate benchmarks; small tail effect, since zlib's share of request time is unknown and results ≥ 16 KiB are cached after the first visit. Confidence: low.
   - Risk: a C build dependency; Apache-2.0/MIT licences.
   - Effort: M.
   - Smallest test: offline byte-compare and MB/s on recorded zlib requests, then cold ABBA; first get the per-kind time split from a diagnostics build.

9. **Decouple IO from decode (asynchronous read-ahead of queued sources and store records)** — new.
   - Mechanism: issue overlapped reads for the next queued requests within the staging budget while workers decode.
   - Expected effect: small on NVMe misses, moderate for store hits and slow drives. Confidence: low. Effort: M-L. IoRing is not justified by any evidence found.
   - Smallest test: only after 1-4; compare read-phase time in a diagnostics build before building it.

10. **Open per-worker archive handles ahead of streaming** — new.
    - Mechanism: create the `ReOpenFile` handles when the archive is opened instead of on each worker's first read during play.
    - Location: `dstorage.rs:334-359`. Expected effect: removes a few one-off stalls per archive; low. Confidence: low. Effort: S. Risk: more handles and startup work.
    - Smallest test: time `reopen` in a diagnostics build; act only if the maximum is above a millisecond.

11. **Stop zero-filling scratch buffers on every request** — new.
    - Location: `dstorage.rs:1745-1757`. Expected effect: minor CPU and cache saving. Confidence: medium that it saves CPU, low that tails move. Effort: S (needs uninitialised-buffer handling). Smallest test: offline microbenchmark, then include in a cold ABBA with candidate 3.

12. **User guidance, no engine change** — exists as documentation in part.
    - Keep the decoded cache on an NVMe at least as fast as the game drive (the engine already logs both devices, `README.md:520`); `docs/cpu.md` already advises `JAXE_DSTORAGE_STORE_ZLIB=0` on slower drives; add a note on checking `fsutil bypassIo state` and antivirus filters only if candidate 7 lands.

13. **Windows DirectStorage runtime as the IO backend, or offline transcoding to GDeflate/Zstd for GPU decompression** — new; not recommended now (section 5): memory destinations are CPU-decompressed, the miss path is decode-bound, GPU decompression competes with rendering, and it needs a second copy of the assets. Effort: L.

Excluded: quality trade-off
- Lowering the title's streamed-memory budget (`--stream-budget`, `apps/jaxe/src/main.rs:150-155`) or otherwise making the title drop mip levels to cut decode volume.
- Skipping, capping or indefinitely deferring high-resolution mip requests, or failing requests under load; widening the existing adaptive deferral (`dstorage.rs:1009-1011`) beyond background classes with proven slack would show as late or blurry textures.
- Reducing workers or confining them so far that textures arrive visibly later than on the console (candidates 4 and 5 must be rejected if late-read counters rise materially).
- Lossy re-encoding of textures, including GACL's perceptual block/component entropy reduction (BLER/CLER) and any re-compression to a lower-quality BC format.
- Any decoder that is not byte-identical to the reference on every request.

### Gaps
- Ranking is by reasoning, not measurement: no captured `storage waits`, `storage demand`, per-kind time split or hitch attribution was available, so the share of frame-time tails actually caused by storage work is unknown. The cheapest next step for the whole list is one diagnostics-build fast drive with a cold store on a 6-core/12-thread host, read for those four signals.
- Candidate 2 depends on container knowledge that was not audited here.
- Candidate 3's in-place decode needs an API that fast-bcpack does not export today.

### Candidates

| Rank | Change | Status | Expected tail effect (confidence) | Quality | Risk | Effort | Smallest matched test |
|---|---|---|---|---|---|---|---|
| 1 | Priority ceiling around storage workers' shared-lock sections (`dstorage.rs:949-979`, `2020-2033`) | new | Fewer rare long stalls, p99.9 and ≥ 50/100 ms hitches on 6-8 cores (medium-low) | none | extra CPU at title priority if sections are long | S | Check `submit_wait_max_us` and lock share first; then switch ABBA ×2, cold fast drive + warm drive, 6c/12t |
| 2 | Prepared decoded store filled before first visit (new command, key `store.rs:697-719`) | new (store is default) | Largest cut in first-visit decode CPU and pop-in; none when warm (medium effect, low feasibility) | none | disk space, long one-time run, key mismatch, invalidation | L | Offline key-equality check; then cold vs prepared ABBA ×2 with fresh seeds, hits replacing misses |
| 3 | In-place fast BCPack decode + fast-bcpack 0.2.1 (`bcpack.rs:650-675`, `Cargo.toml:47`) | new | Less allocation and copy per request, faster BC7; small-moderate (low-medium) | none | one-time cache rebuild; needs upstream API | S-M | Offline byte-identity + MB/s per format; cold fast drive ABBA ×2 |
| 4 | Store writer below title priority + low IO-priority hint (`store.rs:260-274`) | new | Small first-visit gain (low-medium) | none | dropped cache writes, lock inversion with workers | S | Switch ABBA ×2 cold; hitches + `writer's queue full` |
| 5 | CPU-set soft confinement of storage workers (`dstorage.rs:908-918`) | new (opt-in) | Lower p99 in bursts on SMT CPUs (low) | none if late reads do not rise | less throughput, late textures | S-M | Switch ABBA ×2 on 6c/12t and 8c/16t; tails + `storage waits` |
| 6 | Re-measure `JAXE_GPU_BCPACK` and `JAXE_DSTORAGE_PRIORITY=auto` | already default, switches exist | Unknown sign (low) | none | none (measurement) | S | `compare.py --variable`, ABBA ×2, cold and warm |
| 7 | Unbuffered reads for archives and store (`dstorage.rs:139-147`, `347-359`, `store.rs:774-785`) | new (opt-in) | Less kernel copy and cache churn; may hurt on SATA (low) | none | alignment, lost OS cache | M | Switch ABBA ×2 on NVMe and SATA, plus 16 GiB pressure case |
| 8 | libdeflate for storage zlib (`dstorage.rs:1845-1892`) | new | Small (low) | none | C dependency | M | Per-kind time split first; offline byte-compare; cold ABBA |
| 9 | Async read-ahead of queued sources/store records | new | Small on NVMe, moderate on slow drives (low) | none | complexity | M-L | Read-phase time in diagnostics build before building |
| 10 | Pre-open per-worker archive handles (`dstorage.rs:334-359`) | new | Removes one-off stalls (low) | none | handle count | S | Time `reopen`; act only if > 1 ms |
| 11 | No per-request scratch zero-fill (`dstorage.rs:1745-1757`) | new | Minor (low) | none | unsafe buffer handling | S | Offline microbenchmark; ride along with rank 3 |
| 12 | Guidance: cache on fast NVMe, `JAXE_DSTORAGE_STORE_ZLIB=0` on slow drives | exists as documentation | Setup-dependent | none | none | S | Same route with cache on each drive |
| 13 | Windows DirectStorage backend or GDeflate/Zstd GPU transcoding | new, not recommended | None expected for memory destinations (medium) | none | second asset copy, GPU contention | L | Not proposed |
