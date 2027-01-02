"""http record / http replay against small real servers."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = next((p for p in (ROOT / "iyi-anything.exe", ROOT / "iyi-anything") if p.is_file()), None)
pytestmark = pytest.mark.skipif(TOOL is None, reason="build the tool first")

SERVER = """import os, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
items = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, status, body, kind='text/plain; charset=utf-8', extra=()):
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        for k, v in extra: self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path == '/items': self.send(200, ','.join(items))
        elif self.path == '/id': self.send(200, str(uuid.uuid4()))
        elif self.path == '/old': self.send(302, '', extra=[('Location', '/items')])
        else: self.send(404, 'no')
    def do_POST(self):
        items.append(self.rfile.read(int(self.headers['Content-Length'])).decode())
        self.send(201, self.headers.get('X-Who', ''))
ThreadingHTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()
"""
REQUESTS = [
    {"name": "add", "method": "POST", "path": "/items", "body": "muz ğ", "headers": {"X-Who": "a"}},
    {"name": "list", "path": "/items"},
    {"name": "moved", "path": "/old"},
    {"name": "missing", "path": "/nothing"},
    {"name": "random", "path": "/id"},
]


def tool(folder, *args):
    return subprocess.run([str(TOOL), *args], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                          timeout=120, env={**__import__("os").environ, "PYTHON": sys.executable, "PYTHONUTF8": "1"})


def record(folder):
    (folder / "server.py").write_text(SERVER, encoding="utf-8")
    (folder / "requests.jsonl").write_text("".join(json.dumps(r) + "\n" for r in REQUESTS), encoding="utf-8")
    return tool(folder, "http", "record", "requests.jsonl", "--", sys.executable, "server.py")


def replay(folder, source, *options):
    (folder / "port.py").write_text(source, encoding="utf-8")
    return tool(folder, "http", "replay", *options, "--", sys.executable, "port.py")


def test_record_then_replay_the_same_server(tmp_path):
    first = record(tmp_path)
    assert first.returncode == 0 and "5 requests recorded, 1 unstable" in first.stdout, first.stdout + first.stderr
    second = replay(tmp_path, SERVER)
    assert second.returncode == 1 and "4/4 passed, 1 unstable" in second.stdout, second.stdout + second.stderr


@pytest.mark.parametrize("old, new, part", [
    ("','.join(items)", "';'.join(items) + 'x'", "list: body"),
    ("self.send(404, 'no')", "self.send(400, 'no')", "missing: status"),
    ("('Location', '/items')", "('Location', '/other')", "moved: header location"),
    ("'text/plain; charset=utf-8'", "'text/html'", "add: header content-type"),
])
def test_replay_reports_the_difference(tmp_path, old, new, part):
    record(tmp_path)
    assert old in SERVER
    result = replay(tmp_path, SERVER.replace(old, new))
    assert result.returncode == 1 and part in result.stdout, result.stdout + result.stderr


def test_server_that_never_listens_is_an_error(tmp_path):
    record(tmp_path)
    result = replay(tmp_path, "print('boom'); raise SystemExit(3)\n", "--timeout", "3")
    assert result.returncode == 2 and "boom" in result.stderr, result.stdout + result.stderr


def test_server_that_dies_midway_fails_that_request(tmp_path):
    record(tmp_path)
    result = replay(tmp_path, SERVER.replace("if self.path == '/items':", "if self.path == '/items': os._exit(1)\n        if False:"))
    assert result.returncode == 1 and "list: no response" in result.stdout, result.stdout + result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_a_node_port_of_the_server_passes(tmp_path):
    record(tmp_path)
    (tmp_path / "port.mjs").write_text("""import http from 'node:http';
const items = [];
http.createServer((req, res) => {
  const send = (status, body, extra = {}) => {
    res.writeHead(status, { 'Content-Type': 'text/plain; charset=utf-8', ...extra });
    res.end(body);
  };
  if (req.method === 'POST') {
    const parts = [];
    req.on('data', (d) => parts.push(d));
    req.on('end', () => { items.push(Buffer.concat(parts).toString()); send(201, req.headers['x-who'] ?? ''); });
  } else if (req.url === '/items') send(200, items.join(','));
  else if (req.url === '/old') send(302, '', { Location: '/items' });
  else send(404, 'no');
}).listen(process.env.PORT);
""", encoding="utf-8")
    result = tool(tmp_path, "http", "replay", "--", "node", "port.mjs")
    assert result.returncode == 1 and "4/4 passed, 1 unstable" in result.stdout, result.stdout + result.stderr


# json-server takes the port as an option and writes to its database file.
def test_port_option_and_fresh_starting_files(tmp_path):
    server = """import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        with open('db.txt', 'a') as f: f.write('+')
        self.send_response(200); self.end_headers()
        self.wfile.write(open('db.txt', 'rb').read())
HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
"""
    (tmp_path / "s.py").write_text(server, encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data/db.txt").write_text("a", encoding="utf-8")
    (tmp_path / "r.jsonl").write_text('{"name":"one","path":"/"}\n', encoding="utf-8")
    first = tool(tmp_path, "http", "record", "r.jsonl", "--files", "data", "--", sys.executable, "s.py", "__PORT__")
    assert "1 requests recorded, 0 unstable" in first.stdout, first.stdout + first.stderr
    second = tool(tmp_path, "http", "replay", "--files", "data", "--", sys.executable, "s.py", "__PORT__")
    assert second.returncode == 0, second.stdout + second.stderr
    assert (tmp_path / "data/db.txt").read_text(encoding="utf-8") == "a"


def test_files_folder_wins_over_a_file_of_the_same_name(tmp_path):
    server = """import os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        with open(sys.argv[1], 'a') as f: f.write('+')
        self.send_response(200)
        self.send_header('Location', 'http://%s/x' % self.headers['Host'])
        self.end_headers()
        self.wfile.write(open(sys.argv[1], 'rb').read())
HTTPServer(('127.0.0.1', int(os.environ['PORT'])), H).serve_forever()
"""
    (tmp_path / "s.py").write_text(server, encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data/db.txt").write_text("copy", encoding="utf-8")
    (tmp_path / "db.txt").write_text("original", encoding="utf-8")
    (tmp_path / "r.jsonl").write_text('{"name":"one","path":"/"}\n', encoding="utf-8")
    result = tool(tmp_path, "http", "record", "r.jsonl", "--files", "data", "--", sys.executable, "s.py", "db.txt")
    assert "1 requests recorded, 0 unstable" in result.stdout, result.stdout + result.stderr
    saved = (tmp_path / ".iyi-anything/http.jsonl").read_text(encoding="utf-8")
    assert "copy+" in saved and ":__PORT__/x" in saved, saved
    assert (tmp_path / "db.txt").read_text(encoding="utf-8") == "original"
