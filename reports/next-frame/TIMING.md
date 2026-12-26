# Replication and BC1 CPU costs

**Decision.** The 64 KiB scratch result replicated. The mixed-size result remains inconclusive. The compact BC1 mapping loop cost more CPU in ordinary RAM. Fusing compaction into the producer failed to establish a repeatable CPU improvement. On these generated streams the existing CPU decoder completed all decoding faster than the original GPU route could prepare its input, even before a GPU submission. This warrants a device comparison with the CPU control.

With O3 dependencies at 32,768 blocks, the original preparation median was 19.608 ms per call versus 5.273 ms to finish on CPU. At 262,144 blocks the corresponding figures were 153.341 and 43.143 ms. In a separate A/B series the fused producer was 7.01% and 6.26% slower in pooled medians. These latter increases failed the consistency rule. The O2 dependency series even changed the direction of their pooled deltas. **Do not subtract any of these worker durations from a frame interval.** They can overlap rendering, occur during loading or disappear on cache hits.

## Method

One pinned Linux cloud vCPU, logical CPU 1 on an Intel Xeon Platinum 8370C guest. Rust 1.98.1 with `-O`, no Jaxe overrides or competing builds from this job. Independent processes, warmed buffers and two balanced four-run blocks per size and comparison. Host scheduling, clocks and thermals were outside our control. Every timed trial is included. Two AI reviewers checked the workload, normalization and model. This measures a cached CPU operation under a particular compiler and CPU. No title files, disk service, real write-combined memory, driver work, GPU transfers or presentation are measured.

Each block is A B B A or A C C A. Each per-arm number is a median. A spread is max minus min within that group. Change is (other / A − 1) × 100%, so negative is shorter. Require over 5% and an absolute difference greater than A spread in each block and pooled, in the same direction. The final column tests magnitude for each row individually, including regressions. Large outliers stay in the data. A 3,394.667 µs writer trial illustrates why a single ratio is insufficient.

