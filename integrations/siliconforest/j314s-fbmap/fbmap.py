# SPDX-License-Identifier: MIT
"""Boot the T6000 lab kernel with the J314s framebuffer above usable RAM. Offline QEMU TCG only.

The layout and boot arguments come from the built j314s-handoff planner, given a synthetic
firmware handoff. XNU then maps the framebuffer with its own code. Nothing in the guest is patched.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import chdir
import json
import mmap
import multiprocessing
import os
from pathlib import Path
import re
import socket
from struct import pack, pack_into, unpack, unpack_from
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
LOADER = HERE.parent / 't6000-loader'
sys.path[:0] = [str(LOADER), str(HERE.parent / 'j314s-handoff')]
import check  # first: it puts the emulator's and collection's directories on the path
from check import Stage, collection, macho_model, packet, require, topology_tree
from nvram_fixture import with_options
from timer_fixture import with_timer
from test_b1 import adt_build, adt_parse
from test_stage import words
import test_handoff as handoff

PAGE, MIB, GIB, BLOCK = 1 << 14, 1 << 20, 1 << 30, 2 << 20
LOW = 0x40000000            # QEMU RAM: EL2 monitor and stage 2 tables
GUEST = LOW + 32 * MIB      # then the start of the memory XNU was given
GUEST_SIZE = 1 * GIB        # the rest of usable RAM is unmapped and any access stops the run
PANIC_LOG = 0x80000         # size in the comment in XNU pe_init.c. Aurora's trees do not say
SCANOUT = 12096 * 1964
SENTINEL = (bytes(range(1, 252)) * 66)[:PAGE]
CASES = ('normal', 'unbacked', 'outside-dram', 'crosses-dram')


def firmware(seed):
    """The handoff suite's synthetic firmware, with the nodes the emulated XNU needs as well."""
    boot = handoff.Boot(seed)
    pram = (handoff.up(sum(boot.vram)), 0xb4000)
    board = topology_tree(defaults=True).ljust(0x5c284, b'\0')
    board, _ = adt_parse(with_options(with_timer(board)))
    entropy = os.urandom(256)

    def edit(tree):
        arm, chosen = board.find('/arm-io'), tree.find('/chosen')
        arm.children = [n for n in arm.children if n.name != 'dcp'] + [tree.find('/arm-io/dcp')]
        tree.props = board.props
        keep = [n for n in tree.children if n.name not in ('arm-io', 'cpus')]
        tree.children = [n for n in board.children if n.name != 'chosen'] + keep
        for name, _, value in board.find('/chosen').props:
            if name != 'name':
                chosen.set(name, value)
        chosen.set('random-seed', entropy)
        chosen.set('embedded-panic-log-size', pack('<I', PANIC_LOG))
        tree.find('/pram').set('reg', words(*pram))
    boot.edit = edit
    boot.ramdisk = 0
    return boot, pram


def guest_tree(data, lay, dram_size=None):
    """What the stage publishes, without the SEP, trust cache and log payloads the lab lacks."""
    root, _ = adt_parse(data)
    maps = root.find('/chosen/memory-map')
    maps.props = [p for p in maps.props if p[0] == 'name']
    for name, base, size in (('DeviceTree', lay['adt'], lay['tc'] - lay['adt']),
                             ('BootArgs', lay['bootargs'], PAGE),
                             ('Kernel-mach_header', lay['guest_base'], 0)):
        maps.set(name, words(base, size))
    if dram_size is not None:
        root.find('/chosen').set('dram-size', words(dram_size))
    out = adt_build(root)
    require(len(out) <= len(data), 'Guest tree outgrew the planned one')
    return out.ljust(len(data), b'\0')


def stage2(regions):
    """4 KiB granule, 2 MiB blocks: L0, L1, then one L2 page for each GiB that is used."""
    tables = bytearray(8192)
    at = LOW + 0x400000
    pack_into('<Q', tables, 16, (at + 4096) | 3)
    used = {}
    for ipa, pa, size in regions:
        require(not (ipa | pa | size) % BLOCK and ipa >> 39 == 2, 'Bad stage 2 region')
        for off in range(0, size, BLOCK):
            gib = ipa + off >> 30 & 511
            if gib not in used:
                used[gib] = len(tables)
                pack_into('<Q', tables, 4096 + gib * 8, (at + len(tables)) | 3)
                tables.extend(bytes(4096))
            slot = used[gib] + (ipa + off >> 21 & 511) * 8
            require(tables[slot:slot + 8] == bytes(8), 'Stage 2 regions overlap')
            pack_into('<Q', tables, slot, (pa + off) | 0x7fd)
    return tables


