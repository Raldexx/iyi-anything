# iyi-anything 1.0.0-rc1

Answers the question: "Does it behave the same as before?" when porting a command-line program to iyi.

Written with iyi 0.22.0. See the complete plan in [ROADMAP.md](ROADMAP.md).

Tests passed on both Linux and Windows.

Agents: follow [skills/iyi-anything/SKILL.md](skills/iyi-anything/SKILL.md) to migrate a function.

Documentation: [installation](docs/install.md), [first migration](docs/first-migration.md),
[reference](docs/reference.md), [troubleshooting](docs/troubleshooting.md),
[what we do not check](docs/what-we-do-not-check.md). License: [Apache-2.0](LICENSE).

## Helpers for people and agents

```bash
iyi-anything doctor                                  # what is missing
iyi-anything go -- python app.py                     # profile, then suggest a function
iyi-anything go NAME --module src/m.py               # next step; run again to resume
iyi-anything replay NAME --worker iyi/NAME/NAME --json
```

`go` profiles Python and Node programs. Very short functions may not show up in a Node profile.
`--json` works on every command and gives `command`, `ok`, `exit_code`, `output`, `errors` and,
after `record`, `seal`. The output lines themselves are not broken into fields.

MCP: run `src/mcp_server.py` with Python (build the tool first). It offers one tool that takes the
command line and the project folder. Like the command line, it can run your programs.

```json
{"mcpServers": {"iyi-anything": {"command": "python", "args": ["C:/path/to/iyi-anything/src/mcp_server.py"]}}}
```

## Values that change every run

A case whose output changes between two runs is unstable and is not compared. If the changing part
is a UUID or a timestamp, mask it and keep comparing the rest:

```bash
iyi-anything record cases.jsonl --normalize uuid,time -- python original.py
iyi-anything http record requests.jsonl --normalize uuid,time -- python server.py
```

`time` matches `2027-01-01T10:20:30.5Z` style and HTTP date style values, not a date alone and not
epoch numbers. Replay applies the same masks, so a port that writes a different time *format* among
those styles also passes.

## Web servers

Write one request per line. Only `name` and `path` are required:

```json
{"name":"add","method":"POST","path":"/items","headers":{"Content-Type":"application/json"},"body":"{\"id\":1}"}
{"name":"list","path":"/items"}
```

```bash
iyi-anything http record requests.jsonl -- python server.py
iyi-anything http replay -- node server.mjs
```

The server must listen on the port in the `PORT` environment variable, or take it as an argument:
write `__PORT__` where the number goes. It starts in an empty folder, or in a fresh copy of the folder
given with `--files` (pass it to `record` and `replay`), gets the requests in order, and is then stopped.
Name data files relative to that folder. Without `--files`, a file named on the command line is the real
one, and the server can change it. `record` runs it twice and does not compare answers
that change between the runs. Status, body (UTF-8 text) and these headers are compared: `Allow`,
`Cache-Control`, `Content-Disposition`, `Content-Type`, `Location`, `Set-Cookie`, `WWW-Authenticate`.
Files the server writes are not compared.

## Installation

```bash
git clone https://github.com/Raldexx/iyi-anything
cd iyi-anything
```

## Build and Test

```bash
iyi build iyi-anything.iyi -o iyi-anything
iyi test
```

Tests require `python3`. On Windows, the executable is usually named `python`:

```cmd
set PYTHON=python
```

PowerShell:

```powershell
$env:PYTHON="python"
iyi test
```

## Try It (in the examples directory)

```bash
cd examples
iyi build upper.iyi -o upper_iyi
../iyi-anything record cases.jsonl -- python3 upper.py
../iyi-anything replay -- ./upper_iyi
```

Expected result: `2/3 passed`.

The example involving Turkish characters remains failing because `upcase` in iyi 0.22.0 only converts ASCII letters.

## Example Format (cases.jsonl, one example per line)

```json
{"name":"example","args":["a"],"stdin":"text","env":{"X":"1"}}
```

Only `name` is required. `files` puts text files in the case folder before the program starts:

```json
{"name":"cleanup","files":{"old.log":"x","data/in.txt":"a,b"}}
```

`record` saves every file the program creates, changes or deletes there, and `replay` compares them.
Recordings made before this have no file list, so record again to compare files.

## Function recording (Python)

List functions in a Python module:

```bash
iyi-anything analyze src/example.py
```

Record calls from a JSON file. Each item has `args` and optional `kwargs`:

```bash
iyi-anything record normalize --module src/example.py --inputs inputs.json
```

Generate inputs for annotated parameters with `--edge-cases`:

```bash
iyi-anything record normalize --module src/example.py --edge-cases
```

The module is loaded directly. The function runs twice per input; differing results are marked
unstable. Return values, exceptions, stdout, and changed arguments are saved under
`.iyi-anything/units/<function>/cases.jsonl`. Large integers, non-finite floats, and bytes use
tagged JSON objects. `pytest` is required for `--from-tests`:

```bash
iyi-anything record normalize --module src/example.py --from-tests -- pytest tests/test_example.py
```

Generate the first iyi worker skeleton and a Python wrapper:

