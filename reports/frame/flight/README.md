# One private BC1 asset ahead

**Keep speculative work off the title's completion line.** The [extracted production rules](landing.py) show why. With graphics fence 12 complete and compute at 6, the prefix [graphics 12, signal] can land in full. Insert a future compute flight waiting for 7 before the signal and only the graphics flight lands. Both queues reaching their targets permits all three entries. This constructed case demonstrates blocking, not a bug in FIFO landing or an observed game stall.

This Linux experiment on [ea616ed](https://github.com/sak0a/Jaxe/tree/ea616edb5ce8159b25ef49859bce68cf57e6114b) leaves every game path unchanged. Earlier [queue ordering](https://github.com/sak0a/Jaxe/pull/18) and [ownership](https://github.com/sak0a/Jaxe/pull/20) experiments motivate separating private work from title signals. The new probe submits a stream across frame boundaries, reuses bounded storage and verifies actual reconstructed bytes after a later consumer.

## What ran

- [schedule.py](schedule.py) sends the current graphics packet first. Only the next immutable, independent asset can start early. Its lease includes frame, generation, slot and serial. Reuse requires every reader and writer to be covered by completed fence values. The model propagates guarantees through FIFO and explicit waits. A superseded prediction drains without publishing and the correct generation runs on demand. A full pool, shared engine or missing eligibility declines early work. Uncertain submission or device loss poisons the model. The replay exits on an uncertain wait or submission.
- [flight.cpp](flight.cpp) uses three Vulkan timeline semaphores on **one software queue**, with explicit command dependencies, two command pools at most, and coherent memory. Recording the future work precedes the host wait on the current packet. Real parallel GPU execution is unverified. [run.py](run.py) extracts the unchanged [Jaxe BC1 shader](../../../crates/jaxe-gpu/src/gpu_decode.rs) and builds SPIR-V with remapped bindings. It encodes synthetic known endpoint and index words as residuals with no back-references. Each output covers 32,768 blocks. Buffer operations stand in for scene, HUD and present. A separate serial formula checks every BC1 word, one previous-frame history word, the input token and two HUD words after the final copy. No swapchain, generated frames, visual check, title data or gameplay timing.
- All 18 arms passed on llvmpipe LLVM 19.1.7 with Khronos synchronization validation. **144 packets, 742 submissions, 11 stale results discarded.** The negative controls detected wrong bytes, stale history and a wrong HUD at readback. The adapter refused a missing dependency and an early input latch before executing them. Ten [model tests](test_schedule.py) passed, including 128 seeded streams × two policies × two completion orders, early release, cancellation, removed device and failure handling. Five further [admission tests](test_admission.py) and two Rust source checks passed. Independent review identified the limits of a single queue and requested an explicit transfer-to-host dependency. The revised replay includes that barrier and waits for each packet before accepting the following pre-generated input token. The replay has no live input device.

## Sensitivity, in arbitrary ticks

Eight frames per arm including startup and drain. A prepares on demand and B admits one private lookahead when possible. Both overlap current CPU input with ordinary asset work. Each admitted prediction adds one CPU tick to the current frame. The default upload, decode, input, scene, HUD and present costs are 3, 5, 2, 8, 1, 1. The input token is latched no earlier than completion of the previous packet. Age runs from latch start to packet completion. It excludes time before sampling and display latency.

C applies a cost threshold and backoff. Admit only if the smaller of estimated upload + decode − input and scene + HUD + present exceeds booking cost. A stale prediction suppresses the next 2, then 4, then 8 decisions. A hit resets this state. No future stale flag enters the decision. Estimates equal the scenario costs unless overridden. The tests show that incorrect estimates can still regress.

| Case | Total A / B / C | Worst input age A / B / C | Booked (discarded) B / C | Interpretation |
|---|---:|---:|---:|---|
| steady | 144 / 108 / 108 | 18 / 18 / 18 | 7 (0) / 7 (0) | Independent modeled lanes hide work |
| stale | 128 / 142 / 132 | 16 / 16 / 16 | 7 (7) / 2 (2) | Every prediction invalidates. Costs 4, 7, 2, 3, 1, 1. Drains delay later samples |
| short | 96 / 103 / 96 | 12 / 13 / 12 | 7 (0) / 0 (0) | CPU already covers ordinary preparation. Costs 1, 1, 4, 6, 1, 1 |
| pressure | 144 / 144 / 144 | 18 / 18 / 18 | 0 (0) / 0 (0) | One slot. Seven declines |
| shared | 144 / 144 / 144 | 18 / 18 / 18 | 0 (0) / 0 (0) | Prediction disabled on one modeled engine |
| mixed | 144 / 132 / 132 | 18 / 18 / 18 | 3 (1) / 3 (1) | Host reader, alias, held wait and capture declined |

### Where the adaptive policy fails

The sweep covers all 128 possible stale patterns for frames 2 through 8 under two fixed cost profiles, checking all 768 plans with a second completion-order verifier. Each triple counts wins / ties / losses against A by time to the last packet. There is no probability distribution.

| Costs | Always ahead B | Adaptive C | B range | C range |
|---|---:|---:|---:|---:|
| steady | 127 / 1 / 0 | 96 / 32 / 0 | 108–144 | 108–144 |
| stale | 110 / 0 / 18 | 64 / 32 / 32 | 81–142 | 81–132 |

Independent review found a particularly poor sequence. If only frames 2 and 5 are stale under the second cost profile, C misses twice and skips all valid opportunities. It takes 132 ticks against 99 ahead and 128 serial. C reduces the worst loss while increasing the number of losing patterns. Keep both policies experimental. Before choosing one, collect actual lead times, costs, contention, observed generations and invalidation sequences by asset class.

Ticks have no time calibration. Increased throughput in one construction can cost memory and response elsewhere. Each extra slot requests 528,384 bytes of records and 262,144 bytes of decoded data plus two 262,160-byte consumer buffers, excluding driver storage, alignment and command memory. These are fixture sizes. No measured memory saving or speedup.

## Integration constraints

[Submit-ahead](../../../crates/jaxe-gpu/src/submitahead.rs) drains at [PresentX](../../../crates/jaxe-gpu/src/queue.rs#L1448), which also flushes pending submissions and forces remaining held work. Never use that shortcut as proof of readiness. Preserve every title wait, fence and release, [landing order](../../../crates/jaxe-gpu/src/host.rs#L5945), [queue hazards](../../../crates/jaxe-gpu/src/queues.rs), [HUD/plane selection](../../../crates/jaxe-gpu/src/host.rs#L19133) and [present worker join](../../../crates/jaxe-gpu/src/host/frame_schedule.rs). The existing native frame gate defaults to depth two when active and targets copy seven after eight submissions. This experiment takes no extra present or input credit.

The current BC1 worker reads results back before returning. A private path first needs proven independent source snapshots, bounded memory, generation invalidation, readiness at the actual consumer and preservation of DirectStorage completion, cache and CPU visibility. The eligibility flags here are fixture inputs. Measure actual coverage and first-use waits before integration. Hold for independent device validation of lifetime, cancellation, contention, input, images and motion, with matched warm and streaming controls under the [performance protocol](../../../.agents/skills/jaxe-performance/references/protocol.md). Disable early preparation and drain known submissions on rollback. Rebuild uncertain state from trusted data after device loss.

## Replay from the repository root

Use a trusted checkout, Python 3.12 and Rust 2024. The last command also requires G++ 14, Vulkan headers including Vulkan-Hpp, loader, Khronos validation, Mesa Lavapipe, DXC with SPIR-V support and spirv-val. Adjust the software ICD path to match the installation. Generated build files remain in a temporary directory.

~~~sh
python3 -B reports/frame/flight/landing.py
python3 -B -m unittest discover -s reports/frame/flight -v
python3 -B reports/frame/flight/test_admission.py
python3 -B reports/frame/flight/schedule.py
python3 -B reports/frame/flight/schedule.py --trace steady --arm ahead
python3 -B reports/frame/flight/run.py --icd /usr/share/vulkan/icd.d/lvp_icd.json
~~~

Trace IDs are local to one arm. Each event gives the one-based frame, lane, operation, direct predecessors including FIFO, modeled start and end, generation, slot, serial, signal and input token.
