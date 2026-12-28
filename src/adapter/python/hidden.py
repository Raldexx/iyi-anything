"""Generate private replay cases from a unit's recorded call shapes."""
import contextlib
import io
import json
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 5:
        print("usage: hidden.py <unit.json> <cases.jsonl> <count> <worker>", file=sys.stderr)
        return 2
    try:
        unit = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        module = unit["module"]
        function = unit["function"]
        count = int(sys.argv[3])
        cases_path, worker = sys.argv[2], sys.argv[4]
        if not Path(module).is_file():
            raise ValueError(f"original module not found: {module}")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"hidden: {error}", file=sys.stderr)
        return 2
    from record import all_inputs_recorded, main as record_main
    from replay import run
    try:
        lines = Path(cases_path).read_text(encoding="utf-8").splitlines()
        if all_inputs_recorded([json.loads(line) for line in lines if line.strip()]):
            print("hidden: every possible input is already recorded, no new inputs to ask")
            return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"hidden: {error}", file=sys.stderr)
        return 2
    sys.argv = ["record.py", module, function, "--hidden", cases_path, str(count)]
    # The cases stay in memory, so the worker has no answer file to read.
    generated = io.StringIO()
    with contextlib.redirect_stdout(generated):
        status = record_main()
    if status != 0:
        return status
    return run(worker, generated.getvalue().splitlines(), private=True)


if __name__ == "__main__":
    raise SystemExit(main())
