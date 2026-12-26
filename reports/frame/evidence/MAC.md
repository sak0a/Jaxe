# Separate Mac thread

This is an optional prompt for a new Codex thread opened on the Mac. It starts with offline work that can run on Apple silicon without D3D12, a game installation or a second GPU. The cloud thread has no Mac target or remote task creation tool.

> Work entirely on this Mac in a fresh disposable checkout of https://github.com/sak0a/Jaxe. Do not access Windows or a live installation. Do not publish, merge or alter defaults. Base ea616edb5ce8159b25ef49859bce68cf57e6114b. Fetch the four branches listed below, verify the base and record each exact head. Use independent worktrees. If any head moved, report drift and label any new results separately. Use the available subagent slots for independent implementation and adversarial review. Keep measurement jobs serial. Return a local report with commands, versions, raw results, uncertainties, counterexamples and proposed tests.
>
> 1. In test/cross-frame-queues run the flight Python suite and sweep. Write an independent schedule oracle. Randomize completion order, late readers, held waits, stale generations and backpressure. Compare never, always, and adaptive admission against a predictor trained only on earlier completed requests. Include a warm-up phase, a sudden cost change, a bad predictor and an all-hit control. Report time to last packet, steady intervals, worst input age, stale bytes, memory high water and losses against serial, all in original units.
> 2. In test/frame-cost-attribution run the Python suite and feed the flight schedules to exposure.py. Cross-check the ranking using independent backward slack calculations. Stress-test the phase order model with two workers and a third newly ready task. Check partial and out-of-order trace input. Keep tick data in ticks.
> 3. In test/gpu-driven-packets independently check the prefix scan and cache key against an order-preserving scalar reference. Try invalidation, resource aliasing, repeated and empty tuples, nonzero offsets and generation reuse. Prototype a CPU-only retained-list lookup microbenchmark with real hits, misses and rebuilds. Compare with direct CPU packing. Record compiler, Apple chip, thermal state, timing scope, medians, both ABBA blocks and raw spread. Never equate Mac CPU timings or MoltenVK with AMD D3D12.
> 4. In perf/command-streams independently review the default path, partial constants, scratch projections, synchronization, diagnostics and failure recovery. Treat native D3D12 execution as pending. Do not run Linux driver scripts on macOS unchanged.

For the first two tasks with Python 3.12 and Rust 2024, set the two paths to the corresponding worktrees and run the following from the shell.

~~~sh
python3 -B -m unittest discover -s "$queues/reports/frame/flight" -v
python3 -B "$queues/reports/frame/flight/test_admission.py"
python3 -B "$queues/reports/frame/flight/landing.py"
python3 -B -m unittest discover -s "$analysis/reports/frame/evidence" -v
python3 -B "$analysis/reports/frame/evidence/verify.py" --flight "$queues/reports/frame/flight/schedule.py"
~~~

The last command builds a temporary Rust logging fixture. If its dependencies are unavailable, export a flight trace with `schedule.py --trace steady --arm ahead` and pass that JSON file to `exposure.py` directly.
