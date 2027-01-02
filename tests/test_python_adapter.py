import importlib.util
import json
import shutil
import pytest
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


def test_wrapper_reads_the_answer_and_recreates_remote_error(tmp_path, monkeypatch, capsys):
    wrapper, _ = load_wrapper(tmp_path)
    capsys.readouterr()
    monkeypatch.setattr(wrapper, "_exchange", lambda request: ("visible\n", '{"return":42,"error":null}'))
    assert wrapper.double(21) == 42
    assert capsys.readouterr().out == "visible\n"

    answer = '{"return":null,"error":{"type":"ValueError","message":"bad"}}'
    monkeypatch.setattr(wrapper, "_exchange", lambda request: ("", answer))
    with pytest.raises(ValueError, match="bad"):
        wrapper.double(-1)


def test_wrapper_rejects_bad_protocol(tmp_path, monkeypatch):
    wrapper, _ = load_wrapper(tmp_path)
    monkeypatch.setattr(wrapper, "_exchange", lambda request: ("", "not-json"))
    with pytest.raises(wrapper.WorkerFailed, match="invalid protocol JSON"):
        wrapper.double(1)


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


def test_hidden_inputs_are_fresh_and_do_not_change_the_recording():
    record = load_module("record_adapter", ROOT / "src/adapter/python/record.py")
    original = {"name": "known", "input": {"args": [12], "kwargs": {"label": "base"}}}
    snapshot = json.loads(json.dumps(original))
    hidden = record.hidden_inputs([original], 12)

    assert len(hidden) == 12
    assert original == snapshot
    assert len({json.dumps(item, sort_keys=True) for item in hidden}) == 12
    assert all(item != original["input"] for item in hidden)


def fake_replay(monkeypatch, expected, actual):
    replay = load_module("replay_adapter_fake", ROOT / "src/adapter/python/replay.py")
    response = {"error": None, "modified_args": None, "modified_kwargs": None, "return": actual}

    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "", "IYI_JSON:" + json.dumps(response))

    monkeypatch.setattr(replay.subprocess, "run", run)
    case = {"name": "f-1", "input": {"args": [1694]},
            "expected": {"error": None, "modified_args": None, "modified_kwargs": None,
                         "return": expected, "stdout": ""}}
    return replay, [json.dumps(case)]


@pytest.mark.parametrize("expected, actual", [(True, 1), (1, 1.0), (0.0, -0.0), ([1], [True])])
def test_replay_does_not_confuse_value_types(monkeypatch, expected, actual):
    replay, lines = fake_replay(monkeypatch, expected, actual)
    assert replay.run("worker", lines) == 1


def test_hidden_report_reveals_no_values(monkeypatch, capsys):
    replay, lines = fake_replay(monkeypatch, 847, 42)
    assert replay.run("worker", lines, private=True) == 1
    output = capsys.readouterr().out
    assert "return differs in 1 hidden case(s)" in output
    assert not any(secret in output for secret in ("847", "42", "1694", "f-1"))


def test_unsupported_return_type_is_a_tool_error_not_a_recorded_exception():
    record = load_module("record_adapter_types", ROOT / "src/adapter/python/record.py")
    with pytest.raises(TypeError, match="unsupported value: set"):
        record.invoke(lambda: {1}, {})


def test_hidden_integers_also_go_below_the_recorded_value():
    record = load_module("record_adapter_sign", ROOT / "src/adapter/python/record.py")
    values = [record.perturb(0) for _ in range(200)]
    assert min(values) < 0 < max(values)
    assert 0 not in values


def bridged(tmp_path, source):
    module = tmp_path / "m.py"
    module.write_text(source, encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "src/adapter/python/bridge.py"), str(module), "f",
                    str(tmp_path / "out")], check=True, capture_output=True)
    return tmp_path / "out"


def test_wrapper_reports_exceptions_that_need_several_arguments(tmp_path, monkeypatch):
    out = bridged(tmp_path, "def f(x):\n    return x\n")
    wrapper = load_module("generated_wrapper", out / "f_wrapper.py")
    response = {"error": {"type": "UnicodeDecodeError", "message": "bad byte"}}

    monkeypatch.setattr(wrapper, "_exchange", lambda request: ("", json.dumps(response)))
    with pytest.raises(wrapper.IyiRemoteError, match="bad byte") as caught:
        wrapper.f(1)
    assert caught.value.remote_type == "UnicodeDecodeError"


@pytest.mark.skipif(shutil.which("iyi") is None, reason="iyi compiler not installed")
def test_generated_skeleton_is_already_formatted(tmp_path):
    out = bridged(tmp_path, "def f(x):\n    return x\n")
    subprocess.run(["iyi", "fmt", "--check", str(out / "f.iyi")], check=True)


