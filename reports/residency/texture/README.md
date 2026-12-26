# A decoder, a residency plan and an actual texture consumer

## Reproduce

Run from the root of a trusted clone on Linux x86-64. The reference setup used Python 3.12, Rust 1.98.1, the locked fast-bcpack 0.2.0 dependency, g++ in C++17 mode, Microsoft DXC 1.10.2611.19 with dxv, SPIRV-Tools 2025.1, Vulkan-Hpp and Khronos validation 1.4.309, and Mesa 25.0.7 with LLVM 19.1.7. Use a writable, executable scratch area. Leave Jaxe overrides unset. The scripts use an exact Jaxe source boundary and check driver-specific diagnostic text.

~~~sh
python3 -B reports/residency/texture/run.py --out texture-replay
~~~

Both the default and optional commands expect a **new** output directory. Omit the option for automatic temporary storage. Set `--icds` to the directory containing trusted lvp_icd.json and radeon_icd.json manifests if necessary. Set VK_LAYER_PATH for a nonstandard layer directory. Use `--cpu-only` to skip AMD compilation. Use `--no-direct` to skip compatible storage views. The default fails if a required capability is missing. A smoke run with `--no-validation` does not count as validation. The executable submits work only to a CPU device. The compile mode requires the named RADV null adapter.

