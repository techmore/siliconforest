# SPDX-License-Identifier: MIT
"""Build a lab-only kernel fileset with the pinned codeless KPI bundles."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys

import check_collection as check


def assemble(raw, plugins, work):
    work.mkdir()
    # Use the same checked bytes for both validation and assembly.
    (work / "kernel").write_bytes(raw)
    args = ["kc-builder", "-kc-base", f"{check.KC_LINK:x}", "-kernel", "kernel"]
    bundles = sorted(plugins.glob("*.kext"))
    check.require(len(bundles) == 13, "Unexpected pinned KPI bundle set")
    for bundle in bundles:
        info = (bundle / "Info.plist").read_bytes()
        info = info.replace(b"###KERNEL_VERSION_LONG###", b"25.5.0")
        info = info.replace(b"###KERNEL_VERSION_SHORT###", b"25.5")
        check.require(b"###" not in info, "Unexpanded KPI template")
        (work / bundle.name / "Contents").mkdir(parents=True)
        (work / bundle.name / "Contents" / "Info.plist").write_bytes(info)
        args.extend(["-codeless", bundle.name])
    subprocess.run([*args, "-o", "fileset"], cwd=work, check=True)
    return check.bounded_file(work / "fileset")


def reject_virt(parser, data):
    try:
        parser(data)
    except ValueError as exc:
        if str(exc) == "Wrong kernel identity: RELEASE_ARM64_VIRT":
            return
        raise
    raise ValueError("VIRT was incorrectly accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("plugins", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--virt-control", action="store_true")
    args = parser.parse_args()
    raw = check.bounded_file(args.kernel)
    if args.virt_control:
        reject_virt(check.kernel, raw)
    else:
        check.require(check.PARK not in raw, "Diagnostic park")
        version = check.kernel(raw)["version"]
        check.require(version.startswith("Darwin Kernel Version 25.5.0:") and
                      version.endswith("/DEVELOPMENT_ARM64_T6000"),
                      "Expected DEVELOPMENT T6000 for pinned Darwin 25.5.0 KPIs")
    kc = assemble(raw, args.plugins, Path("first"))
    if args.virt_control:
        reject_virt(check.collection, kc)
        check.require(kc == assemble(raw, args.plugins, Path("second")),
                      "VIRT control collections differ")
        report = dict(status="VIRT_NEGATIVE_CONTROL", identical_builds=2,
                      kernel_rejected=True, collection_rejected=True,
                      collection_sha256=check.sha(kc), install_eligible=False)
    else:
        report = check.inspect_pair(raw, kc)
        check.require(report["members"] == 1, "Unexpected executable member")
    report.update(codeless_kpis=13, executable_kexts=0, lab_only=True)
    args.out.mkdir()
    if not args.virt_control:
        (args.out / "kernel").write_bytes(kc)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, struct.error, subprocess.CalledProcessError) as exc:
        sys.exit(f"Packaging blocked: {exc}")
