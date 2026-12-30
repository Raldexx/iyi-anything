import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "src/adapter/js/record.mjs"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def record(tmp_path, file, source, inputs):
    module = tmp_path / file
    module.write_text(source, encoding="utf-8")
    result = subprocess.run(["node", str(RECORD), str(module), "f", json.dumps(inputs)],
                            capture_output=True, text=True, encoding="utf-8")
    cases = [json.loads(line) for line in result.stdout.splitlines()]
    return result, cases


@pytest.mark.parametrize("file, source", [
    ("m.mjs", "export function f(a) { return a * 2 }\n"),
    ("m.cjs", "exports.f = function (a) { return a * 2 }\n"),
    ("m.ts", "export function f(a: number): number { return a * 2 }\n"),
])
def test_records_javascript_and_typescript_modules(tmp_path, file, source):
    result, cases = record(tmp_path, file, source, [{"args": [21]}])
    assert result.returncode == 0, result.stderr
    assert cases[0]["expected"]["return"] == 42 and cases[0]["name"] == "f-1"


def test_keeps_undefined_null_negative_zero_nan_and_bigint_apart(tmp_path):
    source = "export const f = (a) => [a, undefined, null, -0, NaN, 10n]\n"
    result, cases = record(tmp_path, "m.mjs", source, [{"args": [{"$undefined": True}]}])
    values = cases[0]["expected"]["return"]
    assert values[:3] == [{"$undefined": True}, {"$undefined": True}, None]
    assert str(values[3]) == "-0.0" and values[4] == {"$float": "NaN"} and values[5] == {"$int": "10"}


def test_records_async_results_errors_output_and_changed_arguments(tmp_path):
    source = ("export async function f(items) { console.log('çay'); items.push(1);\n"
              "  if (items.length > 1) throw new RangeError('too long'); return items.length }\n")
    result, cases = record(tmp_path, "m.mjs", source, [{"args": [[]]}, {"args": [[5]]}])
    first, second = (case["expected"] for case in cases)
    assert (first["return"], first["stdout"], first["modified_args"]) == (1, "çay\n", [[1]])
    assert second["error"] == {"type": "RangeError", "message": "too long"}
    assert not any(case["unstable"] for case in cases)


def test_unsupported_values_are_a_tool_error(tmp_path):
    result, _ = record(tmp_path, "m.mjs", "export const f = () => new Map()\n", [{"args": []}])
    assert result.returncode == 2 and "unsupported value: Map" in result.stderr


def test_replay_treats_2_and_2_0_as_one_number_only_for_javascript(monkeypatch):
    sys.path.insert(0, str(ROOT / "src/adapter/python"))
    import replay

    answer = '{"return":2.0,"error":null,"modified_args":null,"modified_kwargs":null}'
    monkeypatch.setattr(replay.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "IYI_JSON:" + answer))
    case = {"name": "f-1", "input": {"args": []},
            "expected": {"return": 2, "error": None, "stdout": "", "modified_args": None, "modified_kwargs": None}}
    assert replay.run("worker", [json.dumps(case)]) == 1
    assert replay.run("worker", [json.dumps({**case, "numbers": "double"})]) == 0
    case["expected"]["return"] = -0.0
    assert replay.run("worker", [json.dumps({**case, "numbers": "double"})]) == 1


def load_record():
    sys.path.insert(0, str(ROOT / "src/adapter/python"))
    import record as python_record
    return python_record


def test_javascript_hidden_inputs_keep_their_tags():
    cases = [{"numbers": "double", "input": {"args": [{"$int": "10"}, {"$undefined": True}, {"$float": "NaN"}, 1]}}]
    for entry in load_record().hidden_inputs(cases, 20):
        big, missing, nan, number = entry["args"]
        assert set(big) == {"$int"} and missing == {"$undefined": True} and nan == {"$float": "NaN"}
        assert isinstance(number, int)


def test_hidden_step_asks_the_original_javascript(tmp_path):
    module = tmp_path / "m.mjs"
    module.write_text("export const f = (a) => a * 2\n", encoding="utf-8")
    unit, cases = tmp_path / "unit.json", tmp_path / "cases.jsonl"
    unit.write_text(json.dumps({"module": str(module), "function": "f", "language": "javascript"}), encoding="utf-8")
    result, recorded = record(tmp_path, "m.mjs", module.read_text(encoding="utf-8"), [{"args": [1]}])
    cases.write_text(result.stdout, encoding="utf-8")
    worker = tmp_path / "worker.py"
    worker.write_text("#!" + sys.executable + "\nimport json, sys\n"
                      "for line in sys.stdin:\n"
                      "    value = json.loads(line)['args'][0]\n"
                      "    sys.stderr.write('IYI_JSON:' + json.dumps({'return': value * 2, 'error': None,\n"
                      "        'modified_args': None, 'modified_kwargs': None}) + '\\n')\n", encoding="utf-8")
    worker.chmod(0o755)
    if sys.platform == "win32":
        pytest.skip("a script cannot stand in for the worker executable on Windows")

    done = subprocess.run([sys.executable, str(ROOT / "src/adapter/python/hidden.py"), str(unit), str(cases), "20",
                           str(worker)], capture_output=True, text=True)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "20/20 passed" in done.stdout
