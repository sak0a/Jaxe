# From Jaxe compute SSA to a Vulkan buffer

**A small direct backend can preserve observable integer results across this boundary.** Seven synthetic GFX10 kernels, each with wave32 and wave64 metadata, wrote the expected 34,944 dwords through Vulkan on Mesa's CPU driver. The same inputs passed an independent check of the arithmetic and addresses in Jaxe's emitted DXIL. The comparison starts at a generated Xbox-style container and ends at a guarded consumer buffer. No operating-system changes, title data, custom driver or raw machine-code submission are involved.

This experiment adds no engine path or default. It measures no timings. AMD machine code was compiled offline and never executed. Hardware correctness, title coverage, cost, frame rate and rendering remain unverified.

## What the experiment accepts

[fixtures.py](fixtures.py) builds synthetic DXBC containers following [Jaxe's native layout](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-shader/src/native.rs#L10-L49), with a stripped bitcode stub. LLVM 19 independently disassembles their machine code as gfx1030 and checks instruction names. Inputs are copy, increment with wrap, variable shifts, subtraction in both operand orders, masked 24-bit multiplication and two seeded 16-operation chains with register reuse. The Python oracle evaluates the source operations before encoding, without decoding machine words.

[lower.rs](lower.rs) calls Jaxe's native parser, [GFX10 decoder](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-shader/src/gfx10/mod.rs#L66), [SSA builder](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-shader/src/ir.rs#L174) and [resource tracer](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-shader/src/resource.rs#L201). It requires one compute program, 16 VGPRs, 64 × 1 × 1 threads, one table root, a system X group ID, matching wave size, one SRV and one UAV. A fixed prologue loads the views through separate 32-byte table slots. Only four dwords of each descriptor are loaded. The model binds independent raw storage buffers. It makes no inference about arbitrary guest descriptors.

- The decoder must cover every byte. The exact prologue and epilogue guard the two waits, effect order and buffer access modes. This check precedes SSA because the IR omits waits. The sole block must end normally with no phis. The tracer must locate both descriptor loads through the expected root at byte offsets 0 and 32.
- Each byte address is `(group.x << 8) + (local.x << 2)`. The address registers cannot be changed. This proves a unique aligned dword per invocation at global X. [The SPIR-V interface](kernel.spvasm) uses set 0, binding 1 for read-only storage and binding 2 for write-only storage. The harness supplies disjoint allocations of equal logical length, 1–1,024 whole groups and an additional 512-byte destination guard.
- The integer body lowers the actual Jaxe SSA reads and definitions. It accepts up to 32 simple vector instructions. Unsigned multiplication masks both inputs to 24 bits. Shift counts are reduced modulo 32 before SPIR-V shifts. Unsupported instructions, source modifiers, reserved or uninitialized operands, jumps, offsets and malformed metadata in the tested subset are declined before assembly. The existing host translator remains available independently.

## Independent observations

| Check | Result on this configuration |
|---|---|
| Admission | 27 refusals including bad metadata, waits, addressing, execution-mask change, branch, stale-wave request, truncation and a deliberate slot collision |
| SPIR-V | 14 assemblies validated for Vulkan 1.3, seven distinct modules. Each width pair produced identical bytes |
| AMD compilation | 42 successful pipelines across RADV null NAVI21, NAVI31 and GFX1201 with explicitly required guest width and full subgroups |
| Software execution | 14 unsupported exact-width requests declined. 42 positive dispatches at 1, 7 and 31 groups, 34,944 matching words, input and guard intact. All 14 deliberately wrong last words detected |
| Host comparison | All 14 ordinary Jaxe translations validated with dxv. A model of the actual DXC disassembly agreed with every tested input word |

[run.py](run.py) uses the [#18](https://github.com/sak0a/Jaxe/tree/bb1436d9079766747bbd9481a3632a06a68becc1/reports/next-frame) Vulkan setup and subgroup capability checks. Vulkan receives assembled SPIR-V directly. DXC and dxv are solely controls for Jaxe's separate host output. The Intel-hosted llvmpipe driver exposes only width 8. Its explicit width-8 control is justified here by complete groups, active independent lanes, unique addresses, separate buffers, and no subgroup operations, shared state, barriers or implicit derivatives in the emitted module. The output does not authorize a width substitution for other programs. Upstream Linux already has a [broad translator](https://github.com/JaxeMaster/Jaxe/blob/67dc9c94f911fb909715df10cc2e83aa9e0d37f8/linux/crates/jaxe-shader/src/spirv/mod.rs#L1186) and an [independent-lane check](https://github.com/JaxeMaster/Jaxe/blob/67dc9c94f911fb909715df10cc2e83aa9e0d37f8/linux/crates/jaxe-shader/src/spirv/mod.rs#L1418-L1466). Compare supported operation and binding contracts there before expanding this fixture. This experiment specifically uses the fork's existing Windows-side SSA and ordinary Vulkan storage buffers.

[host.py](host.py) interprets only this straight-line DXIL subset from `dxc -dumpbin`. It evaluates the real descriptor lookup, per-lane addresses, integer operations and store. It supplies a synthetic table base, heap slots and different nonzero source and destination byte offsets. The only wave broadcasts in this output are checked for uniformity. The model treats bitcasts as raw bits. It does not execute D3D12, test its runtime bindings or simulate general DXIL.

**A counterexample caught during review.** Two four-dword reads spaced 16 bytes apart initially appeared plausible. Jaxe's [host view lookup](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-shader/src/emit/mod.rs#L10-L26) divides the guest byte address by 32. At an aligned base, both would select one heap slot. The intentionally malformed control passes dxv but the host model detects the source slot used as a UAV. The direct path rejects this input. This is a fixture error that a validator alone would miss, with no evidence of a title defect.

## Cache implications

Separate identities are needed even when two stages happen to produce the same bytes.

1. For translation reuse, include the complete guest container and metadata, entry point, stage, translator revision, applicable replacement rules, target environment, enabled features and binding convention. Recheck eligibility on lookup. Preserve the exact resource and write metadata. [Jaxe's existing cache](https://github.com/sak0a/Jaxe/blob/ea616edb5ce8159b25ef49859bce68cf57e6114b/crates/jaxe-gpu/src/shader_cache.rs#L337-L417) is the starting point.
2. For a live compute pipeline scope ownership to the logical device and its lifetime. Include full module identity, entry point, layout, specialization, flags and [required subgroup size](https://docs.vulkan.org/refpages/latest/refpages/source/VkPipelineShaderStageRequiredSubgroupSizeCreateInfo.html). The seven module byte strings correspond to 42 tested family/width/module combinations with other inputs fixed. A GPU family label alone cannot identify a device.
3. [cache.inc](cache.inc) asks Vulkan for a local cache, checks the [version-one header](https://docs.vulkan.org/refpages/latest/refpages/source/VkPipelineCacheHeaderVersionOne.html) and recreates a pipeline on the same CPU device using only the bytes it just returned. Four local mismatches in size, vendor, device or UUID are rejected without submitting the mutations. Here every cache was **32 bytes, header only**. This provides no evidence of a cache hit or reusable machine code. For persistence isolate by driver, device and cache UUID, check size and origin and rebuild on incompatibility. A header match alone cannot validate an arbitrary file.

## Replay

Use a trusted Linux x86-64 clone of the fork with the draft checked out. Base [ea616ed](https://github.com/sak0a/Jaxe/commit/ea616edb5ce8159b25ef49859bce68cf57e6114b) has the same shader sources as the separate #18 kit. Keep Jaxe overrides unset. The test uses Python 3.12, Rust 1.98.1, g++ with C++17, LLVM 19 with AMDGPU, SPIRV-Tools 2025.1, Vulkan loader and headers 1.4.309, the Khronos validation layer, Mesa 25.0.7 and Microsoft DXC 1.10.2611.19 with dxv. Use trusted local ICD manifests, shared libraries and an executable temporary directory. Diagnostic text and this narrow DXIL parser deliberately depend on these versions.

~~~sh
git worktree add --detach ../jaxe-18 bb1436d9079766747bbd9481a3632a06a68becc1
KIT="../jaxe-18/reports/next-frame"
python3 -B reports/residency/backend/run.py --kit "$KIT"
~~~

Fetch the #18 pull ref first if missing. Set `VK_LAYER_PATH` to the directory containing the Khronos validation manifest when installed outside standard paths. Use `--icds` for a directory containing `lvp_icd.json` and `radeon_icd.json`, `--llvm` for an alternate LLVM library name, `--engine` for the engine root and `--output` for a new directory to retain generated containers and compiler diagnostics. Only the CPU driver submits work and validation is enabled there. RADV must report the requested null target. No speed claim follows from these checks. Any engine proposal still needs captured shader coverage, the complete binding and cache contract, supported fallback, hardware output checks and controlled measurements.
