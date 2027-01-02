
# iyi-anything: 1.0 Roadmap

## Purpose and Definition of 1.0

iyi-anything is a tool that helps migrate an application written in another language to **iyi, piece by piece**, while checking that each piece behaves the same as the original.

The code is written by an AI agent; the tool provides feedback. The tool itself is written in iyi. Rust Anything is only an example and is not a dependency.

**1.0 is ready when this statement is true:** In a real project written in Python or JavaScript, an agent can select a piece and migrate it to iyi with a single command, the tool can verify the result, and the change can be rolled back if desired. This works on both Linux and Windows.

The following are deliberately **out of scope for 1.0**:

- Source languages other than Python and JavaScript.
- A graphical user interface.
- Mobile support.
- An AI built into the tool itself.

### Assumptions

- Python is the first source language; JavaScript/TypeScript is the second.
- The iyi version is pinned to 0.22.0; upgrading it is a separate, deliberate task.
- No dates are set. Each release is completed when its exit criteria are met.

## Status

| Version | Status |
|---|---|
| 0.1 | Done. Tests and the example run passed on Linux and Windows (2/3, the known `upcase` limit). |
| 0.2 | Complete. Worker, hard-value, and Windows experiments have written results and decisions. |
| 0.3 | Complete. Five functions recorded from itsdangerous; manual, edge-case, and pytest-derived inputs work. |
| 0.4 | Complete. A Python function was recorded, bridged, implemented in iyi, built, replayed, and called through its Python wrapper. |
| 0.5 | Done. `selftest` passed 8/8 on Linux and Windows. See the known limits under 0.5. |
| 0.6 | Done. `enable`, `disable`, shadow mode, fallback and `bench` work. One worker process is reused; small functions are still slower than plain Python. |
| 0.7 | Done. `selftest` passed 16/16. `format` and `parse` from bytes (recorded from its tests), `clamp`, `inRange` and `capitalize` from es-toolkit. Limits: function declarations only; no Jest or Vitest; `analyze` treats every top-level `var` or `let` as global state. |
| 0.8 | Done. Skill file (an unfamiliar agent migrated a JavaScript function with it, unaided), `--json`, MCP server, `go` and `doctor`. Limits: `--json` wraps the text output; `go` profiles Python and Node only. |
| 0.9 | Done. Files, HTTP mode, `--normalize`, and reports for semver, marked and json-server in `reports/`. Limits: text files only; HTTP mode does not compare files the server writes. |
| 1.0 | Done. `v1.0.0`: Apache-2.0, frozen commands and case format, documentation, packages, CI green on Linux and Windows. |

## Experiments Before Starting

Experiments run on Linux:

| Experiment | Result |
|---|---|
| Running another program from iyi and reading JSON | Worked |
| Migrating a Python command-line program to iyi (measured with Rust Anything) | 16 of 23 tests passed |
| Cause of the difference | `upcase` does not convert non-ASCII letters |
| Calling a simple numeric function from C | Worked |
| Calling an iyi function that allocates memory from C | Crashed |
| Producing a shared library (`.so`) | Could not be linked (`-fPIC`) |
| WebAssembly export | Not available in 0.22.0; present in unreleased code |

## Architecture

### Workflow

```text
analyze → record → (agent writes iyi) → build → replay → gate → enable
   what       old                         compile   compare   approve  activate
   to migrate behavior


### **Modules**

| Module                         | Responsibility                                                                        |
| ------------------------------ | ------------------------------------------------------------------------------------- |
| `cli`                          | Reads commands and options                                                            |
| `case`                         | Test case format: reads, writes, and validates it                                     |
| `runner`                       | Runs the program in a clean directory with a time limit                               |
| `compare`                      | Compares expected and actual results and identifies the first difference              |
| `report`                       | Produces human-readable text and JSON for agents                                      |
| `adapter/python`, `adapter/js` | Everything specific to a source language: function discovery, recording, and bridging |
| `bridge`                       | Connects the original application to the iyi component                                |
| `gate`                         | Runs all checks before declaring the migration complete                               |

**Rule:** Language-specific knowledge belongs only in `adapter`. Adding a new language means writing a new adapter.

### **Piece-by-Piece Migration: Worker Process**

Calling a function directly (FFI) currently causes a crash. To keep moving without waiting for that issue to be solved, the iyi component runs as a **separate helper program**.

The original application sends it a line of JSON saying, "Run this function with these values," and receives the answer as a line of JSON.

It is like placing an order with a kitchen helper through a window.

- **Advantages:** No memory-manager issue, usable from any language, and the main application stays alive if the helper crashes.
- **Disadvantages:** Every call has communication overhead. It may be slow for small, frequently called functions; batch calls will be needed.
- **Status:** Tested in 0.2 on Linux and Windows; adopted.

FFI and WebAssembly can be added later as performance options; the interface will remain the same.

### **Target Directory Layout**

```plaintext
project/
  iyi-anything.toml        settings: source language, run command
  .iyi-anything/
    units/<name>/
      unit.json            which function and under what conditions
      cases.jsonl          recorded cases
      recorded-from.json   fingerprint of the original code
      known-diffs.jsonl    intentionally accepted differences and their reasons
  iyi/<name>/              new iyi code and tests
