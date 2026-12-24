# 0.2 risk experiments: results and decisions

iyi 0.22.0.

## 1. Worker process

Python sends one JSON line per call to an iyi program and reads one JSON line back.

| Check | Linux | Windows |
| --- | --- | --- |
| 10,000 echo calls identical | ok | ok |
| Panic reported, worker stays alive | ok | ok |
| Hard crash detected, worker restarted | ok | ok |
| Timeout detected, worker restarted | ok | ok |
| 10,000 calls, total time | 0.18-0.21 s | not recorded |
| Median per call | 16-18 us | not recorded |

**Decision:** use the worker process. It is far slower than a direct Python call for
tiny functions, so batch calls may be needed for hot loops.

## 2. Hard values (same result on Linux and Windows)

| Value | Result |
| --- | --- |
| integer, float, -0.0, null, max int64 | preserved |
| Turkish letters, emoji, zero byte | preserved |
| integer larger than int64 | silently changed to a float |
| float with more digits than a double holds | rounded (normal double precision) |
| NaN, 1e400 | rejected |

**Decision:** the case format stores big integers, NaN and infinities as tagged strings,
for example `{"$int":"123456789012345678901234567890"}`. The adapter must tag them
before the JSON reaches iyi.

Not tested yet: tagged values themselves and raw bytes.

## 3. Windows

Build, process communication and a file path with Turkish letters and emoji work.
