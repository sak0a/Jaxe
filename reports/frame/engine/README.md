# Batch the parts of one indirect dispatch

**Experimental, off by default. Hold for hardware verification.** The fixture preserved eight logical dispatches and recorded one host `ExecuteIndirect` call in place of eight. Frame rate, frame tails, real eligibility and driver cost are unknown.

## Where the calls come from

At [ea616ed](https://github.com/sak0a/Jaxe/commit/ea616edb5ce8159b25ef49859bce68cf57e6114b), the guest [list](../../../crates/jaxe-gpu/src/list.rs) forwards indirect work to [State::execute_indirect](../../../crates/jaxe-gpu/src/draw.rs). For certain translated compute programs, the GPU writes a group count that can exceed the host limit of 65,535 in X. The [existing clamp](../../../crates/jaxe-gpu/src/indirect.rs) splits it in GPU memory. The host sets a starting group before each part, executes it and finally resets the base. Even when only one part contains work, the host records all eight for programs in the `OVER` table.

For example, the source describes 115,200 groups at 2560×1440 for FinalGather `2dc364df5d3278b8`. The two nonempty parts contain 65,535 and 49,665 groups. The other six have zero X. The fixture reproduced these records. It does not show how frequently this program runs. Earlier comments about costs for *unknown* programs at 1440p cannot predict savings here.

Set **`JAXE_INDIRECT_SPLIT_BATCH=1`** and restart to enable the [candidate](../../../crates/jaxe-gpu/src/indirect/batch.rs). Unset it or use `0` and restart to roll back. No cache purge or profile change is needed. Wine always uses the existing path. Some [vkd3d-proton paths](https://github.com/HansKristian-Work/vkd3d-proton/blob/master/libs/vkd3d/command.c) can accept a command signature without implementing the combination at execution. A simulated Wine control checks eight original calls and zero signature creations with the switch enabled.

- Require one uncounted 12-byte record, the existing split decision, one of the eleven known `OVER` hashes, and an in-range translated `USER_GROUP_BASE` dword. Commands from different guest calls are never combined. The variable-length spatial reflection filters, unknowns including the [ray-binning incident hash](../../../docs/amd/ray-binning-hangs.md), mesh guards and direct dispatches keep their paths. No change to the ray-binning workaround.
- Compile a separate clamp variant on first use. The GPU writes `[base,x,y,z]` in fresh list scratch. The budget charge, group bounds, input refresh and `ClampAfter` barrier stay in place. Reflection snapshots and lighting probes read the first XYZ at scratch offset +4. The indirect command reads at the original aligned offset. Keep the explicit zero reset and invalidate the sent root argument as before.
- Use one CONSTANT followed by DISPATCH in the signature for that exact retained host root, parameter and word. Keep up to 64 process-lifetime entries including refusals. On shader, signature, cache-capacity or reservation failure, try the old split path before charging the budget. A failure there keeps its existing rejection. The new path never falls through to an unbounded guest record.
- In a diagnostics run inspect the debug log for `indirect split batch window`. The window reports frames, eligible attempts before setup, and recorded batches after the host call. Existing split logs include counts by shader before the bind. A bind failure can separate these counts, and counters can cross a reporting boundary. In a separate diagnostics capture use `JAXE_CAPTURE` and `JAXE_CAPTURE_FRAMES`. Check the physical command marker `split_batch=1 record_bytes=16` and shader together in `frame-*-ops.txt`. Keep diagnostics separate from scoring.

## Linux reproduction

Run from a checkout containing the baseline Git object and the candidate. Requires Python 3.10+, Rust 2024 edition, g++, Vulkan headers and loader, Mesa lavapipe, DXC with SPIR-V support, dxv and spirv-val. Select a CPU Vulkan ICD. The validation run also uses the Khronos validation layer.

```sh
VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation VK_KHRONOS_VALIDATION_VALIDATE_SYNC=true python3 -B reports/frame/engine/run.py
```

[run.py](run.py) extracts the embedded HLSL from Git and the current checkout. It validates DXIL and SPIR-V, runs the actual clamp on CPU Vulkan using [clamp.cpp](clamp.cpp), and checks each dword against a separate integer reference. Cases include split boundaries, zero axes, 3D counts, oversized values, exact budget exhaustion, overflow of the available budget, inactive tails and deterministic random inputs. Output, canaries, source preservation and all 24 budget words are checked.

The [Rust replay](replay.rs) compiles source slices for the split policy, argument preparation, barrier call and command loop, plus the full new helper. It substitutes a supplied group-base mapping, a fixed full grid at 3440×1440, list and D3D12 test doubles, and the precomputed shader outputs at the clamp recording boundary. The doubles interpret the actual descriptor fields and record calls. They check nonzero scratch placement, all bases and XYZ triples, the first probe record, one barrier, signature reuse across differing roots and slots, the final reset and the sent-state invalidation. The replay stops at selection for unsplit controls. It does not run the full guest entry point, driver or renderer.

| Arm | Rows | Logical dispatches per eligible row | ExecuteIndirect calls | Explicit root writes including reset | Scratch bytes |
|---|---:|---:|---:|---:|---:|
| Original | 128 | 8 | 8 | 9 | 96 |
| Candidate unset, 0, invalid value, simulated Wine or shader failure, each | 128 | 8 | 8 | 9 | 96 |
| Candidate enabled | 128 | 8 | 1 | 1 | 128 |

The counts cover only the split issue loop. The clamp dispatch, synchronization, descriptors and pipeline work still cost time. DXC 1.10 compiled identical original and default DXIL and SPIR-V. All three shader variants matched on llvmpipe with LLVM 19.1.7. The replay also checks signature refusal and cache exhaustion, failure to reserve 128 bytes with 96 still available, complete allocation failure, misalignment, missing group base, counted and multi-record exclusions, padded stride, bounded programs, unknown programs and the three-part reflection filter. Deliberately changing the second packed base from 65,535 to 65,534 must fail.

Independent reviews traced both scratch offsets through reflection and lighting, checked reservation and fallback ordering and identified the Wine risk. The revised helper bypasses Wine before signature creation. See [root constants](https://learn.microsoft.com/en-us/windows/win32/direct3d12/using-constants-directly-in-the-root-signature), [indirect drawing](https://learn.microsoft.com/en-us/windows/win32/direct3d12/indirect-drawing) and [argument restrictions](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12graphicscommandlist-executeindirect). The test double models reset semantics. It cannot verify the real driver.

## Indirect consumption and remaining checks

An additional check compiles the [native test consumer](../../../crates/jaxe-gpu/src/indirect/batch/native.rs) with DXC and validates SPIR-V and DXIL. Five CPU Vulkan cases each issue eight real `vkCmdDispatchIndirect` calls, followed by two direct probes. Atomic counters confirmed every active index exactly once for 115,200 groups, none for the empty case, and the expected errors for a shifted second base, a corrupt adjacent word and wrong reset values. This replay re-uploads already verified GPU output and uses dynamic uniform offsets for the constants. It cannot certify D3D12 reset semantics or the same-list production barrier.

Rust cross-target type checks of the GPU and HLE test code ran from Linux with bench and with bench plus diagnostics. They used pure BLAKE3 and omitted the native GPU build script in a disposable copy. The native Linux GPU library suite was blocked in windows-future 0.3.2 at missing COM bindings. The Windows test below remains unexecuted.

1. On a free native Windows D3D12 test machine run the GPU library suite, then the following ignored test by itself with an external timeout. Confirm one test actually ran. Configure the D3D12 debug layer and GPU validation externally before device creation and verify they are active.

~~~powershell
cargo test --locked -p jaxe-gpu --lib indirect::batch::native::packed_dispatch_covers_each_group_once_and_preserves_constants -- --ignored --exact --nocapture
~~~

The test compiles production cs_5_1, uses a synthetic six-dword root, the actual command signature creator, device-local buffers, scratch offset 16 and two fenced submissions. The first verifies every packed word and the canaries before indirect execution. The second checks the budget, atomic hit counts, root UAV and neighboring words, then automatic zero and an explicit reset after a separate poison write. A synchronous wait can block on driver failure. Run in isolation.

Also check the full engine with the translated root, descriptor heaps and tables, the enhanced ClampAfter dependency on the same list, cached rebind, second root and slot, and normal list retirement. Neither the preflight fence nor a software mock proves these. Compare to the original eight-call output and reject any debug errors or device loss.

2. Check diagnostic eligibility and successful batches in a busy scene and fast traversal. Check the unmodified filter and unsupported routes. Include a cold first use, warm restart and memory pressure. Additional scratch can trigger a larger allocation. Signature lookup takes a lock, and the host driver may emulate root-bearing commands. Compare submission CPU time, waits and GPU cost separately.
3. Follow the [performance protocol](../../../.agents/skills/jaxe-performance/references/protocol.md) for two ABBA blocks per workload, including the default against baseline and opt-in against off. Seek a gain above 3% and baseline spread, with both blocks agreeing. Keep all regression limits, reject new drops, hangs or scratch failures, and compare unchanged controls and motion separately, especially reflections, light gathers and screen edges. No timing or default promotion is justified by this recording replay alone.

Vulkan setup adapted from [the earlier GPL-3.0 fixture](https://github.com/sak0a/Jaxe/blob/bb1436d9079766747bbd9481a3632a06a68becc1/reports/next-frame/bc1/probe.cpp).
