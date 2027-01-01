#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check Codex's direct strong imports and the guest CoreFoundation re-exports."""
import argparse
from pathlib import Path
import re
import subprocess


def output(*args):
    return subprocess.check_output(args, text=True)


def exports(binary):
    return set(output('llvm-nm', '-gjU', binary).splitlines())


def reexports(binary):
    dylibs = output('llvm-objdump', '--macho', '--dylibs-used', binary)
    return set(re.findall(r'^\s+(/usr/lib/\S+) \(.*?, reexport\)$', dylibs, re.M))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('guest_root', type=Path)
    parser.add_argument('codex', type=Path)
    parser.add_argument('prefix', type=Path)
    args = parser.parse_args()
    rel = 'Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation'
    original = args.guest_root / 'System/Library' / rel
    private = args.prefix / rel
    required = set(re.findall(r'^\s*\(undefined\) external (\S+) \(from CoreFoundation\)$',
                              output('llvm-nm', '-um', args.codex), re.M))
    libs = reexports(original)
    if not required or libs != {'/usr/lib/libFoundation.dylib', '/usr/lib/libCoreFoundation.dylib'}:
        parser.error('unexpected reference data')
    if reexports(private) != libs:
        parser.error('re-exports changed')
    shared = set().union(*(exports(args.guest_root / lib[1:]) for lib in libs))
    before, after = exports(original), exports(private)
    missing = required - shared - before
    print(f'{len(required)} strong imports, {len(before)} original and {len(after)} private exports')
    print('Original gaps', *sorted(missing))
    if not before or not before <= after or missing != after - before:
        parser.error('baseline regression, missing imports or unrelated exports')


if __name__ == '__main__':
    main()