- **Storage** in ms per GiB. [#11 original benchmark](https://github.com/sak0a/Jaxe/blob/dd44c6c01f118bd985fb0bfcb5d4a4f18abb86c4/reports/cloud-validation/probes/storage_bench.py), A ea616ed, B 8a65be6. Same 64 validated warm copies, then 1 GiB of RAM copying at 64 KiB steady or alternating 256 KiB and 1 MiB. The earlier steady result was 64.005 → 40.371 ms. Here it was 68.188 → 42.407 ms. The mixed-size second block improved by only 1.32%.
- **Writer** in µs per call. [cpu.py](bc1/cpu.py) and [cpu.rs](bc1/cpu.rs). A copies each stock 16-byte row, B invokes the 12-byte [mapping writer](https://github.com/sak0a/Jaxe/blob/a6b818146a73dbf1b49c329943d7c3d273fbbcdd/crates/jaxe-gpu/src/gpu_decode/compact.rs). Each call includes 256 history entries. After 16 warm calls, trials do 2,033 or 256 calls respectively. Divide by the call count. The actual input volume is calls × (blocks + 256) × 16, slightly over 1 GiB in each case. The compact writer took 5.11× and 2.29× the direct-copy time. The separate differential checked bytes. Timed loops use black box barriers.
- **Producer** in µs per call. [producer.py](bc1/producer.py) and [producer.rs](bc1/producer.rs). A builds all original records and performs the 16-byte copy. B generates packed records during the same entropy walk and copies 12-byte rows. It never uses the slower repacking writer. **CPU decode** compares a fresh set of A trials with C, the existing `bcpack::decode` writing the final CPU output. C and A deliberately have different endpoints. A omits the dispatch, wait and readback that are still required to get that output. These trials use the same synthetic source per size, seed 1217 + block count, built-in tables, 4 warm calls then 128 or 16 calls, each trial representing 32 MiB of logical BC1 output. Source creation, tables and preflight checks are excluded. All 24 eligibility probes accepted fast decoding and CPU outputs matched the reference.

## Measurements

The primary producer and CPU comparison uses release dependencies at O3, no fat LTO, with the standalone fixture at O3. Production Windows code generation may differ. The first run used the default dependency profile, O2 with debug checks, so it is reported separately. An additional guard in the O3 replay checks `fast_enabled()`. The O2 session also had no overrides. Timing began only after malformed-input controls passed. No measured trial was discarded.

| Case | Block | A | Other | A spread | Change | Clears magnitude |
|---|---|---:|---:|---:|---:|---|
| Storage steady | 1 | 68.046 | 42.407 | 3.269 | -37.68% | yes |
| Storage steady | 2 | 69.878 | 40.438 | 6.364 | -42.13% | yes |
| Storage steady | Pooled | 68.188 | 42.407 | 6.648 | -37.81% | yes |
| Storage mixed | 1 | 133.630 | 87.869 | 3.228 | -34.24% | yes |
| Storage mixed | 2 | 125.150 | 123.503 | 0.630 | -1.32% | no |
| Storage mixed | Pooled | 128.740 | 89.569 | 10.410 | -30.43% | yes |
| Writer 32768 | 1 | 25.006 | 109.654 | 6.861 | +338.51% | yes |
| Writer 32768 | 2 | 20.659 | 110.274 | 1.728 | +433.77% | yes |
| Writer 32768 | Pooled | 21.549 | 110.097 | 8.642 | +410.90% | yes |
| Writer 262144 | 1 | 534.576 | 2220.600 | 147.582 | +315.39% | yes |
| Writer 262144 | 2 | 439.130 | 999.231 | 3.414 | +127.55% | yes |
| Writer 262144 | Pooled | 450.811 | 1033.828 | 170.944 | +129.33% | yes |
| Producer 32768 | 1 | 19330.896 | 20144.173 | 239.998 | +4.21% | no |
| Producer 32768 | 2 | 19814.779 | 21128.859 | 555.368 | +6.63% | yes |
| Producer 32768 | Pooled | 19493.995 | 20860.065 | 881.566 | +7.01% | yes |
| CPU decode 32768 | 1 | 19544.552 | 5537.474 | 659.273 | -71.67% | yes |
| CPU decode 32768 | 2 | 19607.796 | 4988.321 | 405.117 | -74.56% | yes |
| CPU decode 32768 | Pooled | 19607.796 | 5272.641 | 659.273 | -73.11% | yes |
| Producer 262144 | 1 | 161069.755 | 165675.576 | 11472.189 | +2.86% | no |
| Producer 262144 | 2 | 155286.268 | 165766.425 | 2413.797 | +6.75% | yes |
| Producer 262144 | Pooled | 155913.414 | 165675.576 | 12726.480 | +6.26% | no |
| CPU decode 262144 | 1 | 157161.163 | 42706.463 | 6855.943 | -72.83% | yes |
| CPU decode 262144 | 2 | 151306.421 | 43631.300 | 3284.854 | -71.16% | yes |
| CPU decode 262144 | Pooled | 153341.019 | 43143.486 | 10925.141 | -71.86% | yes |

### Per-trial normalized values

| Case | A1 | Other 1 | Other 2 | A2 | A3 | Other 3 | Other 4 | A4 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Storage steady | 66.412 | 41.988 | 42.826 | 69.681 | 73.060 | 37.891 | 42.986 | 66.696 |
| Storage mixed | 135.244 | 84.123 | 91.614 | 132.016 | 125.465 | 87.524 | 159.483 | 124.835 |
| Writer 32768 | 28.437 | 110.344 | 108.965 | 21.575 | 19.795 | 109.850 | 110.697 | 21.524 |
| Writer 262144 | 608.367 | 1046.533 | 3394.667 | 460.784 | 437.423 | 1021.123 | 977.339 | 440.837 |
| Producer 32768 | 19450.895 | 21219.817 | 19068.529 | 19210.897 | 19537.095 | 20500.314 | 21757.405 | 20092.463 |
| CPU decode 32768 | 19874.188 | 5477.938 | 5597.011 | 19214.915 | 19405.237 | 4909.299 | 5067.344 | 19810.354 |
| Producer 262144 | 166805.850 | 175801.289 | 155549.863 | 155333.661 | 154079.369 | 151646.964 | 179885.887 | 156493.167 |
| CPU decode 262144 | 153733.191 | 41837.782 | 43575.144 | 160589.134 | 149663.993 | 44550.772 | 42711.827 | 152948.848 |

## First producer run with O2 dependencies

| Case | Block | A | Other | A spread | Change | Clears magnitude |
|---|---|---:|---:|---:|---:|---|
| Producer 32768 | 1 | 20298.309 | 19659.677 | 1185.792 | -3.15% | no |
| Producer 32768 | 2 | 20188.025 | 21154.522 | 1975.297 | +4.79% | no |
| Producer 32768 | Pooled | 20298.309 | 19782.184 | 1975.297 | -2.54% | no |
| CPU decode 32768 | 1 | 19589.264 | 5646.897 | 376.795 | -71.17% | yes |
| CPU decode 32768 | 2 | 20209.800 | 5392.839 | 1853.021 | -73.32% | yes |
| CPU decode 32768 | Pooled | 19589.264 | 5475.664 | 1853.021 | -72.05% | yes |
| Producer 262144 | 1 | 159681.823 | 157924.288 | 5604.050 | -1.10% | no |
| Producer 262144 | 2 | 161520.026 | 152641.867 | 6427.994 | -5.50% | yes |
| Producer 262144 | Pooled | 160394.938 | 156653.090 | 7854.225 | -2.33% | no |
| CPU decode 262144 | 1 | 158507.588 | 44077.825 | 493.471 | -72.19% | yes |
| CPU decode 262144 | 2 | 152308.296 | 44863.972 | 9402.146 | -70.54% | yes |
| CPU decode 262144 | Pooled | 157635.111 | 44077.825 | 11147.101 | -72.04% | yes |

### Per-trial normalized values

| Case | A1 | Other 1 | Other 2 | A2 | A3 | Other 3 | Other 4 | A4 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Producer 32768 | 20891.205 | 19397.348 | 19922.006 | 19705.413 | 19200.376 | 22666.684 | 19642.361 | 21175.673 |
| CPU decode 32768 | 19400.867 | 5505.649 | 5788.145 | 19777.662 | 19283.290 | 5445.679 | 5339.998 | 21136.311 |
| Producer 262144 | 162483.848 | 156197.940 | 159650.636 | 156879.798 | 158306.029 | 148175.494 | 157108.240 | 164734.023 |
| CPU decode 262144 | 158260.853 | 44077.425 | 44078.225 | 158754.324 | 147607.223 | 43507.906 | 46220.038 | 157009.369 |

## Replay

From the experiment checkout set ENGINE to a clean compact-upload checkout and FIRST to the [first validation kit](https://github.com/sak0a/Jaxe/tree/dd44c6c01f118bd985fb0bfcb5d4a4f18abb86c4/reports/cloud-validation). Use an available idle logical CPU. Each BC1 row of program output gives block count, arm, calls and total nanoseconds. Divide by calls and 1,000 for µs per call. For storage divide trial nanoseconds by 1,000,000.

~~~sh
KIT="$PWD/reports/next-frame"
taskset -c 1 python3 -B "$FIRST/probes/storage_bench.py" ea616edb5ce8159b25ef49859bce68cf57e6114b 8a65be6dd3de78df5e2ede039cc252fe5eb6cac4
taskset -c 1 python3 -B "$KIT/bc1/cpu.py" "$ENGINE"
taskset -c 1 python3 -B "$KIT/bc1/producer.py" --time
taskset -c 1 python3 -B "$KIT/bc1/producer.py" --time --release-deps
~~~

### Executables used here

SHA-256 identifies the local executables. Temporary source locations and compiler builds can affect reproducibility of binary hashes.

- Storage A `ebaf393d7433bf0894b058aca7fa9ab5166df06b00c9d155cccca8a955de5feb`
- Storage B `7be14fcc7c291ea801754110bae62c6f329f31ae450277212b3bc0e833440453`
- Writer `ad37478b056ebd748edf320358b48b673294cd93f0b2aaec539e01c53cbddda8`
- Producer O2 dependencies `9b1244c62c86d7bdd688382112a1f23b3dc952f3519d2e28ebeff264101d1b50`
- Producer O3 dependencies `2c662ee541912e3f30d25fd9233b3a991c0a3a7c4c2e1f27f9984e5b95c8f576`
