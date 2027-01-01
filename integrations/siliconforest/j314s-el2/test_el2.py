# SPDX-License-Identifier: MIT
"""Enter the J314s T6000 kernel through the loader's real EL2 page. QEMU TCG, no hardware."""
from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
from struct import pack, pack_into
import subprocess
import tempfile
import unittest

import page as resident
from page import HERE, require
from vm import Guest, UART
import check
from check import RESET_VALUES, collection, layout, macho_model, topology_tree
from test_b1 import PAGE
from timer_fixture import with_timer
from vm_fixture import with_boot_seed, with_dram, with_memory_map

LOADER, KERNEL, KC = (Path(os.environ[n]).resolve() for n in ('SF_LOADER', 'SF_KERNEL', 'SF_KC'))
BASE, LOW = 1 << 40, 0x40000000
PAGE_AT = BASE + 0x0a100000     # below stage_top, as memalign in Aura's heap gives
EL1H, EL2H, MASKED = 1, 2, 0x3c0
SCTLR_MCI_WXN = 1 << 0 | 1 << 2 | 1 << 12 | 1 << 19
PAGE_UTXH, KERNEL_UTXH = (bytes.fromhex(h) for h in ('202100b9', '232000b9'))
# Counters, and encodings whose value is the time or the last exception.
VOLATILE = 'CNT', 'PMCCNTR', 'ESR', 'FAR', 'ELR', 'SPSR', 'HPFAR', 'PAR'


def el(regs):
    return regs[33] >> 2 & 3


