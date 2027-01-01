"""Check libobjc imports in a local ChatGPT.app, without launching the app."""
import argparse
import os
from pathlib import Path
import subprocess

NM = os.getenv("LLVM_NM", "llvm-nm")
CLAIM = "_objc_claimAutoreleasedReturnValue"


def symbols(*args):
    return subprocess.check_output([NM, "--arch=arm64", *args], text=True).splitlines()


def inspect(app, baseline, prefix):
    before = set(symbols("-gUj", baseline))
    after = set(symbols("-gUj", prefix / "lib/libobjc.A.dylib"))
    if after != before | {CLAIM} or CLAIM in before:
        raise ValueError("unexpected libobjc baseline or changed export set")
    scanned = clients = 0
    missing = set()
    for binary in app.rglob("*"):
        if binary.is_symlink() or not binary.is_file():
            continue
        with binary.open("rb") as stream:
            magic = stream.read(4)
        if magic not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            continue
        scanned += 1
        rows = symbols("-um", binary)
        required = {row.split()[2] for row in rows if "(from libobjc)" in row and " weak " not in row}
        if CLAIM in required:
            clients += 1
        if required - after:
            print(binary.relative_to(app), sorted(required - after))
            missing |= required - after
    if not clients or missing:
        raise ValueError("no claim clients found or missing strong imports")
    print(f"{scanned} Mach-O images, {clients} claim clients, no missing strong libobjc imports")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("app", "baseline", "prefix"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    inspect(args.app, args.baseline, args.prefix)
