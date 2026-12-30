// Helper thread: owns the iyi process so that the main thread can wait for an answer synchronously.
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { workerData } from "node:worker_threads";

const { command, port, signal } = workerData;
const MARK = "IYI_JSON:";

function reply(message) {
  port.postMessage(message);
  Atomics.add(signal, 0, 1);
  Atomics.notify(signal, 0);
}

const child = spawn(command[0], command.slice(1), { stdio: ["pipe", "ignore", "pipe"], windowsHide: true });
port.postMessage({ pid: child.pid });
child.stdin.on("error", () => {});
child.on("error", (error) => reply({ failed: `could not start the iyi worker: ${error.message}` }));
createInterface({ input: child.stderr }).on("line", (line) => {
  const at = line.indexOf(MARK);
  if (at >= 0) reply({ answer: line.slice(at + MARK.length) });
  else process.stderr.write(`${line}\n`);
});
child.on("close", (code) => reply({ failed: `iyi worker exited ${code}` }));
port.on("message", (request) => child.stdin.write(`${request}\n`));
