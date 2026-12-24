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
| 10,000 calls, total time | 0.18-0.21 s | 1.09 s |
| Median per call | 16-18 us | 102 us |
| 99th percentile per call | not recorded | 205 us |

Windows measurement: 10,000 calls took 1.09 s; median 102 us. A loop of 10,000
direct `str.upper` calls took 0.9 ms. The worker checks for panic, hard crash,
timeout, and recovery after each failure all passed on Windows.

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

Tagged-value JSON round trips on Windows:

| Tagged value | Result |
| --- | --- |
| big integer (`{"$int":"..."}`) | preserved |
| NaN (`{"$float":"NaN"}`) | preserved |
| positive and negative infinity | preserved |
| bytes (`{"$bytes":"AP9h"}`) | preserved |

The byte check covers preservation of the tagged base64 representation through
iyi JSON parsing and serialization. Decoding the payload back to raw bytes is
left to the adapter and has not been tested here.

**Decision:** use tagged JSON objects for big integers, non-finite floats, and
bytes. Adapters must encode/decode these tags at the language boundary.

## 3. Windows

Build, process communication and a file path with Turkish letters and emoji work.
