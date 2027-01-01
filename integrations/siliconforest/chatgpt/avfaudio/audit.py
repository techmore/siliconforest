"""Verify AVFAudio imports and the private single-image extension on Linux."""
import argparse
import os
from pathlib import Path
import subprocess

ADDED = {"_OBJC_CLASS_$_" + name for name in (
    "AVSpeechSynthesisVoice", "AVSpeechUtterance",
    "AVSpeechSynthesizer")}


def audit(codex, baseline, prefix):
    nm = os.getenv("LLVM_NM", "llvm-nm")
    def symbols(*args):
        return subprocess.check_output([nm, "--arch=arm64", *args], text=True).splitlines()
    imports = {row.split()[2] for row in symbols("-um", codex)
               if "(from AVFAudio)" in row and " weak " not in row}
    provider = prefix / "Frameworks/AVFAudio.framework/Versions/A/AVFAudio"
    before, after = set(symbols("-gUj", baseline)), set(symbols("-gUj", provider))
    if imports - before != ADDED:
        raise ValueError(f"unexpected baseline gaps {imports - before}")
    if (imports | before) - after:
        raise ValueError(f"lost or unresolved symbols {(imports | before) - after}")
    companion = prefix / "Frameworks/AVFoundation.framework/Versions/A/AVFoundation"
    duplicate = ADDED.intersection(symbols("-gUj", companion))
    if duplicate:
        raise ValueError(f"duplicate class implementations {duplicate}")
    libs = subprocess.check_output([str(Path(nm).with_name("llvm-objdump")), "--macho", "--dylibs-used", companion], text=True)
    if not any("AVFAudio.framework/" in line and "reexport" in line for line in libs.splitlines()):
        raise ValueError("AVFoundation no longer reexports AVFAudio")
    print(f"all {len(imports)} strong imports and {len(before)} baseline exports present")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("codex", "baseline", "prefix"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    audit(args.codex, args.baseline, args.prefix)
