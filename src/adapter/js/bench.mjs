// Time the original function and the iyi worker on the recorded inputs; print medians in seconds.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { performance } from "node:perf_hooks";
import { pathToFileURL } from "node:url";
import { decode } from "./record.mjs";
import { WorkerFailed, askWorker } from "./runtime.mjs";

const ROUNDS = 20;

async function measure(target, inputs) {
  const times = [];
  for (let round = 0; round < ROUNDS; round += 1) {
    for (const input of inputs) {
      const args = decode(structuredClone(input));
      const start = performance.now();
      try {
        await target(...args);
      } catch (error) {
        if (error instanceof WorkerFailed) throw error;
        // raising is part of the function's behavior and takes time too
      }
      times.push((performance.now() - start) / 1000);
    }
  }
  times.sort((a, b) => a - b);
  return times[Math.floor(times.length / 2)];
}

async function main() {
  const [path, name, cases, command] = process.argv.slice(2);
  const module = await import(pathToFileURL(resolve(path)).href);
  const original = module[name] ?? module.default?.[name];
  const inputs = readFileSync(cases, "utf-8").split("\n").filter(Boolean).map((line) => JSON.parse(line).input.args);
  const realWrite = process.stdout.write;
  process.stdout.write = () => true;  // the function's own output is not part of the result
  let times;
  try {
    times = { original: await measure(original, inputs), iyi: await measure(askWorker(JSON.parse(command)), inputs) };
  } finally {
    process.stdout.write = realWrite;
  }
  console.log(JSON.stringify(times));
}

main().catch((error) => {
  process.stderr.write(`${error.message}\n`);
  process.exit(1);
});
