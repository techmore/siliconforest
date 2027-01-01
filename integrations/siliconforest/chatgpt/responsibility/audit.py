#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check Codex's direct strong imports and the guest libSystem re-export."""
import argparse
from pathlib import Path
import re
import subprocess


def output(*args):
    return subprocess.check_output(args, text=True)


def exports(binary):
    trie = output('llvm-objdump', '--macho', '--exports-trie', binary)
    return set(re.findall(r'^0x[0-9a-fA-F]+\s+(\S+)', trie, re.M))


def reexports(binary):
    dylibs = output('llvm-objdump', '--macho', '--dylibs-used', binary)
    return set(re.findall(r'^\s+(/usr/lib/\S+) \(.*?, reexport\)$', dylibs, re.M))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('guest_root', type=Path)
    parser.add_argument('codex', type=Path)
    parser.add_argument('prefix', type=Path)
    args = parser.parse_args()
    original = args.guest_root / 'usr/lib/libSystem.B.dylib'
    private = args.prefix / 'lib/libSystem.B.dylib'
    required = set(re.findall(r'^\s*\(undefined\) external (\S+) \(from libSystem\)$',
                              output('llvm-nm', '-um', args.codex), re.M))
    libs = reexports(original)
    if not required or libs != {'/usr/lib/system/libdyld.dylib'}:
        parser.error('unexpected reference data')
    if reexports(private) != libs:
        parser.error('re-exports changed')
    shared = set().union(*(exports(args.guest_root / lib[1:]) for lib in libs))
    before, after = exports(original), exports(private)
    missing = required - shared - before
    print(f'{len(required)} strong imports, {len(before)} original and {len(after)} private exports')
    print('Original gaps', *sorted(missing))
    print('Remaining gaps', *sorted(required - shared - after))
    added = {'_responsibility_get_pid_responsible_for_pid', '__dirhelper',
             '_getsectdata', '___atomic_load', '___atomic_store'}
    if not before or not before <= after or after - before != added or not added <= missing:
        parser.error('baseline regression, absent import or unrelated exports')


if __name__ == '__main__':
    main()
