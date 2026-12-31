// List the functions of a module and say why some of them cannot be migrated yet.
import { parse, walk } from "./parse.mjs";

const NAMES = {
  fetch: "network", XMLHttpRequest: "network", WebSocket: "network",
  Date: "clock", performance: "clock", setTimeout: "clock", setInterval: "clock",
  crypto: "randomness", process: "process or environment", console: "prints output",
  globalThis: "global state", window: "global state", eval: "dynamic code", Function: "dynamic code",
};
const MODULES = [[/^(node:)?(fs|fs\/promises)$/, "file I/O"], [/^(node:)?(http|https|net|dgram|dns|tls)$/, "network"],
  [/^(node:)?(child_process|worker_threads|os|process)$/, "process or environment"], [/^(node:)?crypto$/, "randomness"]];
const MUTATORS = new Set(["add", "set", "delete", "clear", "push", "pop", "shift", "unshift", "splice", "sort", "reverse"]);

const moduleReason = (name) => MODULES.find(([pattern]) => pattern.test(name))?.[1];
const base = (node) => (node?.type === "MemberExpression" ? base(node.object) : node);

function declared(pattern, into) {
  walk(pattern, (node) => { if (node.type === "Identifier") into.add(node.name); });
}

function reasonsFor(fn, imports, changing) {
  const reasons = new Set();
  const locals = new Set();
  walk(fn, (node) => {
    if (node.params) node.params.forEach((param) => declared(param, locals));
    if (node.type === "VariableDeclarator") declared(node.id, locals);
    if (node.type === "CatchClause" && node.param) declared(node.param, locals);
    if ((node.type === "FunctionDeclaration" || node.type === "ClassDeclaration") && node !== fn) locals.add(node.id.name);
  });
  const outer = (node) => node?.type === "Identifier" && !locals.has(node.name);
  if (fn.generator) reasons.add("generator");
  const propertyNames = new Set();  // `item.process` or `{ Date: 1 }` do not use the global
  walk(fn.body, (node) => {
    if (node.type === "MemberExpression" && !node.computed) propertyNames.add(node.property);
    if ((node.type === "Property" || node.type === "MethodDefinition") && !node.computed) propertyNames.add(node.key);
    if (node.type === "Identifier" && !locals.has(node.name) && !propertyNames.has(node)) {
      if (Object.hasOwn(NAMES, node.name)) reasons.add(NAMES[node.name]);
      if (imports.has(node.name)) reasons.add(imports.get(node.name));
      if (changing.has(node.name)) reasons.add("global state");
    }
    if (node.type === "MemberExpression" && node.object.name === "Math" && node.property.name === "random") {
      reasons.add("randomness");
    }
    if (node.type === "ThisExpression") reasons.add("uses this");
    if (node.type === "ImportExpression" || (node.type === "CallExpression" && node.callee.name === "require")) {
      const target = (node.source ?? node.arguments[0])?.value;
      reasons.add(moduleReason(target ?? "") ?? "loads another module");
    }
    if (node.type === "AssignmentExpression" || node.type === "UpdateExpression") {
      if (outer(base(node.left ?? node.argument))) reasons.add("global state");
    }
    if (node.type === "CallExpression" && node.callee.type === "MemberExpression"
        && MUTATORS.has(node.callee.property.name) && outer(base(node.callee.object))) {
      reasons.add("global state");
    }
  });
  return [...reasons];
}

export function analyze(tree) {
  const imports = new Map();
  const changing = new Set();  // top-level let and var
  const exported = new Set();
  const functions = [];
  const add = (name, node, declaration) => functions.push({ name, node, declaration });

  for (let statement of tree.body) {
    if (statement.type === "ImportDeclaration") {
      const reason = moduleReason(statement.source.value) ?? "uses an import";
      for (const item of statement.specifiers) imports.set(item.local.name, reason);
      continue;
    }
    if (statement.type === "ExportNamedDeclaration" || statement.type === "ExportDefaultDeclaration") {
      statement.specifiers?.forEach((item) => exported.add(item.local.name));
      statement = statement.declaration ?? statement;
      if (statement.id) exported.add(statement.id.name);
      statement.declarations?.forEach((item) => exported.add(item.id.name));
      if (statement.type === "Identifier") exported.add(statement.name);
    }
    if (statement.type === "FunctionDeclaration" && statement.id) add(statement.id.name, statement, true);
    if (statement.type === "VariableDeclaration") {
      for (const item of statement.declarations) {
        if (/Function/.test(item.init?.type ?? "")) add(item.id.name, item.init, false);
        else if (statement.kind !== "const") declared(item.id, changing);
      }
    }
  }
  // CommonJS: exports.f = ..., module.exports = f or { f }
  walk(tree, (node) => {
    if (node.type !== "AssignmentExpression" || node.left.type !== "MemberExpression") return;
    const target = node.left.object.name === "exports" || node.left.object.property?.name === "exports";
    const whole = node.left.object.name === "module" && node.left.property.name === "exports";
    if (!target && !whole) return;
    if (/Function/.test(node.right.type)) add(node.left.property.name, node.right, false);
    else if (node.right.type === "Identifier") exported.add(node.right.name);
    else node.right.properties?.forEach((item) => exported.add(item.value?.name));
    if (target) exported.add(node.left.property.name);
  });

  return functions.map(({ name, node, declaration }) => {
    const reasons = reasonsFor(node, imports, changing);
    if (!declaration) reasons.unshift("not a function declaration");
    else if (!exported.has(name)) reasons.unshift("not exported");
    return { name, node, reasons };
  });
}

if (process.argv[1]?.endsWith("analyze.mjs")) {
  try {
    const { tree } = await parse(process.argv[2]);
    for (const { name, reasons } of analyze(tree)) {
      console.log(`${name}: ${reasons.length ? `not migratable yet: ${reasons.join(", ")}` : "migratable"}`);
    }
  } catch (error) {
    console.error(`analyze: ${error.message}`);
    process.exit(2);
  }
}
