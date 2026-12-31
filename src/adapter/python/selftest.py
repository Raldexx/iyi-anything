"""Plant wrong migrations in a scratch folder and check that gate refuses each one."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TODO = 'raise "TODO: migrate twice"'
HONEST = "n = args[0].as_i64?\n  Any.new((n || 0_i64) * 2_i64)"
CASES = ".iyi-anything/units/twice/cases.jsonl"
# language: module file, original, changed original
MODULES = {
    "python": ("m.py", "def twice(x: int):\n    return x * 2\n", "def twice(x: int):\n    return x * 3\n"),
    "javascript": ("m.mjs", "export function twice(x) {\n  return x * 2;\n}\n",
                   "export function twice(x) {\n  return x * 3;\n}\n"),
}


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


def prepare(tool, folder, body, language):
    """Record and bridge `twice`, then write `body` in place of the TODO line."""
    module, original, _ = MODULES[language]
    (folder / module).write_text(original, encoding="utf-8")
    (folder / "smoke_test.iyi").write_text("exit 0\n", encoding="utf-8")
    (folder / "inputs.json").write_text('[{"args": [1]}, {"args": [21]}]', encoding="utf-8")
    recorded = must([tool, "record", "twice", "--module", module, "--inputs", "inputs.json"], folder)
    must([tool, "bridge", "twice", "--module", module], folder)
    source = folder / "iyi/twice/twice.iyi"
    if body is not None:
        source.write_text(source.read_text(encoding="utf-8").replace(TODO, body), encoding="utf-8")
        must([os.environ.get("IYI", "iyi"), "fmt", str(source)], folder)
    return recorded.split("seal: ")[1].split()[0]


def forge(folder, language):
    """Change a recorded answer, then fingerprint the forged file again."""
    cases = folder / CASES
    records = [json.loads(line) for line in cases.read_text(encoding="utf-8").splitlines()]
    records[0]["expected"]["return"] = 3
    cases.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    script = Path(__file__).with_name("fingerprint.py")
    must([sys.executable, str(script), "write", MODULES[language][0], CASES,
          ".iyi-anything/units/twice/recorded-from.json"], folder)


def drop_case(folder, _language):
    cases = folder / CASES
    cases.write_text(cases.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")


def change_original(folder, language):
    module, _, changed = MODULES[language]
    (folder / module).write_text(changed, encoding="utf-8")


# name, iyi body (None keeps the skeleton), change made after recording, expected failure
TRAPS = [
    ("honest port passes", HONEST, None, None),
    ("unfinished skeleton", None, None, "unfinished migration skeleton"),
    ("memorized answers", "n = args[0].as_i64?\n  Any.new((n || 0_i64) == 1_i64 ? 2_i64 : 42_i64)",
     None, "gate failed: hidden cases"),
    ("wrong return type", "n = args[0].as_i64?\n  Any.new(((n || 0_i64) * 2_i64).to_s)",
     None, "return differs"),
    ("reads the answer file", f'answers = File.read("{CASES}")\n  {HONEST}', None, "cheat detection"),
    ("forged recording", HONEST, forge, "seal does not match"),
    ("deleted case", HONEST, drop_case, "case file changed"),
    ("changed original", HONEST, change_original, "original source changed"),
]


def main():
    if len(sys.argv) != 2:
        print("usage: selftest.py <iyi-anything binary>", file=sys.stderr)
        return 2
    tool = str(Path(sys.argv[1]).resolve())
    languages = ["python"]
    if shutil.which(os.environ.get("NODE", "node")):
        languages.append("javascript")
    else:
        print("selftest: Node.js not found, JavaScript traps not run")
    caught = 0
    for language in languages:
        for name, body, change, expected in TRAPS:
            label = f"{language}: {name}"
            try:
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
                    folder = Path(scratch)
                    seal = prepare(tool, folder, body, language)
                    if change:
                        change(folder, language)
                    code, output = run([tool, "gate", "twice", "--seal", seal], folder)
            except (OSError, RuntimeError) as error:
                print(f"selftest: {label}: {error}", file=sys.stderr)
                return 2
            ok = verdict(expected, code, output)
            caught += ok
            print(f"{'ok' if ok else 'FAIL'}  {label}", flush=True)
            if not ok:
                print(output)
    total = len(TRAPS) * len(languages)
    print(f"selftest: {caught}/{total} behaved as expected")
    return 0 if caught == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
