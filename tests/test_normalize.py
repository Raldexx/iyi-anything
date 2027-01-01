"""--normalize masks timestamps and UUIDs, and nothing else."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = next((p for p in (ROOT / "iyi-anything.exe", ROOT / "iyi-anything") if p.is_file()), None)
pytestmark = pytest.mark.skipif(TOOL is None, reason="build the tool first")

PROGRAM = """import sys, uuid, datetime, email.utils
now = datetime.datetime.now(datetime.timezone.utc)
ident = str(uuid.uuid4())
print('id', ident, 'at', now.isoformat(), 'total 5')
print(email.utils.format_datetime(now, usegmt=True), file=sys.stderr)
open(ident + '.log', 'w').write(now.strftime('%Y-%m-%d %H:%M:%SZ') + ' done 2026-01-31 42')
"""


def tool(folder, *args):
    return subprocess.run([str(TOOL), *args], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                          timeout=120, env={**os.environ, "PYTHON": sys.executable})


def record(folder, *options):
    (folder / "p.py").write_text(PROGRAM, encoding="utf-8")
    (folder / "cases.jsonl").write_text('{"name":"a"}\n', encoding="utf-8")
    return tool(folder, "record", "cases.jsonl", *options, "--", sys.executable, "p.py")


def replay(folder, source):
    (folder / "port.py").write_text(source, encoding="utf-8")
    return tool(folder, "replay", "--", sys.executable, "port.py")


def test_without_the_option_the_case_is_unstable(tmp_path):
    assert "1 unstable" in record(tmp_path).stdout


def test_normalized_fields_are_ignored_but_the_rest_is_compared(tmp_path):
    result = record(tmp_path, "--normalize", "uuid,time")
    assert "0 unstable" in result.stdout, result.stdout + result.stderr
    saved = (tmp_path / ".iyi-anything/recorded.jsonl").read_text(encoding="utf-8")
    assert "<uuid>.log" in saved and "<time> done 2026-01-31 42" in saved, saved
    assert replay(tmp_path, PROGRAM).returncode == 0
    for old, new in [("total 5", "total 6"), ("2026-01-31", "2026-02-01"), ("' done ", "' gone ")]:
        assert replay(tmp_path, PROGRAM.replace(old, new)).returncode == 1, new


def test_unknown_name_is_an_error(tmp_path):
    result = record(tmp_path, "--normalize", "dates")
    assert result.returncode == 2 and "uuid" in result.stderr


def test_http_normalize(tmp_path):
    server = """import os, uuid, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = ('{"id":"%s","at":"%sZ","n":1}' % (uuid.uuid4(), datetime.datetime.now().isoformat())).encode()
        self.send_response(200)
        self.send_header('Set-Cookie', 's=' + str(uuid.uuid4()))
        self.end_headers()
        self.wfile.write(body)
HTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()
"""
    (tmp_path / "s.py").write_text(server, encoding="utf-8")
    (tmp_path / "r.jsonl").write_text('{"name":"one","path":"/"}\n', encoding="utf-8")
    result = tool(tmp_path, "http", "record", "r.jsonl", "--normalize", "uuid,time", "--", sys.executable, "s.py")
    assert "0 unstable" in result.stdout, result.stdout + result.stderr
    assert tool(tmp_path, "http", "replay", "--", sys.executable, "s.py").returncode == 0
    (tmp_path / "t.py").write_text(server.replace('"n":1', '"n":2'), encoding="utf-8")
    assert tool(tmp_path, "http", "replay", "--", sys.executable, "t.py").returncode == 1
