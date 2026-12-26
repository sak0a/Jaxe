# When the Windows test machine is free

**Start with a diagnostic baseline.** Keep one owner and one process. Wait until existing testing has ended. Use an isolated CLI fixture and a private copy of the benchmark save. The launcher clears inherited switches, can change the engine, workers and cap, and its watcher can stop every matching Jaxe process by name. Never use it alongside a session. Do not copy test binaries over a live install or use player data.

## 1. Pin and build

Use clean, separate worktrees and targets. Fetch the fork's reviewed heads, compare their full hashes with the PRs and retain the output of `git status --porcelain` and `git rev-parse HEAD`. The tested source baseline is `ea616edb5ce8159b25ef49859bce68cf57e6114b`. If main has changed, repeat review and rebuild the proposed integration against the actual target before any merge decision.

| Fork branch | Purpose |
|---|---|
| `perf/command-streams` | Only new engine candidate in this series. Native D3D12, default off. |
| `test/frame-cost-attribution` | Run this guide and the analysis tools from this checkout. |
| `test/gpu-driven-packets`, `test/cross-frame-queues` | Standalone replays. No runtime switches for these. |

Build each engine from its own root with the pinned Rust toolchain, Visual Studio C++ tools and Windows SDK per the repository build instructions. Save each executable from the correct target. Set $diagnosticTarget and $scoringTarget to different new build directories, unique to this revision. Verify dependent DLLs, working directory and actual launch path.

~~~powershell
cargo test --locked -p jaxe-gpu --lib
cargo build --locked --release -p jaxe --features bench,diagnostics --target-dir $diagnosticTarget
cargo build --locked --release -p jaxe --features bench --target-dir $scoringTarget
Get-FileHash -Algorithm SHA256 -LiteralPath $exe
~~~

Stop on errors. Keep the two feature sets apart. In the following examples define paths and full revision strings from the isolated builds. All Python commands run in the analysis checkout. These helpers never start or stop a game.

## 2. Establish what stalls on the baseline

Use diagnostics for this step. Start with frame generation **off**, native output, identical camera, fixed settings, uncapped with VSync off for throughput. Confirm actual internal pixels, upscaler, RT, worker count and adapter. Separately test the normal capped profile for pacing. Compare a warm busy street, fast traversal, a cold start and an unaffected control. Keep each run's original logs locally.

1. In a fresh process set `JAXE_FRAME_TRACE=1` and `JAXE_LOG=info`. Keep complete stderr in UTF-8 or UTF-16 with BOM. Press Ctrl+F1 on entry to the chosen segment and again on exit. Allow the async writer to drain, verify both boundaries and use the actual intervening mark number. Keep the entire single-run file.
2. Run the following for the 60 FPS and 120 FPS budgets. For uniformly slow workloads predeclare an additional threshold such as 25,000 µs before comparisons. Never select one after seeing which produces a favorite ranking.

~~~powershell
python -B reports/frame/evidence/triage.py $stderrLog --continuous --mark 1 --threshold-us 16667
python -B reports/frame/evidence/triage.py $stderrLog --continuous --mark 1 --threshold-us 8334
~~~

3. Inspect unranked warnings, worst intervals and adjacent records. A busy estimate or a fence wait is insufficient to identify GPU pass cost. Record a separate short PIX timing capture or ETW/GPUView trace. Correlate individual CPU submissions, queue waits, fence signals, copies, page-ins and actual presents on a common calibrated clock. Use Radeon GPU Profiler for individual pass costs where supported. Confirm the bottleneck by changing one factor and repeating. Keep captures out of scoring.
4. For a memory cliff count evictions, PCIe traffic, local budget/headroom, repeated generations, first-use waits and whether the CPU ever reads the bytes. For a GPU-bound trace isolate scene, lighting, RT/BLAS and queue bubbles. For a CPU-bound trace measure actual recording and the last worker to submit. Compare the cost of identified work with the gap to 16.67 or 8.33 ms. Concurrent intervals cannot be added.

## 3. Prove activation and correctness before scoring

Run the new ignored hardware test from the engine branch, in isolation under an external deadline. Configure the D3D12 debug layer and GPU validation externally before device creation. Confirm exactly one test runs.

~~~powershell
cargo test --locked -p jaxe-gpu --lib indirect::batch::native::packed_dispatch_covers_each_group_once_and_preserves_constants -- --ignored --exact --nocapture
~~~

Check the limits in the engine branch's `reports/frame/engine/README.md`. Its synthetic root and two fenced submissions leave the production same-list barrier, translated root, descriptor tables and cached rebind for a separate engine run. Verify production D3DCompile cs_5_1, nonzero offsets, sentinels, zero and 115,200 groups, exact budgets, intact neighboring constants and descriptors, reset, root changes and device health. Stop on any debug error, corruption, hang or device removal. The existing ignored clamp test alone is insufficient.

For a separate candidate diagnostic run use `JAXE_INDIRECT_SPLIT_BATCH=1` and `JAXE_LOG=info,jaxe_gpu=debug`. Restart each time. Verify `indirect split batch window` totals for eligible attempts and recorded groups. Divide by the window’s `frames` to obtain per-frame rates. Set `JAXE_CAPTURE` to a pre-created private capture folder and `JAXE_CAPTURE_FRAMES` to comma-separated frame numbers to check `split_batch=1 record_bytes=16` next to the expected shader in `frame-*-ops.txt`. Compare the fallback, unsupported programs, initial shader creation and low-memory behavior. Wine always falls back. If recording is absent or rare, report coverage and move on. No change can save time on an unused path.

