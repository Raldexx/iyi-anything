# Installation

## From a release

1. Install [iyi 0.22.0](https://github.com/iyilang/iyi/releases/tag/v0.22.0) and Python 3. For
   JavaScript or TypeScript also Node 22.15 or newer (23.6 or newer for TypeScript).
   On Windows, iyi also needs the Visual C++ build tools ("Desktop development with C++").
2. Download the zip for your system from the releases page and extract it anywhere.
3. Run `iyi-anything doctor`. It says what is missing. Set `PYTHON`, `NODE` or `IYI` to a full path
   if a program is not on PATH. On Windows `PYTHON` is usually needed: `$env:PYTHON="python"`.

The Linux build is made on the current Ubuntu and may not run on much older systems.

## From source

```bash
git clone https://github.com/Raldexx/iyi-anything
cd iyi-anything
iyi build iyi-anything.iyi -o iyi-anything    # Windows: -o iyi-anything.exe
npm ci                                        # JavaScript and TypeScript only
```
