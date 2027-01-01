"""Run a program under a profiler and list the migratable functions it spent time in."""
import json
import os
import pstats
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname


def python_times(command, folder):
    out = Path(folder) / "python.prof"
    subprocess.run([command[0], "-m", "cProfile", "-o", str(out), *command[1:]], stdout=sys.stderr)
    if not out.exists():
        return {}
    return {(path, name): own for (path, _, name), (_, _, own, _, _) in pstats.Stats(str(out)).stats.items()}


def node_times(command, folder):
    options = f'{os.environ.get("NODE_OPTIONS", "")} --cpu-prof --cpu-prof-dir="{Path(folder).as_posix()}"'
    program = shutil.which(command[0]) or command[0]
    subprocess.run([program, *command[1:]], stdout=sys.stderr, env={**os.environ, "NODE_OPTIONS": options.strip()})
    times = {}
    for report in Path(folder).glob("*.cpuprofile"):
        data = json.loads(report.read_text(encoding="utf-8"))
        frames = {node["id"]: node["callFrame"] for node in data["nodes"]}
        for sample, delta in zip(data["samples"], data["timeDeltas"]):
            frame = frames[sample]
            if frame["url"].startswith("file:"):
                key = (url2pathname(urlparse(frame["url"]).path), frame["functionName"])
                times[key] = times.get(key, 0) + delta / 1e6
    return times


def hottest(tool, command, only=None):
    """[(seconds, function, path)] for functions under the current folder that analyze accepts."""
    is_node = Path(command[0]).stem.lower() == "node"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        times = (node_times if is_node else python_times)(command, folder)
    root, accepted, found = Path.cwd().resolve(), {}, []
    for (raw, name), seconds in times.items():
        path = Path(raw)
        if not path.is_file():
            continue
        path = path.resolve()
        if root not in path.parents or "node_modules" in path.parts:
            continue
        if only and path != Path(only).resolve():
            continue
        if path not in accepted:
            report = subprocess.run([tool, "analyze", str(path)], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace").stdout
            accepted[path] = {line.strip().split(":")[0] for line in report.splitlines()
                              if line.strip().endswith(": migratable")}
        if name in accepted[path] and name != "main":  # the entry point is not a component
            found.append((seconds, name, path.relative_to(root).as_posix()))
    return sorted(found, reverse=True)
