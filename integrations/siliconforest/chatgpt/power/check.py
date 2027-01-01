"""Only allow the tested load-only power dependencies of ARM64 Codex."""
from pathlib import Path
import re
import subprocess
import sys


def inspect(binary, prefix):
    def dump(option):
        return subprocess.check_output(['llvm-objdump', '--macho', '--arch=arm64', option, binary], text=True)

    libraries = [line.split(' (compatibility version')[0].strip()
                 for line in dump('--dylibs-used').splitlines() if ' (compatibility version' in line]
    if not libraries or not libraries[0].endswith('/Codex Framework'):
        raise ValueError('expected a Codex Framework dylib with an install name')
    records = dump('--chained-fixups')
    count = re.findall(r'imports_count\s*=\s*(\d+)', records)
    ordinals = re.findall(r'lib_ordinal\s*=\s*(-?\d+)', records)
    if count != [str(len(ordinals))] or not ordinals or 'LC_DYLD_INFO' in dump('--private-headers'):
        raise ValueError('incomplete or unsupported import information')
    for name in ('libpmenergy.dylib', 'libpmsample.dylib'):
        path = '/usr/lib/' + name
        if libraries.count(path) != 1 or str(libraries.index(path)) in ordinals:
            raise ValueError('expected load without static imports for ' + name)
        image = prefix / 'lib' / name
        exports = subprocess.check_output(['llvm-nm', '-gjU', image], text=True)
        if exports.strip() or image.read_bytes()[:8] != bytes.fromhex('cffaedfe0c000001'):
            raise ValueError('expected ARM64 image with no exports')
    print(f'{len(ordinals)} chained imports checked, zero power imports')


if __name__ == '__main__':
    inspect(Path(sys.argv[1]), Path(sys.argv[2]))
