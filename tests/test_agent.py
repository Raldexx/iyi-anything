"""doctor, --json, go and the MCP server, run against the built tool."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = next((p for p in (ROOT / "iyi-anything.exe", ROOT / "iyi-anything") if p.is_file()), None)
pytestmark = pytest.mark.skipif(TOOL is None or shutil.which("iyi") is None, reason="build the tool first")
ENV = {**os.environ, "PYTHON": sys.executable, "PYTHONUTF8": "1"}
PY = "def twice(x: int):\n    return x * 2\n\n\ndef main():\n    for i in range(200000):\n        twice(i)\n\n\nmain()\n"


def tool(folder, *args, env=ENV):
    return subprocess.run([str(TOOL), *args], cwd=folder, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=180)


def test_doctor_reports_a_missing_python(tmp_path):
    good = tool(tmp_path, "doctor")
    assert good.returncode == 0 and "ok       iyi" in good.stdout, good.stdout
    bad = tool(tmp_path, "doctor", env={**ENV, "PYTHON": "no-such-python"})
    assert bad.returncode == 1 and "missing  Python" in bad.stdout and "PYTHON" in bad.stdout


def test_json_wraps_any_command(tmp_path):
    (tmp_path / "m.py").write_text(PY, encoding="utf-8")
    result = tool(tmp_path, "record", "twice", "--module", "m.py", "--inputs", '[{"args":[1]}]', "--json")
    report = json.loads(result.stdout)
    assert report["ok"] and report["exit_code"] == 0 and len(report["seal"]) == 16, report
    failed = tool(tmp_path, "gate", "nothing", "--seal", "0", "--json")
    assert failed.returncode == json.loads(failed.stdout)["exit_code"] != 0


def test_go_hands_over_then_resumes(tmp_path):
    (tmp_path / "m.py").write_text(PY, encoding="utf-8")
    (tmp_path / "smoke_test.iyi").write_text("exit 0\n", encoding="utf-8")
    first = tool(tmp_path, "go", "twice", "--module", "m.py", "--inputs", '[{"args":[1]},{"args":[-4]}]')
    assert first.returncode == 1 and "write the iyi code" in first.stdout, first.stdout + first.stderr
    seal = first.stdout.split("seal: ")[1].split()[0]
    worker = tmp_path / "iyi/twice/twice.iyi"
    worker.write_text(worker.read_text(encoding="utf-8").replace(
        'raise "TODO: migrate twice"',
        "n = args[0].as_i64?\n  Any.new((n || 0_i64) * 2_i64)"), encoding="utf-8")
    subprocess.run(["iyi", "fmt", str(worker)], check=True)
    second = tool(tmp_path, "go", "twice", "--module", "m.py", "--seal", seal)
    assert second.returncode == 0 and "gate passed" in second.stdout, second.stdout + second.stderr
    assert "recorded" not in second.stdout


def test_go_profiles_python_and_picks_a_function(tmp_path):
    (tmp_path / "m.py").write_text(PY, encoding="utf-8")
    result = tool(tmp_path, "go", "--", sys.executable, "m.py")
    assert result.returncode == 0 and "go twice --module m.py" in result.stdout, result.stdout + result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_go_profiles_node(tmp_path):
    (tmp_path / "m.mjs").write_text(
        "export function slow(n) { let t = 0; for (let i = 0; i < n; i++) t += Math.sqrt(i); return t }\n"
        "for (let i = 0; i < 300; i++) slow(200000)\n", encoding="utf-8")
    result = tool(tmp_path, "go", "--", "node", "m.mjs")
    assert result.returncode == 0 and "go slow --module m.mjs" in result.stdout, result.stdout + result.stderr


def test_mcp_server_lists_and_calls_the_tool(tmp_path):
    (tmp_path / "m.py").write_text(PY, encoding="utf-8")
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "iyi_anything", "arguments": {"args": ["analyze", "m.py"], "folder": str(tmp_path)}}},
        {"jsonrpc": "2.0", "id": 4, "method": "nothing"},
    ]
    result = subprocess.run([sys.executable, str(ROOT / "src/mcp_server.py")], env=ENV, capture_output=True,
                            text=True, encoding="utf-8", timeout=60,
                            input="".join(json.dumps(r) + "\n" for r in requests))
    replies = {r["id"]: r for r in map(json.loads, result.stdout.splitlines())}
    assert set(replies) == {1, 2, 3, 4}, result.stderr
    assert replies[2]["result"]["tools"][0]["name"] == "iyi_anything"
    called = replies[3]["result"]
    assert not called["isError"] and "twice: migratable" in called["content"][0]["text"]
    assert replies[4]["error"]["code"] == -32601


def test_mcp_server_survives_requests_that_are_not_objects():
    bad = ['null', '5', '[]', '"text"', '{"id":1,"method":"initialize","params":[1]}',
           '{"id":2,"method":"tools/call","params":{"arguments":[1]}}']
    result = subprocess.run([sys.executable, str(ROOT / "src/mcp_server.py")], capture_output=True, text=True,
                            encoding="utf-8", timeout=60,
                            input="\n".join(bad + ['{"id":3,"method":"ping"}']) + "\n")
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert result.returncode == 0, result.stderr
    assert [r["id"] for r in replies] == [None, None, None, None, 1, 2, 3], replies
    assert [r.get("error", {}).get("code") for r in replies] == [-32600] * 4 + [-32602] * 2 + [None]
