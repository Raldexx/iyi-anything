"""MCP server over stdio: one tool that runs iyi-anything with --json. Needs only Python."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = next((p for p in (ROOT / "iyi-anything.exe", ROOT / "iyi-anything") if p.is_file()), None)
SPEC = {
    "name": "iyi_anything",
    "description": "Migrate a Python or JavaScript function to iyi and check it behaves the same. "
                   f"Read {ROOT / 'skills/iyi-anything/SKILL.md'} before using it.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "args": {"type": "array", "items": {"type": "string"},
                     "description": 'command line arguments, such as ["analyze", "src/m.py"]'},
            "folder": {"type": "string", "description": "absolute path of the project being migrated"},
        },
        "required": ["args", "folder"],
    },
}


class Failure(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def call(params):
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise Failure(-32602, "arguments must be an object")
    args, folder = arguments.get("args"), arguments.get("folder")
    if params.get("name") != SPEC["name"] or not isinstance(args, list) or not isinstance(folder, str):
        raise Failure(-32602, "expected the iyi_anything tool with args and folder")
    if TOOL is None or not Path(folder).is_dir():
        text, failed = ("build iyi-anything first" if TOOL is None else f"no such folder: {folder}"), True
    else:
        # --json goes first so that it is never read as part of a program after "--".
        run = subprocess.run([str(TOOL), "--json", *map(str, args)], cwd=folder, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        text, failed = run.stdout or run.stderr, run.returncode != 0
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def answer(method, params):
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "iyi-anything", "version": "1.0.0-rc1"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [SPEC]}
    if method == "tools/call":
        return call(params)
    raise Failure(-32601, f"unknown method: {method}")


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except ValueError:
            request = None
        if not isinstance(request, dict):
            error = {"code": -32600, "message": "invalid request"}
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": error}), flush=True)
            continue
        if "id" not in request:
            continue  # a notification needs no reply
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            params = request.get("params") or {}
            if not isinstance(params, dict):
                raise Failure(-32602, "params must be an object")
            reply["result"] = answer(request.get("method"), params)
        except Failure as error:
            reply["error"] = {"code": error.code, "message": str(error)}
        print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
