"""Record direct calls to one Python function from JSON inputs."""
import base64
import contextlib
import copy
import importlib.util
import io
import json
import types
import sys
from pathlib import Path


def encode(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value if -(2**63) <= value < 2**63 else {"$int": str(value)}
    if isinstance(value, float):
        return {"$float": "NaN" if value != value else ("Infinity" if value > 0 else "-Infinity")} if value != value or abs(value) == float("inf") else value
    if isinstance(value, bytes):
        return {"$bytes": base64.b64encode(value).decode("ascii")}
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: encode(item) for key, item in value.items()}
    raise TypeError(f"unsupported value: {type(value).__name__}")


def decode(value):
    if isinstance(value, list):
        return [decode(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {"$bytes"}:
            return base64.b64decode(value["$bytes"], validate=True)
        if set(value) == {"$int"}:
            return int(value["$int"])
        if set(value) == {"$float"}:
            return {"NaN": float("nan"), "Infinity": float("inf"), "-Infinity": float("-inf")}[value["$float"]]
        return {key: decode(item) for key, item in value.items()}
    return value


def invoke(function, entry):
    args, kwargs = decode(copy.deepcopy(entry.get("args", []))), decode(copy.deepcopy(entry.get("kwargs", {})))
    before_args, before_kwargs = copy.deepcopy(args), copy.deepcopy(kwargs)
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            result = function(*args, **kwargs)
        recorded = {"return": encode(result), "error": None}
    except Exception as error:
        recorded = {"return": None, "error": {"type": type(error).__name__, "message": str(error)}}
    recorded["stdout"] = output.getvalue()
    recorded["modified_args"] = encode(args) if args != before_args else None
    recorded["modified_kwargs"] = encode(kwargs) if kwargs != before_kwargs else None
    return recorded


def main():
    if len(sys.argv) != 4:
        print("usage: record.py <module.py> <function> <inputs-json>", file=sys.stderr)
        return 2
    path, name, raw_inputs = sys.argv[1:]
    try:
        if Path(raw_inputs).is_file():
            raw_inputs = Path(raw_inputs).read_text(encoding="utf-8")
        inputs = json.loads(raw_inputs)
        if not isinstance(inputs, list) or not inputs or not all(isinstance(item, dict) for item in inputs):
            raise ValueError("inputs must be a non-empty JSON array of objects with args and kwargs")
        package_name = "_iyi_anything_original"
        package = types.ModuleType(package_name)
        package.__path__ = [str(Path(path).resolve().parent)]
        sys.modules[package_name] = package
        spec = importlib.util.spec_from_file_location(f"{package_name}.{Path(path).stem}", path)
        if spec is None or spec.loader is None:
            raise ValueError(f"could not load Python file: {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        function = getattr(module, name, None)
        if not callable(function):
            raise ValueError(f"function not found: {name}")
        for index, entry in enumerate(inputs, 1):
            first, second = invoke(function, entry), invoke(function, entry)
            print(json.dumps({"name": f"{name}-{index}", "input": entry, "expected": first,
                              "unstable": first != second}, separators=(",", ":")))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        print(f"record: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
