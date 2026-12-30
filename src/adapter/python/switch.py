"""Turn a verified migration on and off by editing the original module reversibly."""
import ast
import contextlib
import hashlib
import io
import json
import re
import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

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


def contains_tuple(value):
    if isinstance(value, tuple):
        return True
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return any(map(contains_tuple, items))


def check_tuples(module, name, cases):
    """The wrapper turns tuples into lists, so ask the original on the recorded inputs."""
    from record import decode
    sys.path.insert(0, str(Path(module).parent))
    function = runpy.run_path(str(module))[name]
    for line in Path(cases).read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)["input"] if line.strip() else None
        if entry is None:
            continue
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                result = function(*decode(entry.get("args", [])), **decode(entry.get("kwargs", {})))
        except Exception:
            continue  # raising inputs return nothing
        if contains_tuple(result):
            raise ValueError("the function returns a tuple; the wrapper would turn it into a list")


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
    write_enabled(module, state, original, head + block.encode("utf-8").replace(b"\n", newline) + tail, mode)


def write_enabled(module, state, original, changed, mode):
    state.mkdir(parents=True, exist_ok=True)
    (state / "original.bak").write_bytes(original)
    (state / "events.jsonl").unlink(missing_ok=True)
    (state / "enabled.json").write_text(json.dumps(
        {"module": str(module), "mode": mode, "enabled_sha256": digest(changed)}) + "\n", encoding="utf-8")
    module.write_bytes(changed)


JS_BLOCK = """// >>> iyi-anything: {name} is {mode} (remove with: iyi-anything disable {name}) >>>
try {{
  // @ts-ignore
  const iyi = process.getBuiltinModule("node:module").createRequire({runtime})({runtime});
  // @ts-ignore
  const original = {name};
  // @ts-ignore
  {name} = iyi.switchFunction(original, {options});
  try {{
    // CommonJS modules hand out the value, not the binding.
    // @ts-ignore
    if (module.exports === original) module.exports = {name};
    // @ts-ignore
    else if (module.exports.{name} === original) module.exports.{name} = {name};
  }} catch {{ /* an ES module: the exported binding is already live */ }}
}} catch (error) {{
  // @ts-ignore
  console.error("iyi-anything: running the original {name}: " + error.message);
}}
// <<< iyi-anything <<<
"""


def check_silent(cases):
    for line in Path(cases).read_text(encoding="utf-8").splitlines():
        if line.strip() and json.loads(line)["expected"].get("stdout"):
            raise ValueError("the function prints; an enabled JavaScript function would lose that output")


def enable_javascript(module, name, command, state, mode, timeout=10000):
    module, state = Path(module).resolve(), Path(state).resolve()
    if (state / "enabled.json").exists():
        raise ValueError(f"{name} is already enabled; disable it first")
    original = module.read_bytes()
    declaration = rf"(?m)^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+{name}\s*[(<]"
    if not re.search(declaration.encode(), original.removeprefix(b"\xef\xbb\xbf")):
        raise ValueError(f"{name} must be a top-level function declaration: function {name}(...)")
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    options = {"command": [str(part) for part in command], "events": str(state / "events.jsonl"),
               "mode": mode, "timeout": timeout}
    runtime = Path(__file__).resolve().parents[1] / "js" / "runtime.mjs"
    block = JS_BLOCK.format(name=name, mode=mode, runtime=json.dumps(str(runtime)), options=json.dumps(options))
    head = original if original.endswith((b"\n", b"\r")) else original + newline
    write_enabled(module, state, original, head + block.encode("utf-8").replace(b"\n", newline), mode)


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
            saved = json.loads((unit / "unit.json").read_text(encoding="utf-8"))
            module = saved["module"]
            if saved.get("language") == "javascript":
                check_silent(state / "cases.jsonl")
                worker = (unit / name).resolve()
                if worker.with_name(name + ".exe").is_file():
                    worker = worker.with_name(name + ".exe")
                enable_javascript(module, name, [worker], state, mode)
            else:
                wrapper = unit / f"{name}_wrapper.py"
                if "def _exchange" not in wrapper.read_text(encoding="utf-8"):
                    raise ValueError(f"{wrapper} is from an older version; delete iyi/{name} and run bridge again")
                check_tuples(module, name, state / "cases.jsonl")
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
