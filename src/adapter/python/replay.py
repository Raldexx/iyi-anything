"""Replay recorded Python function inputs against an iyi JSON-lines worker."""
import json
import subprocess
import sys
from pathlib import Path


FIELDS = ("return", "error", "stdout", "modified_args", "modified_kwargs")
PROTOCOL_PREFIX = "IYI_JSON:"
WORKER_TIMEOUT = 10


def main():
    if len(sys.argv) not in (3, 5) or (len(sys.argv) == 5 and sys.argv[3] != "--case"):
        print("usage: replay.py <worker> <cases.jsonl> [--case name]", file=sys.stderr)
        return 2
    worker, cases_path = sys.argv[1:3]
    selected = sys.argv[4] if len(sys.argv) == 5 else None
    path = Path(cases_path)
    if not path.is_file():
        print(f"replay: recording not found: {cases_path}", file=sys.stderr)
        return 2
    return run(worker, path.read_text(encoding="utf-8").splitlines(), selected)


def typed(value):
    # JSON text keeps True, 1, 1.0 and -0.0 apart; Python's == does not.
    return json.dumps(value, sort_keys=True)


def one_number_type(value):
    """JavaScript has one number type: 2.0 is 2, but -0.0 stays itself."""
    if isinstance(value, float) and value.is_integer() and str(value) != "-0.0":
        return int(value)
    if isinstance(value, list):
        return [one_number_type(item) for item in value]
    if isinstance(value, dict):
        return {key: one_number_type(item) for key, item in value.items()}
    return value


def run(worker, lines, selected=None, private=False):
    """Compare a worker with case lines. A private run never prints case names or values."""
    passed = compared = unstable = 0
    differences = {}
    for line in lines:
        if not line.strip():
            continue
        try:
            case = json.loads(line)
            if selected is not None and case.get("name") != selected:
                continue
            if case.get("unstable"):
                unstable += 1
                print(f"{case.get('name', '?')}: unstable (not compared)")
                continue
            request = json.dumps(case["input"], ensure_ascii=True) + "\n"
            try:
                result = subprocess.run([worker], input=request, capture_output=True, text=True,
                                        encoding="utf-8", errors="replace", check=False,
                                        timeout=WORKER_TIMEOUT)
            except subprocess.TimeoutExpired:
                key = ("worker timeout", f"under {WORKER_TIMEOUT} seconds", "timed out")
                differences.setdefault(key, []).append(case.get("name", "?"))
                compared += 1
                continue
            if result.returncode:
                key = ("worker exit", str(result.returncode), result.stderr.strip())
                differences.setdefault(key, []).append(case.get("name", "?"))
                compared += 1
                continue
            protocol = [line[len(PROTOCOL_PREFIX):] for line in result.stderr.splitlines()
                        if line.startswith(PROTOCOL_PREFIX)]
            if not protocol:
                raise ValueError("worker returned no protocol response")
            actual = json.loads(protocol[-1])
            actual["stdout"] = result.stdout
            expected = case["expected"]
            if case.get("numbers") == "double":
                expected, actual = one_number_type(expected), one_number_type(actual)
            problem = next((field for field in FIELDS if typed(expected.get(field)) != typed(actual.get(field))), None)
            compared += 1
            if problem is None:
                passed += 1
            else:
                key = (problem, repr(expected.get(problem)), repr(actual.get(problem)))
                differences.setdefault(key, []).append(case.get("name", "?"))
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"replay: invalid case or worker response: {error}", file=sys.stderr)
            return 2
    if selected is not None and compared + unstable == 0:
        print(f"replay: case not found: {selected}", file=sys.stderr)
        return 2
    if private:
        counts = {}
        for (field, _, _), names in differences.items():
            counts[field] = counts.get(field, 0) + len(names)
        for field, count in counts.items():
            print(f"{field} differs in {count} hidden case(s)")
        differences = {}
    for (field, expected_value, actual_value), names in differences.items():
        cases = ", ".join(names)
        print(f"{field} differs in {len(names)} case(s) [{cases}]; expected {expected_value}, got {actual_value}")
    print(f"{passed}/{compared} passed, {unstable} unstable (not compared)")
    return 0 if compared > 0 and passed == compared and unstable == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
