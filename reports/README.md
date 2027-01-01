# Real project reports (0.9)

Three published npm packages, one of each kind. Each folder holds the inputs, pinned versions and a
report. "Changed version" means an older real release or changed data, not an iyi port: these runs
test recording and comparing, not migration.

| Project | Kind | Same version | Changed version |
|---|---|---|---|
| [semver](semver/REPORT.md) | command line | 10/10 | 8/10 (6.3.1) |
| [marked](marked/REPORT.md) | writes files | 8/8 | 8/8 (12.0.2), no difference on these inputs |
| [json-server](json-server/REPORT.md) | web server | 8/8 | 6/8 (changed data) |

## Problems found in iyi-anything, each now with a test in `tests/test_http.py`

- A server that takes the port as an option could not be started. Fixed with `__PORT__`.
- A server's data file was the user's real file, and requests changed it. Fixed with `--files`.
- With a file of the same name in the current folder, the real file was used instead of the `--files` copy.
- The port appears in `Location` headers and differs per run, so answers looked unstable. Now masked.
- `http record` did not say which requests were unstable.