```

### **What a Case Contains**

A case stores its identity, inputs (arguments, stdin, environment variables, files), expected results (return value or error type, stdout, stderr, exit code, written files), and where the case came from (manual, automatic, or test suite).

Values are stored with their types: integers and decimals, `null` and "missing", `NaN`, `-0`, large numbers, and raw bytes must not be confused with one another.

The format will have a version number.

## **Release-by-Release Plan**

### **0.1: Record and Compare Command-Line Programs**

- `iyi-anything init`, `record`, `replay`.
- Inputs: arguments, stdin, environment variables. Outputs: stdout, stderr, exit code.
- Each case runs in an empty temporary directory with a time limit.
- `record` runs the original program twice; if the results differ, the case is marked as "unstable".
- Difference report: which case, which line, and which character.
- Tool exit codes: 0 passed, 1 difference found, 2 tool error.

**Complete when:** The tool catches the Turkish-character issue in the uppercase test, and the same recording works on Linux and Windows.

### **0.2: Risk Experiments**

The three riskiest areas will be tested before the codebase grows.

- Worker-process prototype: 10,000 calls from Python; measure speed, crashes, and timeouts.
- iyi 0.22.0 on Windows: compilation, process execution, and file paths containing Turkish characters.
- Value format: Can the difficult values listed above be read and written in iyi without data loss?

**Complete when:** Each experiment has a written result and a decision. If the worker process is unacceptably slow, the plan will be reconsidered here.

### **0.3: Function-Level Recording (Python)**

- `analyze`: Lists functions; marks those using files, the network, the clock, or global variables as "not migratable yet", with a reason.
- `record <function>`: Records return values, errors, stdout, and modified arguments.
- Inputs: Manually supplied (`--inputs`), type-based edge cases (empty values, emoji, `ığİ`, very large numbers), and existing tests (`--from-tests -- pytest`).

**Complete when:** Five functions can be recorded from a real open-source Python project.

### **0.4: Bridge and Comparison**

- `bridge <function>`: Generates an iyi skeleton, JSON read/write code, and a Python wrapper.
- `build` and function-level `replay`; rerun a single case (`--case`).
- Compilation errors are provided to the agent as data through `iyi check -f json`.
- Differences caused by the same issue are grouped (for example, "1 issue, 40 cases" instead of 40 separate errors).

**Complete when:** A function is migrated to iyi end to end, and the Python application uses it.

### **0.5: Gate (Completion Check)**

- All cases pass; `iyi check`, `iyi test`, `iyi vet`, and `iyi fmt --check` are clean.
- No unfinished skeletons remain.
- **Hidden cases:** New inputs are generated during the gate; the agent cannot see them in advance.
- **Cheat detection:** Hardcoding answers, reading the case file, or running the original code are rejected.
- If the original code changes, the recording is considered stale.
- Deleting or modifying a case is detected.
- `selftest`: Deliberately incorrect components are prepared, and the gate must reject all of them.

**Complete when:** Every trap in `selftest` is caught, and the correct component passes.

**Known limits:** the gate is not a sandbox.

- An agent with full access to the machine can change the tool itself.
- Running `record` again produces a new seal; the user has to notice that and not accept it blindly.
- Cheat detection is a text check of the migrated source.
- Hidden inputs are variations of recorded inputs, so behavior far from them is not tested.

### **0.6: Enable, Roll Back, and Shadow Mode**

- `enable` and `disable`: After rollback, files are restored byte for byte.
- `shadow`: Both versions run; the user receives the original result, and differences are logged.
- If the worker process crashes, the application automatically falls back to the original code, and this is counted.
- `bench`: Compares performance including communication overhead. If the new version is slower, the tool says so clearly.

**Complete when:** The application continues running when the iyi component is deliberately crashed.

### **0.7: JavaScript and TypeScript**

- Second adapter; recording, bridging, and enabling.
- `async` functions, the distinction between `undefined` and `null`, and number formats.
- Remove any language-specific logic that remains in shared code.

**Complete when:** The completion criteria from 0.3 through 0.6 are also met for JavaScript.

### **0.8: Agent Experience**

- Skill file: Workflow and iyi pitfalls (`Program.args`, `upcase`, and issues discovered later).
- `--json` for every command; MCP server.
- `go`: Profile the project, select a component, record it, hand it to the agent, and run it through the gate. If interrupted, resume where it left off.
- `doctor`: Reports missing dependencies or setup.

**Complete when:** An agent unfamiliar with the project can migrate a component using only the skill.

### **0.9: Files, Web Servers, and Reliability**

- Compare created and deleted files.
- HTTP mode: Start the server, replay requests, and compare status codes, headers, and bodies.
- Normalizers for variable fields such as timestamps and UUIDs.
- Test on at least three real projects; add a test for every issue found.

**Complete when:** Reports for all three projects are stored in the repository.

### **1.0: Release**

- Freeze commands and the case format.
- Ready-to-use packages (`.zip`) for Linux and Windows; CI is green on both.
- Documentation: Installation, first migration, limitations, and troubleshooting.
- A clearly written page explaining "What we do not check".

## **Rules That Apply to Every Release**

1. Every bug is first captured by a test that demonstrates it, then fixed.
2. The tool never says "passed" when it is uncertain.
3. Every pitfall found in iyi is documented; if it is a compiler bug, report it to the iyi project with a minimal example.
4. Since recordings may contain sensitive data, warn users before `.iyi-anything/` is shared.

## **Risks**

| Risk                                   | Mitigation                                                                      |
| -------------------------------------- | ------------------------------------------------------------------------------- |
| iyi changes quickly                    | Pin the version; handle upgrades as separate work                               |
| Worker process is too slow             | Batch calls; consider FFI or WebAssembly later                                  |
| iyi has issues on Windows              | Find out early in 0.2                                                           |
| Agent cheats to pass tests             | Hidden cases and cheat detection; this is still not a complete security sandbox |
| Behavior differs for unrecorded inputs | Shadow mode and real-world usage cases                                          |

## **After 1.0: Gaps We Noticed in Rust Anything**

These points come from the documentation of the copy reviewed on December 24, 2026; they were not individually verified against the code. They should be checked again against the current release before implementation begins.

| Gap                                                                                                                                                             | Our idea                                                                                                                              |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| According to the documentation, checks are not a security sandbox; in some languages, the answer file is available inside the process running the migrated code | Keep answers completely hidden from the migrated code; run comparisons in a separate process. The worker-process design supports this |
| Function comparison does not include stderr, and log lines are not compared                                                                                     | Record stderr and logs as well                                                                                                        |
| The list of uncovered conditions is available only for TS/JS and Python                                                                                         | Make a coverage report mandatory for every adapter                                                                                    |
| Freezing time and randomness is available only for TS/JS and Python                                                                                             | Make it an adapter requirement                                                                                                        |
| Shadow mode is unavailable for PHP, C#, PowerShell, and Swift; enabling is available only for TS/JS, Python, and PowerShell                                     | Use the worker process to provide the same shadow mode and activation mechanism for every language                                    |
| Whole-application migration has been validated on a real project only in Node                                                                                   | Require a real project for every language                                                                                             |
| The sandbox relies on macOS and Linux tools; Windows is unsupported                                                                                             | Research a sandbox solution for Windows                                                                                               |
| Dependencies' actions cannot be fully observed after recording                                                                                                  | Monitor file and network access at runtime                                                                                            |

**Suggested order:** First, Windows sandboxing and coverage reports; then new source languages (Go, Ruby); finally, FFI acceleration.

```
```
