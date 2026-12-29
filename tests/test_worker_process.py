"""The generated wrapper keeps one worker process alive. A small Python script plays the worker."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

FAKE = r'''
import json, os, sys, time
for line in sys.stdin:
    value = json.loads(line)["args"][0]
    if value == "die":
        sys.exit(3)
    if value == "hang":
        time.sleep(30)
    if value == "panic":
        print("iyi: panic: boom", file=sys.stderr, flush=True)
    if value == "print":
        print("hello from worker", flush=True)
    response = {"return": os.getpid() if value == "pid" else value, "error": None}
    sys.stderr.write("IYI_JSON:" + json.dumps(response) + "\n")
    sys.stderr.flush()
'''


@pytest.fixture
def wrapper(tmp_path):
    module = tmp_path / "m.py"
    module.write_text("def f(x):\n    return x\n", encoding="utf-8")
    out = tmp_path / "out"
    subprocess.run([sys.executable, str(ROOT / "src/adapter/python/bridge.py"), str(module), "f", str(out)],
                   check=True, capture_output=True)
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("generated", out / "f_wrapper.py")
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    loaded.COMMAND = [sys.executable, str(fake)]
    yield loaded
    loaded._stop()


def test_one_process_serves_many_calls(wrapper):
    first = wrapper.f("pid")
    assert first != os.getpid()
    assert [wrapper.f(number) for number in range(200)] == list(range(200))
    assert wrapper.f("pid") == first


@pytest.mark.parametrize("trouble", ["die", "hang"])
def test_a_dead_or_stuck_worker_fails_once_and_is_replaced(wrapper, trouble):
    wrapper.WORKER_TIMEOUT = 0.5
    before = wrapper.f("pid")
    with pytest.raises(wrapper.WorkerFailed):
        wrapper.f(trouble)
    assert wrapper.f("pid") != before


def test_printed_text_reaches_the_caller_before_the_call_returns(wrapper, capsys):
    assert wrapper.f("print") == "print"
    assert "hello from worker" in capsys.readouterr().out


def test_panic_text_does_not_mix_into_the_applications_output(wrapper, capsys):
    wrapper.f("panic")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "iyi: panic: boom" in captured.err


def test_threads_do_not_receive_each_others_answers(wrapper):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(wrapper.f, range(300))) == list(range(300))


def test_record_notices_type_only_changes():
    spec = importlib.util.spec_from_file_location("record_types", ROOT / "src/adapter/python/record.py")
    record = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(record)

    def rewrite(values):
        values[0] = True  # 1 == True in Python, but it is a different value

    assert record.invoke(rewrite, {"args": [[1]]})["modified_args"] == [[True]]


def test_enable_refuses_functions_that_return_tuples(tmp_path):
    spec = importlib.util.spec_from_file_location("switch_tuples", ROOT / "src/adapter/python/switch.py")
    switch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(switch)
    module = tmp_path / "m.py"
    module.write_text("def f(x):\n    return {'pair': (x, x)}\n", encoding="utf-8")
    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"input": {"args": [1]}, "expected": {}}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="tuple"):
        switch.check_tuples(module, "f", cases)
