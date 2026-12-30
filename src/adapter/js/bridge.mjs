// Generate the iyi skeleton for a JavaScript or TypeScript function. The call wrapper is not written yet.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const [modulePath, name, out] = process.argv.slice(2);
try {
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name ?? "")) throw new Error("function name must be a plain identifier");
  if (!existsSync(modulePath)) throw new Error(`module not found: ${modulePath}`);
  const targets = [join(out, `${name}.iyi`), join(out, "unit.json")];
  if (targets.some(existsSync)) throw new Error(`bridge output already exists under ${out}`);
  const here = dirname(fileURLToPath(import.meta.url));
  const skeleton = readFileSync(join(here, "..", "..", "skeleton.iyi.template"), "utf-8");
  mkdirSync(out, { recursive: true });
  writeFileSync(targets[0], skeleton.replaceAll("__NAME__", name));
  writeFileSync(targets[1], JSON.stringify(
    { function: name, module: resolve(modulePath), language: "javascript", worker: `${name}.iyi` }, null, 2) + "\n");
  console.log(`generated ${name}.iyi and unit.json (no JavaScript wrapper yet)`);
} catch (error) {
  console.error(`bridge: ${error.message}`);
  process.exit(2);
}
