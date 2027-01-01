"""Compare actual arm64 Codex chained imports against each AppKit export trie."""
from pathlib import Path
import argparse
import re
import subprocess


def dump(path, option):
    return subprocess.check_output(['llvm-objdump', '--macho', '--arch=arm64', option, path], text=True)


def dependencies(client):
    libs = [line.split(' (compatibility version')[0].strip()
            for line in dump(client, '--dylibs-used').splitlines() if ' (compatibility version' in line]
    if not libs or not libs[0].endswith('/Codex Framework'):
        raise ValueError('Expected a Codex Framework dylib')
    target = '/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit'
    if libs.count(target) != 1 or 'LC_DYLD_INFO' in dump(client, '--private-headers'):
        raise ValueError('Unexpected client load commands')
    records = dump(client, '--chained-fixups')
    items = re.findall(r'lib_ordinal\s*=\s*(-?\d+)[^\n]*\n\s*weak_import\s*=\s*([01])\s*'
                       r'name_offset\s*=\s*\d+ \(([^\n]+)\)', records)
    if not items or re.findall(r'imports_count\s*=\s*(\d+)', records) != [str(len(items))]:
        raise ValueError('Incomplete chained import parse')
    required, weak = set(), set()
    for ordinal, flag, name in items:
        if int(ordinal) == libs.index(target):
            (weak if flag == '1' else required).add(name)
    if not required:
        raise ValueError('No required AppKit imports found')
    print(f'{len(items)} chained records, {len(required)} strong and {len(weak)} weak AppKit names')
    return required, weak


def exports(path):
    rows = dump(path, '--exports-trie')
    names = set(re.findall(r'^(?:0x[\da-fA-F]+|\[re-export\])\s+(\S+)', rows, re.M))
    if '_NSApp' not in names:
        raise ValueError('Expected an AppKit export trie')
    return names


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', type=Path)
    parser.add_argument('images', type=Path, nargs='+', help='baseline(s) followed by candidate AppKit')
    args = parser.parse_args()
    required, weak = dependencies(args.client)
    for image in args.images:
        names = exports(image)
        missing = required - names
        print(f'{image}: {len(missing)} strong gaps, {len(weak - names)} weak gaps')
        for symbol in sorted(missing):
            print(' ', symbol)
    raise SystemExit(1 if missing else 0)
