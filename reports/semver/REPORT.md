# semver

Run from this folder. `iyi-anything` is the built tool (here `../../iyi-anything`).

```bash
npm install --ignore-scripts
../../iyi-anything record cases.jsonl -- node node_modules/semver/bin/semver.js
../../iyi-anything replay -- node node_modules/semver/bin/semver.js
../../iyi-anything replay -- node node_modules/semver-old/bin/semver.js
```

Result on Linux, Node 22: 10 cases, 0 unstable; 7.8.6 passes 10/10; 6.3.1 passes 8/10.

- `loose` (`-l =v1.2.3`): 6.3.1 exits with 1, 7.8.6 with 0.
- `help`: the help text differs.