For the additional 14 shader handoffs, obtain the [companion backend](https://github.com/sak0a/Jaxe/tree/b5f5f8afd27f0f9f36d3b3d0b31f473c9603e24d/reports/residency/backend) and [PR 18 kit](https://github.com/sak0a/Jaxe/tree/bb1436d9079766747bbd9481a3632a06a68becc1/reports/next-frame) in separate worktrees. Fetch the corresponding refs first if necessary.

~~~sh
git worktree add --detach ../probe-18 bb1436d9079766747bbd9481a3632a06a68becc1
git worktree add --detach ../probe-amd b5f5f8afd27f0f9f36d3b3d0b31f473c9603e24d
python3 -B ../probe-amd/reports/residency/backend/run.py \
  --kit ../probe-18/reports/next-frame --output guest-replay
python3 -B reports/residency/texture/run.py \
  --guest guest-replay/wrap-32/test.spv --out connected-replay
~~~

Use the supplied runner with its own generated files. The expected guest is pinned to SHA-256 `afbbd36758c6c0e6cf485e166948b7f939755f9be2db8b384723a38ff10b2041`. Changes in assembler version can change the bytes. Review and revalidate the ABI before accepting a new module.

## What executes

[The fixture](fixture.rs) encodes seven distinct synthetic BC1 streams. It calls Jaxe's public decode, checks it against decode_reference, generates bc1_gpu_records including bounded history checkpoints and checks both directions of the real texture layout. One private helper and a table field become visible in the scratch copy only. The shaders never receive the CPU address map. [Address inversion](address.hlsl) maps each source block to its logical coordinate. Modes 0, 1, 2, 5, 6, 9 and 10 cover linear and thin standard/display layouts for 256-byte, 4 KiB and 64 KiB tiles. This excludes padded shapes, pipe XOR, arrays, depth and mip tails. Mode 1 has 264 × 132 blocks, leaving 32 active lanes in the last workgroup. Unsupported fixture shapes, long links and invalid history are rejected.

[The runner](run.py) builds the original Jaxe BC1 shader, a run-time layout version, a specialized buffer version, two specialized direct image writers and a [texture consumer](sample.hlsl). Each SPIR-V module passes spirv-val. The three ordinary DXIL variants and 21 baked DXIL mode/width variants pass dxv. The baked variants also have their expected store instruction checked in DXC disassembly. DXIL validation cannot establish resource creation or host driver support.

[The replay](chain.cpp) checks every encoded BC1 block and every RGBA8 texel returned by the same Vulkan sampler path on the CPU-uploaded control. The CPU detile oracle uses the precomputed map. It is not a competitive timing baseline. The comparison covers texture loads at mip zero and excludes filtering, sRGB, whole-frame fidelity and Xbox hardware. A distinct reference generation verifies overwrites. The main run uses these branches.

| Full replay | Number | Required behavior |
|---|---:|---|
| Five plans × seven layouts × two backing policies | 70 | Eager, GPU only, late CPU read, immediate cache store and a complete overwrite |
| Specialized resident buffer | 14 | Same GPU-only output with mode and pitch fixed at pipeline creation |
| Direct compressed image | 14 | Each layout from either reconstruction records or the existing CPU decoder's tiled blocks |
| Optional translated compute | 14 | Each decoded dword incremented modulo 2³² before the image copy, compared against a separate CPU reference |

The last three experiments are explicit companion routes. The optional handoff inserts a separate compute pass with distinct source and destination storage buffers. The maximum is 8,192 whole groups of 64 invocations. Each writes one unique 32-bit word. This is a lane-independent arithmetic test on the software driver's native width. It neither requests wave32 on this device nor substitutes that width for general shaders. Its extra buffer and dispatch test device-side composition.

For the direct paths, create a mutable, extended-usage, block-texel-compatible BC1 image with no transfer-destination usage. Use a storage-only R32G32_UINT view to store one 64-bit block and a sampled-only BC1 view of the same single subresource to consume it. Query the combined flags and usage, require storage support, and enable extended storage formats. Order shader writes in GENERAL before reads in SHADER_READ_ONLY_OPTIMAL. Validate the resource again through a transfer-source copy after sampling. Both direct paths have no intermediate output buffer. Only test these direct routes with a closed GPU consumer.

## Accounting

Let B be the BC1 bytes and R = 2B + 4,096 the input record bytes. The seven cases sum to B = 4,079,872 and R = 8,188,416. A 16-byte shape uniform is separate. A single upload means the CPU writes a mapped input once. Link traversal can read the same data repeatedly, with device-dependent cache behavior.

| Route | Input | Explicit staged readback | CPU payload read | Another upload | Buffer to image | Host waits before sample / in all production steps |
|---|---:|---:|---:|---:|---:|---:|
| Eager reconstruction | R | B | B | B | B | 1 / 1 |
| GPU only | R | 0 | 0 | 0 | B | 0 / 0 |
| CPU asks after sample | R | B | B | 0 | B | 0 / 1 |
| Cache needs bytes | R | B | B | 0 | B | 1 / 1 |
| CPU replaces generation | R | 0 | 0 | B | B | 0 / 0 |
| Direct from records | R | 0 | 0 | 0 | 0 | 0 / 0 |
| Direct from decoded blocks | B | 0 | 0 | 0 | 0 | 0 / 0 |
| CPU detile control | B | 0 | 0 | 0 | B | 0 / 0 |

The shared policy replaces a staged download with a coherent mapped read after synchronization. Staged and shared use the same llvmpipe memory type. The cache step checks exact bytes without filesystem persistence. The late CPU reader reconstructs the original tiled order from the retained linear buffer. Replacing a generation keeps its predecessor alive until retirement. Every audit adds a final fence and 9B of diagnostic payload (encoded image plus packed per-pixel output). This and setup, allocation and shader compilation are excluded from the production columns. There is no physical transfer or elapsed time measurement.

## Compiler results and controls

Static RADV null compiler instruction counts across the seven layouts. Each row covers 24 pipelines including the separate sample shader. No VGPR or SGPR spills were reported.

| Target | Stock | Dynamic buffer | Fixed buffer | Direct records | Direct decoded blocks |
|---|---:|---:|---:|---:|---:|
| NAVI21 | 83 | 165 | 83–111 | 84–115 | 20–51 |
| NAVI31 | 105 | 207 | 105–135 | 106–140 | 23–60 |
| GFX1201 | 104 | 209 | 104–135 | 105–140 | 22–59 |

Stock only reconstructs. The dynamic version does extra address work. The last column moves reconstruction to the CPU. Instruction counts omit loop trip counts, cache behavior, driver costs, occupancy and dispatch latency. Fixed variants can multiply pipeline count. Cap specialization to measured hot shapes and use a ready fallback on a miss.

Khronos synchronization validation explicitly enables the shader access heuristic. Two intentional recording errors omit the buffer and storage-image dependencies. The layer must detect both read-after-write hazards. Neither invalid command buffer is submitted. The positive replay rejects validation diagnostics. Five further controls reject an invalid shape, stale generation, reversed operations, corrupted host output and a changed pixel. The heuristic is incomplete and one software queue cannot prove hardware ordering.
