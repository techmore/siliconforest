#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Host-only checks of the opt-in T6000 early console patch. See README.md.

  python3 integrations/siliconforest/t6000-console/test_t6000_console.py -v

Needs git and clang (CLANG). m1_progress_entry.inc comes entirely from the lab patches, so it is
assembled here without a kernel source, and its instruction words are interpreted in Python against
a simulated UART. No target instruction is executed and no device memory is opened.

  SF_T6000_XNU=<base tree>/src/Kernel/xnu   adds PinnedSourceTests (also needs GNU make, MAKE)
  SF_T6000_DEVICE_TREE=/proc/device-tree    adds DeviceTreeTests, on a J314s running Linux
"""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools import m1_host_inventory as inv  # noqa: E402
from tools import t6000_kernel_config as cfg  # noqa: E402

PATCH = HERE / 'kernel-patches/0001-xnu-t6000-early-console-selection.patch'
ENTRY = 'osfmk/arm64/m1_progress_entry.inc'
CLANG, MAKE = os.environ.get('CLANG', 'clang'), os.environ.get('MAKE', 'make')
XNU, DEVICE_TREE = os.environ.get('SF_T6000_XNU'), os.environ.get('SF_T6000_DEVICE_TREE')
T8103, T6000 = '-DARM64_BOARD_CONFIG_T8103', '-DARM64_BOARD_CONFIG_T6000'
LAB = ('-DDARWIN_LAB_M1_BRINGUP=1', '-DDEVELOPMENT=1')
OPT_IN = '-DDARWIN_LAB_T6000_EARLY_CONSOLE=1'
MESSAGE = b'DARWIN_LAB_M1_BRINGUP checkpoint=start_first_cpu next=bootstrap_tables\r\n'
UTRSTAT, UTXH = 0x10, 0x20
TXFE, TXE = 1 << 1, 1 << 2


def uart0(fixture_or_tree):
    """(SoC, uart0 address) from a device tree. uart0 is found by its interrupt."""
    facts = inv.load(fixture_or_tree)
    found = [item for item in facts['services']['uart'] if item['irq'] == {'apple,t8103': 605,
                                                                           'apple,t6000': 1097}[facts['soc']]]
    if len(found) != 1 or found[0]['compatible'] != 'apple,s5l-uart':
        raise AssertionError(f'No single uart0: {found}')
    return facts['soc'], int(found[0]['base'], 16)


def midr(part, implementer=0x61):
    # The variant, architecture and revision fields of a real M1 Pro core (0x612f0240).
    return implementer << 24 | 0x2f0000 | part << 4


def apply(work, patch):
    # git apply skips every path without an error inside a repository's subdirectory.
    env = {**os.environ, 'GIT_CEILING_DIRECTORIES': str(work.parent)}
    subprocess.run(['git', 'apply', f'--include={cfg.PREFIX}{ENTRY}', str(patch)],
                   cwd=work, env=env, check=True, capture_output=True)


def text_section(data):
    """__text of a single-segment Mach-O object, which must need no relocation."""
    magic, _, _, filetype, commands, _, _, _ = struct.unpack_from('<8I', data)
    if (magic, filetype) != (0xfeedfacf, 1):
        raise AssertionError('Not a 64-bit Mach-O object')
    offset = 32
    for _ in range(commands):
        command, size = struct.unpack_from('<2I', data, offset)
        if command == 0x19:
            for index in range(struct.unpack_from('<I', data, offset + 64)[0]):
                at = offset + 72 + 80 * index
                if data[at:at + 16].rstrip(b'\0') == b'__text':
                    length, start, _, _, relocations = struct.unpack_from('<Q4I', data, at + 40)
                    if relocations:
                        raise AssertionError('Unresolved references')
                    return data[start:start + length]
        offset += size
    raise AssertionError('No __text')


def signed(value, bits):
    return value - (1 << bits) if value >> bits - 1 else value


def interpret(code, midr_value, status=TXFE | TXE, limit=1 << 23):
    """Run the assembled block; return its device accesses and the registers it wrote.

    Implements exactly the instructions this block may contain and raises on any other. Code is at
    address 0, and any access outside it is a device access. Falling off the end is the one exit.
    """
    words = struct.unpack(f'<{len(code) // 4}I', code)
    regs, written, loads, stores = [0] * 32, set(), set(), []
    pc = steps = 0
    zero = False

    def put(register, value):
        written.add(register)
        regs[register] = value & (1 << 64) - 1

    while pc != len(code):
        steps += 1
        if steps > limit:
            raise AssertionError('Did not terminate')
        w = words[pc // 4]
        rd, rn, following = w & 31, w >> 5 & 31, pc + 4
        if w & 0xff800000 == 0xd2800000:                                    # movz
            put(rd, (w >> 5 & 0xffff) << 16 * (w >> 21 & 3))
        elif w & 0xff800000 == 0xf2800000:                                  # movk
            shift = 16 * (w >> 21 & 3)
            put(rd, regs[rd] & ~(0xffff << shift) | (w >> 5 & 0xffff) << shift)
        elif w & 0x9f000000 == 0x10000000:                                  # adr
            put(rd, pc + signed((w >> 5 & 0x7ffff) << 2 | w >> 29 & 3, 21))
        elif w & 0xffffffe0 == 0xd5380000:                                  # mrs MIDR_EL1
            put(rd, midr_value)
        elif w & 0xffc00000 == 0xd3400000 and w >> 10 & 63 >= w >> 16 & 63:  # ubfx
            low, high = w >> 16 & 63, w >> 10 & 63
            put(rd, regs[rn] >> low & (1 << high - low + 1) - 1)
        elif w & 0xffc00000 == 0xf1000000:                                  # subs/cmp, immediate
            value = regs[rn] - (w >> 10 & 0xfff)
            zero = value == 0
            if rd != 31:
                put(rd, value)
        elif w & 0xffe00c00 == 0x38400400:                                  # ldrb, post-indexed
            if not 0 <= regs[rn] < len(code):
                raise AssertionError(f'Byte load from {regs[rn]:#x}')
            put(rd, code[regs[rn]])
            put(rn, regs[rn] + signed(w >> 12 & 0x1ff, 9))
        elif w & 0xffc00000 == 0xb9400000:                                  # ldr w
            loads.add(regs[rn] + (w >> 10 & 0xfff) * 4)
            put(rd, status)
        elif w & 0xffc00000 == 0xb9000000:                                  # str w
            stores.append((regs[rn] + (w >> 10 & 0xfff) * 4, regs[rd] & 0xffffffff))
        elif w & 0xff000000 == 0x34000000:                                  # cbz w
            if not regs[rd] & 0xffffffff:
                following = pc + 4 * signed(w >> 5 & 0x7ffff, 19)
        elif w & 0xff000000 == 0x37000000:                                  # tbnz, bit 0-31
            if regs[rd] >> (w >> 19 & 31) & 1:
                following = pc + 4 * signed(w >> 5 & 0x3fff, 14)
        elif w & 0xff00001f == 0x54000001:                                  # b.ne
            if not zero:
                following = pc + 4 * signed(w >> 5 & 0x7ffff, 19)
        elif w & 0xfc000000 == 0x14000000:                                  # b
            following = pc + 4 * signed(w & 0x3ffffff, 26)
        elif w != 0xd5033f9f:                                               # dsb sy
            raise AssertionError(f'Unexpected instruction {w:#010x} at {pc:#x}')
        if not 0 <= following <= len(code):
            raise AssertionError('Branch out of the block')
        pc = following
    return loads, stores, written


class EntryTests(unittest.TestCase):
    """The assembled m1_progress_entry.inc."""

    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix='t6000-console-')
        cls.addClassCleanup(directory.cleanup)
        cls.trees = {}
        for name in ('before', 'after'):
            work = Path(directory.name).resolve() / name
            work.mkdir()
            for patch in cfg.LAB_PATCHES[:2]:
                apply(work, ROOT / patch)
            if name == 'after':
                apply(work, PATCH)
            cls.trees[name] = work / cfg.PREFIX / ENTRY

    def assemble(self, *flags, tree='after'):
        output = self.trees[tree].with_suffix('.o')
        output.unlink(missing_ok=True)
        result = subprocess.run([CLANG, '--target=arm64-apple-macos', '-mcpu=apple-m1', '-c', '-x',
                                 'assembler-with-cpp', *flags, str(self.trees[tree]), '-o', str(output)],
                                capture_output=True, text=True, timeout=60)
        if result.returncode:
            self.assertIn('error:', result.stderr)
            return result.stderr
        return text_section(output.read_bytes())

    def assertRefused(self, *flags):
        result = self.assemble(*flags)
        self.assertIsInstance(result, str, 'It assembled')
        self.assertIn('#error', result)

    def test_t8103_bytes_are_unchanged(self):
        for kernel in ('-DDEVELOPMENT=1', '-DDEBUG=1'):
            for extra in ((), (OPT_IN,)):
                flags = (T8103, LAB[0], kernel, *extra)
                before = self.assemble(*flags, tree='before')
                self.assertIsInstance(before, bytes, before)
                self.assertEqual(before, self.assemble(*flags))

    def test_t6000_differs_from_t8103_only_before_the_shared_code(self):
        donor, code = self.assemble(T8103, *LAB), self.assemble(T6000, *LAB, OPT_IN)
        self.assertIsInstance(code, bytes, code)
        self.assertEqual(len(code) - len(donor), 7 * 4)
        self.assertEqual(code[9 * 4:], donor[2 * 4:])

    def test_message_goes_to_uart0_of_the_device_tree(self):
        for fixture, flags, parts in (('t8103-j293', (T8103, *LAB), (0x22, 0x23)),
                                      ('t6000-j314s', (T6000, *LAB, OPT_IN), (0x24, 0x25))):
            path = ROOT / f'fixtures/apple-platform/{fixture}.json'
            _, base = uart0(path)
            self.assertEqual([int(p, 16) for p in inv.load(path)['cpus']['midr_parts']], list(parts))
            code = self.assemble(*flags)
            for part in parts:
                loads, stores, written = interpret(code, midr(part))
                self.assertEqual(loads, {base + UTRSTAT})
                self.assertEqual({address for address, _ in stores}, {base + UTXH})
                self.assertEqual(bytes(value for _, value in stores), MESSAGE)
                self.assertLessEqual(written, {1, 2, 3, 4, 5})

    def test_other_cores_touch_no_device(self):
        code = self.assemble(T6000, *LAB, OPT_IN)
        others = [midr(part) for part in range(0x1000) if part not in (0x24, 0x25)]
        others += [0, (1 << 32) - 1, midr(0x24, implementer=0x41), midr(0x25, implementer=0x60)]
        for value in others:
            loads, stores, _ = interpret(code, value)
            self.assertEqual((loads, stores), (set(), []), hex(value))

    def test_a_dead_uart_is_polled_a_bounded_number_of_times(self):
        loads, stores, _ = interpret(self.assemble(T6000, *LAB, OPT_IN), midr(0x24), status=0)
        self.assertEqual((loads, stores), ({0x39b200000 + UTRSTAT}, []))

    def test_everything_else_is_refused(self):
        self.assertRefused(*LAB)                                      # no board
        self.assertRefused(*LAB, OPT_IN)
        self.assertRefused(T6000, *LAB)                               # no opt-in
        self.assertRefused(T6000, *LAB, OPT_IN[:-1] + '0')
        self.assertRefused(T6000, LAB[1], OPT_IN)                     # no lab bring-up
        self.assertRefused(T6000, LAB[0], OPT_IN)                     # RELEASE
        self.assertRefused(T8103, LAB[0])
        self.assertRefused(T8103, T6000, *LAB, OPT_IN)                # two boards
        for board in ('T6001', 'T6002', 'T6020', 'T6030', 'T6031', 'T6041', 'T6050', 'T8101', 'T8112',
                      'T8122_T8130', 'T8132', 'T8142', 'VIRT', 'VMAPPLE'):
            self.assertRefused(f'-DARM64_BOARD_CONFIG_{board}', *LAB, OPT_IN)


class OptInTests(unittest.TestCase):
    def test_no_other_code_names_the_patch_or_its_switch(self):
        result = subprocess.run(['git', 'grep', '-lE', 'DARWIN_LAB_T6000_EARLY_CONSOLE|t6000-console|'
                                 't6000-early-console', '--', ':!*.md'], cwd=ROOT, capture_output=True, text=True)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        prefix = HERE.relative_to(ROOT).as_posix() + '/'
        self.assertEqual([name for name in result.stdout.splitlines() if not name.startswith(prefix)], [])


if XNU:
    class PinnedSourceTests(unittest.TestCase):
        """start.s of the pinned kernel, preprocessed the way tools/t6000_kernel_config.py does it."""

        def collect(self, config, patched, *extra):
            entry, prepare, run = [], cfg.prepare, cfg.run

            def prepare_patched(xnu, work, env):
                tree = prepare(xnu, work, env)
                if patched:
                    apply(work, PATCH)
                return tree

            def run_recorded(args, cwd, env):
                result = run([*args, *extra] if '-E' in args else args, cwd, env)
                if args[-1].endswith('/' + cfg.START):
                    entry.append([line for line in result.stdout.splitlines() if line.strip()])
                return result

            with mock.patch.object(cfg, 'prepare', prepare_patched), mock.patch.object(cfg, 'run', run_recorded):
                evidence = cfg.collect(Path(XNU).resolve(), config, CLANG, MAKE)
            self.assertEqual(len(entry), 1)
            return evidence, entry[0]

        def test_t8103_start_is_unchanged(self):
            before, after = self.collect('T8103', False), self.collect('T8103', True)
            self.assertEqual(before[0]['errors'][cfg.START], [])
            self.assertIn('movz x1, #0x3520, lsl #16', [line.strip() for line in before[1]])
            self.assertEqual(before, after)

        def test_t6000_start_needs_the_opt_in(self):
            self.assertEqual(len(self.collect('T6000', True)[0]['errors'][cfg.START]), 1)

        def test_opt_in_changes_the_console_and_nothing_else(self):
            before, _ = self.collect('T6000', True)
            after, entry = self.collect('T6000', True, OPT_IN)
            self.assertEqual(after['errors'][cfg.START], [])
            self.assertEqual(len(after['errors'][cfg.CACHES]), 1)
            text = [line.strip() for line in entry]
            self.assertIn('movz x1, #0x9b20, lsl #16', text)
            self.assertNotIn('movz x1, #0x3520, lsl #16', text)
            for evidence in (before, after):
                del evidence['errors'][cfg.START]
            self.assertEqual(before, after)


if DEVICE_TREE:
    class DeviceTreeTests(unittest.TestCase):
        """A real J314s, through the property allowlist of tools/m1_host_inventory.py."""

        def test_uart0_is_where_the_fixture_says(self):
            facts = inv.load(Path(DEVICE_TREE))
            self.assertEqual(facts['board'], 'apple,j314s')
            self.assertEqual(uart0(Path(DEVICE_TREE)), ('apple,t6000', 0x39b200000))
            self.assertEqual(uart0(Path(DEVICE_TREE)), uart0(ROOT / 'fixtures/apple-platform/t6000-j314s.json'))
            if facts['cpus']['midr_parts'] is not None:
                self.assertEqual(facts['cpus']['midr_parts'], ['0x24', '0x25'])


if __name__ == '__main__':
    unittest.main()
