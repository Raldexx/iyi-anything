// Loaded by an enabled module: route calls to the iyi worker and fall back to the original.
import { appendFileSync } from "node:fs";
import { MessageChannel, Worker, receiveMessageOnPort } from "node:worker_threads";
import { decode, encode, toJson } from "./record.mjs";

export class WorkerFailed extends Error {}

const PAUSE_MS = 30000;

function connect(command, timeout) {
  let link = null;
  let failures = 0;
  let pausedUntil = 0;

  function stop() {
    if (!link) return;
    if (link.pid) {
      try { process.kill(link.pid); } catch { /* already gone */ }
    }
    link.thread.terminate();
    link = null;
  }

  function start() {
    const { port1, port2 } = new MessageChannel();
    const signal = new Int32Array(new SharedArrayBuffer(4));
    const thread = new Worker(new URL("./thread.mjs", import.meta.url),
      { workerData: { command, port: port2, signal }, transferList: [port2] });
    thread.unref();
    port1.unref();
    link = { thread, port: port1, signal, pid: null, seen: 0 };
  }

  // Blocks the caller until the worker answers, so synchronous callers stay synchronous.
  function exchange(request) {
    if (!link) start();
    link.port.postMessage(request);
    const deadline = Date.now() + timeout;
    for (;;) {
      const received = receiveMessageOnPort(link.port);
      if (received) {
        const { pid, answer, failed } = received.message;
        if (pid !== undefined) { link.pid = pid; continue; }
        link.seen += 1;
        if (answer !== undefined) return answer;
        stop();
        throw new WorkerFailed(failed);
      }
      const left = deadline - Date.now();
      if (left <= 0 || Atomics.wait(link.signal, 0, link.seen, left) === "timed-out") {
        stop();
        throw new WorkerFailed(`iyi worker timed out after ${timeout} ms`);
      }
    }
  }

  // A worker that keeps failing is left alone for a while, so calls stay fast on the original.
  return function guarded(request) {
    if (Date.now() < pausedUntil) throw new WorkerFailed("iyi worker paused after repeated failures");
    try {
      const answer = exchange(request);
      failures = 0;
      return answer;
    } catch (error) {
      failures += 1;
      if (failures >= 3) pausedUntil = Date.now() + PAUSE_MS;
      throw error;
    }
  };
}

function ownError({ type, message }) {
  const known = globalThis[type];
  if (typeof known === "function" && (known === Error || known.prototype instanceof Error)) return new known(message);
  const error = new Error(message);
  error.name = type;
  return error;
}

// One call to the worker: its answer, the function's own error, or WorkerFailed.
export function askWorker(command, timeout = 10000) {
  const exchange = connect(command, timeout);
  return (...args) => {
    let response;
    try {
      response = JSON.parse(exchange(toJson({ args: encode(args), kwargs: {} })));
    } catch (error) {
      throw new WorkerFailed(error.message);
    }
    if (response.error?.type === "Panicked") throw new WorkerFailed(response.error.message);
    if (response.error) throw ownError(response.error);
    return decode(response.return);
  };
}

export function switchFunction(original, { command, events, mode, timeout }) {
  const worker = askWorker(command, timeout);
  const isAsync = original.constructor.name === "AsyncFunction";
  let inOriginal = false;

  function record(kind, detail) {
    try {
      appendFileSync(events, `${JSON.stringify({ kind, detail: String(detail).slice(0, 500) })}\n`);
    } catch { /* logging must never break the application */ }
  }

  const ask = (args) => worker(...args);

  function runOriginal(self, args) {
    const outer = inOriginal;
    inOriginal = true;
    try {
      return original.apply(self, args);
    } finally {
      inOriginal = outer;
    }
  }

  const shown = (value, error) => toJson(error ? { error: [error.constructor.name, error.message] } : encode(value));

  function compare(args, value, error) {
    let other;
    try {
      let migrated, failure;
      try { migrated = ask(args); } catch (caught) { if (caught instanceof WorkerFailed) throw caught; failure = caught; }
      other = shown(migrated, failure);
      const expected = shown(value, error);
      if (other !== expected) record("difference", `input=${toJson(encode(args))} original=${expected} iyi=${other}`);
    } catch (caught) {
      record("fallback", caught.message);
    }
  }

  function shadow(self, args) {
    let copies;
    try { copies = structuredClone(args); } catch { return runOriginal(self, args); }
    const passed = (value) => { compare(copies, value); return value; };
    const threw = (error) => { compare(copies, undefined, error); throw error; };
    let result;
    try { result = runOriginal(self, args); } catch (error) { threw(error); }
    return isAsync ? result.then(passed, threw) : passed(result);
  }

  function migrated(self, args) {
    try {
      return ask(args);
    } catch (error) {
      if (!(error instanceof WorkerFailed)) throw error;
      record("fallback", error.message);
      return runOriginal(self, args);
    }
  }

  const call = function (...args) {
    if (inOriginal) return original.apply(this, args);  // recursion inside the original
    return mode === "shadow" ? shadow(this, args) : migrated(this, args);
  };
  // An async original keeps returning promises, also for errors.
  return isAsync ? async function (...args) { return await call.apply(this, args); } : call;
}
