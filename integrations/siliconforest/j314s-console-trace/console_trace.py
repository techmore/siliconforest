# SPDX-License-Identifier: MIT
"""Trace the T6000 pair to launchd as an M1 Pro core, with uart0 modeled. Offline QEMU TCG only.

Differs from ../j314s-replay/trace.py in the CPU identity, the CPU_OVRD values, which are those
the loader's EL2 page leaves, and monitor.S. Checks and observers are the existing ones.
"""
import argparse
from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
from struct import pack_into, unpack_from
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ('j314s-el2', 'j314s-replay', 't6000-loader', 't6000-uart-check')]
import check
from check import PAGE, Stage, collection, exception_registers, layout, macho_model, packet, require, topology_tree
from check_uart import MESSAGE, UART0
from nvram_fixture import with_options
from ram_root import describe, prepare
from runtime import observer
from serial_fixture import with_uart0
from timer_fixture import with_timer
from trace import symbols_of
from uart import with_uart_clock
from vm import Guest
from vm_fixture import with_boot_seed, with_dram, with_memory_map

LOW = 0x40000000
STATE, CAPTURE = 0x40500000, 0x40600000     # monitor.S
ICESTORM = 0x612f0240       # core 0 of a J314s, as t6000-console/README.md records it
GENERIC = 0                 # QEMU's own, which skips XNU's Apple CPU branch
POLLS = 1 << 20             # XNU's budget per byte
SERIAL_ARGS = b' serial=3'         # XNU's own switches for its console, no debug or policy flag
DENIAL = 'T6000 lab: missing AMFI/CoreEntitlements provider, denying mach_loader request'


def reachable(report, kernel, kc):
    """CPU_OVRD values j314s-el2 saw at the kernel entry of this exact pair."""
    known = json.loads(Path(report).read_text())
    require((known['kernel'], known['collection']) == (kernel, kc), 'EL2 report is for another pair')
    values = sorted({int(r['at_entry'], 16) for r in known['result']})
    require(values and not any(v >> 24 & 3 for v in values), 'EL2 page keeps bits it should clear')
    return values


def pinned(summary, kernel, kc, root):
    """The three files must be the ones j314s-replay already carried through the whole chain."""
    known = json.loads(Path(summary).read_text())
    found = {n: hashlib.sha256(Path(p).read_bytes()).hexdigest()
             for n, p in (('kernel', kernel), ('collection', kc), ('root', root))}
    require(known['status'] == 'OFFLINE_REPLAY_MATCH' and known['inputs'] == found, f'Other inputs: {found}')
    return found


def stage2():
    """1 GiB of RAM at 1 TiB, as check.py maps it. Every other address traps to the monitor."""
    tables = bytearray(3 * 4096)
    pack_into('<Q', tables, 16, 0x40401003)
    pack_into('<Q', tables, 4096, 0x40402003)
    for i in range(512):
        pack_into('<Q', tables, 8192 + i * 8, (LOW + (i << 21)) | 0x7fd)
    return bytes(tables), 0x40400000


def uart_state(stream):
    """The model's registers and every byte it accepted."""
    require(packet(stream, 'Qqemu.PhyMemMode:1') == 'OK', 'Cannot inspect UART state')
    try:
        def read(addr, size):
            return b''.join(bytes.fromhex(packet(stream, f'm{addr + o:x},{min(1024, size - o):x}'))
                            for o in range(0, size, 1024))
        raw = read(STATE, 256)
        sent, trstat, fstat, busy, count = unpack_from('<5Q', raw)
        require(count <= 16 and sent <= 1 << 20, 'Bad UART state')
        data = read(CAPTURE, sent)
    finally:
        require(packet(stream, 'Qqemu.PhyMemMode:0') == 'OK', 'Cannot restore virtual reads')
    return dict(data=data, utrstat_reads=trstat, ufstat_reads=fstat, busy=busy,
                config=[list(unpack_from('<2I', raw, 128 + 8 * i)) for i in range(count)])


