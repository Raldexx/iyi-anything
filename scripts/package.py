"""Make the release zip: package.py <built tool> <output.zip>. Run 'npm ci' first."""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ["LICENSE", "README.md", "iyi.mod", "package.json", "package-lock.json", "src", "docs", "skills",
           "examples", "node_modules/acorn"]


def main(tool, output):
    missing = [name for name in INCLUDE if not (ROOT / name).exists()]
    if missing:
        sys.exit(f"missing: {', '.join(missing)}")
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(tool, Path(tool).name)  # keeps the executable bit
        for name in INCLUDE:
            path = ROOT / name
            for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
                parts = file.relative_to(ROOT).parts
                if file.is_file() and "__pycache__" not in parts and ".iyi-anything" not in parts:
                    archive.write(file, file.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    main(*sys.argv[1:])
