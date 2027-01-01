# marked

Run from this folder. `iyi-anything` is the built tool (here `../../iyi-anything`).

```bash
npm install --ignore-scripts
../../iyi-anything record cases.jsonl -- node node_modules/marked/bin/marked.js
../../iyi-anything replay -- node node_modules/marked/bin/marked.js
../../iyi-anything replay -- node node_modules/marked-old/bin/marked.js
```

Result on Linux, Node 22: 8 cases, 0 unstable; each compares the written `out.html`. 14.1.4 passes 8/8.
12.0.2 also passes 8/8: these small inputs do not show a difference between the releases.
