"""`go`: pick a function, record it, hand it over, and gate it. The files on disk say where to resume."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "adapter" / "python"))
from hotspots import hottest  # noqa: E402

JAVASCRIPT = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")


def step(tool, *args):
    return subprocess.run([tool, *args]).returncode


def pick(tool, module, program):
    found = hottest(tool, program, module)
    if not found:
        print("go: no migratable function showed up in the profile; try: analyze <file>")
        return 1
    print("go: migratable functions, by time spent in the function itself")
    for seconds, name, path in found[:5]:
        print(f"  {seconds:8.3f} s  {name}  ({path})")
    _, name, path = found[0]
    print(f"next: iyi-anything go {name} --module {path}")
    print("Small functions become slower in iyi; check with bench.")
    return 0


def advance(tool, name, module, inputs, seal):
    unit = Path(".iyi-anything/units") / name
    folder = Path("iyi") / name
    source = folder / f"{name}.iyi"
    again = f"iyi-anything go {name} --module {module}"
    if (unit / "enabled.json").exists():
        print(f"go: {name} is already enabled")
        return 0
    if (folder / "unit.json").exists():
        recorded = json.loads((folder / "unit.json").read_text(encoding="utf-8"))["module"]
        if Path(recorded).resolve() != Path(module).resolve():
            print(f"go: {name} was started from {recorded}, not {module}")
            return 2
    if not (unit / "cases.jsonl").exists():
        how = ["--inputs", inputs] if inputs else ["--edge-cases"]
        sys.stdout.flush()
        if step(tool, "record", name, "--module", module, *how):
            print("go: recording failed; give your own inputs with --inputs")
            return 2
    if not source.exists() and step(tool, "bridge", name, "--module", module):
        return 2
    if f'raise "TODO: migrate {name}"' in source.read_text(encoding="utf-8"):
        print(f"go: write the iyi code in {source.as_posix()} (see skills/iyi-anything/SKILL.md), then run:")
        print(f"  {again} --seal <code printed by record>")
        return 1
    sys.stdout.flush()
    if seal:
        code = step(tool, "gate", name, "--seal", seal)
        if code == 0:
            print(f"go: done. Ask the person before: iyi-anything enable {name} --seal <code>")
        return code
    code = step(tool, "build", name) or step(tool, "replay", name, "--worker", f"iyi/{name}/{name}")
    if code == 0:
        print(f"go: replay passed; finish with: {again} --seal <code>")
        return 1
    return code


def main(argv):
    tool, args = argv[0], argv[1:]
    program = []
    if "--" in args:
        at = args.index("--")
        args, program = args[:at], args[at + 1:]
    name = None if not args or args[0].startswith("--") else args.pop(0)
    options = dict(zip(args[::2], args[1::2]))
    if len(args) % 2 or set(options) - {"--module", "--inputs", "--seal"}:
        print("go: unknown option", file=sys.stderr)
        return 2
    module = options.get("--module")
    if name is None and program:
        return pick(tool, module, program)
    if name and module and not program:
        return advance(tool, name, module, options.get("--inputs"), options.get("--seal"))
    print("usage: go [--module <file>] -- <program>  |  go <function> --module <file>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
