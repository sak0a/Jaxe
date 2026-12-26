import type { Area } from "../area.ts";
import { startBenchmark } from "./benchmark.ts";
import { showHistory } from "./history.ts";

export const area: Area = {
  tools: {
    "Start Benchmark Preset": { run: startBenchmark },
    "Benchmark History": { run: showHistory },
  },
};
