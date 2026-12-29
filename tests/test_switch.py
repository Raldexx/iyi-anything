import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", ROOT / f"src/adapter/python/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WRAPPER = """class WorkerFailed(RuntimeError):
    pass

def twice(x):
    {body}
"""


def project(tmp_path, body, source=b"def twice(x):\n    return x * 2\n\nTABLE = {'t': twice}\n"):
    module, wrapper, state = tmp_path / "m.py", tmp_path / "twice_wrapper.py", tmp_path / "state"
    module.write_bytes(source)
    wrapper.write_text(WRAPPER.format(body=body), encoding="utf-8")
    return module, wrapper, state


def imported(module):
    namespace = {"__name__": "app"}
    exec(compile(module.read_bytes(), str(module), "exec"), namespace)
    return namespace


def events(state):
    path = state / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


@pytest.mark.parametrize("source", [
    b"def twice(x):\n    return x * 2\n",
    b"def twice(x):\r\n    return x * 2\r\n\r\nif __name__ == '__main__':\r\n    pass\r\n",
    b"\xef\xbb\xbfdef twice(x):\n    return x * 2",
])
def test_disable_restores_the_file_byte_for_byte(tmp_path, source):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, "return 0", source)
    switch.enable(module, "twice", wrapper, state, "on")
    assert module.read_bytes() != source
    assert imported(module)["twice"](3) == 0
    switch.disable(state)
    assert module.read_bytes() == source


def test_disable_does_not_throw_away_later_edits(tmp_path):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, "return 0")
    switch.enable(module, "twice", wrapper, state, "on")
    edited = module.read_bytes() + b"# my new work\n"
    module.write_bytes(edited)
    with pytest.raises(ValueError, match="edited after enable"):
        switch.disable(state)
    assert module.read_bytes() == edited
    with pytest.raises(ValueError, match="already enabled"):
        switch.enable(module, "twice", wrapper, state, "on")


def test_enable_reaches_references_taken_later_in_the_module(tmp_path):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, "return 0")
    switch.enable(module, "twice", wrapper, state, "on")
    assert imported(module)["TABLE"]["t"](3) == 0


def test_a_crashed_worker_falls_back_and_is_counted(tmp_path):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, "raise WorkerFailed('boom')")
    switch.enable(module, "twice", wrapper, state, "on")
    assert imported(module)["twice"](21) == 42
    assert [event["kind"] for event in events(state)] == ["fallback"]
    assert switch.status(state) == "enabled (on): 1 fallbacks, 0 differences"


def test_a_real_error_from_the_function_is_not_hidden(tmp_path):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, "raise ValueError('bad input')")
    switch.enable(module, "twice", wrapper, state, "on")
    with pytest.raises(ValueError, match="bad input"):
        imported(module)["twice"](1)
    assert events(state) == []


@pytest.mark.parametrize("body, differs", [("return x * 2", False), ("return float(x * 2)", True),
                                           ("raise WorkerFailed('boom')", False)])
def test_shadow_returns_the_original_result_and_logs_differences(tmp_path, body, differs):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, body)
    switch.enable(module, "twice", wrapper, state, "shadow")
    result = imported(module)["twice"](4)
    assert (result, type(result)) == (8, int)
    assert any(event["kind"] == "difference" for event in events(state)) is differs


def test_the_application_still_runs_when_the_unit_folder_is_gone(tmp_path, capsys):
    switch = load("switch")
    module, wrapper, state = project(tmp_path, "return 0")
    switch.enable(module, "twice", wrapper, state, "on")
    wrapper.unlink()
    assert imported(module)["twice"](2) == 4
    assert "running the original twice" in capsys.readouterr().err


def test_recursive_originals_do_not_bounce_through_the_worker(tmp_path):
    switch = load("switch")
    source = b"def twice(x):\n    return 0 if x == 0 else 2 + twice(x - 1)\n"
    module, wrapper, state = project(tmp_path, "raise WorkerFailed('boom')", source)
    switch.enable(module, "twice", wrapper, state, "on")
    assert imported(module)["twice"](5) == 10
    assert len(events(state)) == 1


def test_enable_refuses_functions_that_change_their_arguments(tmp_path):
    switch = load("switch")
    cases = tmp_path / "cases.jsonl"
    cases.write_text(json.dumps({"expected": {"modified_args": [[1]], "modified_kwargs": None}}) + "\n",
                     encoding="utf-8")
    with pytest.raises(ValueError, match="changes its arguments"):
        switch.check_supported(cases)
