"""`http record` and `http replay`: send the same requests to a server and compare the answers."""
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RECORDING = Path(".iyi-anything/http.jsonl")
# Headers that carry behaviour. Others (Date, Server, ETag, ...) differ between servers by design.
HEADERS = ("allow", "cache-control", "content-disposition", "content-type", "location", "set-cookie",
           "www-authenticate")


# Keep the patterns the same as in src/normalize.iyi.
PATTERNS = {
    "uuid": [(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", "<uuid>")],
    "time": [(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:?[0-9]{2})?",
              "<time>"),
             (r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
              r"[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT", "<time>")],
}


def mask(answer, kinds):
    def clean(text):
        for kind in kinds:
            for pattern, word in PATTERNS[kind]:
                text = re.sub(pattern, word, text)
        return text
    if "error" in answer:
        return answer
    headers = {key: [clean(value) for value in values] for key, values in answer["headers"].items()}
    return {"status": answer["status"], "headers": headers, "body": clean(answer["body"])}


class ToolError(Exception):
    pass


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def stop(server):
    if server.poll() is None:
        if os.name == "nt":  # also ends processes the server started
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], capture_output=True)
        else:
            os.killpg(server.pid, signal.SIGKILL)
    server.wait()


def wait_until_listening(server, port, seconds, log):
    end = time.monotonic() + seconds
    while time.monotonic() < end and server.poll() is None:
        for host in ("127.0.0.1", "::1"):
            try:
                socket.create_connection((host, port), timeout=0.2).close()
                return host
            except OSError:
                pass
        time.sleep(0.05)
    said = log.read_text(encoding="utf-8", errors="replace").strip()[-2000:]
    raise ToolError(f"the server did not listen on the port in PORT\n{said}")


def without_port(text, port):
    """The port differs on every run, so addresses that contain it are written with a placeholder."""
    return text.replace(f":{port}", ":__PORT__")


def send(host, port, request, seconds):
    connection = http.client.HTTPConnection(host, port, timeout=seconds)
    try:
        body = request.get("body", "").encode("utf-8")
        connection.request(request.get("method", "GET"), request["path"], body or None, request.get("headers", {}))
        response = connection.getresponse()
        headers = {}
        for key, value in response.getheaders():
            if key.lower() in HEADERS:
                headers.setdefault(key.lower(), []).append(without_port(value, port))
        return {"status": response.status, "headers": headers, "body": without_port(response.read().decode("utf-8"), port)}
    except UnicodeDecodeError:
        raise ToolError(f"{request['name']}: the response is not UTF-8 text")
    except (OSError, http.client.HTTPException) as error:
        return {"error": type(error).__name__}
    finally:
        connection.close()


def run(command, requests, seconds, files=None):
    """Start the server in a fresh folder, send the requests in order, stop it."""
    # Paths of existing files stay valid although the server runs in another folder.
    # A file that --files provides stays relative, so the server gets the copy and not the original.
    command = [os.path.abspath(part) if Path(part).is_file() and not (files and (Path(files) / part).is_file())
               else part for part in command]
    command[0] = shutil.which(command[0]) or command[0]  # finds npm.cmd and the like on Windows
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        work, log, port = Path(folder) / "work", Path(folder) / "server.log", free_port()
        if files:
            shutil.copytree(files, work)  # a fresh copy: the server may change it
        else:
            work.mkdir()
        command = [str(port) if part == "__PORT__" else part for part in command]
        with log.open("wb") as out:
            try:
                server = subprocess.Popen(command, cwd=work, env={**os.environ, "PORT": str(port)},
                                          stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                          start_new_session=os.name != "nt")
            except OSError as error:
                raise ToolError(f"could not start {command[0]}: {error}")
            try:
                host = wait_until_listening(server, port, seconds, log)
                return [send(host, port, request, seconds) for request in requests]
            finally:
                stop(server)


