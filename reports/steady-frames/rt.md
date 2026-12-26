# Keep full ray tracing through a streaming burst

**Revise A4 before timing it.** On the RX 9070 XT, the normal launcher policy overrides the proposed fast-build switch on exactly the static meshes A4 targets. Two other experiments can preserve every requested build, ray and barrier. Both depend on what actually arrives in a batch.

## Which build preference reaches the driver?

In `release/jaxe.ps1`, `Get-Launch` sets `JAXE_RT_FAST_TRACE=1` for current-engine RDNA4 (1785–1796). Extra can override it. The optional Radeon lighting fix forces it to 0 and filters conflicting overrides (`Set-RadeonLighting`, 893–923 and 2024–2053). Keep the lighting profile fixed and verify the child environment on every fresh process.

Under `crates/jaxe-gpu/src/`, `rt.rs::header` calls `test_flags` first. `JAXE_RT_FAST_BUILD=1` forces the build preference even when the title specified neither preference. Later, `host_inputs` invokes `rtfast.rs::flags` for sizing and recording. This second policy wins. With FAST_BUILD absent, the effective preferences are as follows.

| FAST_TRACE | Top level (TLAS) | Fixed bottom level (BLAS) | Updateable BLAS |
|---|---|---|---|
| 1 | Trace | Trace | Title |
| all | Trace | Trace | Trace |
| blas | Build | Trace | Title |
| tlas_fast | Build | Title | Title |
| 0 or unset | Title | Title | Title |

With FAST_BUILD enabled, replace each “Title” with “Build”. The `blas` mode changes **only TLAS** relative to 1. With FAST_BUILD absent, comparing `blas` with `tlas_fast` isolates fixed BLAS preference if the title requested anything other than fast trace. Neither isolates rehydrates. Keep Radeon full TLAS rebuilds and compatible refits intact. [Microsoft’s flag definitions](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ne-d3d12-d3d12_raytracing_acceleration_structure_build_flags) explain why a faster build can hurt traversal and why update flags must remain compatible.

A disposable macOS Rust 1.98.1 harness exercised the actual flag functions through `host_inputs` with stand-in D3D types and logging. All 12 fresh-process combinations (six modes including unset and `all`, FAST_BUILD off/on) matched expected preferences across six inputs each. With mode 1, an unflagged fixed BLAS stayed at 0x4 while an updateable BLAS changed from 0x5 to 0x9. In mode 0, FAST_BUILD changed that fixed BLAS to 0x8 while `rt_preference_changed` stayed zero. `rtfast::built` compares against already rewritten job flags, aggregated across classes. It cannot recover original title preferences.

## Two candidates to test independently

1. **Allocate only the decoded bytes used.** Follow `bvh.rs::rehydrate` → `rt.rs::rehydrated` → `record_jobs` (4167–4277). Static reuse already filters eligible work. Remaining jobs reserve decoded space for every occurrence, then share identical unpack results inside the call. Check the existing cumulative `geometry` counter in `work.rs::detail`. If it rises, log reserved bytes versus final write cursor, allocation time and placement failures. `heaps.rs::buffer` rounds to 64 KiB and rejects requests above 32 MiB for committed fallback in `rt.rs::buffer`. Small savings may change neither allocation class nor committed memory.

   Plan offsets once before allocation, retaining dispatch order and separate exact keys for indices (source, bias, triangles, corner swap) and positions (source, bias, vertices, stride). Preserve 256-byte rounding, transitions and list ownership. Never share across calls. Two synthetic jobs sharing 8,191 triangles and 4,096 positions requested 192 KiB under the extracted sizing expression. A unique-key model needed 96 KiB. Changing both swap and stride restored 192 KiB. Reject if planning overhead outweighs savings or no meaningful placement changes occur.

2. **Reduce CPU scans while preserving every barrier.** For 1,024 independent bottom levels in one uninterrupted batch, `rt.rs::hazard` checks 523,776 destination pairs before accounting for level checks. Track minimum destination and maximum saturating end since the last barrier. For a BLAS using private scratch after only BLAS builds, an interval wholly outside those bounds proves independence. Otherwise call the existing predicate. Reset at every barrier, including forced serialization and Navi 2x limits. Preserve [DXR synchronization](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html). A model matched the original predicate on 262,144 synthetic decisions including reversed order, overlaps, mixed levels, scratch collisions and overflow. Measure batch size distribution, fallback fraction and recording time first. Small or fragmented batches can erase the benefit.

## Deciding on hardware

Six offline tests passed, including four existing flag and hazard tests. Windows, DXR, visuals and performance remain unverified. The minute summary is cumulative and `cardzones.rs::report` sums sampled lists. To explain individual hitches, separately trace per-list recording, submission, GPU completion and the waiting present, including raw and final flags by build kind. Compare the worst 20 intervals with nearby smooth ones. If neither mechanism appears on the critical path, stop. Otherwise score each change alone in two ABBA blocks per workload, including 50 m/s streaming, 20 m/s control and dense traffic. Test allocation under genuine memory pressure and again with ample headroom. Check live and committed MiB, evictions and device health over repeated visits. Require repeatable p99.9 improvement beyond noise, unchanged coverage and separate A/A/B motion checks for wet reflections, shadows and indirect light. Revert on any missing structure, new freeze, instability or visual loss.
