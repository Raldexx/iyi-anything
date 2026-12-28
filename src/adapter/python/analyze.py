"""Small, conservative static inventory for iyi-anything's Python adapter."""
import ast
import sys
from pathlib import Path


# os.path helpers that only work on the string and never touch the disk.
PURE_PATH_CALLS = {f"os.path.{name}" for name in (
    "basename", "commonprefix", "dirname", "isabs", "join", "normcase", "normpath", "split", "splitdrive", "splitext")}


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def analyze(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=path)
    module_names, aliases, state_bindings = set(), {}, set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            module_names.update(n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(node, ast.Import):
            for item in node.names:
                aliases[item.asname or item.name.split(".")[0]] = item.name if item.asname else item.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                binding = item.asname or item.name
                imported = f"{node.module or ''}.{item.name}".lstrip(".")
                aliases[binding] = imported
                if (node.module or "").endswith(".globals") or item.name in {"current_app", "request", "session", "g"}:
                    state_bindings.add(binding)
    functions, methods = [], set()

    def collect(body, prefix=""):
        for item in body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append((prefix + item.name, item))
            elif isinstance(item, ast.ClassDef):
                collect(item.body, prefix + item.name + ".")
                methods.update(name for name, _ in functions if name.startswith(prefix + item.name + "."))

    collect(tree.body)
    print(f"Functions in {path}:")
    if not functions:
        print("  (no top-level functions found)")
    for qualified_name, fn in functions:
        reasons, local_names = set(), {a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}
        if fn.args.vararg:
            local_names.add(fn.args.vararg.arg)
        if fn.args.kwarg:
            local_names.add(fn.args.kwarg.arg)
        if qualified_name in methods:
            reasons.add("class method")
        for node in ast.walk(fn):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.For, ast.AsyncFor)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                local_names.update(n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name))
            elif isinstance(node, ast.Global):
                reasons.add("global state")
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in state_bindings:
                reasons.add("global state")
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in module_names and node.id not in local_names:
                reasons.add("global state")
            elif isinstance(node, ast.Call):
                name = dotted(node.func)
                root = name.split(".")[0]
                resolved = aliases.get(root, root) + name[len(root):]
                file_methods = (".open", ".read_text", ".write_text", ".read_bytes", ".write_bytes", ".iterdir", ".mkdir", ".unlink", ".exists")
                if resolved in PURE_PATH_CALLS:
                    continue
                if name == "open" or resolved.startswith(("os.", "pathlib.", "shutil.")) or resolved.endswith(file_methods) or resolved.rsplit(".", 1)[-1] in {"send_file", "send_from_directory"}:
                    reasons.add("file I/O")
                if resolved.startswith(("socket.", "requests.", "urllib.", "httpx.", "http.client.")):
                    reasons.add("network")
                if resolved in ("time.time", "time.time_ns", "time.monotonic", "time.perf_counter") or resolved.endswith((".now", ".today", ".utcnow")):
                    reasons.add("clock")
        status = "migratable" if not reasons else "not migratable yet: " + ", ".join(sorted(reasons))
        print(f"  {qualified_name}: {status}")


def main():
    if len(sys.argv) != 2:
        print("usage: analyze.py <python-file>", file=sys.stderr)
        return 2
    try:
        analyze(sys.argv[1])
    except (OSError, SyntaxError, UnicodeError) as error:
        print(f"analyze: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
