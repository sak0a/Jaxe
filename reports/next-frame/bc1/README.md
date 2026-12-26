# Can we eliminate BC1 traffic?

**The leading shader candidate uses 12 bytes for a 16-byte input record and adds six channels in one packed word.** It matched the CPU reference on the tested streams. A major CPU cost showed up when packing during the copy. [CPU measurements](../TIMING.md) and [the opt-in engine revision](https://github.com/sak0a/Jaxe/commit/a6b818146a73dbf1b49c329943d7c3d273fbbcdd) make this a falsifiable experiment. Do not select a default from static compiler statistics.

## Path and opportunity

[DirectStorage unpack](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-hle/src/modules/dstorage.rs#L1805-L1842) gives BC1 a GPU attempt, with CPU fallback. The [producer](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-formats/src/bcpack.rs#L2114-L2207) still entropy-decodes on the CPU. It adds 256 history entries, caps each independent chain at 63 links and folds the exhausted component into a checkpoint. The [original compute route](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-gpu/src/gpu_decode.rs) maps an ordinary upload resource, writes the records, dispatches against that resource, copies the result to readback, waits on a private fence and copies into a CPU slice. A busy engine falls back immediately. Initialization or execution failure can leave this lane unavailable.

For N blocks define R = N + 256. Eligible N is 32,768–262,144. The result always has 8N bytes. Count the following separately.

| Quantity | Current | Compact | Split plane |
|---|---:|---:|---:|
| Logical source bytes | 16R | 12R | 8R + 4 ceil(R/2) |
| Largest mapped input | 4,198,400 | 3,148,800 | 2,624,000 |
| Largest GPU result | 2,097,152 | 2,097,152 | 2,097,152 |
| Largest readback | 2,097,152 | 2,097,152 | 2,097,152 |

The compact mapping writer saves exactly 4R logical bytes, a quarter of the input. CPU record capacity stays at 16R in the engine draft. Only the separate producer experiment requests 12R for this CPU vector as well. Split saves up to 37.5% and pads odd R with two bytes. Heap alignment, caching and repeated dependent reads make actual traffic different. Ordinary upload memory can be read remotely by the GPU. The upper bound on the number of shader row visits is 128N. Do not equate the mapping size to PCIe counters or VRAM.

[Upstream #575](https://github.com/JaxeMaster/Jaxe/pull/575) reports 211.5 MiB of GPU BC1 output over available reports from one 20 m/s pass with multiple changes, a Radeon RX 9070 XT and no frame generation. [#576](https://github.com/JaxeMaster/Jaxe/pull/576) enabled long-chain handling. This is stronger engagement evidence than the [older rejection counts](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/docs/rendering-cache-ab.md). For exactly that volume the saving would be about 106 MiB **over the entire sample**, using 0.5 × output bytes + 1,024 per successful call. The original amount is rounded and the number of calls unknown. There is no basis to assign a frame-time change, particularly on a cached drive.

## Four shader variants across three layouts

- Stock stores two byte-spaced RGB residuals, a 32-bit packed index term and two byte distances in a fourth word. Color and index history pointers can differ.
- The [first compact draft](https://github.com/sak0a/Jaxe/commit/4179a1689f33175b2130349548426dac0a4c0c4f) stores two 565 residues in word zero, the unchanged links in word one and the unchanged indices in word two. Both loops use overlapping eight-byte reads, at offsets 0 and 4. Every offset is a multiple of four. The last read ends exactly at the row boundary. The intermediate sum only needs each channel modulo 32, 64 or 32. Reducing the inputs first is exact even for wrapping byte deltas.
- Split stores endpoint pairs and indices contiguously, then two sets of links per word. Dependent loads become more expensive in the static compiled program despite the smaller footprint.
- SWAR uses the same interleaved rows. Each endpoint has high bits at 4, 10 and 15, with the other endpoint shifted by 16. Let H = 0x84108410. The update is `((x & ~H) + (y & ~H)) ^ ((x ^ y) & H)`. In a w-bit channel the low parts sum to at most 2^w − 2. Thus no carry enters the next channel. XOR with the two high bits adds them to the channel's own carry modulo two. A plain 32-bit add would leak a red overflow into the other endpoint's blue channel. The independent index recurrence is unchanged.

Two AI reviewers checked the packing, link bounds, alignment, memory ownership and shader. Independent scalar checks included every 565 value, adversarial neighbors and a million packed pairs. The real dispatch test below also includes simultaneous channel wrap, isolated histories, high distances, the last partial group and a 64-read chain.

## AMD cross-compilation

[DXC](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.10.2611) emitted DXIL and Vulkan 1.2 SPIR-V, both validated. [Mesa RADV](https://docs.mesa3d.org/drivers/radv.html) compiled the SPIR-V to AMD machine code using null devices. Each cell gives **instructions / code bytes / VGPRs / VMEM instructions** from the driver's compiler statistics. These are static counts. A loop can run many times, the weight of an instruction varies, and allocated registers alone do not measure occupancy. No target reported spills or scratch.

| Target | Stock | Interleaved | Split | Interleaved SWAR |
|---|---:|---:|---:|---:|
| NAVI21 | 83 / 492 / 16 / 4 | 87 / 480 / 24 / 3 | 105 / 584 / 24 / 5 | 66 / 364 / 8 / 3 |
| NAVI31 | 105 / 568 / 24 / 4 | 103 / 572 / 24 / 3 | 124 / 648 / 24 / 5 | 80 / 452 / 12 / 3 |
| GFX1201 | 104 / 568 / 24 / 4 | 102 / 524 / 24 / 3 | 126 / 648 / 24 / 5 | 79 / 408 / 12 / 3 |

The exact engine at a6b8181 matched the stock column with the switch off and the SWAR column with it on. All 60 output and guard checks passed on software Vulkan, and all six intentionally wrong results were rejected. Inputs included 1, 63, 64, 65 and 257 blocks, an additional 65-block wraparound case, and real producer outputs of 1,024, 32,768, 32,769 and 262,144 blocks. Sizes below 32,768 serve as controls below the engine's eligibility threshold.

The AMD pipelines are **compile only**. All dispatches here used Mesa's CPU driver. This is one Jaxe helper shader. It establishes no general Xbox translation support or parity. The shipping [pass builder](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-gpu/src/rt.rs#L5490-L5512) calls D3DCompile targeting cs_5_1. It can choose different instructions or reject a shader that DXC accepted.

## Replay

On Linux x86-64 use Python 3.12, Rust 1.98.1, g++ with C++17, Vulkan headers and loader 1.4.309, Mesa Vulkan 25.0.7 with LLVM 19.1.7, SPIRV-Tools 2025.1 and DXC 1.10.2611.19 with dxv on PATH. The tool expects Debian's radeon_icd.json and lvp_icd.json filenames. Pass `--icds` to point at another directory with those names. Other Mesa versions may change target names, debug text, widths or statistics. Only run with trusted source trees and local drivers. The helper accepts generated inputs only and assumes the given shader and buffer layout match. Do not pass an arbitrary module, data or ICD. It uses no title assets.

From the report checkout set ENGINE to a separate checkout at [a6b8181](https://github.com/sak0a/Jaxe/commit/a6b818146a73dbf1b49c329943d7c3d273fbbcdd). The test builds jaxe-formats with the pinned lockfile and compiles disposable copies. Use a fresh output directory to keep the IR, disassembly and stats.

~~~sh
KIT="$PWD/reports/next-frame"
mkdir -p target
python3 -B "$KIT/bc1/run.py" --engine "$ENGINE" --output "$PWD/target/radv-report"
python3 -B "$KIT/bc1/producer.py"
python3 -B "$KIT/native/waves.py"
~~~

The main probe tests four lab variants plus the default and compact shaders extracted from the engine. Without --engine it checks the first four only. [fixture.rs](fixture.rs) invokes the real producer and private CPU reference on synthetic fast-bcpack streams. [run.py](run.py) adds independent forward recurrences using separate base-four index digits. [writer.rs](writer.rs) exercises the actual mapping loop in RAM and compares it to the independent encoder. [probe.cpp](probe.cpp) requires a CPU device to submit any work, uses coherent mappings, a shader-to-host dependency, a queue drain and 512 guard bytes. One wrong expected byte must produce exit 2 for each variant.

[producer.py](producer.py) constructs a temporary second producer from the exact source boundaries. The slow checkpoint path expands earlier packed endpoints back into byte channels. It checks all six residues, indices, links, checkpoint counts, long-chain rejection, zero and excessive sizes, half-stream truncation and nonzero trailer rejection. All 24 streams passed, covering 1,978,374 rows including history and 2,472 folded components. Six 1,024-block controls used no checkpoints. An initial test assumed a nonzero trailer was permitted. The original decoder correctly rejected it, and the control now requires rejection in both producers. No parser changes. The existing CPU decoder also matched the scalar reference. Do not write live history directly into a write-combined mapping. Checkpoints read old rows.

## Device gate

Keep the draft off by default. On an available isolated system test `cargo test --locked -p jaxe-gpu --lib compute_reconstructs_bc1_history_and_tail -- --ignored` first. Compare identical release builds with the compact switch unset, then `JAXE_GPU_BC1_COMPACT=1` from process start. Verify the compact initialization message, successful output counters and real dispatches together. Measure actual service through readback and consumer readiness. Record successful call count, bytes, checkpoints, busy, invalid, device and execution fallbacks, contention, wait, timeout and queue occupancy. Keep a separate `JAXE_GPU_BCPACK=0` CPU control. A forced scalar setting also changes CPU dispatch. Diagnostic cache checks can rerun decodes on hits. Use fresh isolated empty stores for cold comparisons, matched snapshots for warm ones. Editing bcpack.rs changes the decoded-store identity.

Require over 5% lower service time beyond baseline spread in two ABBA blocks, no new byte, visual, motion, pressure or stability failures and the [drive gates](../README.md#device-validation). Compare the original GPU branch against CPU-only as well. If the CPU wins on matched data, prefer the existing CPU path for that class. A readback-free path needs a provably GPU-only final consumer, correct footprints and swizzles, explicit ownership and fence retirement, and a materialization strategy for every CPU read or cache consumer. The current unpack contract requires a CPU result.