def read_lines(path):
    if not path.is_file():
        raise ToolError(f"{path} not found")
    items = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not items:
        raise ToolError(f"{path} is empty")
    return items


def record(path, command, seconds, kinds, files):
    requests = read_lines(path)
    for request in requests:
        unknown = set(request) - {"name", "method", "path", "headers", "body"}
        if unknown or not request.get("name") or not str(request.get("path", "")).startswith("/"):
            raise ToolError(f"each request needs name and a path starting with /; unknown fields: {sorted(unknown)}")
    first, second = run(command, requests, seconds, files), run(command, requests, seconds, files)
    for request, answer in zip(requests, first):
        if "error" in answer:
            raise ToolError(f"{request['name']}: no response from the original server ({answer['error']})")
    RECORDING.parent.mkdir(exist_ok=True)
    first, second = [mask(a, kinds) for a in first], [mask(b, kinds) for b in second]
    lines = [{"request": r, "expected": a, "unstable": a != b, "normalize": kinds}
             for r, a, b in zip(requests, first, second)]
    RECORDING.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")
    for line in lines:
        if line["unstable"]:
            print(f"unstable: {line['request']['name']} (different answers across two runs)")
    print("note: the recording holds requests and responses as plain text; check it before sharing")
    print(f"{len(lines)} requests recorded, {sum(line['unstable'] for line in lines)} unstable")
    return 0


def difference(expected, actual):
    if "error" in actual:
        return f"no response ({actual['error']})"
    if expected["status"] != actual["status"]:
        return f"status: expected {expected['status']}, got {actual['status']}"
    for key in HEADERS:
        want, got = expected["headers"].get(key), actual["headers"].get(key)
        if want != got:
            return f"header {key}: expected {want}, got {got}"
    if expected["body"] != actual["body"]:
        return f"body\n    expected: {expected['body']!r}\n    actual:   {actual['body']!r}"
    return None


def replay(command, seconds, files):
    lines = read_lines(RECORDING)
    answers = run(command, [line["request"] for line in lines], seconds, files)
    compared = passed = 0
    for line, answer in zip(lines, answers):
        if line["unstable"]:
            continue
        compared += 1
        found = difference(line["expected"], mask(answer, line.get("normalize", [])))
        if found:
            print(f"FAIL {line['request']['name']}: {found}")
        else:
            passed += 1
    if compared == 0:
        raise ToolError("every request is unstable, nothing was compared")
    print(f"{passed}/{compared} passed, {len(lines) - compared} unstable (not compared)")
    return 0 if passed == compared == len(lines) else 1  # unchecked is not passed


def main(argv):
    usage = ("usage: http record <requests.jsonl> [--files folder] [--timeout seconds] -- <server>  |  "
             "http replay [--files folder] [--timeout seconds] -- <server>")
    try:
        if "--" not in argv:
            raise ToolError(usage)
        at = argv.index("--")
        args, command = argv[:at], argv[at + 1:]
        seconds = 10.0
        if "--timeout" in args:
            place = args.index("--timeout")
            seconds = int(args[place + 1])
            del args[place:place + 2]
        files = None
        if "--files" in args:
            place = args.index("--files")
            files = args[place + 1]
            if not Path(files).is_dir():
                raise ToolError(f"--files: no such folder: {files}")
            del args[place:place + 2]
        kinds = []
        if "--normalize" in args:
            place = args.index("--normalize")
            kinds = args[place + 1].split(",")
            if args[:1] != ["record"] or set(kinds) - set(PATTERNS):
                raise ToolError("--normalize takes uuid, time or uuid,time, and only with record")
            del args[place:place + 2]
        if command and args[:1] == ["record"] and len(args) == 2:
            return record(Path(args[1]), command, seconds, kinds, files)
        if command and args == ["replay"]:
            return replay(command, seconds, files)
        raise ToolError(usage)
    except (ToolError, ValueError, IndexError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