def test_analyze_allows_pure_path_helpers_and_rejects_methods(tmp_path, capsys):
    analyzer = load_module("analyze_adapter", ROOT / "src/adapter/python/analyze.py")
    module = tmp_path / "m.py"
    module.write_text("import os\nimport os.path\n"
                      "def joined(a):\n    return os.path.join(a, 'b')\n"
                      "def checked(a):\n    return os.path.isfile(a)\n"
                      "class C:\n    def method(self):\n        return 1\n", encoding="utf-8")
    analyzer.analyze(str(module))
    output = capsys.readouterr().out
    assert "joined: migratable" in output
    assert "checked: not migratable yet: file I/O" in output
    assert "C.method: not migratable yet: class method" in output


def test_hidden_report_is_one_line_per_field(monkeypatch, capsys):
    replay, lines = fake_replay(monkeypatch, 847, 42)
    other = json.loads(lines[0])
    other["name"], other["expected"]["return"] = "f-2", 900
    assert replay.run("worker", lines + [json.dumps(other)], private=True) == 1
    assert "return differs in 2 hidden case(s)" in capsys.readouterr().out


def recorded(*inputs):
    return [{"name": f"f-{index}", "input": item} for index, item in enumerate(inputs, 1)]


def test_hidden_inputs_are_exhausted_only_when_every_combination_is_recorded():
    record = load_module("record_adapter_space", ROOT / "src/adapter/python/record.py")
    yes, no = {"args": [True], "kwargs": {}}, {"args": [False]}

    assert record.all_inputs_recorded(recorded(yes, no))
    assert record.all_inputs_recorded(recorded({"args": []}))
    assert not record.all_inputs_recorded(recorded(yes))
    assert not record.all_inputs_recorded(recorded({"args": [1]}, {"args": [0]}))


def test_hidden_inputs_fail_when_not_enough_new_ones_exist():
    record = load_module("record_adapter_short", ROOT / "src/adapter/python/record.py")
    with pytest.raises(ValueError, match="only 1 of 20 new hidden inputs"):
        record.hidden_inputs(recorded({"args": [True]}), 20)


def test_hidden_inputs_never_repeat_a_recorded_input():
    record = load_module("record_adapter_fresh", ROOT / "src/adapter/python/record.py")
    hidden = record.hidden_inputs(recorded({"args": [True, False]}, {"args": [False, False]}), 2)
    assert sorted(item["args"] for item in hidden) == [[False, True], [True, True]]


def test_hidden_step_passes_and_says_so_when_nothing_new_can_be_asked(tmp_path):
    module = tmp_path / "m.py"
    module.write_text("def f(x):\n    return not x\n", encoding="utf-8")
    unit = tmp_path / "unit.json"
    unit.write_text(json.dumps({"module": str(module), "function": "f"}), encoding="utf-8")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(json.dumps(item) + "\n" for item in recorded({"args": [True]}, {"args": [False]})),
                     encoding="utf-8")

    result = subprocess.run([sys.executable, str(ROOT / "src/adapter/python/hidden.py"), str(unit), str(cases),
                             "20", "unused-worker"], capture_output=True, text=True)

    assert result.returncode == 0
    assert "no new inputs to ask" in result.stdout


def test_seal_catches_a_rewritten_recording(tmp_path, monkeypatch, capsys):
    fingerprint = load_module("fingerprint_adapter_seal", ROOT / "src/adapter/python/fingerprint.py")
    source, cases, metadata, unit = (tmp_path / name for name in ("m.py", "cases.jsonl", "meta.json", "unit.json"))
    source.write_text("def f(x):\n    return x\n", encoding="utf-8")
    cases.write_text("original\n", encoding="utf-8")
    unit.write_text(json.dumps({"module": str(source)}), encoding="utf-8")

    def call(*args):
        monkeypatch.setattr(sys, "argv", ["fingerprint.py", *map(str, args)])
        return fingerprint.main()

    assert call("write", source, cases, metadata) == 0
    seal = capsys.readouterr().out.split("seal: ")[1].split()[0]
    assert call("verify-unit", unit, cases, metadata, seal) == 0

    # A cheater changes an answer and writes matching fingerprints again.
    cases.write_text("forged\n", encoding="utf-8")
    assert call("write", source, cases, metadata) == 0
    assert call("verify-unit", unit, cases, metadata) == 0
    assert call("verify-unit", unit, cases, metadata, seal) == 1
    assert "seal does not match" in capsys.readouterr().err


