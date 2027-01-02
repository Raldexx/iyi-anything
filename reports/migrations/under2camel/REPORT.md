# Migration: boltons `under2camel` (Python)

Source: `boltons/strutils.py` (BSD-3-Clause). Tried on Linux, Python 3.12.3, iyi 0.22.0, iyi-anything 1.0.0.

## Result

| Check | Result |
|---|---|
| `gate` | passed: 24/24 recorded, 20/20 hidden |
| `enable --shadow`, small app (20 calls), `status` | 0 fallbacks, 0 differences |
| `bench` | original 0.0009 ms, iyi 0.0556 ms per call (63.4x slower) |

The function is disabled again. It should not be enabled for speed.

## What got in the way

1. The plain `String#capitalize` is not available without `import std/text`, and it changes ASCII
   letters only. `Unicode.capitalize` from `std/unicode` handled every recorded string. The skill
   file does not mention `std/unicode`.
2. The first replay with `Unicode.capitalize` passed 19/24. The 5 failures were wrong types and
   wrong argument counts, which needed the Python error type and message written by hand.

## Wrong types and missing arguments

- `int`, `None`, `list` (recorded): the same `AttributeError` as the original.
- No argument, or two positional arguments (recorded): the same `TypeError`.
- `float`, `bool`, `dict`: handled the same way in the code, not compared.
- Other keyword mistakes: `unsupported input`, so an enabled function runs the original.

## Known difference

A separate comparison of 20,000 random strings found 18 differences. Python 3.12 uses Unicode 15.0
and iyi's `std/unicode` uses Unicode 17.0, so a few characters change case only in iyi, for
example U+1C89 and U+019B. `gate` did not find this.
