---
name: iyi-anything
description: Migrate one Python, JavaScript or TypeScript function to the iyi language and prove it behaves the same. Use when asked to port, migrate or rewrite a function in iyi.
---

# Migrating a function to iyi

You write the iyi code. The `iyi-anything` tool records what the old function does and checks
your code against it. The work is done only when `gate` passes.

## Shortcuts

- `iyi-anything doctor` says what is missing.
- `iyi-anything go -- python app.py` (or `-- node app.mjs`) profiles the program and suggests a function.
- `iyi-anything go NAME --module MODULE` does the next step and stops when it is your turn. Run it again
  to resume. It records with `--edge-cases` unless you pass `--inputs`, and that choice matters: see
  step 2 first. Add `--seal SEAL` to run the gate.
- Add `--json` to any command for machine-readable output.

## Rules

- Move one function at a time.
- Never edit files under `.iyi-anything/`, the original function, or the tool, to make a check pass.
- `record` prints a seal. The person keeps it. If you are the one writing the iyi code and you
  were not given a seal, ask for it. Do not record again just to get a new one.
- Report a failing check as it is. Do not remove the case that fails.

## Before you start

You need iyi 0.22.0, Python 3, and for JavaScript or TypeScript Node 22.15 or newer
(23.6 or newer for TypeScript). Build the tool once, in its own folder:

```bash
iyi build iyi-anything.iyi -o iyi-anything    # Windows: -o iyi-anything.exe
npm install                                   # JavaScript and TypeScript only
```

Set `PYTHON` or `NODE` if they are not on PATH. Run every command below from the root of the
project being migrated, with the full path to the tool.

## 1. Choose

```bash
iyi-anything analyze path/to/module
```

Pick a function marked migratable: it takes values and returns a value, with no files, network,
clock, randomness or shared state. JavaScript needs an exported `function name(...)`
declaration. Small functions become slower in iyi, so say so before you start.

## 2. Record (before writing any iyi)

Use one of these. A second `record` replaces the first, so put all the inputs in one run.

```bash
iyi-anything record NAME --module MODULE --inputs inputs.json
iyi-anything record NAME --module MODULE --edge-cases
iyi-anything record NAME --module MODULE --from-tests -- pytest tests/test_x.py   # Python
iyi-anything record NAME --module MODULE --from-tests -- node --test              # JavaScript
```

`inputs.json` is a list such as `[{"args": [1, "a"]}, {"args": [0, ""]}]`. Include empty values,
zero, negative numbers, fractions, non-ASCII text, and inputs that raise errors. Also record what the
function does with wrong types and missing arguments (`[{"args": ["1", "2"]}, {"args": [1]}]`).
`gate` only checks the kinds of input you give it.

## 3. Write the iyi code

```bash
iyi-anything bridge NAME --module MODULE
```

Replace only the `raise "TODO: ..."` line inside `migrated` in `iyi/NAME/NAME.iyi`.
`args` is `Array(Any)`. Read values with `as_i64?`, `as_f?`, `as_s?`, `as_bool?`, `as_a?`, `as_h?`
and return `Any.new(...)`. To raise the error the original raises:

```crystal
return Any.new({"$error" => Any.new({"type" => Any.new("ValueError"), "message" => Any.new("bad input")})})
```

Never invent an error or a result that the original does not have. For an input you do not handle,
`raise "unsupported input"`: an enabled function then runs the original instead. A recorded case that
does this still fails `gate`, so recorded inputs must really be handled.

### Traps, checked on iyi 0.22.0

| Trap | What happens | What to do |
|---|---|---|
| `upcase` | changes ASCII letters only: `"ığ straße"` gives `"ığ STRAßE"` | `import std/unicode::{Unicode}` and use `Unicode.upcase`, `Unicode.downcase` or `Unicode.capitalize`; its Unicode version may be newer than the original's, so rare letters can differ |
| `//` and `%` | round toward zero: `-7 // 2` is `-3`, `-7 % 3` is `-1`. Same as JavaScript, **not** Python (`-4`, `2`) | for Python, correct the result when the signs differ |
| integer size | a plain literal is 32-bit; overflow panics | use `_i64` literals; Python integers can be larger still |
| `as_i64?` | returns `nil` for `2.0` | for JavaScript numbers use `as_f?`, which also accepts `2` |
| `size` of text | counts characters: `"🙂a".size` is 2, JavaScript `.length` is 3 | count UTF-16 units yourself when JavaScript needs `.length` |
| `Program.args` | does not include the program name | do not skip the first item |
| Python keyword arguments | arrive in `kwargs`, not `args`; `--edge-cases` always passes by name | read `kwargs["x"]?` first, then `args` |
| JavaScript `undefined` | arrives as `{"$undefined": true}` | treat it as a missing argument |
| `File`, `Dir`, `require`, `lib`, macros | `gate` rejects them, even inside a string | do not use them |

## 4. Check

```bash
iyi-anything build NAME
iyi-anything replay NAME --worker iyi/NAME/NAME
iyi fmt iyi/NAME/NAME.iyi
```

Fix one difference at a time. `--case NAME-2` reruns one recorded case.

`gate` also needs at least one `*_test.iyi` file in the project; add a real test if there is none.

```bash
iyi-anything gate NAME --seal SEAL
```

`gate` also tries fresh inputs that are not shown to you. If they differ, find the rule you
missed in the original code. Do not special-case the recorded inputs.

A pass means "same on the inputs that were tried", not "same on every input". Code that differs on one
rare value can pass. Compare your code with the original by reading it too.

## 5. Switch on

```bash
iyi-anything bench NAME                         # only works while the function is not enabled
iyi-anything enable NAME --seal SEAL --shadow   # both run, the original answers
iyi-anything status NAME                        # after the application has run
```

Ask the person before running `enable` without `--shadow`. If `bench` says iyi is slower, tell
them. `iyi-anything disable NAME` restores the file byte for byte; run it before `record`
or `gate` again.

## Report

Say which function moved, the `gate` result, the `bench` numbers, whether the function is enabled, and
which inputs were not tested or behave differently. If you ran `record` yourself, give the person the
seal.