Use separate A / unchanged A / B captures with matching scene and motion. Inspect shadows, reflections, screen edges, residual trails, textures, HUD, lighting and motion in day, night, rain and fast traversal. Check dropped draws, input, device health, restart and cache recovery. Use the A/A difference to judge noise. Any unexplained loss blocks promotion.

## 4. Two independent warm comparisons

Write an experiment note following the [performance protocol](../../../.agents/skills/jaxe-performance/references/protocol.md). Include full source and executable hashes, game build, hardware, driver, thermals, power, fixture and cache hashes, scene, settings, CPU plan and success limits. Use release **bench only**. Remove diagnostic overrides and profilers, including `JAXE_GPU_TIMING` even if set to 0. Set `JAXE_FRAME_TRACE=0` in both scoring arms to suppress the automatic trace windows. Check the effective environment. Do not combine other candidates.

- **Default safety** compares the baseline against candidate with the new variable unset in both.
- **Switch isolation** compares the exact same candidate executable with `JAXE_INDIRECT_SPLIT_BATCH=0` in A and `=1` in B. This is diagnostic evidence about the switch. It cannot certify a changed engine for merge.

Use two new, private paths outside Git and the player installation. Check access rights. The helper hashes the executable bytes and writes builds.json and empty run/logs directories. It cannot verify the provenance of those bytes.

~~~powershell
python -B reports/frame/evidence/prepare.py $defaultRoot --base $base --head $head --a $baselineExe --b $candidateExe
python -B reports/frame/evidence/prepare.py $switchRoot --head $head --switch $candidateExe
~~~

Run **A1 B1 B2 A2 A3 B3 B4 A4** in order for each comparison. One fresh process per run. Each workload gets new roots. Keep warm-ups, cold launches and failed attempts in separate archives. Restore equivalent warmed per-arm cache snapshots to one constant private cache path before each run. Verify no new shader misses. Use fresh private seeds for each separate cold comparison. Never edit or remove a player's cache.

Use the same known working `run "<game exe>" --execute … --` arguments, verified disposable SARC0015 fixture and matching settings. For each run set the working directory to its own absolute run path without a trailing slash. Prepare its data copy under `data` including the expected title and account save tree. In the fresh shell used to start that one run, use this recording template. Supply `$arguments` as the exact argument array, `$exe` as the actual executable, `$run` as the absolute directory and `$privateCache` as the restored location. Apply the arm's settings first.

~~~powershell
$env:JAXE_FRAME_TRACE = '0'
$env:JAXE_DRIVE_BENCH = '1'
$env:JAXE_DRIVE_LAPS = '1'
$env:JAXE_PERF_LOG = '1'
$env:JAXE_NO_MODS = '1'
$env:JAXE_DATA_DIR = Join-Path $run 'data'
$env:JAXE_CACHE_DIR = $privateCache
$env:JAXE_DRIVE_DIR = $run
$env:JAXE_DRIVE_DONE = Join-Path $run 'done.txt'
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash
$settings = Get-ChildItem Env: | Where-Object Name -Like 'JAXE_*' | Sort-Object Name
@($hash, ($arguments -join ' ')) + @($settings | ForEach-Object { "$($_.Name)=$($_.Value)" }) |
    Set-Content -Encoding utf8 -LiteralPath (Join-Path $run 'profile.txt')
~~~

Start the prepared test command from this same environment. Keep UTF-8 `stdout.log` and `stderr.log` in the run folder. Manually check the same `route_blake3` across laps where available, since the checker compares route descriptions. Verify a clean real-time lap with one full telemetry row after lap end, correct exit, `tp-log.txt`, `done.txt`, `profile.txt` and exactly one `logs/perf-*.csv`. Default speed 20 m/s. Repeat at 50 m/s as a separate stress test only if long enough to score. Require at least 60 scored seconds and 1,000 intervals. Preserve every failure and repeat an externally invalidated block in full. A candidate crash is a failure.

~~~powershell
python -B .agents/skills/jaxe-performance/scripts/compare.py $defaultRoot
$LASTEXITCODE
python -B .agents/skills/jaxe-performance/scripts/compare.py $switchRoot --variable JAXE_INDIRECT_SPLIT_BATCH
$LASTEXITCODE
~~~

Save JSON and exit codes. Code 2 means invalid, 1 regression, 3 review and 0 automatic timing checks clear. Require both blocks to agree and a gain above 3% and the full baseline range for a speed claim. Also inspect per-run FPS, p50/p95/p99/p99.9, worst stalls, hitch rates, VRAM and input. For 1% and 0.1% lows, report the reciprocal of the mean of the slowest ceil(1% or 0.1% × N) intervals separately if computed. Do not label reciprocal p99 as a tail mean. Extend runs for rare events.

Reject any new device loss, missing work, unexplained visual loss or additional ≥500 ms freeze. Apply all protocol limits per workload. Before considering any merge, run `python -B .agents/skills/jaxe-performance/scripts/merge.py --base $base --head $head --drive $defaultRoot` from the trusted target checkout. This also verifies the build record. Keep experimental defaults off until a native reviewer accepts the evidence. To roll back, unset the switch, restart and return to the verified baseline executable.
