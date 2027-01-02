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


# Methods that read a list, dict or set and hand back nothing that could change it.
READ_METHODS = {"copy", "count", "get", "index", "items", "join", "keys", "values"}
READ_CALLS = {"all", "any", "dict", "enumerate", "frozenset", "len", "list", "max", "min", "reversed", "set",
              "sorted", "sum", "tuple", "zip"}


def kind_of(value, kinds):
    """'fixed' cannot change, 'flat' is a container of fixed items, None is anything else."""
    if isinstance(value, ast.Constant):
        return "fixed"
    if isinstance(value, ast.Name):
        return kinds.get(value.id)
    if isinstance(value, ast.UnaryOp):
        return kind_of(value.operand, kinds)
    if isinstance(value, ast.BinOp):
        sides = {kind_of(value.left, kinds), kind_of(value.right, kinds)}
        return None if None in sides else "flat" if "flat" in sides else "fixed"
    if isinstance(value, (ast.Tuple, ast.List, ast.Set, ast.Dict)):
        items = value.keys + value.values if isinstance(value, ast.Dict) else value.elts
        if any(kind_of(item, kinds) != "fixed" for item in items):
            return None
        return "fixed" if isinstance(value, ast.Tuple) else "flat"
    if isinstance(value, ast.Subscript):
        kind = kind_of(value.value, kinds)
        return kind if isinstance(value.slice, ast.Slice) or kind is None else "fixed"
    if isinstance(value, ast.ListComp):
        inner = dict(kinds)
        for loop in value.generators:
            if not kind_of(loop.iter, inner):
                return None
            inner.update((n.id, "fixed") for n in ast.walk(loop.target) if isinstance(n, ast.Name))
        return "flat" if kind_of(value.elt, inner) == "fixed" else None
    if isinstance(value, ast.Call):
        name = dotted(value.func)
        if name == "enumerate" and value.args:
            return "flat" if kind_of(value.args[0], kinds) else None
        if name in {"float", "int", "str"}:
            return "fixed" if all(kind_of(arg, kinds) == "fixed" for arg in value.args) else None
        if name == "re.compile":
            return "fixed"
        if name in {"dict", "frozenset", "list", "range", "set", "tuple", "zip"}:
            if all(kind_of(arg, kinds) for arg in value.args + [k.value for k in value.keywords]):
                return "fixed" if name in {"frozenset", "range", "tuple"} else "flat"
    return None


def only_reads(node, parents):
    """True when this use of a flat container cannot change it or pass it on."""
    parent = parents.get(node)
    if isinstance(parent, ast.Subscript) and parent.value is node:
        return isinstance(parent.ctx, ast.Load)
    if isinstance(parent, ast.Attribute):
        call = parents.get(parent)
        return parent.attr in READ_METHODS and isinstance(call, ast.Call) and call.func is parent
    if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)):
        return parent.iter is node
    if isinstance(parent, ast.Call):
        return node in parent.args and dotted(parent.func) in READ_CALLS
    return isinstance(parent, (ast.Compare, ast.BinOp, ast.FormattedValue))


def module_state(tree):
    """Module-level names whose value may differ from one call to the next."""
    kinds, changing = {}, set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            kind = kind_of(node.value, kinds)
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
                        kinds[name.id] = kind
        else:  # bound inside a loop or an if block: the value is not written out
            for name in ast.walk(node):
                if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
                    kinds[name.id] = None
    changing.update(name for name, kind in kinds.items() if kind is None)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Global):
                changing.update(node.names)
            elif isinstance(node, ast.Name) and kinds.get(node.id) == "flat" and not only_reads(node, parents):
                changing.add(node.id)
    return changing


def analyze(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=path)
    module_names, aliases, state_bindings = module_state(tree), {}, set()
    for node in tree.body:
        if isinstance(node, ast.Import):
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
    found = {}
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
        found[qualified_name] = reasons
    # A function that calls another one in this file needs whatever that one needs.
    calls = {name: {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id in found} for name, fn in functions}
    grew = True
    while grew:
        grew = False
        for name, reasons in found.items():
            for other in calls[name]:
                extra = found[other] - reasons - {"class method"}
                reasons.update(extra)
                grew = grew or bool(extra)
    for name, reasons in found.items():
        status = "migratable" if not reasons else "not migratable yet: " + ", ".join(sorted(reasons))
        print(f"  {name}: {status}")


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
