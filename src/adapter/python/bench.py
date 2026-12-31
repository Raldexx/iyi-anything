"""Compare the original function with the iyi worker, including the cost of talking to it."""
import contextlib
import copy
import io
import json
import os
import runpy
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROUNDS = 20


def measure(function, inputs, rounds, fatal):
    """Median seconds per call over every recorded input."""
    times = []
    for _ in range(rounds):
        for args, kwargs in inputs:
            args, kwargs = copy.deepcopy((args, kwargs))
            with contextlib.redirect_stdout(io.StringIO()):
                start = time.perf_counter()
                try:
                    function(*args, **kwargs)
                except fatal:
                    raise
                except Exception:
                    pass  # raising is part of the function's behavior and takes time too
                times.append(time.perf_counter() - start)
    return statistics.median(times)


def verdict(original, migrated):
    ratio = migrated / original
    if ratio > 1.1:
        return f"iyi is {ratio:.1f}x SLOWER. Do not enable it for speed."
    if ratio < 0.9:
        return f"iyi is {1 / ratio:.1f}x faster."
    return "about the same speed."


def bench_javascript(unit, state, source, name):
    worker = (unit / name).resolve()
    if worker.with_name(name + ".exe").is_file():
        worker = worker.with_name(name + ".exe")
    script = Path(__file__).resolve().parents[1] / "js" / "bench.mjs"
    result = subprocess.run([os.environ.get("NODE", "node"), str(script), str(source), name,
                             str(state / "cases.jsonl"), json.dumps([str(worker)])],
                            capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())
    times = json.loads(result.stdout)
    return times["original"], times["iyi"]


def main():
    if len(sys.argv) != 2:
        print("usage: bench.py <function>", file=sys.stderr)
        return 2
    name = sys.argv[1]
    unit, state = Path("iyi") / name, Path(".iyi-anything/units") / name
    try:
        if (state / "enabled.json").exists():
            raise ValueError(f"{name} is enabled; run disable first, or the original cannot be measured")
        saved = json.loads((unit / "unit.json").read_text(encoding="utf-8"))
        source = Path(saved["module"])
        if not any((unit / worker).is_file() for worker in (name, name + ".exe")):
            raise ValueError("the worker is not built yet; run gate first")
        if saved.get("language") == "javascript":
            before, after = bench_javascript(unit, state, source, name)
        else:
            sys.path.insert(0, str(source.parent))
            original = runpy.run_path(str(source))[name]
            wrapper = runpy.run_path(str(unit / f"{name}_wrapper.py"))
            decode, failed = wrapper["_decode"], wrapper["WorkerFailed"]
            cases = [json.loads(line) for line in (state / "cases.jsonl").read_text(encoding="utf-8").splitlines() if line]
            inputs = [(decode(case["input"].get("args", [])), decode(case["input"].get("kwargs", {}))) for case in cases]
            before = measure(original, inputs, ROUNDS, ())
            after = measure(wrapper[name], inputs, ROUNDS, (failed,))
    except Exception as error:
        print(f"bench: {error}", file=sys.stderr)
        return 1
    print(f"original: {before * 1000:.4f} ms per call")
    print(f"iyi:      {after * 1000:.4f} ms per call (includes talking to the worker process)")
    print(verdict(before, after))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
