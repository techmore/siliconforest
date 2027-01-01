# SPDX-License-Identifier: MIT
"""From the loader's EL2 page to the launchd denial in one J314s guest. Offline QEMU TCG only.

j314s-el2 runs the real page but stops at XNU's first PMCR0 read. j314s-console-trace reaches the
denial from a QEMU-only EL2 monitor. This joins them. The page, entry.S and guest are j314s-el2's,
the accepted counter accesses are those of t6000-loader's pmu.inc and active.inc, and the launchd
observer is runtime.py's. The page is the only EL2 code after entry, so the counters are served at
breakpoints rather than by a trap handler.
"""
import argparse
from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
import re
import resource
from struct import pack_into
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ('j314s-console-trace', 'j314s-el2')]
import console_trace as ct
import page as resident
from console_trace import ICESTORM, MESSAGE, PAGE, describe, observer, packet, require, with_boot_seed, with_options
from test_el2 import EL1H, EL2H, EL2Page, LOADER, MASKED, PAGE_AT, SCTLR_MCI_WXN, el
from vm import Guest, UART

COLD, LIMIT = 33, 1057              # accesses before the first live pair, and the most ever accepted
BP_RESET = 0x51
CONTROLS = 0x3403, 0x30300          # PMCR0 and PMCR1, as pmu.py requires them
HCR = 1 << 41 | 1 << 40 | 1 << 34 | 1 << 31     # E2H API APK RW, what the page sets
EL2_STATE = 'HCR_EL2', 'VBAR_EL2', 'SCTLR_EL2', 'VTTBR_EL2', 'CPTR_EL2', 'CNTHCTL_EL2', 'MDCR_EL2', 'VPIDR_EL2'


def esr(word):
    """ESR_EL2 if this MRS or MSR (register) were trapped. pmu.inc names accesses this way."""
    op0, op1, crn, crm, op2 = word >> 19 & 3, word >> 16 & 7, word >> 12 & 15, word >> 8 & 15, word >> 5 & 7
    return 0x62000000 | op0 << 20 | op2 << 17 | op1 << 14 | crn << 10 | (word & 31) << 5 | crm << 1 | word >> 21 & 1


def tables():
    """The two site tables of pmu.inc. Every other literal used below must still be in its source."""
    pmu, active = ((HERE.parent / 't6000-loader' / n).read_text() for n in ('pmu.inc', 'active.inc'))
    counters = [int(v, 16) for v in re.search(r'^\.Lcounter_sites:\n\s+\.byte (.*)$', pmu, re.M)[1].split(',')]
    block = pmu[pmu.index('.Lreset_sites:'):].split('.ltorg')[0]
    resets = [(int(a, 16), int(b, 16)) for a, b in re.findall(r'\.word (0x\w+),(0x\w+)', block)]
    require((len(counters), len(resets)) == (10, 11), 'PMU site tables changed')
    for text, wanted in ((pmu, ('0x62307ec1', '0x6230be80', '0x62317da9', '0x62317da8', 'PMU_SITE - 0xa174',
                                'PMU_SITE - 0xa164', f'.quad {BP_RESET:#x}')),
                         (active, ('0x6230be61', '0x6230be83', 'PMU_SITE + 0x4e4', 'PMU_SITE + 0x4e8', f'#{LIMIT}'))):
        require(all(w in text for w in wanted), 'Counter model changed')
    return counters, resets


