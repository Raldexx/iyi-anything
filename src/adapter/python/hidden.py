"""Generate private replay cases from a unit's recorded call shapes."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def ask_javascript(module, function, inputs):
    """Run the original JavaScript on the hidden inputs. Only inputs touch the disk, never answers."""
    script = Path(__file__).resolve().parents[1] / "js" / "record.mjs"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "inputs.json"
        path.write_text(json.dumps([{"args": entry.get("args", [])} for entry in inputs]), encoding="utf-8")
        result = subprocess.run([os.environ.get("NODE", "node"), str(script), module, function, str(path)],
                                capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode, result.stdout.splitlines()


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
    from record import all_inputs_recorded, hidden_inputs, main as record_main
    from replay import run
    try:
        lines = Path(cases_path).read_text(encoding="utf-8").splitlines()
        if all_inputs_recorded([json.loads(line) for line in lines if line.strip()]):
            print("hidden: every possible input is already recorded, no new inputs to ask")
            return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"hidden: {error}", file=sys.stderr)
        return 2
    if unit.get("language") == "javascript":
        try:
            recorded = [json.loads(line) for line in lines if line.strip()]
            status, answers = ask_javascript(module, function, hidden_inputs(recorded, count))
        except (OSError, ValueError) as error:
            print(f"hidden: {error}", file=sys.stderr)
            return 2
        return status if status != 0 else run(worker, answers, private=True)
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
