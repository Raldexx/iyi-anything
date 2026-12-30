"""Generate the first worker and Python call wrapper for a recorded function."""
import json
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 4:
        print("usage: bridge.py <module.py> <function> <output-dir>", file=sys.stderr)
        return 2
    module_path, function_name, output_dir = sys.argv[1:]
    try:
        if not function_name.isidentifier():
            raise ValueError("function name must be a Python identifier")
        source = Path(module_path).read_text(encoding="utf-8")
        import ast
        tree = ast.parse(source, filename=module_path)
        function = next((node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name), None)
        if function is None:
            raise ValueError(f"top-level function not found: {function_name}")
        if isinstance(function, ast.AsyncFunctionDef):
            raise ValueError("async functions are not supported by the first bridge skeleton")
        names = [arg.arg for arg in function.args.posonlyargs + function.args.args + function.args.kwonlyargs]
        out = Path(output_dir)
        targets = [out / f"{function_name}.iyi", out / f"{function_name}_wrapper.py", out / "unit.json"]
        if any(target.exists() for target in targets):
            raise ValueError(f"bridge output already exists under {out}")
        out.mkdir(parents=True, exist_ok=True)
        skeleton = Path(__file__).resolve().parents[2].joinpath("skeleton.iyi.template").read_text(encoding="utf-8")
        (out / f"{function_name}.iyi").write_text(skeleton.replace("__NAME__", function_name), encoding="utf-8")
        template = Path(__file__).with_name("wrapper_template.py").read_text(encoding="utf-8")
        wrapper = template.replace("__NAME__", function_name)
        (out / f"{function_name}_wrapper.py").write_text(wrapper, encoding="utf-8")
        (out / "unit.json").write_text(json.dumps({"function": function_name, "module": str(Path(module_path).resolve()),
                                                       "parameters": names, "wrapper": f"{function_name}_wrapper.py",
                                                       "worker": f"{function_name}.iyi"}, indent=2) + "\n", encoding="utf-8")
        print(f"generated {function_name}.iyi, {function_name}_wrapper.py, and unit.json")
    except (OSError, SyntaxError, ValueError) as error:
        print(f"bridge: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
