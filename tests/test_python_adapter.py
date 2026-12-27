import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_wrapper(tmp_path):
    bridge = load_module("bridge_adapter", ROOT / "src/adapter/python/bridge.py")
    source = tmp_path / "fixture.py"
    source.write_text("def double(value):\n    return value * 2\n", encoding="utf-8")
    output = tmp_path / "iyi" / "double"
    old_argv = sys.argv
    try:
        sys.argv = ["bridge.py", str(source), "double", str(output)]
        assert bridge.main() == 0
    finally:
        sys.argv = old_argv
    return load_module("generated_wrapper", output / "double_wrapper.py"), output


def test_bridge_generates_worker_defaults_and_absolute_wrapper(tmp_path, capsys):
    wrapper, output = load_wrapper(tmp_path)
    worker_source = (output / "double.iyi").read_text(encoding="utf-8")
    unit = json.loads((output / "unit.json").read_text(encoding="utf-8"))

    assert "([] of Any)" in worker_source
    assert "({} of String => Any)" in worker_source
    assert 'IYI_JSON:' in worker_source
    assert Path(wrapper.WORKER) == (output / "double").resolve()
    assert unit["function"] == "double"
    assert "generated double.iyi" in capsys.readouterr().out


def test_wrapper_round_trips_tagged_values_and_rejects_unsupported(tmp_path):
    wrapper, _ = load_wrapper(tmp_path)
    value = [2**100, b"\x00\xff", float("nan"), float("inf"), -float("inf")]

    decoded = wrapper._decode(wrapper._encode(value))
    assert decoded[:2] == value[:2]
    assert math.isnan(decoded[2])
    assert decoded[3:] == value[3:]
    for unsupported in ({1: "not a string key"}, object()):
        try:
            wrapper._encode(unsupported)
        except TypeError:
            pass
        else:
            raise AssertionError("unsupported value was accepted")


def test_wrapper_reads_marked_protocol_and_recreates_remote_error(tmp_path, monkeypatch, capsys):
    wrapper, _ = load_wrapper(tmp_path)
    capsys.readouterr()
    result = SimpleNamespace(returncode=0, stdout="visible\n",
                             stderr='warning\nIYI_JSON:{"return":42,"error":null}\n')
    monkeypatch.setattr(wrapper.subprocess, "run", lambda *args, **kwargs: result)
    assert wrapper.double(21) == 42
    assert capsys.readouterr().out == "visible\n"

    result.stderr = 'IYI_JSON:{"return":null,"error":{"type":"ValueError","message":"bad"}}\n'
    try:
        wrapper.double(-1)
    except ValueError as error:
        assert str(error) == "bad"
    else:
        raise AssertionError("remote ValueError was not recreated")


def test_wrapper_rejects_bad_protocol_and_times_out(tmp_path, monkeypatch):
    wrapper, _ = load_wrapper(tmp_path)
    result = SimpleNamespace(returncode=0, stdout="", stderr="IYI_JSON:not-json\n")
    monkeypatch.setattr(wrapper.subprocess, "run", lambda *args, **kwargs: result)
    try:
        wrapper.double(1)
    except RuntimeError as error:
        assert "invalid protocol JSON" in str(error)
    else:
        raise AssertionError("invalid protocol JSON was accepted")

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(wrapper.subprocess, "run", timeout)
    try:
        wrapper.double(1)
    except TimeoutError as error:
        assert "timed out" in str(error)
    else:
        raise AssertionError("worker timeout was not surfaced")


def test_replay_uses_marked_protocol_and_reports_timeout(tmp_path, monkeypatch, capsys):
    replay = load_module("replay_adapter", ROOT / "src/adapter/python/replay.py")
    cases = tmp_path / "cases.jsonl"
    case = {"name": "one", "input": {"args": [2]},
            "expected": {"return": 4, "error": None, "stdout": "", "modified_args": None,
                         "modified_kwargs": None}, "unstable": False}
    cases.write_text(json.dumps(case) + "\n", encoding="utf-8")
    old_argv = sys.argv
    try:
        sys.argv = ["replay.py", "worker", str(cases)]
        result = SimpleNamespace(returncode=0, stdout="",
                                 stderr='diagnostic\nIYI_JSON:{"return":4,"error":null, '
                                        '"stdout":"","modified_args":null,"modified_kwargs":null}\n')
        monkeypatch.setattr(replay.subprocess, "run", lambda *args, **kwargs: result)
        assert replay.main() == 0
        assert "1/1 passed" in capsys.readouterr().out

        def timeout(*args, **kwargs):
            raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

        monkeypatch.setattr(replay.subprocess, "run", timeout)
        replay.WORKER_TIMEOUT = 0.01
        assert replay.main() == 1
        assert "worker timeout" in capsys.readouterr().out
    finally:
        sys.argv = old_argv


def test_recording_fingerprint_detects_source_and_case_changes(tmp_path, monkeypatch, capsys):
    fingerprint = load_module("fingerprint_adapter", ROOT / "src/adapter/python/fingerprint.py")
    source = tmp_path / "fixture.py"
    source.write_text("def double(value):\n    return value * 2\n", encoding="utf-8")
    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"name":"one"}\n', encoding="utf-8")
    metadata = tmp_path / "recorded-from.json"
    unit = tmp_path / "unit.json"
    unit.write_text(json.dumps({"module": str(source)}), encoding="utf-8")
    old_argv = sys.argv
    try:
        sys.argv = ["fingerprint.py", "write", str(source), str(cases), str(metadata)]
        assert fingerprint.main() == 0
        capsys.readouterr()
        sys.argv = ["fingerprint.py", "verify-unit", str(unit), str(cases), str(metadata)]
        assert fingerprint.main() == 0
        capsys.readouterr()

        source.write_text(source.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
        assert fingerprint.main() == 1
        assert "source changed" in capsys.readouterr().err

        sys.argv = ["fingerprint.py", "write", str(source), str(cases), str(metadata)]
        assert fingerprint.main() == 0
        capsys.readouterr()
        cases.write_text(cases.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
        sys.argv = ["fingerprint.py", "verify-unit", str(unit), str(cases), str(metadata)]
        assert fingerprint.main() == 1
        assert "case file changed" in capsys.readouterr().err
    finally:
        sys.argv = old_argv