class Counters:
    """pmu.inc and active.inc without the trap: one fixed cold sequence, then at most 512 read pairs.

    An access is accepted only at its own address, in its own position and with its own encoding.
    One difference: GDB cannot read CNTVCT_EL0, so PMC0 also advances by one synthetic unit per
    read, as PMC1 does in active.inc. Neither is a cycle or instruction count.
    """

    def __init__(self, site):
        self.site, (self.counter_sites, self.resets) = site, tables()
        self.count, self.pmcr0, self.pmcr1, self.bp_ret = 0, 0, None, BP_RESET
        self.pmc, self.initial = [0] * 10, None
        self.sites = {site + o for o in (0, *self.counter_sites, *(o for _, o in self.resets),
                                         -0xa174, -0xa164, 0x4e4, 0x4e8)}

    def expected(self):
        """(offset from PMU_SITE, ESR) of the only access allowed next."""
        n = self.count
        if n < 20:
            i = n >> 1
            return (self.counter_sites[i], 0x6230be80 + (i + (i >= 8) << 1)) if n & 1 else (0, 0x62307ec1)
        if n < 31:
            return self.resets[n - 20][::-1]
        if n < COLD:
            return (-0xa174, 0x62317da9) if n == 31 else (-0xa164, 0x62317da8)
        require(n < LIMIT, 'Too many live counter reads')
        return (0x4e4, 0x6230be61) if n & 1 else (0x4e8, 0x6230be83)

    def serve(self, pc, word, regs):
        """Apply one access. Returns (register, value) for a read, None for a write."""
        n, rt, (offset, syndrome) = self.count, word & 31, self.expected()
        require((pc, esr(word)) == (self.site + offset, syndrome),
                f'Counter access {n}: {word:#x} at {pc:#x}, expected {syndrome:#x} at {self.site + offset:#x}')
        value, result = 0 if rt == 31 else regs[rt], None
        if n < 20:
            require(regs[19] == n >> 1, f'Counter index {regs[19]} at access {n}')
            if n & 1:
                self.pmc[n >> 1] = value
            else:
                result = rt, self.pmcr0
        elif n == 20:
            self.initial, result = list(self.pmc), (rt, self.pmcr0)
        elif n == 21:
            self.pmcr1 = value
        elif n == 22:
            self.pmcr0 = value
        elif n < 31:
            self.pmc[n - 21] = value
        elif n == 31:
            result = rt, self.bp_ret
        elif n == 32:
            self.bp_ret = value
        else:
            i = n + 1 & 1       # PMC0 on odd accesses
            self.pmc[i] += 1
            require(self.pmc[i] < 1 << 64, 'Counter overflow')
            result = rt, self.pmc[i]
        self.count += 1
        return result

    def finished(self):
        """The end state pmu.py and active.py require of the trap handler."""
        require(self.count > COLD and self.count & 1, f'Counter sequence stopped after {self.count} accesses')
        require((self.pmcr0, self.pmcr1) == CONTROLS, 'Unexpected PMU controls')
        require(self.bp_ret & ~0xc == BP_RESET, 'Unexpected BP_RET value')
        pairs = (self.count - COLD) // 2
        require(self.pmc == [self.initial[0] + pairs, self.initial[1] + pairs, *[0] * 8], 'Counter state mismatch')
        return dict(accesses=self.count, live_pairs=pairs, pmcr0=hex(self.pmcr0), pmcr1=hex(self.pmcr1),
                    bp_ret=hex(self.bp_ret), live_source='one synthetic unit per read')


class Served:
    """The GDB stream as the existing observers use it, where a continue serves the counters it meets."""

    def __init__(self, guest, model, failures):
        self.guest, self.model, self.failures = guest, model, failures
        self.buffer, self.swallow = b'', False
        for addr in {*model.sites, *failures}:
            guest.arm(addr)

    def write(self, data):
        if data == b'$c#63':
            reply = self.resume().encode()
            self.buffer, self.swallow = b'+$' + reply + b'#%02x' % (sum(reply) & 255), True
        elif self.swallow:
            require(data == b'+' and not self.buffer, 'Unexpected GDB traffic')
            self.swallow = False
        else:
            self.guest.stream.write(data)

    def read(self, size):
        if not self.swallow:
            return self.guest.stream.read(size)
        out, self.buffer = self.buffer[:size], self.buffer[size:]
        return out

    def resume(self):
        guest = self.guest
        while True:
            reply = guest.ask('c')
            require(reply.startswith(('T05', 'S05')), f'Unexpected stop {reply}')
            regs = guest.regs()
            pc = regs[32]
            if pc in self.failures:
                raise ValueError(self.describe(regs))
            if pc not in self.model.sites:
                return reply
            require(el(regs) == EL1H, 'Counter access outside EL1')
            result = self.model.serve(pc, int.from_bytes(guest.read(pc, 4), 'little'), regs)
            if result and result[0] != 31:
                guest.set_reg(*result)
            guest.set_reg(32, pc + 4)

    def describe(self, regs):
        text = f'{self.failures[regs[32]]} at EL{el(regs)}, LR {regs[30]:#x}, after {self.model.count} counter accesses'
        if self.failures[regs[32]] == 'XNU exception':
            state = self.guest.system()
            text += f", ESR {state['ESR_EL1']:#x} ELR {state['ELR_EL1']:#x}"
        elif regs[0] >> 48 == 0xffff:
            text += ' ' + repr(self.guest.read(regs[0], 128).split(b'\0')[0])
        return text


