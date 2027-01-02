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

// Methods and functions that read a value and hand back nothing that could change it.
const READ_METHODS = new Set(["every", "filter", "find", "findIndex", "includes", "indexOf", "join", "map",
  "reduce", "slice", "some"]);
const PATTERN_TAKERS = new Set(["match", "matchAll", "replace", "replaceAll", "search", "split"]);

// "fixed" cannot change, "flat" is a container of fixed items, null is anything else.
function kindOf(node, kinds) {
  if (!node) return null;
  if (node.type === "Literal") return /[gy]/.test(node.regex?.flags ?? "") ? "flat" : "fixed";
  if (node.type === "Identifier") return kinds.get(node.name) ?? null;
  const all = (items) => items.every((item) => kindOf(item, kinds) === "fixed");
  if (node.type === "ArrayExpression") return all(node.elements) ? "flat" : null;
  if (node.type === "ObjectExpression") return all(node.properties.map((item) => item.value)) ? "flat" : null;
  if (node.type === "UnaryExpression") return kindOf(node.argument, kinds);
  if (node.type === "BinaryExpression") return all([node.left, node.right]) ? "fixed" : null;
  if (node.type === "TemplateLiteral") return all(node.expressions) ? "fixed" : null;
  if (node.type === "CallExpression" && node.callee.object?.name === "Math") return all(node.arguments) ? "fixed" : null;
  return null;
}

// True when this use of a flat value cannot change it or pass it on.
function onlyReads(node, parents) {
  const parent = parents.get(node);
  const above = parents.get(parent);
  if (parent.type === "MemberExpression" && parent.object === node) {
    if (above.type === "CallExpression" && above.callee === parent) return READ_METHODS.has(parent.property.name);
    const writes = (above.type === "AssignmentExpression" && above.left === parent)
      || above.type === "UpdateExpression" || above.operator === "delete";
    return !writes;
  }
  if (parent.type === "CallExpression" && parent.arguments.includes(node)) {
    const { object, property } = parent.callee;
    return PATTERN_TAKERS.has(property?.name) || (object?.name === "Object" && ["entries", "keys", "values"].includes(property.name));
  }
  if (parent.type === "ForOfStatement" || parent.type === "ForInStatement") return parent.right === node;
  return ["BinaryExpression", "SpreadElement", "TemplateLiteral"].includes(parent.type);
}

// Top-level variables whose value may differ from one call to the next.
function moduleState(tree, kinds, exported) {
  const changing = new Set();
  const parents = new Map();
  walk(tree, (node) => {
    for (const value of Object.values(node)) {
      for (const child of [value].flat()) if (typeof child?.type === "string") parents.set(child, node);
    }
  });
  for (const [name, kind] of kinds) if (kind === null || (kind === "flat" && exported.has(name))) changing.add(name);
  walk(tree, (fn) => {
    if (!/Function/.test(fn.type)) return;
    walk(fn.body, (node) => {
      const target = node.type === "AssignmentExpression" ? node.left : node.type === "UpdateExpression" ? node.argument : null;
      if (target) walk(target, (item) => { if (item === base(target) && kinds.has(item.name)) changing.add(item.name); });
      if (node.type === "Identifier" && kinds.get(node.name) === "flat" && !isPropertyName(node, parents)
          && !onlyReads(node, parents)) changing.add(node.name);
    });
  });
  return changing;
}

function isPropertyName(node, parents) {
  const parent = parents.get(node);
  if (parent.type === "MemberExpression") return parent.property === node && !parent.computed;
  return parent.type === "Property" && parent.key === node && !parent.computed && !parent.shorthand;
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
  const kinds = new Map();  // top-level variables that are not functions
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
        else {
          const names = new Set();
          declared(item.id, names);
          // A const built by a call was never treated as state; only let and var are.
          const kind = kindOf(item.init, kinds) ?? (statement.kind === "const" && /^(New|Call)/.test(item.init?.type) ? "fixed" : null);
          for (const name of names) kinds.set(name, kind);
        }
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

  const changing = moduleState(tree, kinds, exported);

  const found = new Map(functions.map(({ name, node }) => [name, new Set(reasonsFor(node, imports, changing))]));
  // A function that calls another one in this file needs whatever that one needs.
  let grew = true;
  while (grew) {
    grew = false;
    for (const { name, node } of functions) {
      const reasons = found.get(name);
      walk(node.body, (item) => {
        if (item.type !== "Identifier") return;
        for (const reason of found.get(item.name) ?? []) {
          if (!reasons.has(reason)) { reasons.add(reason); grew = true; }
        }
      });
    }
  }

  return functions.map(({ name, node, declaration }) => {
    const reasons = [...found.get(name)];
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
