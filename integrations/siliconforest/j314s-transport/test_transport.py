# SPDX-License-Identifier: MIT
"""Read sf/kernel.bin through the stage's file transport from a GPT and FAT32 image.

The image comes from sfdisk, mkfs.fat and mcopy. Damage is applied in memory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import mmap
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

BLOCK = 4096
START, SECTORS = 256, 280 << 8  # 280 MiB, enough clusters for FAT32
UUID = '5f314000-0314-4314-8314-000000000314'
OTHER = '5f314000-0314-4314-8314-000000000315'
COMPLETE, TIMEOUT, STATUS_ERROR, WRONG_TAG, SHORT, EMPTY = range(6)
END = 0x0fffffff
NOT_READ = 'PDSF: could not read sf/kernel.bin'
NOT_VERIFIED = 'PDSF: expected one verified PDSF payload envelope'
UNCERTAIN = 'heap-use-after-free'


class Disk:
    """The image, and the few FAT32 and GPT fields the cases change."""

    def __init__(self, path, payload):
        self.path, self.payload = path, payload
        with path.open('wb') as file:
            file.truncate((START + SECTORS + 256) * BLOCK)
        # sfdisk takes the sector size of a regular file from this option only.
        run('sfdisk', '--quiet', '--sector-size', str(BLOCK), str(path), text=(
            f'label: gpt\nfirst-lba: {START}\n'
            f'start={START}, size={SECTORS}, uuid={UUID}, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B\n'
            f'start={START + SECTORS}, size=16, uuid={OTHER}, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4\n'))
        fat = path.with_suffix('.fat')
        with fat.open('wb') as file:
            file.truncate(SECTORS * BLOCK)
        run('mkfs.fat', '-F', '32', '-S', str(BLOCK), '-s', '1', str(fat))
        source = path.with_suffix('.payload')
        source.write_bytes(payload)
        run('mmd', '-i', str(fat), '::sf')
        run('mcopy', '-i', str(fat), str(source), '::sf/boot.bin')  # as installed, before kernel.bin
        run('mcopy', '-i', str(fat), str(source), '::sf/kernel.bin')
        with path.open('r+b') as out, fat.open('rb') as data:
            out.seek(START * BLOCK)
            for block in iter(lambda: data.read(1 << 20), b''):
                out.seek(len(block), 1) if not any(block) else out.write(block)
        with path.open('rb') as file:
            self.data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        base = START * BLOCK
        sector, per_cluster, reserved, fats = struct.unpack_from('<HBHB', self.data, base + 11)
        fat_size, = struct.unpack_from('<I', self.data, base + 36)
        root, = struct.unpack_from('<I', self.data, base + 44)
        assert (sector, per_cluster) == (BLOCK, 1)
        self.fats = [base + (reserved + i * fat_size) * BLOCK for i in range(fats)]
        self.area = base + (reserved + fats * fat_size) * BLOCK
        self.root = self.cluster(root)
        sf = self.entry(self.root, b'SF         ')
        self.sf = self.cluster(self.first(sf))
        self.file = self.entry(self.sf, b'KERNEL  BIN')
        self.chain = [self.first(self.file)]
        while (following := self.next(self.chain[-1])) < 0x0ffffff8:
            self.chain.append(following)
        assert len(self.chain) == -(-len(payload) // BLOCK)
        self.free = [c for c in range(2, fat_size * BLOCK // 4) if c < SECTORS - 2000 and not self.next(c)][-600:]

    def cluster(self, n):
        return self.area + (n - 2) * BLOCK

    def next(self, n):
        return struct.unpack_from('<I', self.data, self.fats[0] + 4 * n)[0] & END

    def entry(self, directory, name):
        found = [o for o in range(directory, directory + BLOCK, 32)
                 if self.data[o:o + 11] == name and self.data[o + 11] != 0x0f]
        assert len(found) == 1, name
        return found[0]

    def first(self, entry):
        high, = struct.unpack_from('<H', self.data, entry + 20)
        low, = struct.unpack_from('<H', self.data, entry + 26)
        return high << 16 | low

    # Each of these returns {offset: bytes}.
    def link(self, n, value):
        return {fat + 4 * n: struct.pack('<I', value) for fat in self.fats}

    def size(self, n):
        return {self.file + 28: struct.pack('<I', n)}

    def root_file(self, name, text=b''):
        """A file in the root. No long name, so the 8.3 name has to match."""
        slot = next(o for o in range(self.root, self.root + BLOCK, 32) if not self.data[o])
        cluster = self.free[0]
        entry = name + b'\x20' + bytes(8) + struct.pack('<HIHI', cluster >> 16, 0, cluster & 0xffff, len(text))
        assert len(entry) == 32
        return {slot: entry, self.cluster(cluster): text, **self.link(cluster, END)}

    def fragment(self):
        """Move every 24th block of the file to the end of the partition, backwards."""
        patch, chain = {}, list(self.chain)
        for target, i in zip(reversed(self.free), range(1, len(chain), 24)):
            at = self.cluster(chain[i])
            patch[self.cluster(target)] = self.data[at:at + BLOCK]
            patch[at] = b'\xee' * BLOCK
            patch.update(self.link(chain[i], 0))
            chain[i] = target
        for here, following in zip(chain, chain[1:] + [END]):
            patch.update(self.link(here, following))
        return patch

    def gpt(self, entries):
        """Change partition entries and make both checksums valid again."""
        table = bytearray(self.data[2 * BLOCK:2 * BLOCK + 128 * 128])
        for offset, value in entries.items():
            table[offset:offset + len(value)] = value
        head = bytearray(self.data[BLOCK:BLOCK + 92])
        assert head[:8] == b'EFI PART' and struct.unpack_from('<II', head, 80) == (128, 128)
        head[88:92] = struct.pack('<I', zlib.crc32(table))
        head[16:20] = bytes(4)
        head[16:20] = struct.pack('<I', zlib.crc32(head))
        return {2 * BLOCK: bytes(table), BLOCK: bytes(head)}


def run(*args, text=None):
    result = subprocess.run(args, input=text, text=True, capture_output=True)
    if result.returncode:
        raise AssertionError(f'{args}: {result.stdout}{result.stderr}')


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.dir = Path(temporary.name)
        cls.payload = (OPTIONS.programs / 'transport.bin').read_bytes()
        cls.disk = Disk(cls.dir / 'disk.img', cls.payload)
        cls.cases = 0

    def patches(self, patch):
        type(self).cases += 1
        path = self.dir / f'patch-{self.cases}'
        with path.open('w') as file:
            for offset, value in patch.items():
                file.writelines(f'{offset + i} {byte:x}\n' for i, byte in enumerate(value)
                                if self.disk.data[offset + i] != byte)
        return path

    def read(self, patch=None, uuid=UUID, command=0, mode=COMPLETE, program='reader'):
        patches = patch if isinstance(patch, Path) else self.patches(patch or {})
        return self.execute([str(x) for x in (
            OPTIONS.qemu, '-cpu', 'max', OPTIONS.programs / program, self.disk.path,
            OPTIONS.programs / 'transport.bin', patches, uuid, command, mode)])

    @staticmethod
    def execute(command):
        result = subprocess.run(command, capture_output=True, timeout=300,
                                env={'ASAN_OPTIONS': 'detect_leaks=0:allocator_may_return_null=1'})
        log = result.stderr.decode(errors='replace')
        return result.returncode, json.loads(result.stdout) if result.returncode == 0 else None, log

    def accepted(self, outcome):
        """Read, verified and refused by the chip check, which nothing here changes."""
        code, r, log = outcome
        self.assertEqual(code, 0, log[-3000:])
        self.assertEqual((r['ret'], r['records'], r['chip_stops'], r['identical'], r['stopped'], r['verdict']),
                         (-1, 1, 1, 1, 1, 'verified'), log[-3000:])
        return r

    def refused(self, outcome, *messages):
        """Refused before the records are looked at, with the controller stopped."""
        code, r, log = outcome
        self.assertEqual(code, 0, log[-3000:])
        self.assertEqual((r['ret'], r['records'], r['chip_stops'], r['stopped_at_end']), (-1, 0, 0, 1), log[-3000:])
        for message in messages:
            self.assertIn(message, log)
        return r

    def test_good_file(self):
        r = self.accepted(self.read())
        fragmented = self.accepted(self.read(self.disk.fragment()))
        self.assertGreater(fragmented['commands'], r['commands'])
        print(f"commands: {r['commands']} contiguous, {fragmented['commands']} fragmented", file=sys.stderr)

    def test_damaged_file_or_filesystem(self):
        d, n, chain = self.disk, len(self.payload), self.disk.chain
        half = len(chain) // 2
        duplicate = d.data[d.file:d.file + 32]
        free_slot = next(o for o in range(d.sf, d.sf + BLOCK, 32) if not d.data[o])
        signature = d.cluster(chain[0])
        cases = {
            'chain ends early': (d.link(chain[half], END), NOT_READ, 'UnexpectedEof'),
            'last block missing': (d.link(chain[-2], END), NOT_READ, 'UnexpectedEof'),
            'size one block too big': (d.size(n + BLOCK), NOT_READ, 'UnexpectedEof'),
            'chain loops': (d.link(chain[half], chain[0]), NOT_VERIFIED, 'bad-signature'),
            'chain enters another file': (d.link(chain[half], d.first(d.entry(d.sf, b'BOOT    BIN')) + 9),
                                          NOT_VERIFIED, 'bad-signature'),
            'size one byte short': (d.size(n - 1), NOT_VERIFIED),
            'size one byte long': (d.size(n + 1), NOT_VERIFIED),
            'size of the envelope only': (d.size(BLOCK), NOT_VERIFIED),
            'size below an envelope': (d.size(100), NOT_VERIFIED),
            'empty file': (d.size(0), NOT_READ, 'InvalidFile'),
            'over 256 MiB': (d.size((256 << 20) + 1), NOT_READ, 'InvalidFile'),
            'a directory': ({d.file + 11: b'\x10'}, NOT_READ, 'InvalidFile'),
            'missing': ({d.file: b'\xe5'}, NOT_READ, 'FileNotFound'),
            'two entries': ({free_slot: duplicate}, NOT_READ, 'AmbiguousFile'),
            'unsigned': ({signature: b'X'}, NOT_VERIFIED),
            'one bit in the last record': ({d.cluster(chain[-1]) + (n - 1) % BLOCK: b'\x01'},
                                           NOT_VERIFIED, 'bad-signature'),
            'no FAT signature': ({START * BLOCK + 510: b'\0\0', START * BLOCK + BLOCK - 2: b'\0\0'}, NOT_READ),
        }
        for name, (patch, *messages) in cases.items():
            with self.subTest(name):
                self.refused(self.read(patch), *messages)

    def test_partition_table(self):
        d = self.disk
        entry = 2 * BLOCK
        cut = START + (d.cluster(d.chain[len(d.chain) // 2]) - START * BLOCK) // BLOCK
        cases = {
            'header checksum': ({BLOCK + 56: bytes([d.data[BLOCK + 56] ^ 1])}, 'InvalidGPTHeader'),
            'table checksum': ({entry + 56: b'\x58'}, 'InvalidGPTHeader'),
            'two partitions with this UUID': (d.gpt({128 + 16: d.data[entry + 16:entry + 32]}), 'DuplicatePartitionUuid'),
            'partition ends inside the file': (d.gpt({40: struct.pack('<Q', cut)}), NOT_READ),
            'partition ends before it starts': (d.gpt({40: struct.pack('<Q', START - 1)}), 'InvalidGPTEntry'),
        }
        for name, (patch, message) in cases.items():
            with self.subTest(name):
                self.refused(self.read(patch), NOT_READ, message)
        self.accepted(self.read(d.gpt({})))
        self.refused(self.read(uuid=UUID[:-1] + '9'), NOT_READ, 'PartitionNotFound')
        self.refused(self.read(uuid=UUID[:-1] + 'x'), NOT_READ, 'BadArgs')
        for uuid in ('-', UUID[:-1]):
            code, r, log = self.read(uuid=uuid)
            self.assertEqual((code, r['ret'], r['commands']), (0, -1, 0))
            self.assertIn('stage 1 named no boot partition', log)

    def test_markers(self):
        # A write would abort the fake controller, so the trial marker is not spent.
        d = self.disk
        proxy = d.root_file(b'AURAPR~1   ')
        name = 'aura-proxy'
        self.refused(self.read(self.long(proxy, name)), 'proxy requests are unsupported')
        trial = d.root_file(b'AURA-TRY   ', b'aura-try 1 sf/boot.bin\n')
        self.refused(self.read(trial), NOT_READ, 'refusing unsupported trial marker')

    def long(self, patch, name):
        """Put a long name in front of the single root entry in patch."""
        slot = min(patch, key=lambda o: o if self.disk.root <= o < self.disk.root + BLOCK else 1 << 60)
        entry = patch.pop(slot)
        total = 0
        for byte in entry[:11]:
            total = ((total & 1) << 7) + (total >> 1) + byte & 0xff
        text = (name.encode('utf-16le') + b'\0\0').ljust(26, b'\xff')
        assert len(text) == 26
        long = b'\x41' + text[:10] + b'\x0f\0' + bytes([total]) + text[10:22] + b'\0\0' + text[22:]
        return {slot: long + entry, **patch}

    def sweep(self, mode):
        """Fail each I/O command of a fragmented read in turn. Returns refused, recovered."""
        fragmented = self.patches(self.disk.fragment())
        commands = range(1, self.accepted(self.read(fragmented))['commands'] + 1)
        with ThreadPoolExecutor(OPTIONS.jobs) as pool:
            outcomes = list(pool.map(lambda n: self.read(fragmented, command=n, mode=mode), commands))
        counts = [0, 0]
        for n, (code, r, log) in zip(commands, outcomes):
            with self.subTest(command=n):
                self.assertEqual(code, 0, log[-3000:])
                if r['records']:
                    self.accepted((code, r, log))
                else:
                    self.refused((code, r, log))
                    if mode in (TIMEOUT, WRONG_TAG):
                        self.assertIn(NOT_READ, log)
                        self.assertEqual(r['commands'], n)  # nothing queued afterwards
                counts[r['records']] += 1
        print(f'{counts[0]} refused, {counts[1]} recovered with identical bytes', file=sys.stderr)
        return counts

    def test_each_command_times_out(self):
        self.assertEqual(self.sweep(TIMEOUT)[1], 0)

    def test_each_command_completes_with_the_wrong_tag(self):
        self.assertEqual(self.sweep(WRONG_TAG)[1], 0)

    def test_each_command_reports_an_error(self):
        self.assertTrue(all(self.sweep(STATUS_ERROR)))

    def test_each_command_writes_half_its_data(self):
        self.assertTrue(all(self.sweep(SHORT)))

    def test_each_command_writes_no_data(self):
        self.assertTrue(self.sweep(EMPTY)[0])

    def test_control_detects_a_freed_buffer(self):
        # The last command of a contiguous read is a bulk read of file data.
        for command in (1, self.accepted(self.read())['commands']):
            for mode in (TIMEOUT, WRONG_TAG):
                with self.subTest(command=command, mode=mode):
                    code, _, log = self.read(command=command, mode=mode, program='frees')
                    self.assertNotEqual(code, 0)
                    self.assertIn(UNCERTAIN, log)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--qemu', type=Path, required=True)
    parser.add_argument('--programs', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    OPTIONS, rest = parser.parse_known_args()
    unittest.main(argv=sys.argv[:1] + rest)
