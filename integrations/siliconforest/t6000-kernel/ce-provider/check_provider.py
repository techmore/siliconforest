#!/usr/bin/env python3
"""Check candidate CE V2 headers and registration evidence without running code."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

CONTRACT = Path(__file__).with_name("contract.c")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xnu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--kdk", type=Path, help="optional local KDK_26.5.kdk")
    parser.add_argument("--provider", type=Path, help="thin ARM64 Mach-O object or kext")
    args = parser.parse_args()
    if not (args.sdk / "usr/include").is_dir():
        parser.error("expected an unpacked MacOSX.sdk")
    sources = [args.xnu / name for name in ("osfmk/arm/pmap/pmap.c", "bsd/kern/ubc_subr.c")]
    consumers = "\n".join(path.read_text() for path in sources)
    required = set(re.findall(r"libCoreEntitlements->(\w+)", consumers))
    covered = set(re.findall(r"api->(\w+)", CONTRACT.read_text()))
    if required != covered:
        parser.error(f"update contract for changed XNU methods: {sorted(required ^ covered)}")
    print(f"Checking {len(required)} pinned dispatch operations", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        ce = Path(tmp) / "CoreEntitlements"
        shutil.copytree(args.xnu / "EXTERNAL_HEADERS/CoreEntitlements", ce,
                        ignore=shutil.ignore_patterns("V2"))
        api = args.xnu / "EXTERNAL_HEADERS/CoreEntitlements/V2"
        kernel = api / "Kernel.h"
        if args.kdk:
            lib = args.kdk / "System/Library"
            api = lib / "Frameworks/Kernel.framework/Versions/A/PrivateHeaders/platform/CoreEntitlements/V2"
            kernel = lib / "KernelSupport/CoreEntitlements/V2/Kernel.h"
        for header in (api / "API.h", kernel):
            if not header.is_file():
                parser.error(f"missing {header}")
        ce.chmod(0o700)
        (ce / "V2").mkdir()
        for header in api.glob("*.h"):
            if header.name != "Kernel.h":
                shutil.copyfile(header, ce / "V2" / header.name)
        shutil.copyfile(kernel, ce / "V2/Kernel.h")
        command = ["clang", "--target=arm64-apple-macos26.5", "-ffreestanding", "-fblocks",
                   "-DKERNEL=1", "-DKERNEL_PRIVATE=1", "-DXNU_KERNEL_PRIVATE=1",
                   "-isysroot", args.sdk, "-I", tmp, "-fsyntax-only", "-Werror",
                   "-ferror-limit=4", CONTRACT]
        headers = subprocess.run(command).returncode == 0
    print("Header contract:", "PASS" if headers else "BLOCKED")
    if not args.provider:
        print("Registration: BLOCKED (supply --provider)")
        return 1
    with args.provider.open("rb") as f:
        if f.read(8) != bytes.fromhex("cf fa ed fe 0c 00 00 01"):
            parser.error("expected a thin little-endian ARM64 Mach-O provider")
    symbols = subprocess.check_output(["llvm-nm", "-guj", args.provider], text=True)
    referenced = "_amfi_core_entitlements_register" in symbols.splitlines()
    print("AMFI registration import:", "present" if referenced else "MISSING")
    return 0 if headers and referenced else 1


if __name__ == "__main__":
    raise SystemExit(main())
