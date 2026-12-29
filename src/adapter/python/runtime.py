"""Loaded by an enabled module: route calls to the iyi worker and fall back to the original."""
import copy
import functools
import json
import runpy
import threading
from pathlib import Path


def same(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(map(same, left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same(value, right[key]) for key, value in left.items())
    if isinstance(left, float):
        return repr(left) == repr(right)  # keeps -0.0 apart and lets NaN match NaN
    return left == right


def outcome(function, args, kwargs):
    try:
        return function(*args, **kwargs), None
    except Exception as error:
        return None, error


def switch(original, wrapper_path, mode, events_path):
    wrapper = runpy.run_path(wrapper_path)
    migrated = wrapper[original.__name__]
    failed = wrapper["WorkerFailed"]
    active = threading.local()

    def record(kind, detail):
        try:
            with Path(events_path).open("a", encoding="utf-8") as log:
                log.write(json.dumps({"kind": kind, "detail": detail[:500]}) + "\n")
        except OSError:
            pass  # logging must never break the application

    def run_original(args, kwargs):
        active.original = True
        try:
            return original(*args, **kwargs)
        finally:
            active.original = False

    def shadow(args, kwargs):
        try:
            copies = copy.deepcopy((args, kwargs))
        except Exception:
            return run_original(args, kwargs)
        result, error = outcome(lambda: run_original(args, kwargs), (), {})
        other, other_error = outcome(migrated, *copies)
        if isinstance(other_error, failed):
            record("fallback", repr(other_error))
        elif not (same(result, other) and same(type(error).__name__, type(other_error).__name__)
                  and str(error) == str(other_error)):
            record("difference", f"input={args!r} {kwargs!r} original={error or result!r} iyi={other_error or other!r}")
        if error is not None:
            raise error
        return result

    @functools.wraps(original)
    def call(*args, **kwargs):
        if getattr(active, "original", False):  # recursion inside the original
            return original(*args, **kwargs)
        if mode == "shadow":
            return shadow(args, kwargs)
        try:
            return migrated(*args, **kwargs)
        except failed as error:
            record("fallback", repr(error))
        return run_original(args, kwargs)

    return call
