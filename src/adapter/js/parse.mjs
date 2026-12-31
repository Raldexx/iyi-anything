// Parse a JavaScript or TypeScript module without running it.
import { readFileSync } from "node:fs";
import * as nodeModule from "node:module";

export async function parse(path) {
  let parser;
  try {
    parser = await import("acorn");
  } catch {
    throw new Error("the JavaScript parser is missing; run 'npm install' in the iyi-anything folder");
  }
  const source = readFileSync(path, "utf-8").replace(/^\uFEFF/, "");
  // Type stripping keeps every position, so AST offsets still point into the original source.
  const code = /\.[cm]?ts$/.test(path) ? nodeModule.stripTypeScriptTypes(source) : source;
  const sourceType = /\.c[jt]s$/.test(path) ? "script" : "module";
  const tree = parser.parse(code, { ecmaVersion: "latest", sourceType, allowHashBang: true });
  return { tree, source };
}

export function walk(node, visit) {
  if (Array.isArray(node)) {
    for (const item of node) walk(item, visit);
  } else if (node && typeof node.type === "string") {
    visit(node);
    for (const value of Object.values(node)) walk(value, visit);
  }
}