class Lab:
    """One matched pair and root, loaded once, run any number of times."""

    def __init__(self, kernel, kc, root):
        self.root = prepare(root)
        raw = collection.bounded_file(kc)
        self.pair = collection.inspect_pair(collection.bounded_file(kernel), raw)
        require(self.pair['version'].endswith('/DEVELOPMENT_ARM64_T6000') and self.pair['members'] == 11,
                'Expected T6000 development storage pair')
        self.symbols = symbols_of(kernel)
        Stage.setUpClass()
        try:
            test = Stage()
            with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
                parsed = test.run_c('macho', test.write('kc', raw), 'loaded')
                low, high, entry, _, self.image = macho_model(raw)
                require(parsed[0] == 'ret 0 ' and self.image == Path('loaded').read_bytes(), 'KC mapping mismatch')
                tree = topology_tree(defaults=True).ljust(0x5c284, b'\0')
                self.base, self.lay = layout(test, high - low, tree, self.root.stat().st_size)
        finally:
            Stage.tearDownClass()
        self.offset = entry - low
        self.plain = with_timer(with_memory_map(with_dram(tree, self.base, 8 << 30), self.lay))
        self.slide = self.lay['virt_base'] + self.lay['guest_base'] - self.lay['phys_base'] - low
        self.site = self.slide + self.symbols['_cpc_counter_set_value'] + 0x20
        require(self.site - (self.slide + self.symbols['_set_bp_ret'] + 12) == 0xa174, 'PMU layout changed')

    def run(self, reset, midr=ICESTORM, serial=False, variant=None, observe=True):
        """Boot once. Without observe, continue from the entry to whatever stops the guest."""
        lay, pc = self.lay, self.lay['guest_base'] + self.offset
        tree = with_uart_clock(with_uart0(self.plain)) if serial else self.plain
        tree = with_boot_seed(describe(with_options(tree), lay, self.root))
        word, = unpack_from('<I', self.image, self.offset)
        require(word >> 26 == 5 and 0 < word & 0x3ffffff < 1 << 25, 'Expected forward ARM64 B')
        start = self.offset + ((word & 0x3ffffff) << 2)
        barrier = self.image.find(bytes.fromhex('9f3b03d501000014'), start, start + 1024)
        require(barrier >= 0 and barrier % 4 == 0, 'No verified bootstrap barrier')
        args = bytearray(PAGE)
        pack_into('<HH4x4Q', args, 0, 3, 2, lay['virt_base'], lay['phys_base'], lay['mem_size'], lay['top'])
        pack_into('<QI', args, 96, lay['virt_base'] + lay['adt'] - lay['phys_base'], len(tree))
        line = b'rd=md0' + (SERIAL_ARGS if serial else b'')
        args[108:108 + len(line)] = line
        loads = dict(tables=stage2())
        for name, data, addr in (('image', self.image, lay['guest_base']), ('args', bytes(args), lay['bootargs']),
                                 ('tree', tree, lay['adt']), ('root', self.root.read_bytes(), lay['ramdisk'])):
            require(lay['phys_base'] <= addr and addr + len(data) <= self.base + (1 << 30), 'Outside backed RAM')
            loads[name] = data, LOW + addr - self.base
        defines = dict(CPU_OVRD_RESET=reset, PMU_SITE=self.site, BP_RET=1, ACTIVE_PMC=1,
                       BOOT_ARGS=lay['bootargs'], KERNEL_ENTRY=pc)
        if variant:
            defines[variant] = 1
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            guest = Guest(loads, defines, midr=midr, source=HERE / 'monitor.S')
            blocked = blocked_stop(Path('entry').read_bytes())
            if not observe:
                with guest:
                    return stopped(guest.stream, blocked)
            try:
                trace = check.observe(guest.vm, pc, lay['guest_base'] + start, lay['bootargs'], bytes(args),
                                      self.image[self.offset:self.offset + 4], lay['guest_base'] + barrier,
                                      True, reset, None, 'launchd', self.watch(midr, serial, blocked))
            finally:
                guest.__exit__()
        require(trace['read'] == hex(reset), 'Another CPU_OVRD value ran')
        return trace

    def watch(self, midr, serial, blocked):
        """runtime.py's enforcing observer, with the console around it."""
        inner = observer(self.symbols, self.slide, False, True, self.root.stat().st_size)

        def trace(stream, pc):
            identity = exception_registers(stream, ('VPIDR_EL2',))['VPIDR_EL2']
            require(not midr or identity == midr, f'Guest identifies as {identity:#x}')
            early = uart_state(stream)
            require(not early['config'] and not early['ufstat_reads'], 'Unexpected early UART access')
            for addr in (blocked, self.slide + self.symbols['_panic']):
                require(packet(stream, f'Z0,{addr:x},4') == 'OK', 'Cannot arm failure stop')
            try:
                result = inner(stream, pc)
            except (ValueError, OSError) as exc:
                raise ValueError(f'{exc}; {failure(stream, blocked)}') from exc
            late = uart_state(stream)
            require(serial or late == early, 'The UART was used after the MMU came on')
            return dict(result, midr=hex(identity), early_console=describe_uart(early),
                        **(dict(console=describe_uart(late)) if serial else {}))
        return trace


