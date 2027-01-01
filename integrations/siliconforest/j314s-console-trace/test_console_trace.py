# SPDX-License-Identifier: MIT
"""J314s CPU branch to the launchd denial, its controls, and the UART model alone. QEMU TCG, no hardware."""
from contextlib import chdir
import functools
import json
import os
from pathlib import Path
from struct import unpack_from
import subprocess
import tempfile
import unittest

import console_trace as ct
from console_trace import DENIAL, HERE, ICESTORM, LOW, MESSAGE, POLLS, UART0
from vm import Guest

KERNEL, KC, ROOT, REPLAY, BOOT, EL2 = (Path(os.environ['SF_' + n]).resolve() for n in
                                       ('KERNEL', 'KC', 'ROOT', 'REPLAY', 'BOOT', 'EL2'))
SETUP = [(4, 0x405), (0, 3), (0x28, 12), (8, 7)]    # apple_uart_init: UCON, ULCON, UBRDIV, UFCON
OURS = 'read', 'write', 'midr', 'early_console', 'console'


@functools.cache
def lab():
    ct.pinned(REPLAY, KERNEL, KC, ROOT)
    return ct.Lab(KERNEL, KC, ROOT)


@functools.cache
def resets():
    return ct.reachable(EL2 / 'page_to_arm_init.json', lab().pair['kernel_sha256'], lab().pair['collection_sha256'])


class J314sBranch(unittest.TestCase):
    maxDiff = None

    def check_denial(self, run, reset):
        """The same guest-visible result as the earlier boot record of this pair, enforcement included."""
        known = json.loads(BOOT.read_text())
        self.assertEqual((known['kernel'], known['collection']),
                         (lab().pair['kernel_sha256'], lab().pair['collection_sha256']))
        expected = {k: v for k, v in known['runs'][0].items() if k not in OURS}
        self.assertEqual({k: v for k, v in run.items() if k not in OURS}, expected)
        self.assertEqual(run['stop'], 'LAUNCHD_LOAD_PROTECT')
        self.assertEqual(set(run['enforcement'].values()), {1})
        self.assertEqual((run['read'], run['write']), (hex(reset), hex(reset & ~0xf00000)))

    def check_early(self, console):
        self.assertEqual(console['text'].encode(), MESSAGE)
        self.assertGreater(console['utrstat_reads'], len(MESSAGE) + 1)     # some polls found it busy

    def test_reaches_launchd_denial(self):
        self.assertEqual(resets(), [0, 0xa00000, 0xf00000])
        for reset in resets():
            with self.subTest(reset=hex(reset)):
                run = lab().run(reset)
                self.check_denial(run, reset)
                self.check_early(run['early_console'])
                self.assertEqual(run['midr'], hex(ICESTORM))

    def test_kernel_reports_denial_on_uart0(self):
        """With uart0 as XNU's console the kernel itself names the core and the refusal."""
        for reset in resets():
            with self.subTest(reset=hex(reset)):
                run = lab().run(reset, serial=True)
                self.check_denial(run, reset)
                self.check_early(run['early_console'])
                console = run['console']
                self.assertEqual([(int(c['ipa'], 16) - UART0, int(c['value'], 16)) for c in console['config']],
                                 SETUP * 2)
                lines = [line.strip('\r') for line in console['text'].split('\n')]
                self.assertEqual(sum('cpu 0: MIDR part 0x024' in line for line in lines), 1)
                self.assertIn('BSD root: md0, major 2, minor 0', lines)
                self.assertEqual(lines[-3:], ['load_init_program: attempting to load /sbin/launchd', DENIAL, ''])

    def test_earlier_midr_variant(self):
        """The revision j314s-el2 used takes the same path."""
        run = lab().run(0, midr=0x611f0240)
        self.check_denial(run, 0)
        self.check_early(run['early_console'])

    def test_generic_core_skips_uart(self):
        """What every earlier boot record ran: no UART access at all, same ending."""
        run = lab().run(0, midr=ct.GENERIC)
        self.check_denial(run, 0)
        self.assertEqual((run['early_console']['bytes'], run['early_console']['utrstat_reads']), (0, 0))

    def test_stuck_uart_loses_only_the_line(self):
        """A UART that never gets ready costs one byte's budget, then XNU goes on."""
        run = lab().run(0, variant='UART_STUCK')
        self.check_denial(run, 0)
        self.assertEqual((run['early_console']['bytes'], run['early_console']['utrstat_reads']), (0, POLLS))

    def test_without_model_stalls_as_recorded(self):
        known = json.loads((EL2 / 'emulator_with_j314s_midr.json').read_text())
        self.assertEqual(known['kernel'], lab().pair['kernel_sha256'])
        found = lab().run(0, variant='NO_UART', observe=False)
        self.assertEqual(found, dict(ipa=known['result']['address'], esr=known['result']['esr'],
                                     elr=known['result']['elr']))

    def test_other_inputs_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'Other inputs'):
            ct.pinned(REPLAY, KERNEL, KC, KERNEL)
        with self.assertRaisesRegex(ValueError, 'another pair'):
            ct.reachable(EL2 / 'page_to_arm_init.json', '0' * 64, lab().pair['collection_sha256'])


