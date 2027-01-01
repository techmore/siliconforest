"""Compare a local ARM64 Codex Framework's Intents ABI with the private build."""
import argparse
import os
from pathlib import Path
import re
import subprocess

EXPECTED = {"_OBJC_CLASS_$_" + name for name in (
    "INImage", "INInteraction", "INPerson", "INPersonHandle", "INSendMessageIntent")}
SELECTORS = [
    "imageWithImageData:", "initWithValue:type:",
    "initWithPersonHandle:nameComponents:displayName:image:contactIdentifier:customIdentifier:",
    "initWithRecipients:outgoingMessageType:content:speakableGroupName:conversationIdentifier:serviceName:sender:attachments:",
    "initWithIntent:response:", "setDirection:", "donateInteractionWithCompletion:",
]
INSTALL_NAME = "/System/Library/Frameworks/Intents.framework/Versions/A/Intents"


def check(codex, prefix):
    nm = os.getenv("LLVM_NM", "llvm-nm")
    dump = os.getenv("LLVM_OBJDUMP", "llvm-objdump")
    dylib = prefix / "Frameworks/Intents.framework/Intents"
    imports = subprocess.check_output([nm, "-um", codex], text=True)
    required = {line.split()[2] for line in imports.splitlines()
                if "(from Intents)" in line and " weak " not in line}
    exports = subprocess.check_output([nm, "-gU", dylib], text=True)
    names = {line.split()[-1] for line in exports.splitlines() if line.strip()}
    if required != EXPECTED or required - names:
        raise ValueError(f"changed imports {required ^ EXPECTED}, missing exports {required - names}")
    info = subprocess.check_output([dump, "--macho", "--private-header", "--dylib-id", dylib], text=True)
    if INSTALL_NAME not in info.splitlines() or not re.search(r"MH_MAGIC_64\s+ARM64\s+ALL\s+0x00\s+DYLIB", info):
        raise ValueError("unexpected arch, library type or install name")
    for binary in (codex, prefix / "bin/probe"):
        links = subprocess.check_output([dump, "--macho", "--dylibs-used", binary], text=True)
        if INSTALL_NAME + " (compatibility version 1.0.0," not in links:
            raise ValueError(f"unexpected Intents link in {binary}")
    client = subprocess.check_output([dump, "--macho", "--section=__TEXT,__objc_methname", codex])
    provider = dylib.read_bytes()
    for selector in SELECTORS:
        if selector.encode() not in client or selector.encode() + b"\0" not in provider:
            raise ValueError(f"missing selector string {selector}")
    print("ARM64 Intents matches five imports, seven selector strings, install name and compatibility")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("codex", type=Path)
    parser.add_argument("prefix", type=Path)
    args = parser.parse_args()
    check(args.codex, args.prefix)