class EL2Page(unittest.TestCase):
    maxDiff = None
    report, results = {}, {}

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.enterClassContext(chdir(cls.tmp.name))
        cls.c = resident.constants()
        cls.page = resident.resident(LOADER)
        cls.sites = resident.sites(cls.page)
        raw = collection.bounded_file(KC)
        pair = collection.inspect_pair(collection.bounded_file(KERNEL), raw)
        require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000'), 'Expected a T6000 development pair')
        cls.low, high, entry, _, cls.image = macho_model(raw)
        cls.sym = {f[2]: int(f[0], 16) for f in (r.split() for r in subprocess.check_output(
            ['llvm-nm', KERNEL], text=True).splitlines()) if len(f) == 3 and f[1] in 'SsDd'}
        tree = topology_tree(defaults=True).ljust(0x5c284, b'\0')
        check.Stage.setUpClass()
        try:
            base, cls.lay = layout(check.Stage(), high - cls.low, tree)
        finally:
            check.Stage.tearDownClass()
        require(base == BASE and PAGE_AT + PAGE <= cls.lay['phys_base'], 'Layout moved')
        cls.tree = with_timer(with_memory_map(with_dram(tree, BASE, 8 << 30), cls.lay))
        args, lay = bytearray(PAGE), cls.lay
        pack_into('<HH4x4Q', args, 0, 3, 2, lay['virt_base'], lay['phys_base'], lay['mem_size'], lay['top'])
        pack_into('<QI', args, 96, lay['virt_base'] + lay['adt'] - lay['phys_base'], len(tree))
        cls.args = bytes(args)
        # The collection moves as a whole, so one delta serves every kernel symbol.
        cls.kc_slide = entry - cls.sym['__start']
        cls.to_phys = lay['guest_base'] - cls.low
        cls.to_virt = lay['virt_base'] + lay['guest_base'] - lay['phys_base'] - cls.low
        cls.entry = entry + cls.to_phys
        cls.report.update(kernel=pair['kernel_sha256'], collection=pair['collection_sha256'],
                          page_sha256=hashlib.sha256(cls.page).hexdigest(), entry=hex(cls.entry),
                          install_eligible=False, hardware_boot_observed=False)

    @classmethod
    def tearDownClass(cls):
        for name, value in cls.results.items() if 'SF_REPORT' in os.environ else ():
            out = Path(os.environ['SF_REPORT']) / f'{name}.json'
            out.write_text(json.dumps(dict(cls.report, result=value), indent=2) + '\n')

    def phys(self, name):
        return self.sym[name] + self.kc_slide + self.to_phys

    def virt(self, name):
        return self.sym[name] + self.kc_slide + self.to_virt

    def code(self, name, word, size=0x200):
        """Offsets of an instruction in a function of the loaded kernel."""
        at = self.phys(name) - self.lay['guest_base']
        return [i for i in range(0, size, 4) if self.image[at + i:at + i + 4] == word]

    def payload(self, image=None, move=0):
        tree = with_boot_seed(self.tree)
        return dict(image=(image or self.image, self.lay['guest_base'] + move),
                    args=(self.args, self.lay['bootargs'] + move), tree=(tree, self.lay['adt'] + move))

    def boot(self, flags=3, offset=None, image=None, poison=True, args=None):
        """Through the page, with the payload at its real addresses and no stage 2."""
        held = resident.with_params(self.page, self.c, UART, flags)
        offset = self.c['EL2_BOOT_ENTRY'] if offset is None else offset
        call = dict(zip(('ARG0', 'ARG1', 'ARG2', 'ARG3'), args or (self.entry, self.lay['bootargs'], 0, 0)))
        return Guest(dict(self.payload(image), page=(held, PAGE_AT)),
                     dict(call, PAGE_ENTRY=PAGE_AT + offset, **({'POISON': 1} if poison else {})))

    def emulator(self, midr):
        """The existing emulator entry: el2.S, stage 2 and trapped CPU_OVRD."""
        tables = bytearray(3 * 4096)
        pack_into('<Q', tables, 16, 0x40401003)
        pack_into('<Q', tables, 4096, 0x40402003)
        for i in range(512):
            pack_into('<Q', tables, 8192 + i * 8, (LOW + (i << 21)) | 0x7fd)
        return Guest(dict(self.payload(move=LOW - BASE), tables=(bytes(tables), 0x40400000)),
                     dict(CPU_OVRD_RESET=0, BOOT_ARGS=self.lay['bootargs'], KERNEL_ENTRY=self.entry),
                     midr=midr, source=HERE.parent / 't6000-loader/el2.S')

    def service(self):
        return [PAGE_AT + o for o in self.sites]

    def putc(self):
        return [PAGE_AT + o for o in range(0, 0x400, 4) if self.page[o:o + 4] == PAGE_UTXH]

    def halts(self):
        """The page's two `wfe; b .-4` stops: no secondary entry, and after a report."""
        loop = bytes.fromhex('5f2003d5ffffff17')
        found = [PAGE_AT + o for o in range(0, 0x400, 4) if self.page[o:o + 8] == loop]
        self.assertEqual(len(found), 2)
        return found

    def kernel_console(self):
        found = self.code('_start_first_cpu', KERNEL_UTXH)
        self.assertEqual(len(found), 1)
        return [self.phys('_start_first_cpu') + found[0]]

    def overrides(self):
        """common_start's read and write of CPU_OVRD. The MMU is on, the PC still physical."""
        read = self.code('common_start', bytes.fromhex('09f53dd5'))
        write = self.code('common_start', bytes.fromhex('09f51dd5'))
        self.assertEqual((len(read), write), (1, [read[0] + 8]))
        return [self.phys('common_start') + o for o in (read[0], write[0])]

    def faults(self):
        """Nothing may arrive here: EL1 vectors of the page and of XNU, before and after its MMU."""
        out = [PAGE_AT + 0x800 + i * 0x80 for i in range(16)] + [PAGE_AT + 0x1000 + i * 0x80 for i in range(16)]
        for table in (self.phys('_LowExceptionVectorBase'), self.virt('_ExceptionVectorsBase')):
            out += [table, table + 0x200]
        return out

    def check_entry(self, guest, regs, seed, flags):
        self.assertEqual(regs[32], self.entry, bytes(guest.console))
        self.assertEqual(regs[:4], (self.lay['bootargs'], 0, 0, 0))
        self.assertEqual((el(regs), regs[33] & 1, regs[33] & MASKED), (EL1H, 1, MASKED))
        state = guest.system()
        # E2H API APK RW only: no stage 2, no trap, no interrupt routed to EL2.
        self.assertEqual(state['HCR_EL2'], 1 << 41 | 1 << 40 | 1 << 34 | 1 << 31)
        self.assertEqual(state['SCTLR_EL1'] & SCTLR_MCI_WXN, 0)
        self.assertEqual(state['SCTLR_EL2'] & 0x1005, 0)
        self.assertEqual(state['VBAR_EL1'], PAGE_AT + 0x1000)
        self.assertEqual(state['VBAR_EL2'], PAGE_AT + 0x800)
        self.assertEqual(state['CPTR_EL2'] >> 20 & 3, 3)
        self.assertEqual(state['CNTHCTL_EL2'] & 0xc00, 0xc00)
        for name in ('VTTBR_EL2', 'CNTVOFF_EL2', 'MDCR_EL2', 'HACR_EL2'):
            self.assertEqual(state.get(name, 0), 0, name)
        self.assertEqual(state['VPIDR_EL2'], 0x611f0240)
        self.assertEqual(state['VMPIDR_EL2'] & 0xffffff, 0)
        expected = [('write', 'VM_TMR_FIQ_ENA', 3), ('read', 'ACTLR_EL12', 0), ('write', 'ACTLR_EL12', 1 << 12),
                    ('write', 'APVMKEYLO', 0x4E7672476F6E6147), ('write', 'APVMKEYHI', 0x697665596F755570),
                    ('write', 'APSTS_EL12', 1), ('read', 'CYC_OVRD', seed), ('write', 'CYC_OVRD', seed & ~(3 << 24))]
        if flags & 2:
            expected += [('read', 'AMX_CTL_EL2', 0), ('write', 'AMX_CTL_EL2', 1 << 62)]
        if flags & 1:
            expected += [('write', 'SPRR_CONFIG', 1), ('write', 'GXF_CONFIG', 1)]
        self.assertEqual([a[:3] for a in guest.accesses], expected)
        self.assertEqual({a[3] for a in guest.accesses}, {EL2H})
        # The page prints the words it reads at the entry with its MMU off.
        at = self.entry - self.lay['guest_base']
        words = [int.from_bytes(self.image[at + i:at + i + 8], 'little') for i in (0, 8)]
        self.assertEqual(guest.console.decode(), '\r\nPDNB stub at EL2\r\nPDNB EL2 configured, entering EL1 at '
                         '%016x code %016x %016x\r\n' % (self.entry, *words))
        self.assertEqual(guest.read(PAGE_AT, PAGE, physical=True), resident.with_params(self.page, self.c, UART, flags))
        self.assertEqual(guest.read(self.lay['bootargs'], 120), self.args[:120])
        return state

    def start(self, guest, seed):
        guest.model.update(ACTLR_EL12=0, AMX_CTL_EL2=0, CYC_OVRD=seed)
        regs = guest.run([self.entry, *self.halts()], self.service(), self.putc())
        return regs

    def test_page_reaches_arm_init(self):
        """Every CPU_OVRD seed, and the flag combinations the configuration allows."""
        runs = []
        for seed, flags in [(s, 3) for s in (*RESET_VALUES, 0x3f00000)] + [(0, 0), (0, 1), (0, 2)]:
            with self.subTest(seed=hex(seed), flags=flags), self.boot(flags) as guest:
                self.check_entry(guest, self.start(guest, seed), seed, flags)
                count = len(guest.accesses)
                guest.console.clear()
                regs = guest.run([self.virt('_arm_init'), *self.halts(), *self.faults()],
                                 self.overrides(), self.kernel_console())
                self.assertEqual(regs[32], self.virt('_arm_init'), guest.system().get('ESR_EL1'))
                self.assertEqual(regs[0], self.lay['virt_base'] + self.lay['bootargs'] - self.lay['phys_base'])
                # The kernel's own mask composes with the page's on the same register.
                left = seed & ~(3 << 24)
                self.assertEqual(guest.accesses[count:], [('read', 'CYC_OVRD', left, EL1H),
                                                          ('write', 'CYC_OVRD', left & ~0xf00000, EL1H)])
                self.assertIn(b'checkpoint=start_first_cpu', guest.console)
                runs.append(dict(seed=hex(seed), flags=flags, at_entry=hex(left),
                                 after_kernel=hex(guest.model['CYC_OVRD']), console=guest.console.decode(),
                                 stop='ARM_INIT'))
        self.results['page_to_arm_init'] = runs


    def test_continues_to_first_counter(self):
        """arm_init, platform setup and topology run on the page's EL2 state up to PMCR0."""
        with self.boot() as guest:
            self.start(guest, 0)
            found = self.code('_cpc_counter_set_value', bytes.fromhex('16f039d5'))
            self.assertEqual(len(found), 1)
            counter = self.virt('_cpc_counter_set_value') + found[0]
            seen = []
            for stop in (self.virt('_arm_init'), self.virt('_PE_init_platform'), counter):
                regs = guest.run([stop, self.virt('_panic'), *self.halts(), *self.faults()],
                                 self.overrides(), self.kernel_console())
                self.assertEqual(regs[32], stop, guest.system())
                seen.append(hex(stop))
            self.assertEqual(el(regs), EL1H)
            self.assertEqual(guest.read(PAGE_AT, PAGE, physical=True), resident.with_params(self.page, self.c, UART, 3))
        self.results['continuation'] = dict(checkpoints=seen, stop='PMCR0_READ')

    def states(self, guest, seed=None):
        """System registers at the kernel entry and at arm_init."""
        entry = self.start(guest, seed) if seed is not None else guest.run([self.entry])
        out = [(entry, guest.system())]
        service = self.overrides() if seed is not None else []
        regs = guest.run([self.virt('_arm_init'), *(self.faults() if seed is not None else [])], service,
                         self.kernel_console())
        self.assertEqual(regs[32], self.virt('_arm_init'))
        return out + [(regs, guest.system())]

    def test_differences_from_emulator(self):
        with self.boot(poison=False) as guest:
            real = self.states(guest, 0)
        with self.emulator(0) as guest:
            old = self.states(guest)
        report = {}
        for when, (a, x), (b, y) in zip(('kernel_entry', 'arm_init'), real, old):
            names = {n for n in x.keys() & y.keys() if x[n] != y[n] and not n.startswith(VOLATILE)}
            report[when] = {n: dict(page=hex(x[n]), emulator=hex(y[n])) for n in sorted(names)}
            report[when + '_gprs'] = {f'x{i}' if i < 31 else ('sp', 'pc', 'pstate')[i - 31]: [hex(p), hex(q)]
                                      for i, (p, q) in enumerate(zip(a, b)) if p != q}
        self.results['differences'] = report
        # Everything that differs, and why. SP_EL0 is QEMU's stale banked copy while SPSel is 0;
        # the live stack pointer is in the general registers, compared below.
        always = {'CPTR_EL2', 'HCR_EL2', 'MDCR_EL2', 'SP_EL2', 'VBAR_EL2', 'VPIDR_EL2', 'VTCR_EL2', 'VTTBR_EL2'}
        self.assertEqual(set(report['kernel_entry']), always | {'VBAR_EL1'})
        self.assertEqual(set(report['arm_init']), always | {'SP_EL0'})
        # x12 holds MIDR_EL1, x16 the page's link register. Nothing else survives to arm_init.
        self.assertEqual(set(report['arm_init_gprs']), {'x12', 'x16'})
        self.assertEqual(real[1][0][31], old[1][0][31])

    def test_emulator_stops_at_j314s_console(self):
        """With a J314s MIDR the older entry never gets past XNU's first UART poll."""
        with self.emulator(0x611f0240) as guest:
            blocked = [0x40200000 + i for i in range(0, 0x2000, 4)
                       if Path('entry').read_bytes()[i:i + 4] == bytes.fromhex('00000014')]
            self.assertEqual(len(blocked), 1)
            regs = guest.run([*blocked, self.virt('_arm_init')], (), self.kernel_console())
            self.assertEqual(regs[32], blocked[0])
            state = guest.system()
            self.assertEqual(regs[10] >> 26, 0x24)      # data abort from a lower level
            self.assertEqual((state['HPFAR_EL2'] & ~0xf) << 8 | state['FAR_EL2'] & 0xfff, UART + 0x10)
            self.results['emulator_with_j314s_midr'] = dict(
                stop='STAGE2_ABORT', address=hex(UART + 0x10), esr=hex(regs[10]), elr=hex(regs[11]))

    def test_unserved_register_is_reported(self):
        """Without Apple's registers the page's own EL2 vector names the first one and stops."""
        with self.boot() as guest:
            regs = guest.run([self.entry, *self.halts()], (), self.putc())
            self.assertEqual(regs[32], self.halts()[1])
            first = PAGE_AT + min(self.sites)
            self.assertRegex(guest.console.decode(), r'PDNB EXCEPTION at EL2 vector 0{15}4 esr 00000000020+ '
                             r'elr %016x' % first)

    def test_early_el1_fault_is_reported(self):
        """A kernel that faults before it sets its vectors reaches the page's EL1 vectors."""
        image, at = bytearray(self.image), self.entry - self.lay['guest_base']
        image[at:at + 4] = bytes(4)     # udf #0
        with self.boot(image=bytes(image)) as guest:
            self.start(guest, 0)
            guest.console.clear()
            regs = guest.run(self.halts(), (), self.putc())
            self.assertEqual((regs[32], el(regs)), (self.halts()[1], EL1H))
            self.assertRegex(guest.console.decode(), r'PDNB EXCEPTION at EL1 vector 0{15}4 esr 00000000020+ '
                             r'elr %016x' % self.entry)

    def test_wrong_page_offset_never_enters(self):
        """Offset 0 is a secondary's reset entry. The loader leaves it without a kernel address."""
        with self.boot(offset=0) as guest:
            regs = self.start(guest, 0)
            self.assertEqual(regs[32], self.halts()[0])
            self.assertEqual(guest.console.decode(), '\r\nPDNB secondary reset without an entry\r\n')

    def test_held_core_enters_reset_vector(self):
        """A held secondary leaves for XNU's reset vector when its RVBAR word changes."""
        word, ack, magic = 0x40500000, PAGE_AT + self.c['EL2_PARAMS'] + 0x48, 0x50444e4200000001
        target = self.phys('_LowResetVectorBase')
        self.assertEqual(target & 0xfff, 0)
        loop = bytes.fromhex('5f2003d5fbffff17')
        wait, = [PAGE_AT + o for o in range(0, 0x400, 4) if self.page[o:o + 8] == loop]
        with self.boot(offset=self.c['EL2_HOLD_ENTRY'], args=(word, PAGE_AT, ack, magic)) as guest:
            guest.write(word, pack('<Q', PAGE_AT))
            self.assertEqual(guest.run([wait, target, *self.halts()])[32], wait)
            self.assertEqual(guest.read(ack, 8), pack('<Q', magic))
            # The lock bit alone is not a release.
            guest.write(word, pack('<Q', PAGE_AT | 1))
            self.assertEqual(guest.run([wait, target, *self.halts()])[32], wait)
            self.assertEqual(guest.accesses, [])
            guest.write(word, pack('<Q', target | 1))
            guest.model.update(ACTLR_EL12=0, AMX_CTL_EL2=0, CYC_OVRD=0)
            regs = guest.run([target, *self.halts()], self.service(), self.putc())
            self.assertEqual((regs[32], el(regs), regs[0]), (target, EL1H, 0))
            state = guest.system()
            self.assertEqual(state['SCTLR_EL1'] & SCTLR_MCI_WXN, 0)
            self.assertEqual(state['VBAR_EL1'], PAGE_AT + 0x1000)
            regs = guest.run([self.phys('_reset_vector') + 0x14, *self.halts()], (), self.putc())
            self.assertEqual(guest.system()['VBAR_EL1'], self.phys('_LowExceptionVectorBase'))
        self.results['secondary_release'] = dict(target=hex(target), stop='XNU_RESET_VECTOR')


if __name__ == '__main__':
    unittest.main()