def test_selftest_counts_a_trap_only_when_it_fails_for_the_right_reason():
    selftest = load_module("selftest_adapter", ROOT / "src/adapter/python/selftest.py")
    assert selftest.verdict(None, 0, "gate passed: twice")
    assert selftest.verdict("cheat detection", 1, "gate failed: cheat detection, line 3")
    assert not selftest.verdict("cheat detection", 0, "gate passed: twice")
    assert not selftest.verdict("cheat detection", 1, "gate failed: format (exit 1)")
    assert not selftest.verdict(None, 1, "gate failed: iyi tests (exit 1)")


def test_hidden_inputs_do_not_invent_element_types():
    record = load_module("record_adapter_elements", ROOT / "src/adapter/python/record.py")
    assert record.perturb([]) is None
    assert record.perturb({}) is None
    assert record.perturb([None]) is None
    hidden = record.hidden_inputs(recorded({"args": [[]]}, {"args": [[1.5, 2.5]]}), 20)
    assert all(isinstance(item, float) for entry in hidden for item in entry["args"][0])


def test_analyze_allows_module_data_that_no_function_changes(tmp_path, capsys):
    analyzer = load_module("analyze_adapter", ROOT / "src/adapter/python/analyze.py")
    module = tmp_path / "m.py"
    module.write_text(
        "import re, random\n"
        "NAMES = ['B', 'K']\nSIZES = list(zip((1, 1024), NAMES))\nSUFFIX = {'1': 'st'}\n"
        "PATTERN = re.compile('a+')\nCOUNT = 0\nSEEN = []\nTABLE = {}\nRNG = random.Random()\n"
        "def read(a):\n    return SIZES[0], SUFFIX.get(a), PATTERN.sub('', a)\n"
        "def bump():\n    global COUNT\n    COUNT += 1\n"
        "def keep(a):\n    SEEN.append(a)\n"
        "def store(a):\n    TABLE[a] = 1\n"
        "def seen():\n    return SEEN\n"
        "def roll():\n    return RNG.random()\n",
        encoding="utf-8")
    analyzer.analyze(str(module))
    report = dict(line.strip().split(": ", 1) for line in capsys.readouterr().out.splitlines()[1:])
    assert report["read"] == "migratable", report
    for name in ("bump", "keep", "store", "seen", "roll"):
        assert "global state" in report[name], (name, report)


def test_analyze_follows_aliases_and_helpers(tmp_path, capsys):
    analyzer = load_module("analyze_adapter", ROOT / "src/adapter/python/analyze.py")
    module = tmp_path / "m.py"
    module.write_text(
        "TABLE = {}\nLEAKED = []\nGIVEN = []\nNESTED = {'a': []}\nNAMES = ['a']\nLIMIT = 3\nif LIMIT:\n    LATE = []\n"
        "def alias(a):\n    m = TABLE\n    m[a] = 1\n"
        "def leak():\n    return LEAKED\n"
        "def give(f):\n    f(GIVEN)\n"
        "def nested(a):\n    NESTED['a'].append(a)\n"
        "def late():\n    LATE.append(1)\n"
        "def clean(a):\n    return [n for n in NAMES if a in NAMES], len(NAMES), LIMIT\n"
        "def outer(a):\n    return middle(a)\n"
        "def middle(a):\n    return alias(a)\n"
        "def fine(a):\n    return clean(a)\n",
        encoding="utf-8")
    analyzer.analyze(str(module))
    report = dict(line.strip().split(": ", 1) for line in capsys.readouterr().out.splitlines()[1:])
    for name in ("alias", "leak", "give", "nested", "late", "outer", "middle"):
        assert "global state" in report[name], (name, report)
    assert report["clean"] == report["fine"] == "migratable", report


def test_analyze_reads_tables_built_at_import_time(tmp_path, capsys):
    analyzer = load_module("analyze_adapter", ROOT / "src/adapter/python/analyze.py")
    module = tmp_path / "m.py"
    module.write_text(
        "SYMBOLS = ('B', 'K')\n"
        "BOUNDS = [(1024 ** i, s) for i, s in enumerate(SYMBOLS)]\n"
        "BOUNDS.append((float('inf'), ''))\n"
        "RANGES = list(zip(BOUNDS, BOUNDS[1:]))\n"
        "OBJECTS = [object() for _ in SYMBOLS]\n"
        "def size(n):\n    for (a, b), (c, d) in RANGES:\n        return b\n"
        "def objects():\n    return len(OBJECTS)\n",
        encoding="utf-8")
    analyzer.analyze(str(module))
    report = dict(line.strip().split(": ", 1) for line in capsys.readouterr().out.splitlines()[1:])
    assert report["size"] == "migratable", report
    assert "global state" in report["objects"], report
