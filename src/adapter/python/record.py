"""Record direct calls to one Python function from JSON inputs."""
import base64
import contextlib
import copy
import importlib.util
import inspect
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


def edge_values(annotation):
    import typing
    choices = []
    for kind in typing.get_args(annotation) or (annotation,):
        origin = typing.get_origin(kind) or kind
        if origin is str:
            choices.extend(["", "🙂", "ığİ"])
        elif origin is int:
            choices.extend([0, -1, 2**80])
        elif origin is float:
            choices.extend([0.0, -0.0, float("nan"), float("inf")])
        elif origin is bool:
            choices.extend([False, True])
        elif origin is bytes:
            choices.extend([b"", b"\x00\xff"])
        elif origin is list:
            choices.extend([[], ["🙂", "ığİ"]])
    return choices


def edge_inputs(function):
    try:
        hints = __import__("typing").get_type_hints(function)
    except (NameError, TypeError):
        hints = getattr(function, "__annotations__", {})
    parameters = list(inspect.signature(function).parameters.values())
    baseline = {}
    options = {}
    for parameter in parameters:
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        values = edge_values(hints.get(parameter.name, parameter.annotation))
        if parameter.default is not inspect.Parameter.empty:
            baseline[parameter.name] = parameter.default
        elif values:
            baseline[parameter.name] = values[0]
        else:
            raise ValueError(f"cannot generate inputs for untyped parameter '{parameter.name}'")
        options[parameter.name] = values
    cases = []
    for parameter in parameters:
        if parameter.name not in options:
            continue
        for value in options[parameter.name]:
            kwargs = dict(baseline)
            kwargs[parameter.name] = value
            if parameter.kind == parameter.POSITIONAL_ONLY:
                args = [kwargs.pop(p.name) for p in parameters if p.kind == p.POSITIONAL_ONLY]
                cases.append({"args": args, "kwargs": kwargs})
            else:
                cases.append({"args": [], "kwargs": kwargs})
    return cases


def main():
    if len(sys.argv) < 4:
        print("usage: record.py <module.py> <function> <inputs-json | --edge-cases | --from-tests pytest [args...]>", file=sys.stderr)
        return 2
    path, name, raw_inputs = sys.argv[1:4]
    try:
        edge_mode = raw_inputs == "--edge-cases"
        if raw_inputs == "--from-tests":
            try:
                import pytest
            except ImportError as error:
                raise ValueError("pytest is required for --from-tests") from error

            pytest_args = sys.argv[4:]
            if pytest_args and pytest_args[0] == "pytest":
                pytest_args = pytest_args[1:]
            if not pytest_args:
                pytest_args = ["tests"] if Path("tests").is_dir() else ["test"]
            module_path = str(Path(path).resolve())
            target_name = name
            calls = []

            class Capture:
                def pytest_collection_finish(self, session):
                    originals = []
                    for loaded in list(sys.modules.values()):
                        if loaded is None or not getattr(loaded, "__file__", None):
                            continue
                        try:
                            same_file = str(Path(loaded.__file__).resolve()) == module_path
                        except OSError:
                            same_file = False
                        if not same_file:
                            continue
                        original = getattr(loaded, target_name, None)
                        if not callable(original):
                            continue
                        originals.append(original)

                    wrappers = {}
                    for original in originals:
                        def wrapped(*args, __original=original, **kwargs):
                            try:
                                calls.append({"args": encode(args), "kwargs": encode(kwargs)})
                            except TypeError:
                                return __original(*args, **kwargs)
                            return __original(*args, **kwargs)
                        wrappers[id(original)] = wrapped
                    for loaded in list(sys.modules.values()):
                        if loaded is None or not hasattr(loaded, "__dict__"):
                            continue
                        for key, value in list(vars(loaded).items()):
                            wrapper = wrappers.get(id(value))
                            if wrapper is not None:
                                setattr(loaded, key, wrapper)

            with contextlib.redirect_stdout(sys.stderr):
                test_status = pytest.main(pytest_args, plugins=[Capture()])
            if test_status not in (0, 1):
                raise ValueError(f"pytest returned status {test_status}")
            inputs = calls
        elif not edge_mode:
            if Path(raw_inputs).is_file():
                raw_inputs = Path(raw_inputs).read_text(encoding="utf-8")
            inputs = json.loads(raw_inputs)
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
        if edge_mode:
            inputs = edge_inputs(function)
        if not isinstance(inputs, list) or not inputs or not all(isinstance(item, dict) for item in inputs):
            raise ValueError("no function calls captured; inputs must be a non-empty JSON array")
        for index, entry in enumerate(inputs, 1):
            first, second = invoke(function, entry), invoke(function, entry)
            print(json.dumps({"name": f"{name}-{index}", "input": encode(entry), "expected": first,
                              "unstable": first != second}, separators=(",", ":")))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        print(f"record: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
