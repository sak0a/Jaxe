# Who needs the latest bytes?

[Planner](planner.rs) is an executable ownership model for one allocation. Every alias must resolve into the same canonical allocation before use. An access may split it into disjoint ranges. Each has a generation, a current location (CPU, GPU or both), a last device writer and per-queue readers. Adjacent ranges merge only with identical metadata. This is a conservative model of one logical address space with separate host and device storage.

## Contract

- A CPU write changes the host generation. It leaves dependencies on the old physical device bytes in place. A later GPU reader needs only the new spans. A fully mediated GPU producer can leave output resident until a CPU reader actually appears. A cache store requires materialization even if a draw also uses the output. The eager route deliberately discards device validity after readback, modelling a second upload in another layout.
- A GPU access orders after its last writer. A write also orders after any prior readers. Same-queue order still requires the correct memory dependencies. Across queues take the maximum required fence per queue. The adapter supplies the resource states, aliasing barriers and ownership transfers, which can require more synchronization than byte dependencies alone.
- Snapshot upload data before accepting a request. Pin physical storage and scratch until the corresponding completions, including after overwrite. Overlapping moves snapshot **all** source bytes before the first destination store. A blocking readback cannot return success until completion and CPU visibility. Memory shared between processors still requires ordering. A live CPU pointer cannot safely observe deferred bytes.
- Submit is serialized. Accept only after fulfilling the plan, including host obligations. Cancel or reject only before side effects. An uncertain submission, a callback panic or a device-removal fence poisons the model. Reconstruct from known-good data on loss. Eviction requires current host data and completion of every device timeline.
- Use a piece cap in real workloads. A proposal clones a vector and may split and coalesce it, with work linear in the number of pieces. Tiny alternating writes can be expensive. Exceeding the cap declines before submission. Drain, materialize all missing data and retire safely before switching to conventional copies. The model omits allocator failure recovery, memory budgeting and the cost of the adapter.

## Replay

From the checkout root with Rust 2024 support, in an executable temporary directory on Linux.

~~~sh
out=$(mktemp -d)
rustc --edition 2024 --test -O reports/residency/ownership/main.rs -o "$out/check"
"$out/check" --test-threads=1
rustc --edition 2024 -O reports/residency/ownership/main.rs -o "$out/plan"
"$out/plan" --bc1 2097152
~~~

All ten tests passed in Linux. The independent [byte oracle](tests.rs) replays 128 sequences of 128 attempts including cancellations, rejection, delayed completions and aliasing. Another test exhausts all 285 equal-length moves in a nine-byte allocation. It models versions and source positions and detects an intentionally dropped compute wait. It checks bounds, poisoned submissions, piece limits, rollback, retirement, and a stale CPU copy. Reviewers checked immutable snapshots and later readers. No device is involved in these tests.

[The executable](main.rs) emits case, operation, offset, length and generation for five full-span texture scenarios. The [Vulkan harness](../texture/chain.cpp) accepts these sequences and rejects wrong generations and ordering. The adapter serializes GPU work on one queue and handles memory barriers itself. The three virtual timelines and arbitrary subranges are exercised separately by the oracle. The texture replay never treats a partial tiled block as independently writable.
