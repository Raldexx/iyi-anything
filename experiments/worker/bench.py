"""Measures the worker: speed of 10,000 calls, panic, hard crash and timeout."""
import json
import os
import queue
import subprocess
import sys
import threading
import time

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "worker.exe" if os.name == "nt" else "worker")


class Worker:
    def __init__(self):
        self.start()

    def start(self):
        self.process = subprocess.Popen([WORKER], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.lines = queue.Queue()
        threading.Thread(target=self.read, args=(self.process, self.lines), daemon=True).start()

    @staticmethod
    def read(process, lines):
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def call(self, fn, arg, timeout=5.0):
        try:
            self.process.stdin.write((json.dumps({"fn": fn, "arg": arg}) + "\n").encode())
            self.process.stdin.flush()
            line = self.lines.get(timeout=timeout)
        except (OSError, queue.Empty) as error:
            line, reason = None, "timeout" if isinstance(error, queue.Empty) else "crash"
        else:
            reason = "crash"
        if line is None:
            self.restart()
            return {"failed": reason}
        return json.loads(line)

    def stop(self):
        self.process.kill()
        self.process.wait()

    def restart(self):
        self.stop()
        self.start()


def check(name, passed):
    print(("ok   " if passed else "FAIL ") + name)
    return passed


def main():
    worker = Worker()
    worker.call("upper", "warmup")
    times = []
    wrong = 0
    for i in range(10_000):
        text = f"call {i} ığ\nline"
        start = time.perf_counter()
        reply = worker.call("echo", text)
        times.append(time.perf_counter() - start)
        wrong += reply.get("ok") != text
    times.sort()
    print(f"10000 calls: {sum(times):.2f} s, median {times[5000] * 1e6:.0f} us, "
          f"p99 {times[9900] * 1e6:.0f} us")
    results = [
        check("all echoes identical", wrong == 0),
        check("panic is reported", "error" in worker.call("panic", "")),
        check("alive after panic", worker.call("echo", "a") == {"ok": "a"}),
        check("hard crash is detected", worker.call("exit", "") == {"failed": "crash"}),
        check("restarted after crash", worker.call("echo", "b") == {"ok": "b"}),
        check("timeout is detected", worker.call("hang", "", 1.0) == {"failed": "timeout"}),
        check("restarted after timeout", worker.call("echo", "c") == {"ok": "c"}),
    ]
    start = time.perf_counter()
    for i in range(10_000):
        str.upper("abc")
    print(f"same loop as a direct Python call: {(time.perf_counter() - start) * 1000:.1f} ms")
    worker.stop()
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
