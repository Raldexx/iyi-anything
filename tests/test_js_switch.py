"""enable for JavaScript: calls stay the same; a small Python script plays the iyi worker."""
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")

FAKE = r'''
import json, sys, time
for line in sys.stdin:
    value = json.loads(line)["args"][0]
    if value == "die":
        sys.exit(3)
    if value == "hang":
        time.sleep(30)
    if value == "panic":
        answer = {"return": None, "error": {"type": "Panicked", "message": "boom"}}
    elif value == "bad":
        answer = {"return": None, "error": {"type": "RangeError", "message": "bad input"}}
    else:
        answer = {"return": "iyi:" + str(value), "error": None}
    sys.stderr.write("IYI_JSON:" + json.dumps(answer) + "\n")
    sys.stderr.flush()
'''
ESM = "export function f(x) { return 'js:' + x }\n"
CALL = "import { f } from './m.mjs'\nconsole.log([f('a'), f('b')].join(' '))\n"


def switch():
    spec = importlib.util.spec_from_file_location("switch_js", ROOT / "src/adapter/python/switch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def setup(tmp_path, source=ESM, file="m.mjs", mode="on", timeout=10000):
    module, fake, state = tmp_path / file, tmp_path / "fake.py", tmp_path / "state"
    module.write_bytes(source.encode("utf-8"))
    fake.write_text(FAKE, encoding="utf-8")
    switch().enable_javascript(module, "f", [sys.executable, str(fake)], state, mode, timeout)
    return module, state


def run(tmp_path, script):
    (tmp_path / "app.mjs").write_text(script, encoding="utf-8")
    result = subprocess.run(["node", "app.mjs"], cwd=tmp_path, capture_output=True, text=True,
                            encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip(), result.stderr


def kinds(state):
    log = state / "events.jsonl"
    return [json.loads(line)["kind"] for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


@pytest.mark.parametrize("file, source, call", [
    ("m.mjs", ESM, CALL),
    ("m.ts", "export function f(x: string): string { return 'js:' + x }\n", CALL.replace("m.mjs", "m.ts")),
    ("m.cjs", "function f(x) { return 'js:' + x }\nmodule.exports = { f }\n", CALL.replace("m.mjs", "m.cjs")),
])
def test_synchronous_callers_do_not_change(tmp_path, file, source, call):
    module, state = setup(tmp_path, source, file)
    assert run(tmp_path, call)[0] == "iyi:a iyi:b"
    switch().disable(state)
    assert module.read_bytes() == source.encode("utf-8")
    assert run(tmp_path, call)[0] == "js:a js:b"


def test_async_functions_still_return_promises(tmp_path):
    setup(tmp_path, "export async function f(x) { return 'js:' + x }\n")
    script = "import { f } from './m.mjs'\nconst p = f('a'); console.log(p instanceof Promise, await p)\n"
    assert run(tmp_path, script)[0] == "true iyi:a"


@pytest.mark.parametrize("trouble", ["die", "panic", "hang"])
def test_a_failing_worker_falls_back_is_counted_and_recovers(tmp_path, trouble):
    _, state = setup(tmp_path, timeout=1500)
    script = f"import {{ f }} from './m.mjs'\nconsole.log(f('{trouble}'), f('next'))\n"
    assert run(tmp_path, script)[0] == f"js:{trouble} iyi:next"
    assert kinds(state) == ["fallback"]


def test_the_functions_own_error_is_not_hidden(tmp_path):
    _, state = setup(tmp_path)
    script = ("import { f } from './m.mjs'\n"
              "try { f('bad') } catch (e) { console.log(e.constructor.name, e.message) }\n")
    assert run(tmp_path, script)[0] == "RangeError bad input"
    assert kinds(state) == []


def test_shadow_returns_the_original_and_logs_the_difference(tmp_path):
    _, state = setup(tmp_path, mode="shadow")
    assert run(tmp_path, CALL)[0] == "js:a js:b"
    assert kinds(state) == ["difference", "difference"]


def test_the_application_runs_when_the_tool_folder_is_gone(tmp_path):
    module, _ = setup(tmp_path)
    module.write_bytes(module.read_bytes().replace(b"runtime.mjs", b"gone.mjs"))
    output, errors = run(tmp_path, CALL)
    assert output == "js:a js:b" and "running the original f" in errors


def test_only_function_declarations_can_be_enabled(tmp_path):
    with pytest.raises(ValueError, match="function declaration"):
        setup(tmp_path, "export const f = (x) => x\n")


def test_enable_refuses_javascript_functions_that_print(tmp_path):
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({"expected": {"stdout": "hello\n"}}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="prints"):
        switch().check_silent(cases)


def test_a_missing_worker_does_not_make_every_call_slow(tmp_path):
    module, state = tmp_path / "m.mjs", tmp_path / "state"
    module.write_text(ESM, encoding="utf-8")
    switch().enable_javascript(module, "f", [str(tmp_path / "no-such-worker")], state, "on")
    script = "import { f } from './m.mjs'\nfor (let i = 0; i < 2000; i++) f(i)\nconsole.log(f('end'))\n"
    assert run(tmp_path, script)[0] == "js:end"
    assert len(kinds(state)) == 2001  # every fallback is still counted


def bench(tmp_path, inputs):
    module, fake, cases = tmp_path / "m.mjs", tmp_path / "fake.py", tmp_path / "cases.jsonl"
    module.write_text(ESM, encoding="utf-8")
    fake.write_text(FAKE, encoding="utf-8")
    cases.write_text("".join(json.dumps({"input": {"args": [value]}}) + "\n" for value in inputs), encoding="utf-8")
    command = json.dumps([sys.executable, str(fake)])
    return subprocess.run(["node", str(ROOT / "src/adapter/js/bench.mjs"), str(module), "f", str(cases), command],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)


def test_bench_times_both_sides(tmp_path):
    result = bench(tmp_path, ["a", "b", "bad"])
    assert result.returncode == 0, result.stderr
    times = json.loads(result.stdout)
    assert times["iyi"] > times["original"] > 0


def test_bench_does_not_report_a_speed_for_a_failing_worker(tmp_path):
    result = bench(tmp_path, ["panic"])
    assert result.returncode == 1 and "boom" in result.stderr
