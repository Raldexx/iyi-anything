# What we do not check

"Passed" means the two programs answered the same to the inputs that were tried. Nothing more.

- **Untried inputs.** Code that differs on one rare value passes. Read the migrated code too.
- **A hostile author.** `gate` is not a sandbox. Someone with access to your machine can change the
  tool, the recordings or the original.
- **Speed and memory.** Only `bench` measures time, and only for recorded inputs. Memory is not measured.
- **Other side effects.** Network calls, databases, environment changes, files written outside the
  case folder, empty folders and permissions.
- **Files in HTTP mode.** What a server writes is not compared.
- **Concurrency.** Cases and requests run one at a time.
- **Logs in function mode.** What a function prints is not compared.
- **Masked values.** With `--normalize`, the format and value of masked parts are ignored.
- **Most headers.** HTTP mode compares only those listed in the [reference](reference.md).
- **Binary data.** Only UTF-8 text is supported.

## Your data

Everything under `.iyi-anything/` holds inputs and outputs as plain text, including environment
variables and cookies. Check it before you share or commit it.
