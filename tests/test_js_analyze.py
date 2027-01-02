import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def tool(script, tmp_path, file, source, *args):
    module = tmp_path / file
    module.write_text(source, encoding="utf-8")
    return subprocess.run(["node", str(ROOT / "src/adapter/js" / script), str(module), *args],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)


SOURCE = """import { readFileSync } from 'node:fs'
let counter = 0
const cache = new Map()
export function pure(a) { const items = []; items.push(a); return Math.max(...items) }
export function reads(path) { return readFileSync(path) }
export function fetches(url) { return fetch(url) }
export function clock() { return Date.now() }
export function dice() { return Math.random() }
export function counts() { counter += 1; return counter }
export function remembers(a) { cache.set(a, 1); return a }
export function prints(a) { console.log(a) }
export function env() { return process.env.HOME }
export const arrow = (a) => a
function hidden(a) { return a }
"""


def test_analyze_says_which_functions_can_move_and_why(tmp_path):
    result = tool("analyze.mjs", tmp_path, "m.mjs", SOURCE)
    assert result.returncode == 0, result.stderr
    report = dict(line.split(": ", 1) for line in result.stdout.splitlines())
    assert report["pure"] == "migratable"
    for name, reason in [("reads", "file I/O"), ("fetches", "network"), ("clock", "clock"), ("dice", "randomness"),
                         ("counts", "global state"), ("remembers", "global state"), ("prints", "prints output"),
                         ("env", "process or environment"), ("arrow", "not a function declaration"),
                         ("hidden", "not exported")]:
        assert reason in report[name], (name, report[name])


def test_analyze_reads_typescript_and_commonjs(tmp_path):
    typed = tool("analyze.mjs", tmp_path, "m.ts", "export function f(a: number): number { return a }\n")
    assert typed.stdout.strip() == "f: migratable", typed.stderr
    common = tool("analyze.mjs", tmp_path, "m.cjs", "function f(a) { return a }\nmodule.exports = { f }\n")
    assert common.stdout.strip() == "f: migratable", common.stderr


def test_edge_cases_follow_typescript_types(tmp_path):
    source = "export function f(a: number, b: string[], c?: boolean): void {}\n"
    result = tool("edges.mjs", tmp_path, "m.ts", source, "f")
    assert result.returncode == 0, result.stderr
    inputs = [entry["args"] for entry in json.loads(result.stdout)]
    first = [args[0] for args in inputs]
    assert {"$float": "NaN"} in first and 9007199254740991 in first and "-0.0" in result.stdout
    assert [] in [args[1] for args in inputs] and ["ığİ"] in [args[1] for args in inputs]
    assert {"$undefined": True} in [args[2] for args in inputs]
    assert len({json.dumps(args) for args in inputs}) == len(inputs)


def test_edge_cases_refuse_to_guess_untyped_parameters(tmp_path):
    result = tool("edges.mjs", tmp_path, "m.mjs", "export function f(a) { return a }\n", "f")
    assert result.returncode == 2 and "has no type" in result.stderr


def test_analyze_ignores_property_names_that_look_like_globals(tmp_path):
    source = ("export function read(item) { return item.process + item.window }\n"
              "export function build() { return { Date: 1, fetch: 2 } }\n"
              "export function short() { return { fetch } }\n"
              "export function computed(item) { return item[process.pid] }\n")
    result = tool("analyze.mjs", tmp_path, "m.mjs", source)
    report = dict(line.split(": ", 1) for line in result.stdout.splitlines())
    assert report["read"] == "migratable" and report["build"] == "migratable", report
    assert "network" in report["short"] and "process or environment" in report["computed"], report


def test_edge_cases_read_parenthesized_union_arrays(tmp_path):
    source = "export function f(xs: (number | string)[], n: number): void {}\n"
    result = tool("edges.mjs", tmp_path, "m.ts", source, "f")
    assert result.returncode == 0, result.stderr
    firsts = [entry["args"][0] for entry in json.loads(result.stdout)]
    assert [1] in firsts and ["a"] in firsts and [] in firsts


def test_analyze_allows_top_level_data_that_no_function_changes(tmp_path):
    source = ("var UNITS = { kb: 1 << 10, tb: Math.pow(1024, 4) }\n"
              "let PATTERN = /(\\d+)/\n"
              "var count = 0\nvar seen = []\nvar table = { a: 1 }\nvar sticky = /a/g\nvar later\n"
              "var rng = new Random()\n"
              "function read(a) { return UNITS.kb * a + PATTERN.exec(a).length }\n"
              "function bump() { count++; return count }\n"
              "function keep(a) { seen.push(a); return a }\n"
              "function drop() { delete table.a; return 1 }\n"
              "function assign(a) { Object.assign(table, a); return a }\n"
              "function match(a) { return sticky.test(a) }\n"
              "function empty() { return later }\n"
              "function random() { return rng.next() }\n"
              "module.exports = { read, bump, keep, drop, assign, match, empty, random }\n")
    result = tool("analyze.mjs", tmp_path, "m.cjs", source)
    report = dict(line.split(": ", 1) for line in result.stdout.splitlines())
    assert report["read"] == "migratable", report
    for name in ("bump", "keep", "drop", "assign", "match", "empty", "random"):
        assert "global state" in report[name], (name, report)


def test_analyze_follows_aliases_and_helpers(tmp_path):
    source = ("const TABLE = {}\nconst LEAKED = []\nvar GIVEN = []\nconst NESTED = { a: [] }\n"
              "const NAMES = ['a']\nvar SPACES = /\\s/g\n"
              "function alias(a) { const m = TABLE; m[a] = 1 }\n"
              "function leak() { return LEAKED }\n"
              "function give(f) { f(GIVEN) }\n"
              "function nested(a) { NESTED.a.push(a) }\n"
              "function clean(a) { return NAMES.includes(a) && a.replace(SPACES, '') + NAMES[0] }\n"
              "function outer(a) { return middle(a) }\n"
              "function middle(a) { return alias(a) }\n"
              "function fine(a) { return clean(a) }\n"
              "module.exports = { alias, leak, give, nested, clean, outer, middle, fine }\n")
    result = tool("analyze.mjs", tmp_path, "m.cjs", source)
    report = dict(line.split(": ", 1) for line in result.stdout.splitlines())
    for name in ("alias", "leak", "give", "nested", "outer", "middle"):
        assert "global state" in report[name], (name, report)
    assert report["clean"] == report["fine"] == "migratable", report
