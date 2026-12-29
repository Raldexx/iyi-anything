"""Turn a verified migration on and off by editing the original module reversibly."""
import ast
import hashlib
import json
import sys
from pathlib import Path

BLOCK = """# >>> iyi-anything: {name} is {mode} (remove with: iyi-anything disable {name}) >>>
try:
    import runpy as _iyi_runpy
    {name} = _iyi_runpy.run_path({runtime!r})["switch"]({name}, {wrapper!r}, {mode!r}, {events!r})
except Exception as _iyi_error:
    import sys as _iyi_sys
    print(f"iyi-anything: running the original {name} ({{_iyi_error!r}})", file=_iyi_sys.stderr)
# <<< iyi-anything <<<
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_supported(cases):
    for line in Path(cases).read_text(encoding="utf-8").splitlines():
        expected = json.loads(line)["expected"] if line.strip() else {}
        if expected.get("modified_args") is not None or expected.get("modified_kwargs") is not None:
            raise ValueError("the function changes its arguments; the wrapper cannot copy that back yet")


def enable(module, name, wrapper, state, mode):
    module, state = Path(module).resolve(), Path(state).resolve()
    if (state / "enabled.json").exists():
        raise ValueError(f"{name} is already enabled; disable it first")
    original = module.read_bytes()
    node = next((node for node in ast.parse(original).body
                 if isinstance(node, ast.FunctionDef) and node.name == name), None)
    if node is None:
        raise ValueError(f"top-level function not found: {name}")
    lines = original.splitlines(keepends=True)
    head, tail = b"".join(lines[:node.end_lineno]), b"".join(lines[node.end_lineno:])
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    if not head.endswith((b"\n", b"\r")):
        head += newline
    block = BLOCK.format(name=name, mode=mode, runtime=str(Path(__file__).resolve().with_name("runtime.py")),
                         wrapper=str(Path(wrapper).resolve()), events=str(state / "events.jsonl"))
    changed = head + block.encode("utf-8").replace(b"\n", newline) + tail
    state.mkdir(parents=True, exist_ok=True)
    (state / "original.bak").write_bytes(original)
    (state / "events.jsonl").unlink(missing_ok=True)
    (state / "enabled.json").write_text(json.dumps(
        {"module": str(module), "mode": mode, "enabled_sha256": digest(changed)}) + "\n", encoding="utf-8")
    module.write_bytes(changed)


def disable(state):
    state = Path(state)
    if not (state / "enabled.json").exists():
        raise ValueError("this function is not enabled")
    saved = json.loads((state / "enabled.json").read_text(encoding="utf-8"))
    module, original = Path(saved["module"]), (state / "original.bak").read_bytes()
    current = module.read_bytes()
    if current != original:
        if digest(current) != saved["enabled_sha256"]:
            raise ValueError(f"{module} was edited after enable; remove the iyi-anything block by hand, "
                             f"the original is in {state / 'original.bak'}")
        module.write_bytes(original)
    (state / "enabled.json").unlink()


def status(state):
    state = Path(state)
    if not (state / "enabled.json").exists():
        return "not enabled"
    mode = json.loads((state / "enabled.json").read_text(encoding="utf-8"))["mode"]
    log = state / "events.jsonl"
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    kinds = [json.loads(line)["kind"] for line in text.splitlines()]
    return f"enabled ({mode}): {kinds.count('fallback')} fallbacks, {kinds.count('difference')} differences"


def main():
    args = sys.argv[1:]
    if len(args) < 2 or args[0] not in ("enable", "disable", "status"):
        print("usage: switch.py enable|disable|status <function> [on|shadow]", file=sys.stderr)
        return 2
    command, name = args[0], args[1]
    unit, state = Path("iyi") / name, Path(".iyi-anything/units") / name
    try:
        if command == "enable":
            mode = args[2] if len(args) > 2 else "on"
            check_supported(state / "cases.jsonl")
            module = json.loads((unit / "unit.json").read_text(encoding="utf-8"))["module"]
            wrapper = unit / f"{name}_wrapper.py"
            if "class WorkerFailed" not in wrapper.read_text(encoding="utf-8"):
                raise ValueError(f"{wrapper} is from an older version; delete iyi/{name} and run bridge again")
            enable(module, name, wrapper, state, mode)
            print(f"{name}: enabled ({mode})")
        elif command == "disable":
            disable(state)
            print(f"{name}: disabled, original file restored")
        else:
            print(f"{name}: {status(state)}")
    except (OSError, SyntaxError, ValueError, KeyError) as error:
        print(f"{command}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
