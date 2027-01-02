# Reference

The commands and file formats below are frozen for 1.x: they may gain options and fields, but
existing ones keep their meaning.

## Commands

```text
iyi-anything init
iyi-anything analyze <module>
iyi-anything record <function> --module <module> --inputs <json>
iyi-anything record <function> --module <module> --edge-cases
iyi-anything record <function> --module <module> --from-tests -- pytest [pytest arguments]
iyi-anything record <function> --module <js-module> --from-tests -- node --test
iyi-anything bridge <function> --module <module>
iyi-anything build <function>
iyi-anything replay <function> --worker <iyi-worker>
iyi-anything replay <function> --worker <iyi-worker> --case <case-name>
iyi-anything gate <function> --seal <code>
iyi-anything selftest
iyi-anything record <cases.jsonl> --normalize uuid,time -- <original command>
iyi-anything http record <requests.jsonl> [--files <folder>] [--normalize uuid,time] [--timeout SECONDS] -- <server command>
iyi-anything http replay [--files <folder>] [--timeout SECONDS] -- <server command>
iyi-anything doctor
iyi-anything --version
iyi-anything go [--module <file>] -- <python or node program>
iyi-anything go <function> --module <file> [--inputs <json>] [--seal <code>]
iyi-anything enable <function> --seal <code> [--shadow]
iyi-anything status <function>
iyi-anything disable <function>
iyi-anything bench <function>
iyi-anything record <cases.jsonl> [--timeout SECONDS] -- <original program>
iyi-anything replay [--timeout SECONDS] -- <new program>
```

`--timeout` is in seconds. `--json` works on every command and gives `command`, `ok`, `exit_code`,
`output`, `errors` and, after a function `record`, `seal`.

Exit codes: `0` passed, `1` a difference or a check that could not be made (such as an unstable case),
`2` the tool could not run.

## Command cases (`cases.jsonl`, one per line)

| Field | Meaning |
|---|---|
| `name` | required |
| `args` | list of strings |
| `stdin` | text |
| `env` | object of strings |
| `files` | relative path to text, placed in the case folder |

Compared: exit code, stdout, stderr, and files created, changed or deleted in the case folder.

## HTTP requests (`requests.jsonl`, one per line)

| Field | Meaning |
|---|---|
| `name`, `path` | required; the path starts with `/` |
| `method` | default `GET` |
| `headers` | object |
| `body` | text |

Compared: status, body, and the headers `Allow`, `Cache-Control`, `Content-Disposition`,
`Content-Type`, `Location`, `Set-Cookie`, `WWW-Authenticate`. The server's own port is written as
`__PORT__`.

## Normalizers

`--normalize uuid,time` replaces UUIDs, and timestamps in ISO 8601 or HTTP date form, before comparing.
A date alone and epoch numbers are kept.
