# Troubleshooting

Run `iyi-anything doctor` first.

| You see | Cause and fix |
|---|---|
| `could not run recorder 'python3'` | `PYTHON` is not set. Windows: `$env:PYTHON="C:\path\to\python.exe"` in every new window |
| `cl.exe` or linker errors on Windows | install the Visual C++ build tools |
| `unstable` cases | output changes between runs; see `--normalize` in the [reference](reference.md) |
| `the server did not listen on the port in PORT` | read the port from `PORT`, or write `__PORT__` where your server takes it |
| a server cannot find its files | it starts in a fresh folder; pass `--files <folder>` |
| `gate` fails on "iyi tests" | add at least one `*_test.iyi` file to the project |
| `already enabled` or a changed original | `iyi-anything disable <function>`, then `record` again |
| an iyi build fails with access denied inside a sandboxed agent | run it in a normal terminal |
