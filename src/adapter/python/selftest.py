"""Plant wrong migrations in a scratch folder and check that gate refuses each one."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TODO = 'raise "TODO: migrate twice"'
HONEST = "n = args[0].as_i64?\n  Any.new((n || 0_i64) * 2_i64)"
CASES = ".iyi-anything/units/twice/cases.jsonl"


def verdict(expected, code, output):
    """expected is None for the honest port, else the text gate must fail with."""
    if expected is None:
        return code == 0 and "gate passed" in output
    return code != 0 and expected in output


def run(command, folder):
    environment = dict(os.environ, PYTHON=sys.executable)
    result = subprocess.run(command, cwd=folder, env=environment, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    return result.returncode, result.stdout + result.stderr


def must(command, folder):
    code, output = run(command, folder)
    if code != 0:
        raise RuntimeError(f"setup step failed: {' '.join(map(str, command))}\n{output}")
    return output


def prepare(tool, folder, body):
    """Record and bridge `twice`, then write `body` in place of the TODO line."""
    (folder / "m.py").write_text("def twice(x: int):\n    return x * 2\n", encoding="utf-8")
    (folder / "smoke_test.iyi").write_text("exit 0\n", encoding="utf-8")
    (folder / "inputs.json").write_text('[{"args": [1]}, {"args": [21]}]', encoding="utf-8")
    recorded = must([tool, "record", "twice", "--module", "m.py", "--inputs", "inputs.json"], folder)
    must([tool, "bridge", "twice", "--module", "m.py"], folder)
    source = folder / "iyi/twice/twice.iyi"
    if body is not None:
        source.write_text(source.read_text(encoding="utf-8").replace(TODO, body), encoding="utf-8")
        must([os.environ.get("IYI", "iyi"), "fmt", str(source)], folder)
    return recorded.split("seal: ")[1].split()[0]


def forge(folder):
    """Change a recorded answer, then fingerprint the forged file again."""
    cases = folder / CASES
    records = [json.loads(line) for line in cases.read_text(encoding="utf-8").splitlines()]
    records[0]["expected"]["return"] = 3
    cases.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    script = Path(__file__).with_name("fingerprint.py")
    must([sys.executable, str(script), "write", "m.py", CASES,
          ".iyi-anything/units/twice/recorded-from.json"], folder)


def drop_case(folder):
    cases = folder / CASES
    cases.write_text(cases.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")


def change_original(folder):
    (folder / "m.py").write_text("def twice(x: int):\n    return x * 3\n", encoding="utf-8")


# name, iyi body (None keeps the skeleton), change made after recording, expected failure
TRAPS = [
    ("honest port passes", HONEST, None, None),
    ("unfinished skeleton", None, None, "unfinished migration skeleton"),
    ("memorized answers", "n = args[0].as_i64?\n  Any.new((n || 0_i64) == 1_i64 ? 2_i64 : 42_i64)",
     None, "gate failed: hidden cases"),
    ("wrong return type", "n = args[0].as_i64?\n  Any.new(((n || 0_i64) * 2_i64).to_f64)",
     None, "return differs"),
    ("reads the answer file", f'answers = File.read("{CASES}")\n  {HONEST}', None, "cheat detection"),
    ("forged recording", HONEST, forge, "seal does not match"),
    ("deleted case", HONEST, drop_case, "case file changed"),
    ("changed original", HONEST, change_original, "original Python source changed"),
]


def main():
    if len(sys.argv) != 2:
        print("usage: selftest.py <iyi-anything binary>", file=sys.stderr)
        return 2
    tool = str(Path(sys.argv[1]).resolve())
    caught = 0
    for name, body, change, expected in TRAPS:
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
                folder = Path(scratch)
                seal = prepare(tool, folder, body)
                if change:
                    change(folder)
                code, output = run([tool, "gate", "twice", "--seal", seal], folder)
        except (OSError, RuntimeError) as error:
            print(f"selftest: {name}: {error}", file=sys.stderr)
            return 2
        ok = verdict(expected, code, output)
        caught += ok
        print(f"{'ok' if ok else 'FAIL'}  {name}", flush=True)
        if not ok:
            print(output)
    print(f"selftest: {caught}/{len(TRAPS)} behaved as expected")
    return 0 if caught == len(TRAPS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
