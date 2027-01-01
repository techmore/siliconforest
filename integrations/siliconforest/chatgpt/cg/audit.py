#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare Mach-O exports and Codex's direct imports without launching anything."""
import argparse
from pathlib import Path
import re
import subprocess


def symbols(path, flags):
    return subprocess.check_output(["llvm-nm", flags, path], text=True).splitlines()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("guest", type=Path, help="unpacked guest filesystem root")
    p.add_argument("codex", type=Path, help="original Codex Framework binary")
    p.add_argument("prefix", type=Path)
    args = p.parse_args()
    rel = "Frameworks/CoreGraphics.framework/Versions/A/CoreGraphics"
    original = args.guest / "System/Library" / rel
    built = args.prefix / rel
    baseline = set(symbols(original, "-gjU"))
    current = set(symbols(built, "-gjU"))
    required = {m[1] for line in symbols(args.codex, "-um")
                if (m := re.search(r"external (\S+) \(from CoreGraphics\)$", line))}
    extra_imports = set(symbols(built, "-uj")) - set(symbols(original, "-uj"))
    if not baseline or not required:
        p.error("empty baseline or no direct CoreGraphics imports")
    providers = set()
    for library in ("libSystem.B.dylib", "libCoreFoundation.dylib"):
        output = subprocess.check_output(["llvm-objdump", "--macho", "--exports-trie",
                                          args.guest / "usr/lib" / library], text=True)
        providers.update(re.findall(r"^0x[0-9A-Fa-f]+\s+(\S+)", output, re.M))
    print(f"Baseline {len(baseline)}, private {len(current)}, required {len(required)}")
    print("New imports", *sorted(extra_imports))
    failures = (required - current) | (baseline - current) | (extra_imports - providers)
    if failures:
        raise SystemExit("Missing symbols " + ", ".join(sorted(failures)))


if __name__ == "__main__":
    main()
