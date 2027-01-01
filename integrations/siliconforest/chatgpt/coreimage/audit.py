"""Verify CoreImage imports and the private single-image extension on Linux."""
import argparse
import os
from pathlib import Path
import subprocess


def audit(codex, baseline, prefix):
    nm = os.getenv("LLVM_NM", "llvm-nm")
    def symbols(*args):
        return subprocess.check_output([nm, "--arch=arm64", *args], text=True).splitlines()
    imports = {row.split()[2] for row in symbols("-um", codex)
               if "(from CoreImage)" in row and " weak " not in row}
    if not imports or "_OBJC_CLASS_$_CIDetector" not in imports:
        raise ValueError("Codex CoreImage imports not found")
    provider = prefix / "Frameworks/CoreImage.framework/Versions/A/CoreImage"
    before, after = set(symbols("-gUj", baseline)), set(symbols("-gUj", provider))
    quartz = baseline.parents[3] / "QuartzCore.framework/Versions/A/QuartzCore"
    retained = quartz.with_suffix(".pd")
    for image, target in ((provider, quartz), (quartz, retained)):
        libs = subprocess.check_output([str(Path(nm).with_name("llvm-objdump")), "--macho", "--dylibs-used", image], text=True)
        if not any(line.strip().startswith("/System/Library/Frameworks/QuartzCore.framework/Versions/A/" + target.name + " ")
                   and "reexport" in line for line in libs.splitlines()):
            raise ValueError(f"missing reexport from {image} to {target}")
    image_class = "_OBJC_CLASS_$_CIImage"
    if image_class in after or image_class not in symbols("-gUj", retained):
        raise ValueError("missing or duplicated retained image class")
    after.add(image_class)
    if (imports | before) - after:
        raise ValueError(f"lost or unresolved symbols {(imports | before) - after}")
    print(f"all {len(imports)} strong imports and {len(before)} baseline exports present")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("codex", "baseline", "prefix"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    audit(args.codex, args.baseline, args.prefix)
