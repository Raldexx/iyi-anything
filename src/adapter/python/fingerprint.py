"""Write or verify the source and case-file fingerprints for a recording."""
import hashlib
import json
import sys
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def seal_of(metadata):
    """Short code over the fingerprints. The user keeps it outside the project."""
    return digest(metadata)[:16]


def main():
    seal = sys.argv.pop() if len(sys.argv) == 6 and sys.argv[1] != "write" else None
    if len(sys.argv) != 5 or sys.argv[1] not in ("write", "verify", "verify-unit"):
        print("usage: fingerprint.py <write|verify|verify-unit> <module.py|unit.json> <cases.jsonl> <metadata.json> [seal]",
              file=sys.stderr)
        return 2
    action, module_path, cases_path, metadata_path = sys.argv[1:]
    try:
        if action == "verify-unit":
            unit = json.loads(Path(module_path).read_text(encoding="utf-8"))
            module_path = unit["module"]
            action = "verify"
        current = {"version": 1, "source_sha256": digest(module_path),
                   "cases_sha256": digest(cases_path)}
        metadata = Path(metadata_path)
        if action == "write":
            metadata.parent.mkdir(parents=True, exist_ok=True)
            metadata.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
            print("recording fingerprints saved")
            print(f"seal: {seal_of(metadata)}  (keep it yourself; gate asks for it)")
            return 0
        if not metadata.is_file():
            print("recording has no integrity metadata; record it again", file=sys.stderr)
            return 1
        if seal is not None and seal != seal_of(metadata):
            print("seal does not match: the recording was written again or the code is wrong", file=sys.stderr)
            return 1
        saved = json.loads(metadata.read_text(encoding="utf-8"))
        if saved.get("version") != 1:
            print("unsupported recording metadata version", file=sys.stderr)
            return 1
        if saved.get("source_sha256") != current["source_sha256"]:
            print("recording is stale: original Python source changed", file=sys.stderr)
            return 1
        if saved.get("cases_sha256") != current["cases_sha256"]:
            print("recording was modified: case file changed", file=sys.stderr)
            return 1
        print("recording source and cases are unchanged")
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"fingerprint: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
