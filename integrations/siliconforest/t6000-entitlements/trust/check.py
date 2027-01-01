"""Read-only audit of the two ad-hoc signed ARM64 BaseSystem binaries."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile

FILES = ('sbin/launchd', 'usr/lib/dyld')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def directory(data, name):
    magic, cpu, _, _, count, size = struct.unpack_from('<6I', data)
    require((magic, cpu) == (0xfeedfacf, 0x100000c), 'expected thin ARM64')
    pos = 32
    signatures = []
    for _ in range(count):
        cmd, length = struct.unpack_from('<II', data, pos)
        require(length >= 8 and pos + length <= 32 + size, 'bad load command')
        if cmd == 0x1d:
            require(length == 16, 'unexpected LC_CODE_SIGNATURE')
            signatures.append(struct.unpack_from('<II', data, pos + 8))
        pos += length
    require(pos == 32 + size and len(signatures) == 1, 'missing or ambiguous signature')
    end, length = signatures[0]
    require(pos <= end and end + length == len(data), 'unexpected signed extent')
    require(struct.unpack_from('>5I', data, end) == (0xfade0cc0, length, 1, 0, 20),
            'expected one CodeDirectory and no CMS')
    cd = data[end + 20:]
    magic, size, version, flags, hashes, ident, special, slots, limit = struct.unpack_from('>9I', cd)
    require((magic, size, version, flags) == (0xfade0c02, len(cd), 0x20400, 0x20002),
            'unexpected ad-hoc linker signature profile')
    require(cd[36:40] == bytes((32, 2, 0, 12)) and not special and limit == end and
            slots == (end + 4095) // 4096 and hashes + 32 * slots == size and
            ident == 88 and cd[ident:hashes] == name.encode() + b'\0', 'CodeDirectory layout')
    for i in range(slots):
        page = data[i * 4096:min(end, (i + 1) * 4096)]
        require(hashlib.sha256(page).digest() == cd[hashes + 32*i:hashes + 32*(i+1)],
                f'{name} page {i} digest mismatch')
    return hashlib.sha256(cd).digest()[:20], slots


def compare_segment(segment, expected):
    # Strict single-module profile. Offsets are relative to the DT region.
    count, offset = struct.unpack_from('<II', segment)
    require(count == 1 and offset >= 8 and not any(segment[8:offset]), 'offset table')
    version, uuid, n = struct.unpack_from('<I16sI', segment, offset)
    start = offset + 24
    end = start + 22*n
    require(version == 1 and any(uuid) and n and end <= len(segment) and
            not any(segment[end:]), 'unsupported v1 module size or header')
    prior = b''
    missing = set(expected)
    for digest, kind, flags in struct.iter_unpack('<20sBB', segment[start:end]):
        require(digest > prior, 'unordered or duplicate CDHash')
        prior = digest
        if digest in missing:
            require(kind == 2 and flags == 0, 'unexpected hash type or privilege flags')
            missing.remove(digest)
    require(not missing, 'missing CDHashes: ' + ', '.join(d.hex() for d in missing))


def audit(image, tree):
    hashes = []
    with tempfile.TemporaryDirectory() as tmp:
        for path in FILES:
            name = Path(path).name
            subprocess.run(['debugfs', '-R', f'dump /{path} {name}', image.resolve()],
                           cwd=tmp, check=True)
            data = (Path(tmp) / name).read_bytes()
            digest, pages = directory(data, name)
            require(data == (tree / path).read_bytes(), f'{path} differs from reference')
            print(f'/{path}: identical, ad hoc, {pages} SHA-256 pages, CDHash {digest.hex()}')
            hashes.append(digest)
    return hashes


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('reference', type=Path)
    parser.add_argument('--segment', type=Path)
    args = parser.parse_args()
    hashes = audit(args.image, args.reference)
    if args.segment is None:
        print('No static cache compared. Authenticity unavailable.')
    else:
        compare_segment(args.segment.read_bytes(), hashes)
        print('Both entries present. Cache authenticity and kernel acceptance unverified.')
