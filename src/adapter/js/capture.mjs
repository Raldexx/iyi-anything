// Preloaded into the test run (through NODE_OPTIONS): notes every call to one function.
import { appendFileSync, realpathSync } from "node:fs";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";
import { encode, toJson } from "./record.mjs";

const { IYI_TARGET: target, IYI_FUNCTION: name, IYI_CALLS: calls } = process.env;

globalThis.__iyiCapture = (original) => new Proxy(original, {
  apply(fn, self, args) {
    let line;
    try {
      line = toJson({ args: encode(args) });
    } catch {
      line = "null";  // a value that cannot be stored, such as a callback
    }
    appendFileSync(calls, `${line}\n`);
    return Reflect.apply(fn, self, args);
  },
});

registerHooks({
  load(url, context, nextLoad) {
    const loaded = nextLoad(url, context);
    if (!url.startsWith("file:") || realpathSync.native(fileURLToPath(url)) !== target) return loaded;
    if (loaded.source == null) throw new Error(`cannot read the source of ${target}`);
    const source = loaded.source.toString();
    // Function declarations are hoisted, so they can be replaced before the module runs.
    // Stay behind a hashbang and "use strict", and on their line so line numbers do not move.
    const head = /^(#!.*\r?\n)?(\s*(["'])use strict\3;?)?/.exec(source)[0];
    const hook = `;${name} = globalThis.__iyiCapture(${name});`;
    return { ...loaded, source: head + hook + source.slice(head.length) };
  },
});
