// Build edge-case inputs from the TypeScript parameter types of one function.
import { analyze } from "./analyze.mjs";
import { parse } from "./parse.mjs";
import { encode, toJson } from "./record.mjs";

const SIMPLE = {
  number: [1, 0, -0, -1, 0.5, Number.MAX_SAFE_INTEGER, Number.MAX_VALUE, NaN, Infinity, -Infinity],
  string: ["a", "", " ", "ığİ", "🙂", "x".repeat(1000)],
  boolean: [true, false],
  bigint: [1n, 0n, -1n, 2n ** 70n],
  null: [null],
  undefined: [undefined],
};

function values(type, name) {
  return type.split(/\|(?![^()]*\))/).map((part) => part.trim()).filter(Boolean).flatMap((part) => {
    if (Object.hasOwn(SIMPLE, part)) return SIMPLE[part];
    if (part.endsWith("[]")) {
      const items = values(part.slice(0, -2).replace(/^\((.*)\)$/, "$1"), name);
      return [[items[0]], [], ...items.slice(1).map((item) => [item]), items.slice(0, 3)];
    }
    throw new Error(`parameter ${name}: cannot make edge cases for type '${part}'; use --inputs`);
  });
}

function parameters(fn, source) {
  return fn.params.map((param, index) => {
    const id = param.left ?? param;
    if (id.type !== "Identifier") throw new Error("only plain parameters are supported; use --inputs");
    const end = fn.params[index + 1]?.start ?? fn.body.start;
    const match = /^\s*(\?)?\s*:\s*((?:\([^()]*\)|[^,=()])+)/.exec(source.slice(id.end, end));
    if (!match) throw new Error(`parameter ${id.name} has no type; use --inputs`);
    const list = values(match[2], id.name);
    return match[1] || param.left ? [...list, undefined] : list;
  });
}

try {
  const [path, name] = process.argv.slice(2);
  const { tree, source } = await parse(path);
  const found = analyze(tree).find((item) => item.name === name);
  if (!found) throw new Error(`function not found: ${name}`);
  const lists = parameters(found.node, source);
  const usual = lists.map((list) => list[0]);
  // Vary one parameter at a time around the usual values.
  const all = [usual, ...lists.flatMap((list, index) => list.map((value) => usual.with(index, value)))];
  const unique = new Set(all.map((args) => toJson({ args: encode(args) })));
  process.stdout.write(`[${[...unique].join(",")}]\n`);
} catch (error) {
  console.error(`edge cases: ${error.message}`);
  process.exit(2);
}
