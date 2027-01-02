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


MUTATORS = {"add", "append", "clear", "discard", "extend", "insert", "pop", "popitem", "remove", "reverse",
            "setdefault", "sort", "update"}
# Calls whose result is plain data, so reading it later gives the same answer every time.
DATA_CALLS = {"dict", "frozenset", "list", "range", "re.compile", "set", "tuple", "zip"}


def is_data(value):
    return value is not None and all(
        dotted(node.func) in DATA_CALLS for node in ast.walk(value) if isinstance(node, ast.Call))


def changed_names(tree):
    """Names that some function writes to. Writes at import time are only setup."""
    changed = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        for node in ast.walk(fn):
            target = None
            if isinstance(node, ast.Global):
                changed.update(node.names)
            elif isinstance(node, (ast.Subscript, ast.Attribute)) and not isinstance(node.ctx, ast.Load):
                target = node.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in MUTATORS:
                target = node.func.value
            while isinstance(target, (ast.Subscript, ast.Attribute)):
                target = target.value
            if isinstance(target, ast.Name):
                changed.add(target.id)
    return changed


def analyze(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=path)
    module_names, aliases, state_bindings = set(), {}, set()
    changed, not_data = changed_names(tree), set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name)}
            module_names.update(names)
            if not is_data(node.value):
                not_data.update(names)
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
    # Names bound any other way (loops, if blocks) are not collected above, as before.
    module_names = {name for name in module_names if name in changed or name in not_data}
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
                local_names.update(n.id for target in targets for n in ast.walk(target)
                                   if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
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
