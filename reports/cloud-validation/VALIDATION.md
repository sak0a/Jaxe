# Reproduction and hardware plan

## Reproduce the code experiments

Use a disposable local clone of [sak0a/Jaxe](https://github.com/sak0a/Jaxe) with full history containing `ea616edb5ce8159b25ef49859bce68cf57e6114b`. Run from its root. Keep this report checked out in another directory so its scripts remain available while testing a draft. The probes read the current working tree and the Git object for the baseline. Use a clean checkout of the indicated source. Tested on Linux x86-64, Python 3.12 and Rust 1.98.1. Use Git, Cargo, a C compiler, Pillow for the optics tests and a temporary directory that permits executables. The shader and storage probes need cached dependencies or registry access.

Example from a clone with this report checked out, using a fresh directory for #10. The fetched revision is checked before running the probe. Stop if it differs and reassess the new commit.

```bash
KIT="$PWD/reports/cloud-validation"
git fetch https://github.com/sak0a/Jaxe.git refs/pull/10/head &&
test "$(git rev-parse FETCH_HEAD)" = 42854250af9da0f671233c187da9044bc365dd6d &&
  git worktree add --detach ../rt-check FETCH_HEAD &&
  (cd ../rt-check && python3 -B "$KIT/probes/rt.py") &&
python3 -B "$KIT/test_lows.py"
```

### Pinned heads

| Draft | Tested source |
|---|---|
| [#6](https://github.com/sak0a/Jaxe/pull/6) | [`82f563b4bfc61d02e79357e61fe911abaa37d3f7`](https://github.com/sak0a/Jaxe/commit/82f563b4bfc61d02e79357e61fe911abaa37d3f7) |
| [#7](https://github.com/sak0a/Jaxe/pull/7) | [`e53a96dc810bd111b8a1b76ea63835294beb47b2`](https://github.com/sak0a/Jaxe/commit/e53a96dc810bd111b8a1b76ea63835294beb47b2) |
| [#8](https://github.com/sak0a/Jaxe/pull/8) | [`7df18eb1b27d0d8ab33208e226be4e3d3295e070`](https://github.com/sak0a/Jaxe/commit/7df18eb1b27d0d8ab33208e226be4e3d3295e070) |
| [#9](https://github.com/sak0a/Jaxe/pull/9) | [`5ab34ebfe5bdf04b8f9d76de70d21f6757f7a551`](https://github.com/sak0a/Jaxe/commit/5ab34ebfe5bdf04b8f9d76de70d21f6757f7a551) |
| [#10](https://github.com/sak0a/Jaxe/pull/10) | [`42854250af9da0f671233c187da9044bc365dd6d`](https://github.com/sak0a/Jaxe/commit/42854250af9da0f671233c187da9044bc365dd6d) |
| [#11](https://github.com/sak0a/Jaxe/pull/11) | [`8a65be6dd3de78df5e2ede039cc252fe5eb6cac4`](https://github.com/sak0a/Jaxe/commit/8a65be6dd3de78df5e2ede039cc252fe5eb6cac4) |
| [#12](https://github.com/sak0a/Jaxe/pull/12) | [`927c7f20f358871c3cb756d1d512a930e625702e`](https://github.com/sak0a/Jaxe/commit/927c7f20f358871c3cb756d1d512a930e625702e) |
| [#13](https://github.com/sak0a/Jaxe/pull/13) | [`0d01d640ad05b2182c3fe97a7d1815aaf1c44ddb`](https://github.com/sak0a/Jaxe/commit/0d01d640ad05b2182c3fe97a7d1815aaf1c44ddb) |
| [#14](https://github.com/sak0a/Jaxe/pull/14) | [`e266d4102330dbba446627cb88451462d603e251`](https://github.com/sak0a/Jaxe/commit/e266d4102330dbba446627cb88451462d603e251) |

Each probe can also run directly from its matching revision. In the following table use `python3 -B "$KIT/probes/NAME.py"`. Only run against a trusted checkout. The tests compile code from the working tree and extract functions using fixed source boundaries. An upstream refactor can invalidate a fixture. Resolve that against the new source before interpreting results.

| Draft | NAME | What is real and what is simulated |
|---|---|---|
| #6 | `queue_lock`, `queue_order` | Production pending and flush logic. Mock lookup and host. The baseline lock failure is expected. Both revisions reproduce the distinct detached-work gap. |
| #7 | `uploads` | Production direct write logic and interval selection, allocation counter and normal RAM destination. No write-combined PCIe mapping. |
| #8 | `mips` | Store release/trim and eviction logic. Synthetic time, allocations and DXGI reports. |
| #9 | `planner` | Production planning and range helpers. Generated summaries, mocked host state. |
| #10 | `rt` | Previous barrier loop, current planner and overlap rules over synthetic shapes. No command execution. `decoded` is an additional model of a different resource. |
| #11 | `storage` | Production scratch, range, inflation and retry paths. The old implementation must fail one new test. Windows I/O is outside this fixture. |
| #12 | `shader` | First run `cargo build --locked -p jaxe-shader --lib`. Both sides use this library and the actual metadata consumer with an unused D3D12 binding plan stubbed. |
| #13 | `order` | Complete synchronous cut path with real preparation and pending helpers. Mocked handles, host, group planning and wait release. |
| #14 | `pso` | Queue methods with synthetic shader jobs and ownership. No driver compiler is invoked. |

### Additional checks

```bash
python3 -B -m unittest discover -s .agents/tests
(cd tools && python3 -B -m unittest test_frame_lab test_frame_work test_regression_batch test_inspect_lighting test_measure_optics)
bash "$KIT/probes/portable_tests.sh"
python3 -B "$KIT/probes/guards.py" --dxc "$DXC"
```

The shell test uses abort-on-call stand-ins for two Win32 imports to link the shader suite on Linux. It leaves the repository's existing ignored tests alone. The DXIL check uses a real [Microsoft DXC release](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611), the optimization flags in `apps/jaxe/build.rs` and the project's `tools/test_ray_query_guards.py`. Its 17 builds cover the query guard check, including the guarded and base binning shaders. To inspect a full pack built in the standard location run `python3 -B "$KIT/probes/pack_check.py"`. For a warm audit add `--builder` and the path to the standalone compiled Rust build script with `DXC` set. The temporary guard directory is a fixture. This checks compiler output only.

For the CPU scratch benchmark use a local clone containing the two Git objects. Fetch the exact draft into a disposable clone if needed. Pin one available logical CPU, reserve it from other jobs and retain all outputs. The two arms use identical local memory copies and no I/O. See [the evidence summary](README.md#scope-of-verification).

```bash
git fetch https://github.com/sak0a/Jaxe.git refs/pull/11/head &&
test "$(git rev-parse FETCH_HEAD)" = 8a65be6dd3de78df5e2ede039cc252fe5eb6cac4 &&
taskset -c 1 python3 -B "$KIT/probes/storage_bench.py" ea616edb5ce8159b25ef49859bce68cf57e6114b 8a65be6dd3de78df5e2ede039cc252fe5eb6cac4
```

## First device experiment

**Only when a separate Windows D3D12 test setup is available and idle.** Keep the active desktop and other sessions untouched. The project warns that the launcher benchmark watcher terminates processes by name. Never run it alongside another session. Use private isolated copies of the prepared data and save.

1. Choose one draft. For #10, first collect an unchanged diagnostic traversal. Log accepted build count, private and title count, aligned private sum and largest group per call, barrier reason, actual backing class, pool hits, idle bytes and local DXGI usage. The global high-water value alone cannot identify the saving. Include a scene transition that rehydrates geometry. If private work rarely spans barriers, defer this draft.
2. On confirmed hits compare base and #10 only. Preserve the existing guard, title scratch and list order. Compare Navi 2x, an unguarded adapter and the forced serial control independently. Include refit-to-rebuild, mixed title/private jobs, abandoned and replayed lists, overlapping queues and allocation failure. Inspect debug layer and GPU-based validation outside timing. Abort on any overlap, altered geometry or new device error.
3. Require at least 10% lower matched per-call peak private bytes above the baseline spread. Record real heap blocks, committed fallback, budget, headroom, shared memory, idle pool after reset, evictions and repeated traversal. A smaller requested allocation alone cannot support a claim about physical memory. If scratch is immaterial, prioritize the measured stall class in the next table.

| Observation | Candidate and specific evidence | Negative control |
|---|---|---|
| Cold preparation or warm restart dominates | #12 and #14 separately. Keep cache seeds and worker limits fixed. Count decodes, first binds, lock hold distributions, permit waits and dropped work. Require over 3% faster preparation for #12. | Already resident first binds. Verify identical flags, final bound DXIL and audit results. |
| Queue CPU work limits the route | #9. Confirm `split_points` actually plans, log joins, peak capacity and CPU per plan. Require over 5% lower median planning time. | GPU-lagged and disabled cases. Match cuts, readbacks and fence order. |
| Direct uploads dominate recording | #7. Verify direct-feed startup log. Track single/multi-stripe mix, allocator events and p99. Require over 1% p99 reduction. | Staged path with `JAXE_FEED_DIRECT=0`. Verify bytes, fences and motion. |
| Streaming bursts after cache misses | #11. Separate queue time and read-to-ready service time per format. Require over 5% lower matched service time. Inspect actual decoded bytes and fine mip arrival. | Cache hits, cold growth, oversized, malformed and short-read cases. |
| Budget query failures or growth in retirement history | #8. Simulate only on a test build, then verify real local failures separately. Track frame zero, repeated reports, retirement lag, re-creation and stutters. | Valid automatic, explicit zero/unlimited, successful zero-value report and recovery. |
| Synchronous hangs or wrong order | #6 and #13 separately using settings in [the queue findings](README.md#three-different-queue-findings). Unset `JAXE_GPU_TIMING` and confirm late submission. For #6 force expired replacements with `JAXE_MERGE_WINDOW_US=0`. Trace actual host enqueue and signals. | Test default submit-ahead and merging disabled separately for both. For #13 also test cut-first enabled. Require no lost work or inversions. |

## Matched measurement contract

Follow the fork's [measurement protocol](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/.agents/skills/jaxe-performance/references/protocol.md) including the private `builds.json` record. Record hardware, driver, build flags, Git SHA, full executable SHA-256, effective settings, data and cache history. Use matched Windows release builds, the real D3D12 SDK and native dependencies. Start with `cargo test --locked -p jaxe-gpu -p jaxe-hle --lib` and `cargo build --locked --release -p jaxe --features bench`. Confirm the benchmark engine and current presentation path. An integrated image must be remeasured after any change.

- One timing owner. Freeze worker settings and driver configuration. Native internal and output resolution, full intended detail and RT, frame generation off, no dynamic scaling, identical AA and refresh. Check effective settings in logs. Keep a reconstructed 4K run separate. Uncap throughput tests. Test pacing under a fixed cap separately.
- Separate a busy city, fast entry into a new district, wet night traffic, indoor transitions and a quiet control. Keep 20 and 50 m/s drives separate. Use roomy and physically constrained memory conditions. Include a repeated traversal soak and cold preparation, warm restart, obsolete blob and fallback cases. Warm up each arm unscored and reset each cold attempt from equivalent private seeds.
- Keep diagnostics, debug layer, GPU timing, frame trace, PIX/RGP, image capture and latency instruments out of scored runs. For isolated CLI runs use known working fixture arguments with `JAXE_DRIVE_BENCH=1`, `JAXE_DRIVE_LAPS=1`, `JAXE_PERF_LOG=1`, unique `JAXE_DRIVE_DIR` and its `JAXE_DRIVE_DONE` pointing to `done.txt`. Create `logs` before launch. Preserve `profile.txt`, `tp-log.txt`, `done.txt` and the original CSV as specified in the protocol.
- Collect A1 B1 B2 A2, then A3 B3 B4 A4 in chronological order per condition. Verify genuine completed laps and zero deaths. Retain every failed attempt. Repeat a whole invalid block and explain why. Accept a gain only in the intended direction in both blocks and above the declared minimum and A's full range. Include absolute as well as relative deltas. A single block is a screen.
- Reject any extra ≥500 ms freeze, over 3% FPS loss, p95/p99/p99.9 worsening over 8/12/15%, or extra ≥50/100 ms hitches above 3/0.5 per minute. Treat added drops, pressure, latency, visible differences, hangs, stale output or driver loss as independent blockers. Stop and capture DRED breadcrumbs and fault category privately on device removal. Restore base and verify recovery.

### Scoring and latency

```powershell
python -B .agents/skills/jaxe-performance/scripts/compare.py $comparisonRoot
python -B "$kit/lows.py" $comparisonRoot
python -B .agents/skills/jaxe-performance/scripts/merge.py --base $base --head $head --drive $root20 --drive $root50
```

The supplementary scorer loads the trusted repository's scorer in an isolated Python module. It adds metrics at the original sample boundary. Existing decisions and limits are unchanged. Keep raw logs private. Use absolute microseconds, complete scored rows and nearest-rank percentiles. Use at least 60 seconds and 1,000 intervals. At 60 FPS a minute yields only four frames in the slowest 0.1%, so collect longer runs and report each lap separately.

- **1% and 0.1% low FPS** equal 1,000,000 divided by the mean microseconds of the slowest `ceil(n × fraction)` frames. The report also includes the count and share of elapsed time. These differ from reciprocal p99 or p99.9.
- **Over 60 Hz budget** means `60 × present_us > 1,000,000`. Report the total, fraction, stretches and longest run. A 16,667 µs interval exceeds that exact threshold. At a locked cap microsecond rounding can exaggerate the count. Inspect excess magnitude and actual display changes.
- **Excess ms per minute** sums only time above the budget, normalized by recorded elapsed minutes. The share contributed by intervals ≥50 ms helps distinguish isolated hitches from sustained misses. It measures engine pacing, without assigning a cause or predicting recoverable time.
- Compare [PresentMon](https://github.com/GameTechDev/PresentMon/blob/main/README-ConsoleApplication.md) display changes against engine intervals. Measure input-to-photon with a high-speed camera or hardware latency tool under CPU and GPU load. A marker alone cannot prove lower latency.

### Visual and stability review

Pair identical A, repeated A and B captures with the same game build, seed, weather, camera path and time of day. Review stills and motion. Check wet reflections, vegetation, distant LOD changes, glass tint, shadow edges, skinning, indirect light, temporal ghosting, road markings, particle effects, fine texture arrival and camera reversals. Disable draw-skipping shortcuts. Match console motion blur, vignette and postprocessing intentionally. Verify final title shader or replacement selection. Keep the same color space and HDR state. Use A/A to estimate natural variation. Console parity additionally requires time-aligned original Xbox reference captures and review of differences across the full sequence. No such captures were available.
