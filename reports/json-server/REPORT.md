# json-server

Run from this folder. `iyi-anything` is the built tool (here `../../iyi-anything`).

```bash
npm install --ignore-scripts
../../iyi-anything http record requests.jsonl --files data -- node node_modules/json-server/lib/cli/bin.js --port __PORT__ db.json
../../iyi-anything http replay --files data -- node node_modules/json-server/lib/cli/bin.js --port __PORT__ db.json
../../iyi-anything http replay --files changed -- node node_modules/json-server/lib/cli/bin.js --port __PORT__ db.json
```

Result on Linux, Node 22: 8 requests (read, create, change, delete, search), 0 unstable; the same data
passes 8/8. With one title changed in `changed/db.json`, `list` and `one` fail and the other 6 pass.
