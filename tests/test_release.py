"""What 1.0 promises: --help and --version, documented commands, a package that runs elsewhere."""
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = next((p for p in (ROOT / "iyi-anything.exe", ROOT / "iyi-anything") if p.is_file()), None)
pytestmark = pytest.mark.skipif(TOOL is None, reason="build the tool first")


def run(*args, tool=TOOL, cwd=None):
    return subprocess.run([str(tool), *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=60)


def test_help_is_not_an_error():
    result = run("--help")
    assert result.returncode == 0 and "Usage:" in result.stdout and "error" not in result.stderr


def test_every_command_in_the_help_is_in_the_reference():
    reference = (ROOT / "docs/reference.md").read_text(encoding="utf-8")
    commands = [line.strip() for line in run("--help").stdout.splitlines() if line.startswith("  iyi-anything ")]
    assert len(commands) > 20
    assert [c for c in commands if c not in reference] == []


def test_the_package_runs_from_another_folder(tmp_path):
    made = subprocess.run([sys.executable, str(ROOT / "scripts/package.py"), str(TOOL), str(tmp_path / "p.zip")],
                          capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    folder = tmp_path / "başka klasör"
    with zipfile.ZipFile(tmp_path / "p.zip") as archive:
        archive.extractall(folder)
        names = archive.namelist()
    assert "LICENSE" in names and "src/go.py" in names and not [n for n in names if "__pycache__" in n]
    tool = folder / TOOL.name
    os.chmod(tool, 0o755)
    result = run("--version", tool=tool, cwd=tmp_path)
    assert "1.0.0-rc1" in result.stdout and "başka klasör" in result.stdout, result.stdout + result.stderr
    (tmp_path / "m.py").write_text("def twice(x: int):\n    return x * 2\n", encoding="utf-8")
    assert "twice: migratable" in run("analyze", "m.py", tool=tool, cwd=tmp_path).stdout
