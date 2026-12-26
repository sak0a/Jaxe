# Forward an exact root SRV from a live shadow

## Predeclared experiment

For two separately registered, overlapping card buffers, let a live shader writer cover a 64 KiB exact setter-sized root view in the other buffer. Try to send one device copy before the consumer instead of waiting for that producer to land and uploading 64 KiB from title memory. Keep the original writer's required publication to title memory intact. Require bit identity at the draw, after original landing, and after consumer retirement. Count waits attributable to the conflicting step, upload bytes, device copy bytes, and writer publication bytes separately.

Compare ea616ed with the candidate disabled and enabled. Require fallback for unknown or multiple owners, gaps, conflicting steps, changed journal generations, early landing, CPU reads, finals, private ranges, missing card resources and untracked memory. Check that ordinary refresh and same-owner behaviour survive. Simulated bytes and fences cannot validate D3D12 resource state or actual engagement.

Before enabling outside experiments, record matches and misses on the same capture on AMD and NVIDIA, with low and ample memory, direct and staged paths, native frames, no frame generation. Compare two release ABBA blocks per case after matching shader and asset cache state for both cold streaming and warm dense-city runs. Require at least 5% lower consumer reupload volume and waits beyond baseline spread among participating draws, identical content and no frame-time, tail, input-latency, visual, memory or stability regression. Check queue order, resource lifetime, debug layer and GPU-based validation separately. Keep disabled without observed matches and an end-to-end win. Roll back by unsetting the opt-in.

## Amendment before testing

Review identified a blocker for the original two-card case. A device-only write into a staged destination does not update its CPU reference. A following unpaired shader write that restores the old value could compare equal and disappear. Reject all destinations with separate staging. Use a 512 KiB nested, ordinary CPU-visible single-backing mirror under a 4 MiB card writer for the same 64 KiB view. Require a wait before a later overlapping writer can snapshot the destination even when no refresh was recorded. Reject batched signals, which can erase the layer/title execute boundary. Count CPU copies avoided separately from physical PCIe traffic. A GPU copy to a system-memory destination may still cross the bus, and hardware impact is unknown.
