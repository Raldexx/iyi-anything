"""record and replay compare the files a program creates, changes and deletes."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = next((p for p in (ROOT / "iyi-anything.exe", ROOT / "iyi-anything") if p.is_file()), None)
pytestmark = pytest.mark.skipif(TOOL is None, reason="build the tool first")

GOOD = """import os
open('out/new.txt' if os.path.isdir('out') else 'new.txt', 'w').write('made ğ')
open('keep.txt', 'a').write('+more')
os.remove('old.txt')
"""
CASE = {"name": "files", "files": {"keep.txt": "a", "old.txt": "b", "same.txt": "c", "out/x.txt": ""}}


def tool(folder, *args):
    return subprocess.run([str(TOOL), *args], cwd=folder, capture_output=True, text=True,
                          encoding="utf-8", timeout=60)


def record(folder):
    (folder / "good.py").write_text(GOOD, encoding="utf-8")
    (folder / "cases.jsonl").write_text(json.dumps(CASE) + "\n", encoding="utf-8")
    result = tool(folder, "record", "cases.jsonl", "--", sys.executable, "-X", "utf8", "good.py")
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads((folder / ".iyi-anything/recorded.jsonl").read_text(encoding="utf-8"))


def replay(folder, source):
    (folder / "port.py").write_text(source, encoding="utf-8")
    return tool(folder, "replay", "--", sys.executable, "-X", "utf8", "port.py")


def test_records_created_changed_and_deleted_files(tmp_path):
    saved = record(tmp_path)
    assert saved["changed"] == {"out/new.txt": "made ğ", "keep.txt": "a+more", "old.txt": None}
    assert replay(tmp_path, GOOD).returncode == 0


@pytest.mark.parametrize("extra, name", [
    ("open('junk.txt', 'w').write('x')", "junk.txt"),
    ("os.remove('same.txt')", "same.txt"),
    ("open('keep.txt', 'a').write('!')", "keep.txt"),
    ("open('old.txt', 'w').write('b')", "old.txt"),
])
def test_replay_reports_a_file_difference(tmp_path, extra, name):
    record(tmp_path)
    result = replay(tmp_path, GOOD + extra + "\n")
    assert result.returncode == 1 and f"file {name}" in result.stdout, result.stdout + result.stderr


def test_old_recordings_still_replay(tmp_path):
    saved = record(tmp_path)
    del saved["changed"]
    (tmp_path / ".iyi-anything/recorded.jsonl").write_text(json.dumps(saved) + "\n", encoding="utf-8")
    assert replay(tmp_path, GOOD).returncode == 0


@pytest.mark.parametrize("name", ["../escape.txt", "/tmp/escape.txt", "C:/escape.txt", "a\\..\\..\\b"])
def test_case_files_must_stay_inside_the_folder(tmp_path, name):
    (tmp_path / "cases.jsonl").write_text(json.dumps({"name": "bad", "files": {name: "x"}}) + "\n")
    result = tool(tmp_path, "record", "cases.jsonl", "--", sys.executable, "-c", "pass")
    assert result.returncode == 2 and "file name" in result.stderr, result.stderr
