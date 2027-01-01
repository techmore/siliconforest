"""Verify Vision imports and the private single-image extension on Linux."""
import argparse
import os
from pathlib import Path
import subprocess


def audit(codex, baseline, prefix):
    nm = os.getenv("LLVM_NM", "llvm-nm")
    def symbols(*args):
        return subprocess.check_output([nm, "--arch=arm64", *args], text=True).splitlines()
    imports = {row.split()[2] for row in symbols("-um", codex)
               if "(from Vision)" in row and " weak " not in row}
    if not imports or "_OBJC_CLASS_$_VNDetectBarcodesRequest" not in imports:
        raise ValueError("Codex Vision imports not found")
    provider = prefix / "Frameworks/Vision.framework/Versions/A/Vision"
    before, after = set(symbols("-gUj", baseline)), set(symbols("-gUj", provider))
    if (imports | before) - after:
        raise ValueError(f"lost or unresolved symbols {(imports | before) - after}")
    print(f"all {len(imports)} strong imports and {len(before)} baseline exports present")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("codex", "baseline", "prefix"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    audit(args.codex, args.baseline, args.prefix)