class UartModel(unittest.TestCase):
    """Small EL1 programs against monitor.S, without a kernel. x1 is uart0."""

    def probe(self, code):
        """Run to the closing HVC or to the first refused access."""
        entry = (1 << 40) + 0x10000000
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            Path('probe.S').write_text(f'ldr x1, ={UART0:#x}\n{code}\nhvc #0\n.ltorg\n')
            subprocess.run(['clang', '--target=aarch64-none-elf', '-c', 'probe.S', '-o', 'probe.o'], check=True)
            subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', 'probe.o', 'probe'], check=True)
            loads = dict(tables=ct.stage2(), code=(Path('probe').read_bytes(), LOW + 0x10000000))
            defines = dict(CPU_OVRD_RESET=0, PMU_SITE=0xfffffe0012000000, BP_RET=1, ACTIVE_PMC=1, BOOT_ARGS=0,
                           KERNEL_ENTRY=entry)
            with Guest(loads, defines, midr=ICESTORM, source=HERE / 'monitor.S') as guest:
                stop = ct.stopped(guest.stream, ct.blocked_stop(Path('entry').read_bytes()))
                return int(stop['esr'], 16), guest.regs(), ct.uart_state(guest.stream), int(stop['ipa'], 16)

    def accepted(self, code):
        esr, regs, state, _ = self.probe(code)
        self.assertEqual(esr, 0x5a000000, 'refused')
        return regs, state

    def test_status_follows_the_line(self):
        regs, state = self.accepted("""
            ldr w2, [x1, #0x10]
            mov w0, #'A'
            str w0, [x1, #0x20]
            ldr w3, [x1, #0x10]
            str w0, [x1, #0x20]
            ldr w4, [x1, #0x10]
            .rept 6
            ldr w5, [x1, #0x10]
            .endr
            ldr w6, [x1, #0x10]""")
        # Idle; one byte on the wire; a second waiting; still shifting; idle again.
        self.assertEqual((regs[2], regs[3], regs[4], regs[5], regs[6]), (6, 2, 0, 2, 6))
        self.assertEqual((state['data'], state['utrstat_reads']), (b'AA', 10))

    def test_fifo_depth(self):
        fill = "mov w0, #'f'\n.rept 17\nstr w0, [x1, #0x20]\n.endr\n"
        regs, state = self.accepted(fill + '.rept 4\nldr w2, [x1, #0x18]\n.endr\nldr w3, [x1, #0x18]')
        # One byte on the wire for four reads and sixteen waiting, then fifteen.
        self.assertEqual((regs[2], regs[3], len(state['data'])), (1 << 9, 15 << 4, 17))
        esr, regs, state, ipa = self.probe(fill + 'str w0, [x1, #0x20]')
        self.assertEqual((esr >> 26, ipa, len(state['data'])), (0x24, UART0 + 0x20, 17))

    def test_configuration_reads_back(self):
        regs, state = self.accepted("""
            ldr w2, [x1]
            ldr w3, [x1, #4]
            mov w0, #'x'
            str w0, [x1, #0x20]
            mov w0, #7
            str w0, [x1, #8]
            ldr w4, [x1, #8]
            ldr w5, [x1, #0x10]
            str wzr, [x1, #0x28]""")
        self.assertEqual(regs[2:6], (3, 0x405, 1, 6))       # the FIFO reset also drops the byte in flight
        self.assertEqual(state['config'], [[8, 7], [0x28, 0]])

    def test_registers_survive(self):
        fill = '\n'.join(f'mov x{i}, #{0x100 + i}' for i in range(31) if i != 1)
        regs, state = self.accepted(fill + """
            mov sp, x28
            ldr w7, [x1, #0x10]
            ldr wzr, [x1, #0x10]
            str wzr, [x1, #0x20]
            mov w30, #'z'
            str w30, [x1, #0x20]
            mov x29, sp
            mov x24, x10
            mov x25, x11
            mov x26, x12
            mov x27, x13""")
        # The reused stop path overwrites x10 to x13, so their copies are compared.
        expected = {i: 0x100 + i for i in range(24) if not 10 <= i <= 13}
        expected |= {24 + i: 0x10a + i for i in range(4)} | {28: 0x11c, 1: UART0, 7: 6, 29: 0x11c, 30: ord('z'),
                                                         31: 0x403ff000 - 32}   # EL2's stack, only the stop's frame on it
        self.assertEqual({i: regs[i] for i in expected}, expected)
        self.assertEqual(state['data'], b'\0z')

    def test_everything_else_is_refused(self):
        cases = {'receive data': ('ldr w0, [x1, #0x24]', 0x24), 'modem control': ('ldr w0, [x1, #0xc]', 0xc),
                 'baud rate read': ('ldr w0, [x1, #0x28]', 0x28), 'status write': ('str w0, [x1, #0x10]', 0x10),
                 'byte store': ('strb wzr, [x1, #0x20]', 0x20), 'doubleword load': ('ldr x0, [x1, #0x10]', 0x10),
                 'sign-extending load': ('ldrsw x0, [x1, #0x10]', 0x10), 'pair load': ('ldp w0, w2, [x1]', 0),
                 'wide data': ('mov w0, #0x141\nstr w0, [x1, #0x20]', 0x20),
                 'transmit interrupt': ('mov w0, #0x2405\nstr w0, [x1, #4]', 4),
                 'transmitter off': ('str wzr, [x1, #4]\nstr wzr, [x1, #0x20]', 0x20),
                 'next page': ('ldr w0, [x1, #0x1010]', 0x1010),
                 'config flood': ('.rept 17\nstr wzr, [x1]\n.endr', 0)}
        for name, (code, offset) in cases.items():
            with self.subTest(name):
                esr, _, state, ipa = self.probe(code)
                self.assertEqual((esr >> 26, ipa), (0x24, UART0 + offset))
                self.assertEqual((state['data'], state['utrstat_reads']), (b'', 0))


if __name__ == '__main__':
    unittest.main()
