# SPDX-License-Identifier: MIT
"""Build a lab-only kernel fileset with the pinned codeless KPI bundles."""
import argparse
import json
import plistlib
from pathlib import Path
import struct
import subprocess
import sys

import check_collection as check


DRIVERS = ("SFArmPlatformExpert", "IOPCIFamily", "IOStorageFamily", "IOHIDFamily", "IONVMEFamily")


def driver_uuid(data, base=0):
    kind, flags, cmds = check.commands(data, base)
    check.require(kind in (8, 11) and bool(flags & 0x80000000) == bool(base),
                  "Expected ARM64 driver bundle")
    _, pos, length = check.one([c for c in cmds if c[0] == check.UUID], "driver UUID")
    uuid = data[pos + 8:pos + length]
    check.require(length == 24 and any(uuid), "Invalid driver UUID")
    return uuid.hex()


def read_drivers(root, graphics=None):
    result = {}
    for name in DRIVERS + (("IOGraphicsFamily",) if graphics else ()):
        bundle = graphics.resolve() if name == "IOGraphicsFamily" else root.resolve() / (name + ".kext")
        info = plistlib.loads(check.bounded_file(bundle / "Contents/Info.plist", 1 << 20))
        ident = ("org.siliconforest.kext." if name == "SFArmPlatformExpert" else "com.apple.iokit.") + name
        check.require(info.get("CFBundleExecutable") == name and info.get("CFBundleIdentifier") == ident,
                      "Unexpected driver identity: " + name)
        for required in info.get("OSBundleLibraries", {}):
            check.require(required.startswith("com.apple.kpi.") or required in result,
                          "Missing earlier driver dependency: " + required)
        binary = check.bounded_file(bundle / "Contents/MacOS" / name)
        result[ident] = dict(path=bundle, uuid=driver_uuid(binary), sha256=check.sha(binary))
    return result


def verify_drivers(kc, drivers):
    found = {}
    for cmd, pos, length in check.commands(kc)[2]:
        if cmd != check.FILESET_ENTRY:
            continue
        _, base, index, _ = struct.unpack_from("<QQII", kc, pos + 8)
        name = kc[pos + index:pos + length].partition(b"\0")[0].decode("ascii")
        if name != "com.apple.kernel":
            found[name] = driver_uuid(kc, base)
    check.require(found == {k: v["uuid"] for k, v in drivers.items()}, "Embedded driver UUID mismatch")


def assemble(raw, plugins, work, drivers=None):
    work.mkdir()
    # Use the same checked bytes for both validation and assembly.
    (work / "kernel").write_bytes(raw)
    args = ["kc-builder", "-kc-base", f"{check.KC_LINK:x}", "-kernel", "kernel"]
    for driver in (drivers or {}).values():
        args.extend(["-kext", str(driver["path"])])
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
    result = subprocess.run([*args, "-o", "fileset"], cwd=work, text=True, stderr=subprocess.PIPE)
    sys.stderr.write(result.stderr)
    result.check_returncode()
    if drivers:
        for line in result.stderr.splitlines():
            if "UNRESOLVED" in line or "panic trampoline" in line:
                check.require(line.strip() == "UNRESOLVED: dyld_stub_binder", line.strip())
        (work / "link.log").write_text(result.stderr)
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--virt-control", action="store_true")
    mode.add_argument("--drivers", type=Path)
    parser.add_argument("--graphics", type=Path, help="explicit rebuilt IOGraphicsFamily.kext")
    args = parser.parse_args()
    if args.graphics and not args.drivers:
        parser.error("--graphics requires --drivers")
    raw = check.bounded_file(args.kernel)
    if args.virt_control:
        reject_virt(check.kernel, raw)
    else:
        check.require(check.PARK not in raw, "Diagnostic park")
        version = check.kernel(raw)["version"]
        check.require(version.startswith("Darwin Kernel Version 25.5.0:") and
                      version.endswith("/DEVELOPMENT_ARM64_T6000"),
                      "Expected DEVELOPMENT T6000 for pinned Darwin 25.5.0 KPIs")
    drivers = read_drivers(args.drivers, args.graphics) if args.drivers else {}
    kc = assemble(raw, args.plugins, Path("first"), drivers)
    if args.virt_control:
        reject_virt(check.collection, kc)
        check.require(kc == assemble(raw, args.plugins, Path("second")),
                      "VIRT control collections differ")
        report = dict(status="VIRT_NEGATIVE_CONTROL", identical_builds=2,
                      kernel_rejected=True, collection_rejected=True,
                      collection_sha256=check.sha(kc), install_eligible=False)
    else:
        report = check.inspect_pair(raw, kc)
        check.require(report["members"] == 1 + len(drivers), "Unexpected executable member")
        if drivers:
            verify_drivers(kc, drivers)
            report["drivers"] = {k: dict(uuid=v["uuid"], sha256=v["sha256"]) for k, v in drivers.items()}
            report["driver_execution_verified"] = False
            report["binder_warnings"] = Path("first/link.log").read_text().count("UNRESOLVED: dyld_stub_binder")
    report.update(codeless_kpis=13, executable_kexts=len(drivers), lab_only=True)
    args.out.mkdir()
    if drivers:
        (args.out / "link.log").write_bytes(Path("first/link.log").read_bytes())
    if not args.virt_control:
        (args.out / "kernel").write_bytes(kc)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, struct.error, subprocess.CalledProcessError) as exc:
        sys.exit(f"Packaging blocked: {exc}")