class Boot(EL2Page):
    """j314s-el2's helpers over console_trace.Lab's layout, which leaves room for the real root."""

    def runTest(self):
        """Not a test. Instances only lend their methods."""

    def __init__(self, kernel, kc, root):
        super().__init__()
        self.lab = lab = ct.Lab(kernel, kc, root)
        self.c, self.page = resident.constants(), resident_page()
        self.sites = resident.sites(self.page)
        self.lay, self.image, self.sym, self.kc_slide = lab.lay, lab.image, lab.symbols, 0
        low = lab.lay['virt_base'] + lab.lay['guest_base'] - lab.lay['phys_base'] - lab.slide
        self.to_phys, self.to_virt = lab.lay['guest_base'] - low, lab.slide
        self.entry = lab.lay['guest_base'] + lab.offset
        require(self.phys('__start') == self.entry, 'Kernel and collection are linked apart')
        require(PAGE_AT + PAGE <= lab.lay['phys_base'], 'EL2 page overlaps managed memory')
        self.tree = describe(with_options(lab.plain), lab.lay, lab.root)
        args, lay = bytearray(PAGE), lab.lay
        pack_into('<HH4x4Q', args, 0, 3, 2, lay['virt_base'], lay['phys_base'], lay['mem_size'], lay['top'])
        pack_into('<QI', args, 96, lay['virt_base'] + lay['adt'] - lay['phys_base'], len(self.tree))
        args[108:114] = b'rd=md0'
        self.args = bytes(args)

    def guest(self, flags, midr):
        held = resident.with_params(self.page, self.c, UART, flags)
        loads = dict(self.payload(), page=(held, PAGE_AT), root=(self.lab.root.read_bytes(), self.lay['ramdisk']))
        for data, addr in loads.values():
            require(ct.LOW <= addr - self.lab.base + ct.LOW and addr + len(data) <= self.lab.base + (1 << 30),
                    'Outside backed RAM')
        return Guest(loads, dict(ARG0=self.entry, ARG1=self.lay['bootargs'], ARG2=0, ARG3=0, POISON=1,
                                 PAGE_ENTRY=PAGE_AT + self.c['EL2_BOOT_ENTRY']), midr=midr)

    def check_entry(self, guest, regs, seed, flags, midr):
        require(regs[32] == self.entry, f'The page stopped at {regs[32]:#x}: {bytes(guest.console)}')
        require(regs[:4] == (self.lay['bootargs'], 0, 0, 0) and el(regs) == EL1H and regs[33] & MASKED == MASKED,
                'Wrong entry registers')
        state = guest.system()
        require(state['HCR_EL2'] == HCR and not state['SCTLR_EL1'] & SCTLR_MCI_WXN and
                state['VBAR_EL2'] == PAGE_AT + 0x800 and state['VBAR_EL1'] == PAGE_AT + 0x1000, 'Wrong entry state')
        # The page copies MIDR_EL1 to VPIDR_EL2, which is what EL1 reads.
        require(state['VPIDR_EL2'] == midr, f"Guest identifies as {state['VPIDR_EL2']:#x}")
        require({a[3] for a in guest.accesses} == {EL2H} and guest.model['CYC_OVRD'] == seed & ~(3 << 24),
                'Unexpected Apple register accesses in the page')
        require(guest.read(self.lay['bootargs'], 120) == self.args[:120], 'Boot arguments changed')
        return {n: state[n] for n in EL2_STATE}

    def failures(self, guest):
        """Addresses that end a run: an XNU panic, and any return to the page."""
        stops = {self.virt('_panic'): 'XNU panic', **{a: 'page halt' for a in self.halts()}}
        for i in range(16):
            stops[PAGE_AT + 0x800 + i * 0x80] = f'EL2 vector {i}'
            stops[PAGE_AT + 0x1000 + i * 0x80] = f'page EL1 vector {i}'
        return stops

    def run(self, seed, flags=3, midr=ICESTORM, counters=True):
        """One boot. Without counters, continue from arm_init to the failure that causes."""
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), self.guest(flags, midr) as guest:
            guest.sock.settimeout(60)
            at_entry = self.check_entry(guest, self.start(guest, seed), seed, flags, midr)
            page_console = guest.console.decode()
            guest.console.clear()
            served = len(guest.accesses)
            arm_init = self.virt('_arm_init')
            regs = guest.run([arm_init, *self.halts(), *self.faults()], self.overrides(), self.kernel_console())
            require(regs[32] == arm_init, f'Stopped at {regs[32]:#x} before arm_init')
            require(guest.console == MESSAGE, 'Unexpected early console')
            left = seed & ~(3 << 24)
            require(guest.accesses[served:] == [('read', 'CYC_OVRD', left, EL1H),
                                                ('write', 'CYC_OVRD', left & ~0xf00000, EL1H)], 'Wrong CPU_OVRD accesses')
            # From here only the counters and the failure stops stay armed.
            for addr in sorted(guest.breakpoints):
                require(guest.ask(f'z0,{addr:x},4') == 'OK', 'Cannot disarm')
            guest.breakpoints.clear()
            uart = guest.read(UART, 64, physical=True)
            model = Counters(self.lab.site)
            stops = self.failures(guest)
            if not counters:
                model.sites = set()
                stops |= {self.virt('_ExceptionVectorsBase') + o: 'XNU exception' for o in (0, 0x200)}
            stream = Served(guest, model, stops)
            launchd = observer(self.sym, self.lab.slide, False, True, self.lab.root.stat().st_size)(stream, arm_init)
            state = guest.system()
            # The page is still what EL2 would run, and nothing has entered it.
            require({n: state[n] for n in EL2_STATE} == at_entry, 'EL2 state changed after the entry')
            held = resident.with_params(self.page, self.c, UART, flags)
            require(guest.read(PAGE_AT, PAGE, physical=True) == held, 'EL2 page changed')
            require(guest.read(UART, 64, physical=True) == uart, 'The UART was used after arm_init')
            return dict(launchd, seed=hex(seed), flags=flags, midr=hex(midr), at_entry=hex(left),
                        after_kernel=hex(guest.model['CYC_OVRD']), high_return=hex(arm_init),
                        virtual_boot_args=hex(regs[0]), page_console=page_console, console=guest.console.decode(),
                        el2={n: hex(v) for n, v in at_entry.items()}, counters=model.finished())


def resident_page():
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        return resident.resident(LOADER)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('kernel', 'kc', 'root', 'replay', 'output'):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))    # QEMU inherits it
    a.output = a.output.absolute()
    require(not a.output.exists(), 'Never reuse an earlier report')
    inputs = ct.pinned(a.replay, a.kernel, a.kc, a.root)
    boot = Boot(a.kernel, a.kc, a.root)
    runs = [boot.run(seed) for seed in ct.check.RESET_VALUES]
    require(ct.pinned(a.replay, a.kernel, a.kc, a.root) == inputs, 'Inputs changed during the run')
    report = dict(inputs, page_sha256=hashlib.sha256(boot.page).hexdigest(), runs=runs, userspace_started=False,
                  install_eligible=False, hardware_boot_observed=False)
    with a.output.open('x') as f:
        f.write(json.dumps(report, indent=2) + '\n')
    print(a.output)


if __name__ == '__main__':
    main()