```bash
iyi-anything bridge normalize --module src/example.py
iyi-anything build normalize
```

The generated iyi function is a TODO stub. Implement it before using the wrapper in an application.
To preserve a Python exception, return an error marker from `migrated`, for example
`Any.new({"$error" => Any.new({"type" => Any.new("ValueError"), "message" => Any.new("bad input")})})`.
The wrapper recreates built-in Python exception types; other names become `IyiRemoteError`.
After building the worker, replay the saved function cases against it:

```bash
iyi-anything replay normalize --worker iyi/normalize/normalize
```

Rerun one recorded case by its generated name, such as `normalize-2`:

```bash
iyi-anything replay normalize --worker iyi/normalize/normalize --case normalize-2
```

Run the current completion checks for a migrated function:

```bash
iyi-anything gate normalize --seal <code>
```

`iyi-anything selftest` plants wrong migrations in a temporary folder and checks that the gate refuses
each one for the right reason.

`enable` runs the gate and, only if it passes, adds a small marked block after the function in the
original module. With `--shadow` both versions run, you get the original result and differences are
logged. Without it the iyi worker answers, and if the worker crashes or times out the original runs
and the fallback is counted. `status` shows the counts. `disable` restores the file byte for byte.
Run `disable` before `record` or `gate`, because an enabled file counts as changed source.

Limits: paths in the block are absolute, so it works on this machine only. Shadow mode runs both
versions one after the other, which is slower. A call that passes arguments differently from every recorded one (by name instead of position)
is not tested by the gate, so record those forms too. Functions that change their arguments or return tuples on a recorded input are refused.

## JavaScript and TypeScript

`record`, `bridge`, `build`, `replay` and `gate` accept `.js`, `.mjs`, `.cjs` and `.ts` modules (set `NODE`
if `node` is not on PATH; TypeScript needs Node 23.6 or newer). Exported functions only, `--inputs`
only. `async` results are awaited. `undefined` is passed to the worker as `{"$undefined": true}`,
BigInt as `{"$int": "..."}`, and `2` and `2.0` are the same number. `bench`, `analyze` and `--edge-cases` work too. The last two need a parser: run `npm install` once
in the iyi-anything folder. `--edge-cases` reads TypeScript parameter types (number, string, boolean,
bigint, null, undefined, their unions and arrays); untyped parameters need `--inputs`.
`--from-tests` records the calls made while your tests run under `node` (Node 22.15 or newer):

```bash
iyi-anything record format --module index.js --from-tests -- node --test
iyi-anything record format --module index.js --from-tests -- node node_modules/mocha/bin/mocha test/
```

It sees top-level function declarations only. Runners that load modules through their own
transformer (Jest, Vitest) are not supported. `selftest` also runs its traps on JavaScript
when Node is installed.

`enable` works for top-level function declarations (`function name(...)`, not `const name = ...`).
Callers do not change: a helper thread waits for the worker, so a synchronous function stays
synchronous (the event loop is blocked for the length of one call). The block is added at the end of
the module, so a reference taken earlier inside that module keeps the original. Functions that print
are refused. After three failures in a row the worker is not tried again for 30 seconds.

`bench` times the original and the iyi worker on the recorded inputs and says which is slower. The
wrapper keeps one worker running and reuses it; talking to it still costs time, so very small
functions stay slower than plain Python. On Windows, stop the application before rebuilding the
worker, because a running `.exe` cannot be replaced.

`record` prints a seal. Keep it outside the project and do not give it to the agent that writes the
code: a recording that was edited and fingerprinted again no longer matches it.

The gate verifies that the original Python source and recorded cases have not changed, checks
the Iyi source, runs `iyi vet`, `iyi fmt --check`, and the project Iyi tests, then builds the
worker and replays both the recorded cases and 20 fresh randomized variations. The variations
are kept in memory only, and their report shows which field differs and how often, never the
values. If every argument is a `True`/`False` flag and all combinations are already recorded, the
gate says so and passes this step. Otherwise it fails unless 20 new inputs can be generated.
Before compiling, the
gate also rejects source that names `File`, `Dir`, `require`, `lib` or macros, or imports anything
but pure std modules. This is a text check, not a sandbox, so such a word inside a string is rejected
too. The project needs at least one `*_test.iyi` file, or the test step fails.

A passed gate means the two versions agreed on the inputs that were tried. It is not a proof: code that
differs on one untried value passes, so read the migrated code as well.

Replay groups cases with the same mismatch so repeated differences show one report.

Records are saved to `.iyi-anything/recorded.jsonl`. Environment variables and outputs are stored in plain text, so do not include sensitive information.

## Exit Codes

- `0` – All tests passed.
- `1` – Differences detected or an inconclusive test.
- `2` – Tool error.

## Limitations

- stdout, stderr, exit codes and files inside the case folder are compared. Files written elsewhere,
  empty folders and permissions are not. Files must be UTF-8.
- Each test case runs in an empty directory. Files specified in commands are converted to absolute paths.
- Output must be UTF-8.
- On Windows, `\r\n` and `\n` are treated as equivalent.
- `record` stops if no test case exits with code 0. Add at least one successful test case.
- No sandboxing: the original program actually runs.
