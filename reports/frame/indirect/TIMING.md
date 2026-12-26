# Cost of recording one synthetic run

**Reuse is worth testing first on long, unchanged runs.** At 64 nonempty events, median host cost per run fell from 4.016 to 0.852 µs for an exact cache hit. Even changing the final argument invalidates the run. There is no measured hit rate in Jaxe. Single-draw generation was slower and the other single-draw results were inconclusive.

## Paired observations on a CPU Vulkan driver

Each row compares a fresh set of direct launches (A) to a single candidate (B). Units are **microseconds per group of draws**, with pooled median [minimum, maximum] across four launch medians. Negative changes mean less host time. Each launch median is over nine averages of 10,000 recordings after 500 warmups. This does not measure p95 submission time.

| Input | Candidate | A, µs | B, µs | Block 1 | Block 2 | Pooled | Screen |
|---|---|---:|---:|---:|---:|---:|---|
| 1 | packed | 0.381 [0.358, 0.509] | 0.463 [0.440, 0.503] | +5.3% | +26.3% | +21.5% | inconclusive |
| 1 | gpu | 0.392 [0.281, 0.466] | 0.930 [0.897, 0.977] | +165.7% | +126.6% | +137.6% | slower |
| 1 | retained | 0.387 [0.386, 0.590] | 0.436 [0.356, 0.465] | +12.6% | -15.8% | +12.6% | inconclusive |
| 64 mixed | packed | 4.151 [3.819, 4.479] | 1.950 [1.840, 2.033] | -51.2% | -54.8% | -53.0% | faster |
| 64 mixed | gpu | 4.114 [4.006, 5.254] | 2.630 [2.612, 2.650] | -34.8% | -44.2% | -36.1% | faster |
| 64 mixed | retained | 4.232 [4.019, 5.128] | 0.846 [0.805, 0.952] | -82.7% | -77.8% | -80.0% | faster |
| 64 mixed | skip | 3.933 [3.761, 4.485] | 3.047 [2.969, 3.805] | -9.9% | -29.3% | -22.5% | faster |
| 64 mixed | miss | 4.270 [3.720, 5.775] | 4.346 [4.281, 4.386] | -8.5% | +1.5% | +1.8% | inconclusive |
| 64 live | packed | 4.070 [3.934, 4.560] | 2.022 [1.998, 2.713] | -44.8% | -50.1% | -50.3% | faster |
| 64 live | gpu | 4.029 [3.809, 4.569] | 2.633 [2.612, 2.653] | -34.5% | -37.3% | -34.7% | faster |
| 64 live | retained | 4.016 [3.876, 4.099] | 0.852 [0.813, 0.911] | -77.7% | -79.5% | -78.8% | faster |

Run order was A B B A A B B A per row. All 88 timed processes succeeded, giving 792 batch times. The predeclared screen requires both blocks and pooled change to exceed 5% in one direction, with the absolute pooled delta greater than both arm ranges. The shared cloud CPU exhibited substantial spread. This screen is descriptive. Separate pairs cannot establish differences between candidates. No benchmarks on a discrete GPU, AMD driver, D3D12 or in-game workload.

- **packed** validates and allocates a fresh CPU list, writes the arguments and records one multidraw. **gpu** validates the dictionary, performs per-event lookups, writes IDs and records dispatch, barrier and indirect count. Direct uses prepared events and skips the batching checks. The cost includes these choices, so it cannot isolate API call cost.
- **retained** reuses one private packed buffer on a hit. It compares live state, index data, each tuple, serial, binding and eligibility every time. Its initial certification, copying and upload are outside timing. The **miss** control changes the last tuple of the cached run, then records all current draws on every miss. It excludes rebuild. Mixed runs contain 16 empty events. **skip** omits only these on the direct path. The live control replaces each empty event with the first nonempty draw.
- **Coverage.** Check mode submits and verifies coherent generation and pipeline changes and a changed first instance via the current direct fallback. It also checks 11 rejection cases and two unchanged hits at each of four sizes, plus dense, skip-only and late-miss controls. These identities are synthetic. A production key must track every observable state change and resource lifetime. For repeated reads a buffer must stay immutable until its last reader retires.
- **Boundary.** Timed work includes preparation as above, command buffer begin, render setup, binding, recording, end and reset. No submit, GPU execution, completion, CPU guest translation, cache construction, Vulkan validation layers or readback. Warmup cannot rule out page faults. Full GPU generation still owes compute and a dependency. A retained hit would need roughly 32 fully exposed live groups at the observed difference to sum to 0.1 ms of this host work. That arithmetic establishes a coverage target only. The game may have zero such groups.

## Reproduction on Linux

Use the [fixture prerequisites](README.md#reproduce). The test ran on a virtual Xeon Platinum 8370C with GCC 14, Mesa 25.0.7 llvmpipe LLVM 19.1.7 and CPU 1. Use a new private directory and select a CPU in the allowed affinity mask. One timing process at a time, no concurrent builds. Executable SHA-256 `4c0c4cb71c732473ae86e6251caa363dbe38fd9d44c2f012bf9be21b238e9a5b`.

~~~sh
python3 -B reports/frame/indirect/measure.py "$out" --icds "$icds" --build-only
python3 -B reports/frame/indirect/measure.py "$out" --icds "$icds" --cpu 1
~~~

Keep attempts.jsonl and results.json from the selected directory. The first run builds and checks. The second repeats the controls and uses exclusive creation for the timing records. A failed launch is logged and stops the series. Repeat a new complete series if needed, retaining the failure separately.
