"""Verify private metadata, preserve existing exports and report CLI gaps."""
import argparse
import os
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent


def exports(path):
    return set(subprocess.check_output([os.environ.get('NM', 'llvm-nm'), '-gjU', path],
                                       text=True).splitlines())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('--baseline', type=Path, help='existing guest Security binary')
    args = parser.parse_args()
    binary = args.prefix / 'Frameworks/Security.framework/Security'
    data = binary.read_bytes()
    if data[:8] != bytes.fromhex('cffaedfe0c000001'):
        raise SystemExit('Expected ARM64 Mach-O')
    metadata = re.findall(r'SEC_CONST_DECL \((\w+), "([^"]+)"\);',
                          (HERE / 'metadata.inc').read_text())
    symbols = exports(binary)
    required = set((HERE / 'imports').read_text().splitlines())
    additions = {'_' + name for name, _ in metadata}
    if len(additions) != 3 or not additions <= (symbols & required):
        raise SystemExit('Expected all three CLI constants')
    for name, value in metadata:
        if value.encode() + b'\0' not in data:
            raise SystemExit('Missing string for ' + name)
    if args.baseline:
        old = exports(args.baseline)
        if old - symbols:
            raise SystemExit('Lost existing exports: ' + ', '.join(sorted(old - symbols)))
        print('New exports:', ', '.join(sorted(symbols - old)))
    missing = sorted(required - symbols)
    print(f'{len(required & symbols)} of {len(required)} CLI Security imports present')
    print('Unresolved:', ', '.join(missing))
    if any(s.startswith('_k') for s in missing):
        raise SystemExit('Still missing constant exports')


if __name__ == '__main__':
    main()
