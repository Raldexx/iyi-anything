"""Record direct calls to one Python function from JSON inputs."""
import base64
import contextlib
import copy
import importlib.util
import inspect
import io
import itertools
import json
import math
import types
import sys
import secrets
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


def exact(value):
    """JSON text keeps True, 1, 1.0 and -0.0 apart; Python's == does not."""
    return json.dumps(value, sort_keys=True)


def invoke(function, entry):
    args, kwargs = decode(copy.deepcopy(entry.get("args", []))), decode(copy.deepcopy(entry.get("kwargs", {})))
    before_args, before_kwargs = copy.deepcopy(args), copy.deepcopy(kwargs)
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            result = function(*args, **kwargs)
        failure = None
    except Exception as error:
        result, failure = None, {"type": type(error).__name__, "message": str(error)}
    # Encoded outside the try: an unsupported result is a tool error, not the function's error.
    recorded = {"return": encode(result), "error": failure}
    recorded["stdout"] = output.getvalue()
    recorded["modified_args"] = encode(args) if exact(encode(args)) != exact(encode(before_args)) else None
    recorded["modified_kwargs"] = encode(kwargs) if exact(encode(kwargs)) != exact(encode(before_kwargs)) else None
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


def perturb(value):
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + secrets.choice((-1, 1)) * (secrets.randbelow(2001) + 1)
    if isinstance(value, float):
        return secrets.SystemRandom().uniform(-1000000.0, 1000000.0) if not math.isfinite(value) else value + secrets.choice((-1, 1)) * secrets.SystemRandom().uniform(0.01, 10.0)
    if isinstance(value, str):
        return value + "_iyi_hidden_" + secrets.token_hex(4)
    if isinstance(value, bytes):
        return value + secrets.token_bytes(2)
    if isinstance(value, list):
        # An empty or all-None container says nothing about its element type, so it is not varied.
        for index in secrets.SystemRandom().sample(range(len(value)), len(value)):
            changed = perturb(value[index])
            if changed is not None:
                return value[:index] + [changed] + value[index + 1:]
        return None
    if isinstance(value, dict):
        for key in secrets.SystemRandom().sample(list(value), len(value)):
            changed = perturb(value[key])
            if changed is not None:
                return {**value, key: changed}
        return None
    return None


def identity(entry):
    call = {"args": entry.get("args", []), "kwargs": entry.get("kwargs", {})}
    return json.dumps(encode(call), sort_keys=True, separators=(",", ":"))


def recorded_inputs(recorded_cases):
    bases = [case.get("input") for case in recorded_cases if isinstance(case, dict)]
    # JavaScript inputs stay in JSON form: decoding would lose tags such as $int and $undefined.
    raw = bool(recorded_cases) and recorded_cases[0].get("numbers") == "double"
    bases = [copy.deepcopy(item) if raw else decode(copy.deepcopy(item)) for item in bases if isinstance(item, dict)]
    if not bases:
        raise ValueError("recording has no usable inputs for hidden cases")
    return bases


def all_inputs_recorded(recorded_cases):
    """True when every argument is a bool and each combination is already recorded."""
    bases = recorded_inputs(recorded_cases)
    seen = {identity(base) for base in bases}
    for base in bases:
        args, kwargs = base.get("args", []), base.get("kwargs", {})
        if not all(isinstance(value, bool) for value in [*args, *kwargs.values()]):
            return False
        # Lazy, so a function with many flags stops at the first missing combination.
        for values in itertools.product((False, True), repeat=len(args) + len(kwargs)):
            call = {"args": list(values[:len(args)]), "kwargs": dict(zip(kwargs, values[len(args):]))}
            if identity(call) not in seen:
                return False
    return True


def perturb_tagged(value):
    """Vary a value in its JSON form, so JavaScript tags such as $int and $undefined survive."""
    if isinstance(value, dict) and len(value) == 1 and next(iter(value)).startswith("$"):
        return {"$int": str(perturb(int(value["$int"])))} if "$int" in value else None
    if isinstance(value, (list, dict)):
        keys = range(len(value)) if isinstance(value, list) else list(value)
        for key in secrets.SystemRandom().sample(keys, len(value)):
            changed = perturb_tagged(value[key])
            if changed is not None:
                copied = value.copy()
                copied[key] = changed
                return copied
        return None
    return perturb(value)


def hidden_inputs(recorded_cases, count):
    bases = recorded_inputs(recorded_cases)
    vary = perturb_tagged if recorded_cases[0].get("numbers") == "double" else perturb
    generated, seen = [], {identity(base) for base in bases}
    for _ in range(count * 20):
        base = copy.deepcopy(secrets.choice(bases))
        slots = [("args", index) for index in range(len(base.get("args", [])))]
        slots += [("kwargs", key) for key in base.get("kwargs", {})]
        secrets.SystemRandom().shuffle(slots)
        for group, key in slots:
            values = base[group]
            changed = vary(values[key])
            if changed is None:
                continue
            values[key] = changed
            break
        else:
            continue
        key = identity(base)
        if key not in seen:
            seen.add(key)
            generated.append(base)
        if len(generated) == count:
            break
    if len(generated) < count:
        raise ValueError(f"only {len(generated)} of {count} new hidden inputs could be generated; record more inputs")
    return generated


def main():
    if len(sys.argv) < 4:
        print("usage: record.py <module.py> <function> <inputs-json | --edge-cases | --from-tests pytest [args...]>", file=sys.stderr)
        return 2
    path, name, raw_inputs = sys.argv[1:4]
    try:
        edge_mode = raw_inputs == "--edge-cases"
        hidden_mode = raw_inputs == "--hidden"
        hidden_bases = []
        hidden_count = 0
        if hidden_mode:
            if len(sys.argv) != 6:
                raise ValueError("--hidden requires a recording path and case count")
            hidden_count = int(sys.argv[5])
            if not 1 <= hidden_count <= 100:
                raise ValueError("hidden case count must be between 1 and 100")
            hidden_bases = [json.loads(line) for line in Path(sys.argv[4]).read_text(encoding="utf-8").splitlines() if line.strip()]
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
        elif not edge_mode and not hidden_mode:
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
        elif hidden_mode:
            inputs = hidden_inputs(hidden_bases, hidden_count)
        if not isinstance(inputs, list) or not inputs or not all(isinstance(item, dict) for item in inputs):
            raise ValueError("no function calls captured; inputs must be a non-empty JSON array")
        for index, entry in enumerate(inputs, 1):
            first, second = invoke(function, entry), invoke(function, entry)
            print(json.dumps({"name": f"{name}-{index}", "input": encode(entry), "expected": first,
                              "unstable": exact(first) != exact(second)}, separators=(",", ":")))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
        print(f"record: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
