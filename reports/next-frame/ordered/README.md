# Does the host lock order a pending flush before a signal?

**A signal can publish a fence early even while the host submission mutex is locked.** The detached submission is temporarily absent from both the merge slot and the list of flights. This affects synchronous late merging. High confidence in the source-level interleaving, unknown incidence during gameplay. No timed or physical device measurements.

## Decisive interleaving

At [ea616ed](https://github.com/sak0a/Jaxe/tree/ea616edb5ce8159b25ef49859bce68cf57e6114b), submit A, then race a present against a signal on the same queue. The queue has no held tail. Leave `JAXE_GPU_TIMING` unset, set `JAXE_SUBMIT_AHEAD=0` and `JAXE_MERGE_SUBMISSIONS=1`. Normal submit-ahead bypasses this buffer at `queue.rs:583–590`. No cut or special merge window is needed.

1. Present takes A in `queue.rs:200–223`. Another thread can now see an empty slot. `Host::submit` takes `submitted` at `host.rs:13375`. `execute_late` adds the flight to `LINE` later at `host.rs:13199`.
2. `signal` → `signal_now` at `queue.rs:1218–1252` finds nothing to flush or hold. `late_signal` at `host.rs:7864` locks only `LINE`. With no flight or settlement it returns false. `fence::signal` calls `set`, which stores the value at `fence.rs:229` before checking held work. During settlement, `late_signal` can instead enqueue the signal ahead of A.
3. [replay.py](replay.py) pauses the sender at three boundaries. With an empty line or an earlier landing in progress, each of the first four variants below produced the same observations. The manual completion check uses the production `landable` rule at `host.rs:5945`.

| Sender pause | Base, #6 alone, #13 alone, #6 plus #13 | [Isolated prototype](dispatch.patch) |
|---|---|---|
| Before acquiring `submitted` | Empty line exposed 42 immediately. Settling line ordered signal before A. | Signal waited. A appeared first in both cases. |
| Holding `submitted`, before appending A | Same failures. The mutex did not protect the signal. | Both ordered A before the signal. |
| After appending A, before returning | Both already ordered A before the signal. | Correct order, but the signal still waited. |

Four of six deliberately selected schedules failed per original variant. Those counts do not estimate failure probability. In three reverse schedules a signal took A first and a concurrent present missed the in-progress send on each original variant. The prototype made present wait. This observation covers its flush only. It says nothing about final display order.

## Prototype and hold reasons

[dispatch.patch](dispatch.patch) replaces the raw queue address registry with weak references to merge slots allocated on first use. A present upgrades a still-listed slot under the registry lock, then releases the registry before locking the slot. It holds the slot through `execute_late` and unlists before unlocking. A replacement stays listed during its send. The title queue can be freed after a successful upgrade because present owns only the slot. The patch supersedes the #6 implementation for this experiment. It does not include #13. The 144-case single-thread fixture still found seven cut inversions with the prototype alone and zero with the #13 branch added.

**Hold this prototype.** Medium implementation complexity, high consequence. Two independent AI reviewers found no direct callback to the same slot on the inspected path. An independent forced final-release interleaving after upgrade preserved both the old job and its replacement in a new slot. These checks have limits.

- The nonrecursive slot lock can deadlock a same-slot callback. The harness verifies that an attempted lock during the send would block. Existing expired replacement already holds its slot across dispatch. The prototype extends that restriction to other flushes. Audit indirect driver, helper, cleanup and error callbacks before adoption.
- Frame admission, contention on `submitted` and post-publication `relay_wait` can delay the caller. Try a shorter gate ending at flight publication only after proving progress and covering cancellation and empty lists. Check separately for waits holding the release or held-work lock.
- The new `Send` assertion relies on the detached-list ownership used by `Ahead`. The fixture cannot validate D3D12 object lifetimes, title mappings, the last release of unsent work, native calls or a driver reset. Exercise abandoned, replayed and destroyed queues and verify actual device-fence completion and event order before considering integration.

## Replay

Run from a disposable full clone of `sak0a/Jaxe` containing the revisions below, with this directory available as `$KIT`. Review the pinned sources before running. The scripts compile temporary Rust fixtures on Linux x86-64 with Git, Python 3.12, Rust 1.98.1 and a native linker. They use Git objects directly. Neither script edits the checkout. Fetch missing PR refs from the fork into the clone before replay. Exact Git objects must be present even if the refs have moved.

```bash
python3 -B "$KIT/replay.py"
python3 -B "$KIT/pressure.py"
```

- Base `ea616edb5ce8159b25ef49859bce68cf57e6114b`, [#6](https://github.com/sak0a/Jaxe/pull/6) `82f563b4bfc61d02e79357e61fe911abaa37d3f7`, [#13](https://github.com/sak0a/Jaxe/pull/13) `0d01d640ad05b2182c3fe97a7d1815aaf1c44ddb`. The combination substitutes the #13 `submit_cut` into #6, after verifying the old function matches base. The prototype is applied in a temporary directory and its two Git blob IDs checked. Use `--only ordered` to replay that arm with only the base object.
- [chain.rs](chain.rs) uses the actual `submit_cut`, pending flush, queue signal, `hold`, `execute_late`, `late_signal`, fence store and landing eligibility functions. It substitutes mock list handles and a submission body containing the source lock acquisition, manually advances completion and suppresses OS wakes and the empty held-work scan. Other controls check worker selection and merging disabled. Barriers and lock observations choose the schedule. Passing baseline tests require reproducing the expected failures.
- Cloud test kit `dd44c6c01f118bd985fb0bfcb5d4a4f18abb86c4` supplies the #13 fixture and helpers for [pressure.py](pressure.py). The pressure test also reads [#9](https://github.com/sak0a/Jaxe/pull/9) `5ab34ebfe5bdf04b8f9d76de70d21f6757f7a551` and [#14](https://github.com/sak0a/Jaxe/pull/14) `e266d4102330dbba446627cb88451462d603e251`.

## Challenges to the earlier scheduling results

**#9.** All 72 overlapping-list plans preserved cuts and rejection counters. With 64 lists and two requested groups, each list reading and writing the same copy 16 times, joins fell from 189 to 12 and sort inputs from 3,210 to 1,545. The largest observed vector capacity increased from 32 to 256 slots. With 2,048 reads and writes per list that capacity stayed at 4,096 slots. The raw cap limits batching. It does not guarantee smaller vectors. Replay real summary distributions and measure planning CPU and peak bytes separately.

**#14.** Across 12,000 synthetic two-stage starts with a spare retry per start, 32 active owners produced 24,005 → 7 allocation requests and 112 → 224 peak lookup slots in one run. With one owner left the table retained 3 → 224 slots. Both drained to zero. With one active owner, new starts still allocated 12,000 times. This is a data-structure stress case with a synthetic extra worker ID. It does not reproduce an actual worker pool. Hash-table capacity and allocator counts vary. Measure real lock hold times, occupancy and first-bind waits before attributing any stutter reduction.
