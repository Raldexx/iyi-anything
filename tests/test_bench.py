import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("bench_under_test", ROOT / "src/adapter/python/bench.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("original, migrated, words", [
    (0.000001, 0.010, "iyi is 10000.0x SLOWER"),
    (0.010, 0.005, "iyi is 2.0x faster"),
    (0.010, 0.010, "about the same"),
])
def test_the_verdict_says_plainly_which_side_is_slower(original, migrated, words):
    assert words in load().verdict(original, migrated)


def test_timing_counts_calls_that_raise_the_functions_own_error(capsys):
    def noisy(x):
        print("noise")
        raise ValueError(x)

    assert load().measure(noisy, [([1], {})], rounds=3, fatal=()) > 0
    assert "noise" not in capsys.readouterr().out


def test_timing_stops_when_the_worker_fails():
    class WorkerFailed(RuntimeError):
        pass

    def broken():
        raise WorkerFailed("boom")

    with pytest.raises(WorkerFailed):
        load().measure(broken, [([], {})], rounds=3, fatal=(WorkerFailed,))
