"""Generated wrapper for __NAME__; it keeps one compiled iyi worker running."""
import atexit
import base64
import builtins
import json
import math
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

WORKER = str(Path(__file__).resolve().with_name("__NAME__"))
COMMAND = [WORKER]
WORKER_TIMEOUT = 10
MARK = "IYI_JSON:"

_lock = threading.Lock()
_running = None  # (owner pid, process, output lines)


class WorkerFailed(RuntimeError):
    """The worker could not give an answer (crash, timeout, panic), unlike an error of the function."""


class WorkerTimeout(WorkerFailed, TimeoutError):
    pass


class IyiRemoteError(Exception):
    def __init__(self, remote_type, message):
        super().__init__(message)
        self.remote_type = remote_type


def _encode(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value if -(2**63) <= value < 2**63 else {"$int": str(value)}
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return {"$float": "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")}
    if isinstance(value, bytes):
        return {"$bytes": base64.b64encode(value).decode("ascii")}
    if isinstance(value, (list, tuple)):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("dictionary keys must be strings")
        return {key: _encode(item) for key, item in value.items()}
    raise TypeError(f"unsupported value: {type(value).__name__}")


def _decode(value):
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if isinstance(value, dict):
        if set(value) == {"$bytes"}:
            return base64.b64decode(value["$bytes"], validate=True)
        if set(value) == {"$int"}:
            return int(value["$int"])
        if set(value) == {"$float"}:
            return {"NaN": float("nan"), "Infinity": float("inf"), "-Infinity": float("-inf")}[value["$float"]]
        return {key: _decode(item) for key, item in value.items()}
    return value


def _pump(stream, lines):
    for line in stream:
        lines.put(line)
    lines.put(None)


def _start():
    global _running
    try:
        # One pipe for both streams keeps printed text in order with the answer.
        process = subprocess.Popen(COMMAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    except OSError as error:
        raise WorkerFailed(f"could not start the iyi worker: {error}") from error
    lines = queue.Queue()
    threading.Thread(target=_pump, args=(process.stdout, lines), daemon=True).start()
    _running = (os.getpid(), process, lines)


def _stop():
    global _running
    running, _running = _running, None
    if running is None or running[0] != os.getpid():  # a forked child must not stop its parent's worker
        return
    process = running[1]
    try:
        process.stdin.close()
        process.wait(timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        process.kill()
        process.wait()


atexit.register(_stop)


def _exchange(request):
    """Send one request line; return (printed text, answer line)."""
    with _lock:
        if _running is None or _running[0] != os.getpid() or _running[1].poll() is not None:
            _stop()
            _start()
        _, process, lines = _running
        printed, answered = [], False
        try:
            process.stdin.write(request + "\n")
            process.stdin.flush()
            while True:
                line = lines.get(timeout=WORKER_TIMEOUT)
                if line is None:
                    raise WorkerFailed("iyi worker exited: " + "".join(printed)[-500:])
                text, mark, answer = line.partition(MARK)
                if text.startswith("iyi: panic:"):  # a diagnostic, not the function's output
                    sys.stderr.write(text)
                else:
                    printed.append(text)
                if mark:
                    answered = True
                    return "".join(printed), answer
        except queue.Empty as error:
            raise WorkerTimeout(f"iyi worker timed out after {WORKER_TIMEOUT} seconds") from error
        except OSError as error:
            raise WorkerFailed(f"lost the iyi worker: {error}") from error
        finally:
            if not answered:  # never reuse a worker that may still send a late answer
                process.kill()
                _stop()


def __NAME__(*args, **kwargs):
    try:
        request = json.dumps({"args": _encode(args), "kwargs": _encode(kwargs)}, ensure_ascii=True)
    except TypeError as error:
        raise WorkerFailed(str(error)) from error
    printed, answer = _exchange(request)
    if printed:
        sys.stdout.write(printed)
    try:
        response = json.loads(answer)
    except json.JSONDecodeError as error:
        raise WorkerFailed("iyi worker returned invalid protocol JSON") from error
    if not isinstance(response, dict):
        raise WorkerFailed("iyi worker returned a non-object protocol response")
    if response.get("error"):
        remote = response["error"]
        if isinstance(remote, dict):
            remote_type = remote.get("type", "IyiRemoteError")
            message = remote.get("message", "iyi worker failed")
        else:
            remote_type, message = "IyiRemoteError", str(remote)
        if remote_type == "Panicked":
            raise WorkerFailed(f"iyi worker panicked: {message}")
        error_class = getattr(builtins, remote_type, None)
        if isinstance(error_class, type) and issubclass(error_class, Exception):
            try:
                rebuilt = error_class(message)
            except TypeError:  # e.g. UnicodeDecodeError needs five arguments
                rebuilt = None
            if rebuilt is not None:
                raise rebuilt
        raise IyiRemoteError(remote_type, message)
    if "return" not in response:
        raise WorkerFailed("iyi worker protocol response has no return value")
    return _decode(response["return"])