class Guest:
    """One paused QEMU with XNU's symbols."""

    def __init__(self, stream, ram, lay, symbols, slide, monitor):
        blocked, self.complete = (LOW + 0x200000 + monitor.index(bytes.fromhex(code)) for code in (
            '00000014', '6b1100912b401cd5'))  # b . and .Lcomplete in cpu-ovrd.inc
        self.hid, self.hid_log = 0x800, []  # DisDcMVAOps set, a synthetic value
        self.stream, self.ram, self.symbols, self.slide = stream, ram, symbols, slide
        self.phys_base = lay['phys_base']
        self.deadline = time.monotonic() + 300
        self.stops = {blocked: 'EL2_TRAP', self.at('_panic'): 'PANIC'}
        for addr in self.stops:
            self.command(f'Z0,{addr:x},4')
        self.sysregs = {}
        xml = packet(stream, 'qXfer:features:read:system-registers.xml:0,fffff')
        require(xml[:1] == 'l', 'Truncated register list')
        for name, num in re.findall(r'name="(\w+)"[^>]*regnum="(\d+)"', xml):
            self.sysregs[name] = int(num)

    def at(self, name):
        return self.slide + self.symbols[name]

    def command(self, text):
        require(packet(self.stream, text) == 'OK', 'Debugger refused ' + text)

    def sysreg(self, name):
        return int.from_bytes(bytes.fromhex(packet(self.stream, f'p{self.sysregs[name]:x}')), 'little')

    def read(self, addr, size):
        data = bytes.fromhex(packet(self.stream, f'm{addr:x},{size:x}'))
        require(len(data) == size, f'Cannot read {addr:#x}')
        return data

    def cache_control(self, regs):
        """Storage for HID4/EHID4, which XNU toggles around cleaning the panic log. Nothing else."""
        esr, pc = regs[10:12]
        first = self.at('_CleanPoC_DcacheRegion_Force_nopreempt')
        if esr & ~(0x1f << 5 | 1 | 1 << 17) != 0x62303c08 or not first <= pc < first + 0x200:
            return False
        rt, read = esr >> 5 & 31, esr & 1
        sp = regs[31]  # cpu-ovrd.inc saved x12, x13, x10, x11 there
        saved = sp - LOW + {12: 0, 13: 8, 10: 16, 11: 24}.get(rt, 0)
        if read:
            if rt in (10, 11, 12, 13):
                pack_into('<Q', self.ram, saved, self.hid)
            else:
                self.command(f'P{rt:x}={pack("<Q", self.hid).hex()}')
        else:
            value = unpack_from('<Q', self.ram, saved)[0] if rt in (10, 11, 12, 13) else regs[rt]
            require((value ^ self.hid) & ~0x800 == 0, 'Unexpected HID4 write')
            self.hid = value
        self.hid_log.append('read' if read else f'write {self.hid:#x}')
        require(len(self.hid_log) <= 3, 'Too many HID4 accesses')
        self.command(f'P20={pack("<Q", self.complete).hex()}')
        return True

    def go(self, where):
        """Continue to a symbol or address. Returns (stop name, registers)."""
        addr = self.at(where) if isinstance(where, str) else where
        self.command(f'Z0,{addr:x},4')
        while True:
            regs = self.resume(where)
            if self.stops.get(regs[32]) != 'EL2_TRAP' or not self.cache_control(regs):
                break
        self.command(f'z0,{addr:x},4')
        if regs[32] != addr:
            require(regs[32] in self.stops, f'Stopped at {regs[32]:#x} before {where}')
            return self.stops[regs[32]], regs
        return where, regs

    def resume(self, where):
        self.stream.write(b'$c#63')
        while True:  # the socket timeout is per read, the deadline covers the run
            require(time.monotonic() < self.deadline, f'Deadline before {where}')
            try:
                char = self.stream.read(1)
            except TimeoutError:
                raise ValueError(f'No stop at {where}') from None
            require(char, 'Debugger closed')
            if char == b'#':
                self.stream.read(2)
                self.stream.write(b'+')
                break
        return unpack_from('<33Q', bytes.fromhex(packet(self.stream, 'g')))

    def need(self, where):
        stop, regs = self.go(where)
        if stop == 'PANIC':
            raise ValueError(f'Panic before {where}: {self.text(regs[0])}')
        if stop == 'EL2_TRAP':
            raise ValueError(f'Trap before {where}: ESR={regs[10]:#x} ELR={regs[11]:#x} '
                             f'FAR={self.sysreg("FAR_EL2"):#x} HPFAR={self.sysreg("HPFAR_EL2"):#x}')
        return regs

    def text(self, addr):
        out = b''
        while b'\0' not in out and len(out) < 256:
            out += self.read(addr + len(out), 16)
        return out.split(b'\0')[0].decode(errors='replace')

    def phys(self, addr):
        off = addr - self.phys_base
        require(0 <= off < GUEST_SIZE, 'Translation table outside guest RAM')
        return unpack_from('<Q', self.ram, GUEST - LOW + off)[0]

    def walk(self, va):
        """XNU's own stage 1 leaf for a kernel address. 16 KiB granule, from TTBR1."""
        tcr = self.sysreg('TCR_EL1')
        bits = 64 - (tcr >> 16 & 63)
        require(tcr >> 30 & 3 == 1 and 36 < bits <= 47, f'Unexpected TCR {tcr:#x}')
        va &= (1 << bits) - 1
        table = self.sysreg('TTBR1_EL1') & 0xffffffffc000
        for shift in (36, 25, 14):
            entry = self.phys(table + (va >> shift & 2047) * 8)
            require(entry & 3 == 3, f'No page for {va:#x} at shift {shift}: {entry:#x}')
            table = entry & 0xffffffffc000
        return table, entry


