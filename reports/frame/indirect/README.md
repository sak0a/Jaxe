# Generating a stable indexed run on the device

This is an isolated Linux experiment on Jaxe `ea616edb5ce8159b25ef49859bce68cf57e6114b`. It changes no launcher, runtime, cache or default.

## Target and boundary

[List slot 13](../../../crates/jaxe-gpu/src/list.rs#L3096) calls [State::draw_indexed](../../../crates/jaxe-gpu/src/draw.rs#L9161). Each ready draw can incur a separate host `DrawIndexedInstanced`, even when [input_buffers](../../../crates/jaxe-gpu/src/draw.rs#L4203) can reuse bindings. This experiment targets that final recording cost. The guest [ExecuteIndirect path](../../../crates/jaxe-gpu/src/draw.rs#L9237) and [argument guards](../../../crates/jaxe-gpu/src/indirect.rs) remain separate.

[Recurring indexed draws](../../../docs/frame-work.md#reproduction-and-offline-tools) motivate trying a dictionary. The script runs the repository's [recurring_sequences](../../../tools/gpu_replay.py#L133) on **synthetic** captures offset by 13 draw ordinals, checks a changed index binding breaks the match and feeds the surviving triplet to all three routes. A signature match provides neither a state proof nor evidence of prevalence in gameplay.

The fixture supplies an immutable, already prepared sequence on one list with fixed pipeline, root, descriptors, attachments, dynamic state, vertex/index bindings and generation. Unknown effects, extra effects, a serial gap, missing identity, stale generation or any mismatch decline the run. The guard checks every referenced index, signed vertex offset, first instance and count in a narrow domain of triangle lists. A production recorder would need to prove these facts before deferring the first call. Flush before anything that might observe a delay, including barriers, queries, HUD capture, VRS, predication, UAV writes, draw-ID use, descriptor changes, refreshes or list boundaries. Keep per-draw preparation, resource-use accounting and diagnostics. The prototype does not extract these proofs from Jaxe.

## Experiment

| Route | Host work after preparation | Device work |
| --- | --- | --- |
| Direct | Record N original tuples including empty draws | N indexed calls |
| Packed | Check, filter empty tuples, upload 20 × M bytes | One indexed indirect call with a known count |
| Generated | Check, look up each exact 20-byte tuple, upload 16 + 4 × N bytes | One group, one compute-to-indirect dependency, one indexed indirect count call |

The group has 64 lanes. A shared-memory prefix sum keeps original order, including repeated draws. Only zero-index or zero-instance tuples disappear. Count and 20-byte records share a guarded allocation. No host readback intervenes before drawing. The fixture uses coherent mapped buffers and serial submissions. A native D3D12 trial would need a private per-list allocation retired on its fence, UAV-to-indirect ordering, [host_signature(1, 20)](../../../crates/jaxe-gpu/src/draw.rs#L9945), a valid count buffer and restoration of compute state. A dispatch in an open render pass can split it. Measure the resulting cost too.

## Reproduce

Use Python 3, g++ with C++20, Vulkan-Hpp and loader, Vulkan 1.3 Mesa lavapipe, Khronos synchronization validation, DXC, dxv and spirv-val. The default also needs Mesa RADV with null-device support. Use `--cpu-only` to skip offline AMD compilation. Run from the repository root with the ICD folder containing `lvp_icd.json` and `radeon_icd.json`.

```sh
python3 -B reports/frame/indirect/run.py --icds /usr/share/vulkan/icd.d
```

Add `--out NEW_DIRECTORY` to keep binaries, shader disassembly and validation logs privately. The probe refuses non-CPU devices for execution. RADV null only builds pipelines.

## What the checks establish

- Nine synthetic sequences contain 1, 2, 3, 7, 31, 32, 33, 63 and 64 calls. The two-call case has no work. Each route is compared against an independent reconstruction from the original tuples. The comparison covers all 1,300 output bytes including count, signed base bits, unused slots and guards, plus all 64 R32_UINT texels. Overlapping triangles make a swap visible. Vertex and instance IDs affect the output.
- There are 29 host refusal tests, including malformed index ranges, unsafe signed offsets and changed bindings. Two safe direct fallbacks render after refusal, including a dictionary larger than the device path accepts. An extra-effect bit models the reason to fall back. The associated guest effect is outside this fixture.
- Two deliberate corruptions after host validation, reversing overlapping draws and dropping the final command, must change both bytes and pixels. A bad ID, a stale device table, over-capacity count or table, and bad stride must all write a zero count with no draws. The over-table control also disagrees with the stored table length, so it cannot isolate the capacity check. This containment check is **not** a recovery mechanism. A real submission must exclude mutation after validation.
- The missing-dependency control records without submitting. Synchronization validation must detect a read-after-write at `vkCmdDrawIndexedIndirectCount`. Valid submissions must be clean. DXC compiles compute, vertex and pixel stages to SPIR-V and DXIL. Each binary is validated. The D3D12 shaders are never executed here.

## Observed in the Linux run

See [host recording measurements](TIMING.md) for all eleven comparisons. Test short and long runs separately.

llvmpipe (LLVM 19.1.7) passed all 27 route comparisons, 29 refusals, two fallback renders and seven device controls. The deliberate barrier omission exposed separate read-after-write hazards at argument offset 16 and count offset 4. Normal submissions had no reported validation errors. The three SPIR-V and three DXIL modules validated. The probe executable SHA-256 was `58c94d53c8d7e2146eaf0e91f6a7d1f4fe3e8ca9f3c46e07fecbec71dfa5896f`.

RADV null compiled all three stages for NAVI21, NAVI31 and GFX1201. In that order the compute stage had 172, 193 and 197 static instructions, 888, 972 and 1,020 bytes of code, and zero register spills. These are compiler observations only.

For N = 64, M = 48 and D = 8 dictionary entries, the packed route writes 960 argument bytes. The generated route uploads 272 bytes per run, requires a separate 168-byte dictionary and produces 964 bytes on device. These are payload sizes, excluding allocation padding, setup, guards, index data, shader reads and cache traffic. The host checks the entire dictionary each run and linearly searches it for each event. This can easily cost more than packing, especially on short runs.

Keep this experiment outside the engine. First count certified run lengths and decline reasons on real traces. Only pursue device generation if matched trials beat both original recording and CPU packing after accounting for state changes, pass splits, upload and GPU dependencies. The proposed threshold is a reduction above noise and 5% in p95 CPU submission critical path with no Jaxe regression-limit violations, output losses, motion differences or stability regressions. Use two balanced ABBA blocks per workload for the warm drive, busy city, fast streaming and an unaffected short-run control. No game, discrete GPU performance, D3D12 execution or visual parity conclusion follows from this fixture.
