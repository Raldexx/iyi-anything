import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def record(folder, module, *args):
    result = subprocess.run(["node", str(ROOT / "src/adapter/js/record.mjs"), module, "twice", *args],
                            cwd=folder, capture_output=True, text=True, encoding="utf-8", timeout=60)
    return result, [json.loads(line) for line in result.stdout.splitlines()]


def test_inputs_keep_negative_zero(tmp_path):
    (tmp_path / "m.mjs").write_text("export function twice(x) { return x * 2 }\n", encoding="utf-8")
    result, _ = record(tmp_path, "m.mjs", "[{\"args\": [-0.0]}]")
    assert '"args":[-0.0]' in result.stdout, result.stdout


@pytest.mark.parametrize("module, source, load", [
    ("m.mjs", "export function twice(x) { return x * 2 }\n", "import { twice } from './m.mjs'"),
    ("m.ts", "export function twice(x: number): number { return x * 2 }\n", "import { twice } from './m.ts'"),
    ("m.cjs", "'use strict'\nfunction twice(x) { return x * 2 }\nmodule.exports = { twice }\n",
     "const { twice } = require('./m.cjs')"),
])
def test_from_tests_records_the_calls_the_tests_make(tmp_path, module, source, load):
    (tmp_path / module).write_text(source, encoding="utf-8")
    name = "a.test.cjs" if load.startswith("const") else "a.test.mjs"
    header = "const test = require('node:test')" if load.startswith("const") else "import test from 'node:test'"
    (tmp_path / name).write_text(f"{header}\n{load}\ntest('t', () => {{ twice(1); twice(21); twice(1); twice(() => 1) }})\n",
                                 encoding="utf-8")
    result, records = record(tmp_path, module, "--from-tests", "node", "--test")
    assert result.returncode == 0, result.stderr
    assert [r["input"]["args"] for r in records] == [[1], [21]]
    assert [r["expected"]["return"] for r in records] == [2, 42]
    assert "1 call(s) skipped" in result.stderr


def test_from_tests_fails_when_the_function_is_never_called(tmp_path):
    (tmp_path / "m.mjs").write_text("export function twice(x) { return x * 2 }\n", encoding="utf-8")
    (tmp_path / "a.test.mjs").write_text("import test from 'node:test'\ntest('t', () => {})\n", encoding="utf-8")
    result, _ = record(tmp_path, "m.mjs", "--from-tests", "node", "--test")
    assert result.returncode == 2 and "never called" in result.stderr


def test_from_tests_says_when_the_test_command_itself_failed(tmp_path):
    (tmp_path / "m.mjs").write_text("export function twice(x) { return x * 2 }\n", encoding="utf-8")
    result, _ = record(tmp_path, "m.mjs", "--from-tests", "node", "missing.js")
    assert result.returncode == 2 and "exited with status 1" in result.stderr
