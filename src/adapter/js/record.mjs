// Record direct calls to one exported JavaScript or TypeScript function from JSON inputs.
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import * as nodeModule from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const NEGATIVE_ZERO = "__iyi_negative_zero__";
const BIG_FLOAT = "__iyi_float__";

class Unsupported extends Error {}

// JavaScript values -> the tagged JSON shared with the other adapters.
export function encode(value) {
  if (value === undefined) return { $undefined: true };
  if (value === null || typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "bigint") return { $int: value.toString() };
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return { $float: String(value) };
    if (Object.is(value, -0)) return NEGATIVE_ZERO;
    // Keep large whole numbers as floats so no reader takes them for exact integers.
    return Number.isInteger(value) && !Number.isSafeInteger(value) ? BIG_FLOAT + value : value;
  }
  if (value instanceof Uint8Array) return { $bytes: Buffer.from(value).toString("base64") };
  if (Array.isArray(value)) return Array.from(value, encode);
  const prototype = typeof value === "object" ? Object.getPrototypeOf(value) : undefined;
  if (prototype === Object.prototype || prototype === null) {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, encode(item)]));
  }
  throw new Unsupported(`unsupported value: ${value?.constructor?.name ?? typeof value}`);
}

export function decode(value) {
  if (Array.isArray(value)) return value.map(decode);
  if (value === null || typeof value !== "object") return value;
  const keys = Object.keys(value);
  if (keys.length === 1) {
    if (keys[0] === "$undefined") return undefined;
    if (keys[0] === "$int") return BigInt(value.$int);
    if (keys[0] === "$float") return Number(value.$float);
    if (keys[0] === "$bytes") return new Uint8Array(Buffer.from(value.$bytes, "base64"));
  }
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, decode(item)]));
}

export function toJson(value) {
  return JSON.stringify(value)
    .replaceAll(`"${NEGATIVE_ZERO}"`, "-0.0")
    .replace(new RegExp(`"${BIG_FLOAT}([^"]+)"`, "g"), (_, text) => (/[.e]/.test(text) ? text : `${text}.0`));
}

async function invoke(target, entry) {
  const args = decode(entry.args ?? []);
  const before = toJson(encode(args));
  let printed = "";
  const realWrite = process.stdout.write;
  process.stdout.write = (chunk) => { printed += chunk; return true; };
  let result, failure = null;
  try {
    result = await target(...args);
  } catch (error) {
    failure = { type: error?.constructor?.name ?? "Error", message: String(error?.message ?? error) };
  } finally {
    process.stdout.write = realWrite;
  }
  const after = encode(args);
  return {
    // A failed call has no result; a successful call may really return undefined.
    return: failure ? null : encode(result),
    error: failure,
    stdout: printed,
    modified_args: toJson(after) === before ? null : after,
    modified_kwargs: null,
  };
}

// Run the project's tests and collect the arguments the function was called with.
function inputsFromTests(path, name, command) {
  if (!nodeModule.registerHooks) throw new Unsupported("--from-tests needs Node 22.15 or newer");
  if (command[0] !== "node") throw new Unsupported("JavaScript tests must be started with node, such as: -- node --test");
  if (!/^[A-Za-z_$][\w$]*$/.test(name)) throw new Unsupported("function name must be a plain identifier");
  const folder = mkdtempSync(join(tmpdir(), "iyi-anything-"));
  const calls = join(folder, "calls.jsonl");
  try {
    writeFileSync(calls, "");
    const preload = `--import=${new URL("./capture.mjs", import.meta.url).href}`;
    const env = {
      ...process.env, NODE_OPTIONS: `${process.env.NODE_OPTIONS ?? ""} ${preload}`.trim(),
      IYI_TARGET: realpathSync.native(path), IYI_FUNCTION: name, IYI_CALLS: calls,
    };
    delete env.NODE_TEST_CONTEXT;  // set when this tool itself runs inside node --test
    // Test output goes to stderr: stdout carries the recording.
    const run = spawnSync(process.execPath, command.slice(1), { env, stdio: ["ignore", 2, 2] });
    if (run.status !== 0 && run.status !== 1) throw new Unsupported(`the tests could not run (status ${run.status})`);
    const lines = readFileSync(calls, "utf-8").split("\n").filter(Boolean);
    const unique = [...new Set(lines.filter((line) => line !== "null"))];
    const skipped = lines.filter((line) => line === "null").length;
    if (skipped) process.stderr.write(`record: ${skipped} call(s) skipped, their arguments cannot be stored\n`);
    if (unique.length === 0) {
      const failed = run.status === 1 ? " (the test command exited with status 1, see its output)" : "";
      throw new Unsupported(`${name} was never called with storable arguments by these tests${failed}`);
    }
    return unique.map((line) => JSON.parse(line));
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

async function main() {
  const [path, name, raw] = process.argv.slice(2);
  if (raw === undefined) throw new Unsupported("usage: record.mjs <module> <function> <inputs-json or file>");
  const inputs = raw === "--from-tests" ? inputsFromTests(path, name, process.argv.slice(5))
    : JSON.parse(existsSync(raw) ? readFileSync(raw, "utf-8").replace(/^\uFEFF/, "") : raw);
  if (!Array.isArray(inputs) || inputs.length === 0) throw new Unsupported("inputs must be a non-empty JSON array");
  if (inputs.some((entry) => entry.kwargs && Object.keys(entry.kwargs).length > 0)) {
    throw new Unsupported("JavaScript has no keyword arguments; use args only");
  }
  const module = await import(pathToFileURL(resolve(path)).href);
  const target = module[name] ?? module.default?.[name];
  if (typeof target !== "function") throw new Unsupported(`exported function not found: ${name}`);
  for (const [index, entry] of inputs.entries()) {
    const first = await invoke(target, entry);
    const second = await invoke(target, entry);
    console.log(toJson({
      name: `${name}-${index + 1}`,
      input: { args: encode(decode(entry.args ?? [])), kwargs: {} },
      expected: first,
      unstable: toJson(first) !== toJson(second),
      numbers: "double",
    }));
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(realpathSync(process.argv[1])).href) {
  main().catch((error) => {
    process.stderr.write(`record: ${error.message}\n`);
    process.exit(2);
  });
}