def mapping(guest, call, phys, size):
    """Follow one io_map call and check the leaf of every page it promised."""
    require(call[:2] == (phys, size), f'io_map({call[0]:#x}, {call[1]:#x}) instead of {phys:#x}, {size:#x}')
    va = guest.need(call[30])[0]
    mair, leaves = guest.sysreg('MAIR_EL1'), set()
    for off in range(0, size, PAGE):
        page, entry = guest.walk(va + off)
        require(page == phys + off, f'Page {off:#x} maps {page:#x}')
        leaves.add(entry & ~0xffffffffc000)
    require(len(leaves) == 1, f'Mixed attributes {leaves}')
    leaf = leaves.pop()
    index = leaf >> 2 & 7
    return dict(virt=hex(va), pages=-(-size // PAGE), attribute_index=index,
                memory_type=hex(mair >> index * 8 & 255), writable=leaf >> 7 & 1 == 0,
                executable=leaf >> 53 & 3 != 3, shareability=leaf >> 8 & 3)


def untouched(ram, first, last):
    """First page in the range that no longer starts with the sentinel, or None."""
    for off in range(first, last, PAGE):
        skip, size = off % PAGE, min(PAGE - off % PAGE, last - off)
        if ram[off:off + size] != SENTINEL[skip:skip + size]:
            return off
    return None


def trace(guest, case, video, pram, lay, island, ram, frame):
    fb = video[0]
    result = {}
    guest.need('_PE_create_console')
    dram = [unpack('<Q', guest.read(guest.at(n), 8))[0] for n in ('_gDramBase', '_gDramSize')]
    usable = [unpack('<Q', guest.read(guest.at(n), 8))[0] for n in ('_gPhysBase', '_mem_size')]
    require(usable == [lay['phys_base'], lay['mem_size']], 'XNU does not manage the planned RAM')
    result.update(framebuffer_above_usable_ram=fb >= sum(usable),
                  gap_bytes=fb - sum(usable), dram_gib=dram[1] / GIB,
                  framebuffer_inside_dram=dram[0] <= fb and fb + SCANOUT <= sum(dram))
    require(result['framebuffer_above_usable_ram'], 'Framebuffer is not above usable RAM')
    if case == 'normal':
        call = guest.need('_io_map')
        result['panic_log'] = mapping(guest, call, pram[0], PANIC_LOG)
    call = guest.need('_initialize_screen')
    require(unpack_from('<Q', guest.read(call[0], 8))[0] == fb, 'PE_state has another framebuffer')
    size = handoff.up(SCANOUT)
    if case == 'crosses-dram':
        stop, regs = guest.go('_bsd_init')
        require(stop == 'PANIC', f'Expected a panic, got {stop}')
        result.update(stop='PANIC', message=guest.text(regs[0]))
        require('crosses DRAM boundary' in result['message'], result['message'])
        return result
    call = guest.need('_io_map')
    result['framebuffer'] = mapping(guest, call, fb, size)
    if case == 'unbacked':
        stop, regs = guest.go('_bsd_init')
        fault = (guest.sysreg('HPFAR_EL2') >> 4 & (1 << 40) - 1) << 12
        require(stop == 'EL2_TRAP' and regs[10] >> 26 == 0x24 and regs[10] >> 6 & 1 and
                fb <= fault < fb + SCANOUT, f'Expected a framebuffer write, got {stop} at {fault:#x}')
        result.update(stop='STAGE2_WRITE_FAULT', framebuffer_offset=fault - fb)
        return result
    guest.need('_bsd_init')
    if case == 'normal':
        require(guest.hid_log == ['read', 'write 0x0', 'write 0x800'],
                f'Unexpected panic log cleaning {guest.hid_log}')
    va = int(result['framebuffer']['virt'], 16)
    for off in range(0, size, PAGE):  # unchanged by VM startup
        require(guest.walk(va + off)[0] == fb + off, 'Framebuffer mapping changed by bsd_init')
    start = island[1] + fb - island[0]
    end, log = start + SCANOUT, island[1] + pram[0] - island[0]
    pixels = ram[start:end]
    for off in range(0, SCANOUT, PAGE):
        require(pixels[off:off + PAGE] != SENTINEL[:len(pixels) - off], f'Nothing drawn at {off:#x}')
    tail = log + (PANIC_LOG if case == 'normal' else 0)
    for first, last in ((island[1], start), (handoff.up(end), log), (tail, island[1] + island[2])):
        bad = untouched(ram, first, last)
        require(bad is None, f'XNU wrote outside the scanout and panic log: {bad}')
    gap = end % PAGE
    require(ram[end:handoff.up(end)] == SENTINEL[gap:], 'XNU wrote past the last row')
    cells = memoryview(pixels).cast('I')
    rows = [y for y in range(1964) if len(set(cells[y * 3024:(y + 1) * 3024])) > 1]
    if frame:
        frame.write_bytes(pixels)
    result.update(stop='BSD_INIT', colors=len(Counter(cells)), rows_with_text=len(rows),
                  last_text_row=max(rows, default=None), outside_scanout_unchanged=True)
    return result


def run(seed, case, image, low, entry, symbols, frame=None):
    boot, pram = firmware(seed)
    if case != 'normal':  # without a panic log the framebuffer is XNU's first use of that memory
        edit = boot.edit
        boot.edit = lambda tree: (edit(tree), tree.find('/chosen').props.remove(
            next(p for p in tree.find('/chosen').props if p[0] == 'embedded-panic-log-size')))
    boot.image = len(image)
    firmware_tree = boot.tree()
    planned = handoff.probe(boot, firmware_tree)
    require(isinstance(planned, handoff.Result), f'Handoff refused: {planned}')
    names = ('phys_base', 'virt_base', 'mem_size', 'guest_base', 'sepfw', 'preoslog',
             'bootargs', 'adt', 'tc', 'ramdisk', 'top')
    lay = dict(zip(names, planned.layout))
    video = unpack_from('<6Q', planned.args, 40)
    fb = video[0]
    dram = {'outside-dram': fb - boot.dram[0], 'crosses-dram': fb - boot.dram[0] + SCANOUT // 2 // PAGE * PAGE}
    tree = guest_tree(firmware_tree, lay, dram.get(case))
    args = bytearray(planned.args).ljust(PAGE, b'\0')
    args[0x6c:0x6c + 608] = b'-v'.ljust(608, b'\0')  # the stage writes its own command line too

    first = fb // BLOCK * BLOCK
    island = (first, GUEST - LOW + GUEST_SIZE, handoff.up(sum(pram), BLOCK) - first)
    regions = [(lay['phys_base'], GUEST, GUEST_SIZE)]
    if case != 'unbacked':
        regions.append((first, LOW + island[1], island[2]))
    total = handoff.up(island[1] + island[2], 64 * MIB)
    slide = lay['virt_base'] + lay['guest_base'] - lay['phys_base'] - low
    site = slide + symbols['_cpc_counter_set_value'] + 0x20
    require(site - (slide + symbols['_set_bp_ret'] + 12) == 0xa174, 'PMU layout changed')

    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        subprocess.run(['clang', '--target=aarch64-none-elf', '-c', LOADER / 'el2.S', '-o', 'entry.o',
                        '-DCPU_OVRD_RESET=0', f'-DPMU_SITE={site:#x}', '-DBP_RET', '-DACTIVE_PMC',
                        f'-DBOOT_ARGS={lay["bootargs"]:#x}',
                        f'-DKERNEL_ENTRY={lay["guest_base"] + entry - low:#x}'], check=True)
        subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', 'entry.o', 'entry'], check=True)
        monitor = Path('entry').read_bytes()
        require(monitor.count(bytes.fromhex('00000014')) == 1, 'Ambiguous monitor stop')
        with open('ram', 'w+b') as file:
            file.truncate(total)
            with mmap.mmap(file.fileno(), total) as ram:
                def put(data, offset):
                    ram[offset:offset + len(data)] = bytes(data)
                put(monitor, 0x200000)
                put(stage2(regions), 0x400000)
                for data, where in ((image, 'guest_base'), (args, 'bootargs'), (tree, 'adt')):
                    offset = lay[where] - lay['phys_base']
                    require(offset + len(data) <= GUEST_SIZE, 'Outside guest window')
                    put(data, GUEST - LOW + offset)
                for off in range(island[1], island[1] + island[2], PAGE):
                    put(SENTINEL, off)
                with subprocess.Popen([
                        'qemu-system-aarch64', '-machine', 'virt,virtualization=on,memory-backend=mem',
                        '-object', f'memory-backend-file,id=mem,size={total},mem-path=ram,share=on',
                        '-accel', 'tcg', '-cpu', 'max', '-m', f'{total // MIB}M', '-smp', '1', '-nodefaults',
                        '-display', 'none', '-nic', 'none', '-S', '-gdb', 'unix:debug.sock,server=on,wait=off',
                        '-device', f'loader,addr={LOW + 0x200000:#x},cpu-num=0']) as vm:
                    try:
                        with socket.socket(socket.AF_UNIX) as sock:
                            sock.settimeout(120)
                            until = time.monotonic() + 5
                            while True:
                                try:
                                    sock.connect('debug.sock')
                                    break
                                except (FileNotFoundError, ConnectionRefusedError):
                                    require(vm.poll() is None and time.monotonic() < until, 'QEMU startup failed')
                                    time.sleep(.02)
                            with sock.makefile('rwb', buffering=0) as stream:
                                guest = Guest(stream, ram, lay, symbols, slide, monitor)
                                return dict(seed=seed, case=case,
                                            **trace(guest, case, video, pram, lay, island, ram, frame))
                    finally:
                        vm.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('probe', type=Path, help='output of nix-build ../j314s-handoff')
    parser.add_argument('kernel', type=Path, help='standalone kernel.development.t6000')
    parser.add_argument('collection', type=Path, help='matching lab collection')
    parser.add_argument('--seed', type=int, action='append', help='synthetic firmware, default 0 to 3')
    parser.add_argument('--case', choices=CASES, action='append')
    parser.add_argument('--frames', type=Path, help='existing directory for raw x2rgb10le frames')
    parser.add_argument('--jobs', type=int, default=3, help='virtual machines at a time')
    opts = parser.parse_args()
    handoff.PROBE = opts.probe.absolute()
    frames = opts.frames and opts.frames.absolute()
    raw = collection.bounded_file(opts.collection)
    pair = collection.inspect_pair(collection.bounded_file(opts.kernel), raw)
    require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000'), 'Expected the T6000 lab kernel')
    low, high, entry, _, image = macho_model(raw)
    symbols = {}
    for row in subprocess.check_output(['llvm-nm', opts.kernel], text=True).splitlines():
        fields = row.split()
        if len(fields) == 3:
            symbols.setdefault(fields[2], int(fields[0], 16))
    plan = [(seed, 'normal') for seed in opts.seed or range(4)]
    plan += [((opts.seed or [0])[0], case) for case in CASES[1:]]
    plan = [(seed, case) for seed, case in plan if not opts.case or case in opts.case]
    # Separate processes: each run has its own directory. Forked, so they share the parsed kernel.
    with ProcessPoolExecutor(opts.jobs, multiprocessing.get_context('fork')) as pool:
        runs = list(pool.map(run, *zip(*[
            (seed, case, image, low, entry, symbols,
             frames / f'seed{seed}.x2rgb10le' if frames and case == 'normal' else None)
            for seed, case in plan])))
    for r in runs:
        if 'framebuffer' not in r:
            continue
        # Normal uncached memory inside DRAM, a device type if the tree says it is not DRAM.
        kind = (7, '0xc') if r['case'] == 'outside-dram' else (1, '0x44')
        for name in {'framebuffer', 'panic_log'} & set(r):
            m = r[name]
            require((m['attribute_index'], m['memory_type']) == kind and m['writable'] and
                    not m['executable'], f'Unexpected {name} attributes {m}')
    print(json.dumps(dict(status='OFFLINE_MAPPING_CHECKED', kernel_sha256=pair['kernel_sha256'],
                          collection_sha256=pair['collection_sha256'], runs=runs,
                          install_eligible=False, hardware_boot_observed=False), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