def describe_uart(state):
    data = state['data']
    return dict(text=data.decode('ascii', 'backslashreplace'), bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                utrstat_reads=state['utrstat_reads'], ufstat_reads=state['ufstat_reads'],
                config=[dict(ipa=hex(UART0 + off), value=hex(value)) for off, value in state['config']])


def blocked_stop(monitor):
    found = [i for i in range(0, len(monitor) & ~3, 4) if monitor[i:i + 4] == bytes.fromhex('00000014')]
    require(len(found) == 1, 'Expected one stop in the monitor')
    return 0x40200000 + found[0]


def stopped(stream, blocked):
    """Run to the monitor's stop and name the access it refused."""
    require(packet(stream, f'Z0,{blocked:x},4') == 'OK', 'Cannot arm the stop')
    require(packet(stream, 'c').startswith(('T05', 'S05')), 'No stop')
    regs = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
    require(regs[32] == blocked, f'Unexpected PC {regs[32]:#x}')
    fault = exception_registers(stream, ('HPFAR_EL2', 'FAR_EL2'))
    return dict(esr=hex(regs[10]), elr=hex(regs[11]),
                ipa=hex((fault['HPFAR_EL2'] & 0xfffffffff0) << 8 | fault['FAR_EL2'] & 0xfff))


def failure(stream, blocked):
    try:
        regs = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
        text = f'PC {regs[32]:#x} LR {regs[30]:#x} x0 {regs[0]:#x}'
        if regs[32] == blocked:
            text += f', monitor stop ESR {regs[10]:#x} ELR {regs[11]:#x}'
        elif regs[0] >> 48 == 0xffff:
            text += ' ' + repr(bytes.fromhex(packet(stream, f'm{regs[0]:x},80')).split(b'\0')[0])
        return text + ' console ' + repr(uart_state(stream)['data'][-400:])
    except (ValueError, OSError) as exc:
        return f'guest unreadable: {exc}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('kernel', 'kc', 'root', 'replay', 'el2_report', 'output'):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    os.umask(0o077)
    inputs = pinned(a.replay, a.kernel, a.kc, a.root)
    a.output = a.output.absolute()
    a.output.mkdir(mode=0o700)      # never reuse an earlier run
    lab = Lab(a.kernel, a.kc, a.root)
    values = reachable(a.el2_report, lab.pair['kernel_sha256'], lab.pair['collection_sha256'])
    report = dict(inputs,
                  el2_report=hashlib.sha256(a.el2_report.read_bytes()).hexdigest(),
                  cpu_ovrd=[hex(v) for v in values], runs=[lab.run(v) for v in values],
                  serial_runs=[lab.run(v, serial=True) for v in values],
                  userspace_started=False, install_eligible=False, hardware_boot_observed=False)
    require(pinned(a.replay, a.kernel, a.kc, a.root) == inputs, 'Inputs changed during the run')
    with (a.output / 'trace.json').open('x') as f:
        f.write(json.dumps(report, indent=2) + '\n')
    print(a.output / 'trace.json')


if __name__ == '__main__':
    main()
