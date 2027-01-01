"""Verify strong Codex Metal imports and preserve the pinned guest export surface."""
import argparse
import os
from pathlib import Path
import subprocess

GAPS = {"_MTLCommonCounterSetTimestamp", "_MTLCommonCounterTimestamp",
        "_OBJC_CLASS_$_MTLBlitPassDescriptor"}


def audit(codex, baseline, prefix):
    nm = os.getenv("LLVM_NM", "llvm-nm")
    def symbols(*args):
        return subprocess.check_output([nm, "--arch=arm64", *args], text=True).splitlines()
    imports = {row.split()[2] for row in symbols("-um", codex)
               if "(from Metal)" in row and " weak " not in row}
    provider = prefix / "Frameworks/Metal.framework/Versions/A/Metal"
    before, after = set(symbols("-gUj", baseline)), set(symbols("-gUj", provider))
    if imports - before != GAPS:
        raise ValueError(f"unexpected baseline gaps {imports - before}")
    if (imports | before) - after:
        raise ValueError(f"lost or unresolved symbols {(imports | before) - after}")
    print(f"all {len(imports)} strong imports and {len(before)} baseline exports present")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("codex", "baseline", "prefix"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    audit(args.codex, args.baseline, args.prefix)
