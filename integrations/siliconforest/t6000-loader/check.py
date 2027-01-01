"""J314s address geometry and real ARM64 fileset loader test, without hardware."""
import argparse
from contextlib import chdir
import hashlib
import json
from pathlib import Path
import re
import socket
from struct import pack_into, unpack_from
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 't6000-emulation'))
from run import packet, require, tables
from test_b1 import Stage, align, PAGE, macho_model
from test_stage import adt_build, sample, u32, node, words
sys.path.insert(0, str(HERE.parent / 't6000-collection'))
import check_collection as collection


# Published representation in Aurora extracted/*/t6000-j314s.txt.
# The exporter can zero-fill private or unrecognized values.
RESTORE_DEVICE_TYPE = bytes(6)
J314S_DEVICE_TYPE = b't600x\0'


def topology_tree(defaults=False):
    root = sample()
    root.find('/arm-io').set('device_type', J314S_DEVICE_TYPE)
    root.children.append(node('chosen'))
    if defaults:
        root.children.append(node("defaults"))
        root.set('model', b'MacBookPro18,3\0')
        root.set('compatible', b'J314sAP\0MacBookPro18,3\0AppleARM\0')
        # Aurora J314s AIC phandle. The UART interrupt is one cell in this tree.
        aic = root.find('/arm-io/aic')
        aic.set('AAPL,phandle', u32(130))
        aic.set('interrupt-controller', b'master\0')
        aic.set('#address-cells', u32(0))
        root.find('/arm-io/uart0').set('interrupt-parent', u32(130))
    for i, cpu in enumerate(root.find('/cpus').children):
        cluster = 0 if i < 2 else 1 if i < 6 else 2
        core = i - (0, 2, 6)[cluster]
        cpu.set('device_type', b'cpu\0')
        cpu.set('reg', u32(cluster << 8 | core))
        cpu.set('state', b'waiting\0' if i else b'running\0')
        cpu.set('cluster-type', b'P\0' if cluster else b'E\0')
        cpu.set('cpu-impl-reg', words(0x210050000 + (cluster << 24) + (core << 20), 0x9008))
        # Synthetic disjoint lab IPAs only. EL2 traps any access to these pages.
        if defaults:
            cpu.set('acc-impl-reg', words(0x500000000 + (cluster << 24), 0x10000))
            cpu.set('cpm-impl-reg', words(0x500100000 + (cluster << 24), 0x10000))
    return adt_build(root)


PANEL_OFFSET = 192 << 20
PANEL_SIZE = 12096 * 1964
BACKED_VM = ('seed', 'map', 'uart', 'active', 'uart_model', 'console', 'iokit', 'platform', 'md0', 'launchd', 'amfi')
BP_MODES = ('bp', *BACKED_VM)
RESET_VALUES = (0, 0xf00000, 0x2a00000)


def layout(test, size, tree, root_size=384 << 20):
    board = json.loads((HERE.parents[2] / 'fixtures/apple-platform/t6000-j314s.json').read_text())
    hi, lo, shi, slo = board['nodes']['memory@10000000000']['reg']
    base = hi << 32 | lo
    end = base + (shi << 32 | slo)
    require(base == 1 << 40 and end == base + (8 << 30), 'Unexpected fixture geometry')
    # Rebase the existing test_b1 startup high-water mark. Capacities model
    # the launcher's reservations. No firmware or ramdisk is loaded here.
    top, reserve = base + 0x0a123440, 64 << 20
    sizes = (size, len(tree), align(len(tree) + 1024), 0x5d8000, 0x40000, 0x58000, root_size)
    phys = align(top + reserve, 32 << 20)
    for fixed in (0, phys + PAGE):
        actual = test.layout_c(top, reserve, fixed, end, *sizes)
        test.assertEqual(actual, test.layout_model(fixed or phys, end, *sizes))
    result = test.layout_c(top, reserve, 0, end, *sizes)
    test.assertEqual(test.layout_c(top, reserve, 0, result['top'] - 1, *sizes), -2)
    test.assertEqual(test.layout_c(top, reserve, phys + 4, end, *sizes), -3)
    test.assertEqual(test.layout_c(top, reserve, base, end, *sizes), -3)
    return base, result


def model_startup(stream, initial, reset, result, vector, corrected, observer=None):
    """Observe both EL2 traps and XNU's actual cold return, without writing registers."""
    ip = initial[32]
    expected = reset & ~0xf00000
    require(packet(stream, f'm{ip:x},c') == '09f53dd529ed689209f51dd5',
            'Unexpected CPU_OVRD read/modify/write sequence')
    require(initial[21] == 0, 'Warm restart is outside the model')

    def step():
        require(packet(stream, 's').startswith(('T05', 'S05')), 'Unexpected CPU_OVRD stop')
        return unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))

    for site, syndrome, value in ((ip, 0x62317d2b, reset), (ip + 8, 0x62317d2a, expected)):
        current = step()
        require(current[32] == 0x40200c00, f'Expected EL2 sync, got {current[32]:#x}')
        observed = False
        for _ in range(48):
            pc = current[32]
            require(0x40200000 <= pc < 0x40202000, 'Unexpected exit from EL2')
            opcode = packet(stream, f'm{pc:x},4')
            if opcode == '00000014':
                raise ValueError(f'Unhandled EL2 trap ESR={current[10]:#x} ELR={current[11]:#x}')
            if opcode == '2b401cd5':  # msr ELR_EL2, x11
                require(current[10] == syndrome and current[11] == site + 4, 'Wrong emulated access')
                saved, = unpack_from('<Q', bytes.fromhex(packet(stream, f'm{current[12]:x},8')))
                require(saved == value, 'CPU_OVRD storage mismatch')
                observed = True
            current = step()
            if current[32] == site + 4:
                break
        require(observed and current[32] == site + 4 and current[9] == value, 'Trap did not complete')
        require(current[:9] + current[10:32] == initial[:9] + initial[10:32],
                'Unexpected GPR or stack change')
        if site == ip:
            current = step()  # XNU executes its own AND
            require(current[32] == ip + 8 and current[9] == expected, 'Unexpected CPU_OVRD mask')
    for _ in range(4):
        current = step()
    require(current[32] == initial[30] and current[32] >> 48 == 0xffff,
            f'Expected high kernel return, got {current[32]:#x} LR={initial[30]:#x}')
    require(current[0] == initial[20] + initial[22] - initial[23], 'Wrong virtual boot args')
    # Verify that the high mapping is executable, not just a computed LR.
    opcode, = unpack_from('<I', bytes.fromhex(packet(stream, f'm{current[32]:x},4')))
    require(opcode & 0xffc003ff == 0xd10003ff, 'Expected SUB SP, SP, #imm at arm_init')
    frame_size = (opcode >> 10) & 0xfff
    entered = step()
    require(frame_size > 0 and entered[32] == current[32] + 4 and
            entered[31] == current[31] - frame_size and entered[0] == current[0],
            'High kernel prologue did not execute')
    result.update(mmu_enabled=True, register='CPU_OVRD', read_pc=hex(ip), read=hex(reset),
                  write=hex(expected), high_return=hex(current[32]), virtual_boot_args=hex(current[0]),
                  frame_size=frame_size, prologue_pc=hex(entered[32]), stop='ARM_INIT_PROLOGUE')

    if observer is not None:
        result.update(observer(stream, current[32]))
        return
    if vector is not None:
        result['arm_init_trace'] = trace_arm_init(stream, current[32], current[0], vector, corrected)
        result['stop'] = result['arm_init_trace']['stop']


def exception_registers(stream, names=('VBAR_EL1', 'ESR_EL1', 'ELR_EL1', 'FAR_EL1')):
    # QEMU assigns GDB register numbers dynamically. Read the live XML
    # description instead of assuming a particular set of CPU features.
    xml = packet(stream, 'qXfer:features:read:system-registers.xml:0,efff')
    require(xml.startswith('l'), 'Incomplete QEMU system register description')
    numbers = {r.get('name'): int(r.get('regnum')) for r in ET.fromstring(xml[1:]).iter('reg')}
    syndrome = {}
    for name in names:
        require(name in numbers, f'Missing {name}')
        value = packet(stream, f'p{numbers[name]:x}')
        require(len(value) == 16, f'Cannot read {name}')
        syndrome[name] = int.from_bytes(bytes.fromhex(value), 'little')
    return syndrome


def trace_arm_init(stream, start, boot_args, vector, corrected):
    """Follow the pinned development kernel to the expected abort or platform return."""
    # Linked PCs from llvm-objdump on the matched lab kernel. QEMU TCG
    # breakpoints stop before execution and never patch the guest image.
    pmu = corrected in ('pmu', *BP_MODES)
    topology = pmu or corrected == 'topology'
    expected = J314S_DEVICE_TYPE if topology else RESTORE_DEVICE_TYPE
    slide = start - 0xfffffe0007beb2c8
    stops = [
        ('static_if_init_return', start + 0x58c),
        ('memmove', slide + 0xfffffe0007bf2690),
        ('memmove_return', start + 0x5a4),
        ('cpu_data_init_return', start + 0x5bc),
        ('PE_init_platform', slide + 0xfffffe0007bb80a8),
        ('pe_arm_get_soc_base_phys', slide + 0xfffffe0007bb7814),
        ('property_call', slide + 0xfffffe0007bb7884),
        ('property_return', slide + 0xfffffe0007bb7888),
        ('strlcpy', slide + 0xfffffe00075633e8),
    ]
    if corrected:
        stops.extend([
            ('strlcpy_return', slide + 0xfffffe0007bb78a0),
            ('soc_base_return', slide + 0xfffffe0007bb74c4),
            ('identify_return', slide + 0xfffffe0007bb8194),
            ('platform_return', start + 0x5c8),
        ])
    else:
        stops.extend([
            ('strlen_load', slide + 0xfffffe00075b334c),
            ('EL1_sync', vector),
        ])
    if topology:
        stops.extend([
            ('chosen_return', start + 0x600),
            ('topology_entry', slide + 0xfffffe00075afd1c),
            ('topology_return', start + 0x6a4),
            ('boot_cpu_return', start + 0x6a8),
            ('max_cpu_return', start + 0xb50),
            ('thread_bootstrap_return', start + 0x700),
            ('cpu_bootstrap_return', start + 0x718),
            ('clock_return', start + 0x71c),
            ('startup_return', start + 0x72c),
            ('timer_call_return', start + 0x730),
            ('pmcr0_read', slide + 0xfffffe00075bc4f0),
        ])
    deadline = time.monotonic() + 15

    def memory(addr, size):
        data = packet(stream, f'm{addr:x},{size:x}')
        require(len(data) == size * 2, f'Cannot read {size} bytes at {addr:#x}')
        return bytes.fromhex(data)

    # Keep the exception breakpoint armed throughout. Helpers such as
    # strlcpy can also run earlier, so arm only the next expected site.
    require(packet(stream, f'Z0,{vector:x},4') == 'OK', 'Vector breakpoint failed')
    if topology:
        monitor = Path('entry').read_bytes()
        blocked = 0x40200000 + monitor.index(bytes.fromhex('00000014'))
        require(packet(stream, f'Z0,{blocked:x},4') == 'OK', 'EL2 trap breakpoint failed')
    for name, addr in stops:

        if addr != vector:
            require(packet(stream, f'Z0,{addr:x},4') == 'OK', 'Trace breakpoint failed')
        require(time.monotonic() < deadline, f'Trace deadline before {name}')
        require(packet(stream, 'c').startswith(('T05', 'S05')), f'Unexpected stop before {name}')
        regs = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
        if topology and regs[32] == blocked:
            raise ValueError(f'EL2 trap before {name}: ESR={regs[10]:#x} ELR={regs[11]:#x}')
        require(regs[32] == addr, f'Expected {name} at {addr:#x}, stopped at {regs[32]:#x}')
        require(packet(stream, f'z0,{addr:x},4') == 'OK', 'Trace breakpoint removal failed')
        if name == 'memmove':
            dest, src, size = regs[:3]
            require(src == boot_args and dest != src and size == 0x480, 'Unexpected boot_args copy')
            original = memory(src, size)
        elif name == 'memmove_return':
            require(regs[0] == dest and memory(dest, size) == original, 'Bad boot_args copy')
        elif name == 'PE_init_platform':
            require(regs[:2] == (0, dest) and regs[30] == start + 0x5c8, 'Wrong platform arguments')
        elif name == 'property_call':
            require(memory(regs[0] + 8, 5) == b'name\0' and memory(regs[0] + 44, 7) == b'arm-io\0',
                    'Expected the synthetic arm-io node')
            require(memory(regs[1], 12) == b'device_type\0' and
                    memory(addr, 4).hex() == '15f7ff97', 'Unexpected SecureDTGetProperty call')
            output, length = regs[2:4]
        elif name == 'property_return':
            status = regs[0] & 0xffffffff
            source = int.from_bytes(memory(output, 8), 'little')
            if corrected:
                count = int.from_bytes(memory(length, 4), 'little')
                require(status == 1 and source != 0 and count == 6, 'Expected six-byte device_type')
                value = memory(source, count)
                require(memory(source - 36, 12) == b'device_type\0' and value == expected,
                        'Unexpected restore device_type payload')
            else:
                require(status == 0xffffffff and source == 0, 'Expected missing device_type')
        elif name == 'strlcpy':
            require(regs[1:3] == (source, 32) and regs[30] == slide + 0xfffffe0007bb78a0,
                    'Unexpected strlcpy source, size or caller')
            buffer = regs[0]
        elif name == 'strlcpy_return':
            copied = expected.rstrip(b'\0')
            require(regs[0] == len(copied) and memory(buffer, len(copied)+1) == copied+b'\0',
                    'Wrong copied device type')
        elif name == 'chosen_return':
            require(regs[0] == 1, 'Missing chosen node')
        elif name == 'topology_return':
            inventory = unpack_from('<6I', memory(slide + 0xfffffe0007238d88, 24))
            require(inventory == (2, 10, 9, 3, 2, 0), f'Wrong XNU topology {inventory}')
        elif name == 'max_cpu_return':
            require(regs[0] == 9, f'Wrong max CPU {regs[0]}')
        elif name == 'boot_cpu_return':
            require(regs[0] == 0, 'Unexpected boot CPU')
        elif name == 'soc_base_return':
            soc_base = regs[0]
            require(soc_base == 0x200000000, 'Unexpected arm-io parent address')
        elif name == 'platform_return':
            require(regs[30] == addr, 'Wrong PE_init_platform return link')
        elif name == 'strlen_load':
            fault = addr
            require(regs[:2] == (0, 0) and regs[30] == slide + 0xfffffe000756340c and
                    memory(addr, 4).hex() == '2000c03d', 'Expected strlen LDR Q0, [X1] at NULL')

    trace = dict(checkpoints={name: hex(pc) for name, pc in stops},
                 boot_args_copy=hex(dest), copied_bytes=size, node='arm-io', property='device_type',
                 property_status=hex(status), strlcpy_source=hex(source))
    if topology:
        require(memory(addr, 4) == bytes.fromhex('16f039d5'), 'Expected PMCR0 read into x22')
        if pmu:
            from pmu import trace_pmu
            trace.update(soc_base=hex(soc_base), cpus=inventory[1], clusters=inventory[3], boot_cpu=0)
            return trace_pmu(stream, trace, slide, regs[21], memory, monitor, blocked, deadline, corrected, exception_registers)
        require(packet(stream, 'c').startswith(('T05', 'S05')), 'Expected a performance monitor trap')
        trapped = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
        require(trapped[32] == blocked and trapped[10:12] == (0x62307ec1, addr),
                'Unexpected EL2 performance counter syndrome or address')
        return dict(trace, stop='PMCR0_TRAP', soc_base=hex(soc_base), cpus=inventory[1],
                    clusters=inventory[3], boot_cpu=0, syndrome=hex(trapped[10]), elr=hex(trapped[11]))
    if corrected:
        return dict(trace, stop='PE_INIT_PLATFORM_RETURN', property_bytes=value.hex(),
                    property_length=count, soc_base=hex(soc_base))
    syndrome = exception_registers(stream)
    require(syndrome == dict(VBAR_EL1=vector, ESR_EL1=0x96000005, ELR_EL1=fault, FAR_EL1=0),
            f'Unexpected EL1 exception: {syndrome}')
    return dict(trace, stop='EL1_DATA_ABORT', instruction='ldr q0, [x1]',
                registers={k: hex(v) for k, v in syndrome.items()})


def observe(vm, pc, target, ba, args, code, barrier, stage2, reset, vector, corrected, observer=None):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(8)
        deadline = time.monotonic() + 5
        while True:
            try:
                sock.connect('debug.sock')
                break
            except (FileNotFoundError, ConnectionRefusedError):
                require(vm.poll() is None and time.monotonic() < deadline, 'QEMU startup failed')
                time.sleep(.01)
        with sock.makefile('rwb', buffering=0) as stream:
            for address in (pc, target):
                require(packet(stream, f'Z0,{address:x},4') == 'OK', 'Breakpoint failed')
                require(packet(stream, 'c').startswith(('T05', 'S05')), 'Unexpected stop')
                regs = bytes.fromhex(packet(stream, 'g'))
                require(unpack_from('<Q', regs, 32 * 8)[0] == address, 'Wrong XNU PC')
                require(unpack_from('<Q', regs)[0] == ba, 'Wrong x0 boot_args')
                require(packet(stream, f'z0,{address:x},4') == 'OK', 'Breakpoint removal failed')
                require(packet(stream, f'm{pc:x},4') == code.hex(), 'Entry changed')
                require(packet(stream, f'm{ba:x},6c') == args[:108].hex(), 'Bad boot_args prefix')

            if barrier is not None:
                require(packet(stream, f'Z0,{barrier:x},4') == 'OK', 'Bootstrap breakpoint failed')
                require(packet(stream, 'c').startswith(('T05', 'S05')), 'Bootstrap stop failed')
                values = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
                require(values[32] == barrier and values[20] == ba, 'Unexpected bootstrap PC or x20')
                root = values[25]
                require(root % PAGE == 0 and 1 << 40 <= root < (1 << 40) + (512 << 20) - 4*PAGE,
                        'Unexpected bootstrap page tables')
                # A 16 KiB translation granule has 2048 entries per page.
                # Check both initial L1 tables point inside the four-page allocation.
                for index, cursor in enumerate((values[23], values[22])):
                    address = root + index * PAGE + ((cursor >> 36) & 2047) * 8
                    descriptor, = unpack_from('<Q', bytes.fromhex(packet(stream, f'm{address:x},8')))
                    child = descriptor & 0x0000ffffffffc000
                    require(descriptor & 3 == 3 and child in (root + 2*PAGE, root + 3*PAGE),
                            f'Unexpected L1 descriptor {descriptor:#x} at {address:#x}')
                    slot = child + ((cursor >> 25) & 2047) * 8
                    block, = unpack_from('<Q', bytes.fromhex(packet(stream, f'm{slot:x},8')))
                    require(block & 3 == 1 and (block & 0x0000fffffe000000) == (values[23] & ~((1 << 25) - 1)),
                            f'Unexpected L2 block {block:#x} for {cursor:#x}')
                result = dict(before_common_start=hex(barrier), tables=hex(root),
                              physical=hex(values[23]), virtual=hex(values[22]))
                if stage2:
                    require(packet(stream, f'z0,{barrier:x},4') == 'OK', 'Cannot resume bootstrap')
                    enabled = False
                    for step in range(128):
                        state = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
                        ip = state[32]
                        require(1 << 40 <= ip < (1 << 40) + (512 << 20), 'Left the initial mapping')
                        op = packet(stream, f'm{ip:x},4')
                        if op == '001018d5':  # msr SCTLR_EL1, x0
                            enabled = bool(state[0] & 1)
                        if op == '09f53dd5':  # mrs x9, CPU_OVRD on H13
                            require(enabled, 'No MMU enable observed')
                            high = ip + values[22] - values[23]
                            require(packet(stream, f'm{high:x},4') == op, 'No matching kernel mapping')
                            if reset is not None:
                                model_startup(stream, state, reset, result, vector, corrected, observer)
                                break
                            require(packet(stream, 's').startswith(('T05','S05')), 'Unexpected register step')
                            vector, = unpack_from('<Q', bytes.fromhex(packet(stream,'g')), 32 * 8)
                            require(vector >> 48 == 0xffff and vector % 0x800 == 0,
                                    'Expected a high exception vector on generic QEMU')
                            result.update(mmu_enabled=True, register='CPU_OVRD',
                                          fault_pc=hex(ip), vector=hex(vector),
                                          stop='UNIMPLEMENTED_APPLE_REGISTER')
                            break
                        require(packet(stream, 's').startswith(('T05', 'S05')), 'Unexpected step')
                    else:
                        raise ValueError('No T6000 register checkpoint observed')
                return result


def execute(image, base, lay, tree, offset, bootstrap, stage2, reset=None, vector=None, corrected=False, pmu_site=None, root_file=None, panel_dir=None, aic_probe=False, observer=None):
    pc, ba = lay['guest_base'] + offset, lay['bootargs']
    word, = unpack_from('<I', image, offset)
    require(word >> 26 == 5 and 0 < (word & 0x3ffffff) < (1 << 25), 'Expected forward ARM64 B')
    delta = (word & 0x3ffffff) << 2
    require(offset + delta + 4 <= len(image), 'Entry branch outside image')
    barrier = None
    if bootstrap or stage2:
        # DSB ISH followed by the branch to common_start in the pinned XNU.
        pos = image.find(bytes.fromhex('9f3b03d501000014'), offset + delta, offset + delta + 1024)
        require(pos >= 0 and pos % 4 == 0, 'No verified bootstrap barrier')
        barrier = pc + pos - offset
    args = bytearray(PAGE)
    pack_into('<HH4x4Q', args, 0, 3, 2, lay['virt_base'], lay['phys_base'], lay['mem_size'], lay['top'])
    pack_into('<QI', args, 96, lay['virt_base'] + lay['adt'] - lay['phys_base'], len(tree))
    if root_file is not None:
        require(corrected in ('md0', 'launchd', 'amfi'), 'RAM root needs platform trace')
        args[108:114] = b'rd=md0'
    if panel_dir:
        require(base + PANEL_OFFSET + PANEL_SIZE <= lay['phys_base'], 'Panel overlaps managed RAM')
        pack_into('<6Q', args, 40, base + PANEL_OFFSET, 2, 12096, 3024, 1964, 0x1001e)
        args[114:117] = b' -v'
    if corrected == 'console':
        cmdline = b'debug=8 -enable_kprintf_spam'
        args[108:108 + len(cmdline)] = cmdline
    machine, assembly, translation = 'virt', 'handoff.S', tables()
    if stage2:
        machine, assembly = 'virt,virtualization=on', 'el2.S'
        translation = bytearray(3 * 4096)
        pack_into('<Q', translation, 16, 0x40401003)
        pack_into('<Q', translation, 4096, 0x40402003)
        for i in range(512 if corrected in BACKED_VM else 256):
            pack_into('<Q', translation, 8192 + i*8, (0x40000000 + (i << 21)) | 0x7fd)
    subprocess.run(['clang', '--target=aarch64-none-elf', '-c', HERE / assembly, '-o', 'entry.o',
                    *([] if reset is None else [f'-DCPU_OVRD_RESET={reset:#x}']),
                    *([] if pmu_site is None else [f'-DPMU_SITE={pmu_site:#x}']),
                    *(['-DBP_RET'] if corrected in BP_MODES else []),
                    *(['-DACTIVE_PMC'] if corrected in ('active', 'iokit', 'platform', 'md0', 'launchd', 'amfi') else []),
                    *(['-DAIC_PROBE'] if aic_probe else []),
                    *(['-DUART_MODEL'] if corrected in ('uart_model', 'console') else []),
                    *(['-DUART_TX'] if corrected == 'console' else []),
                    f'-DBOOT_ARGS={ba:#x}', f'-DKERNEL_ENTRY={pc:#x}'], check=True)
    subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', 'entry.o', 'entry'], check=True)
    qemu = ['qemu-system-aarch64', '-machine', machine, '-accel', 'tcg', '-cpu', 'max',
            '-m', '1G' if corrected in BACKED_VM else '512M', '-smp', '1', '-nodefaults', '-display', 'none', '-nic', 'none',
            '-S', '-gdb', 'unix:debug.sock,server=on,wait=off',
            '-device', 'loader,file=entry,addr=0x40200000,force-raw=on,cpu-num=0']
    for name, data, addr in [('tables', translation, base + 0x400000), ('image', image, lay['guest_base']),
                             ('args', args, ba), ('tree', tree, lay['adt'])]:
        require(base < addr <= base + (512 << 20) - len(data), 'Outside emulated RAM')
        Path(name).write_bytes(data)
        qemu.extend(['-device', f'loader,file={name},addr={0x40000000 + addr - base:#x},force-raw=on'])
    if root_file is not None:
        root_offset = lay['ramdisk'] - base
        require(0 < root_offset and root_offset + root_file.stat().st_size <= 1 << 30,
                'RAM root outside backed VM')
        qemu.extend(['-device', f'loader,file={root_file},addr={0x40000000 + root_offset:#x},force-raw=on'])
    if panel_dir:
        Path('panel-ram').unlink(missing_ok=True)
        qemu.extend(['-object', 'memory-backend-file,id=mem,size=1G,mem-path=panel-ram,share=on',
                     '-machine', 'memory-backend=mem'])
    with subprocess.Popen(qemu) as vm:
        try:
            checkpoint = observe(vm, pc, pc + delta, ba, args, image[offset:offset + 4], barrier,
                                 stage2, reset, vector, corrected, observer)
            if panel_dir:
                with open('panel-ram', 'rb') as f:
                    f.seek(PANEL_OFFSET)
                    frame = f.read(PANEL_SIZE)
                require(len(frame) == PANEL_SIZE and frame != frame[:4] * (3024 * 1964),
                        'Incomplete or uniform framebuffer')
                name = f'panel-{reset:08x}.x2rgb10le'
                with (panel_dir / name).open('xb') as output:
                    output.write(frame)
                checkpoint['panel'] = dict(file=name, sha256=hashlib.sha256(frame).hexdigest(),
                                           width=3024, height=1964, pitch=12096, hardware=False)
        finally:
            vm.kill()
    return dict(entry=hex(pc), observed_branch_target=hex(pc + delta), x0=hex(ba), bootstrap=checkpoint)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('collection', type=Path)
    parser.add_argument('--t6000-kernel', type=Path, help='validate a matching standalone T6000 kernel')
    parser.add_argument('--bootstrap', action='store_true', help='also verify XNU builds both early translation tables')
    parser.add_argument('--stage2', action='store_true', help='enter EL1 with the guest MMU initially off')
    parser.add_argument('--cpu-ovrd', action='store_true', help='also emulate startup CPU_OVRD at EL2')
    parser.add_argument('--trace-arm-init', action='store_true', help='trace cold arm_init after CPU_OVRD')
    parser.add_argument('--restore-device-type', action='store_true',
                        help='also trace the six-byte Aurora restore fixture')
    parser.add_argument('--j314s-topology', action='store_true', help='trace the ten-core J314s boot fixture')
    parser.add_argument('--pmu-init', action='store_true', help='also model one cold counter resync')
    parser.add_argument('--bp-ret', action='store_true', help='model one cold set_bp_ret register pair')
    parser.add_argument('--quick', action='store_true', help='development only: exercise one CPU_OVRD reset')
    parser.add_argument('--uart', action='store_true', help='trace UART selection to its first MMIO access')
    parser.add_argument('--active-pmc', action='store_true', help='exercise bounded cycle and instruction reads')
    parser.add_argument('--uart-model', action='store_true', help='model selected UART register accesses')
    parser.add_argument('--console', action='store_true', help='trace serial console output after initialization')
    parser.add_argument('--iokit', action='store_true', help='trace early IOKit and extension registration')
    parser.add_argument('--platform', action='store_true', help='trace AppleARM selection with the provider collection')
    parser.add_argument('--ram-root', type=Path, help='load an unmounted raw ext4 file for md0')
    parser.add_argument('--launchd', action='store_true', help='verify md0 mount and launchd image activation')
    parser.add_argument('--trace-amfi', action='store_true', help='reproduce the missing AMFI table fault on the pinned lab kernel')
    parser.add_argument('--panel-dir', type=Path, help='new directory for modeled J314s raw frames')
    parser.add_argument("--aic-probe", action="store_true", help="model two read-only J314s AICv2 probe loads")
    args = parser.parse_args()
    require(not args.trace_amfi or args.launchd, '--trace-amfi requires --launchd')
    require(not args.aic_probe or args.launchd, "--aic-probe requires --launchd")
    if args.panel_dir:
        require(args.launchd, '--panel-dir requires --launchd')
        args.panel_dir = args.panel_dir.absolute()
    require(not args.launchd or args.ram_root, '--launchd requires --ram-root')
    root_file = None
    if args.ram_root:
        require(args.platform, '--ram-root requires --platform')
        from ram_root import prepare
        root_file = prepare(args.ram_root)
    require(not args.platform or args.iokit, '--platform requires --iokit')
    require(not args.iokit or args.active_pmc, '--iokit requires --active-pmc')
    require(not args.console or args.uart_model, '--console requires --uart-model')
    require(not args.active_pmc or args.bp_ret, '--active-pmc requires --bp-ret')
    require(not args.uart_model or args.uart, '--uart-model requires --uart')
    require(not args.uart or args.bp_ret, '--uart requires --bp-ret')
    require(not args.quick or args.cpu_ovrd, '--quick requires --cpu-ovrd')
    resets = RESET_VALUES[:1] if args.quick else RESET_VALUES
    require(not args.bp_ret or args.pmu_init, '--bp-ret requires --pmu-init')
    require(not args.pmu_init or args.j314s_topology, '--pmu-init requires --j314s-topology')
    require(not args.j314s_topology or args.trace_arm_init, '--j314s-topology requires --trace-arm-init')
    require(not args.restore_device_type or args.trace_arm_init, '--restore-device-type requires --trace-arm-init')
    require(not args.trace_arm_init or args.cpu_ovrd, '--trace-arm-init requires --cpu-ovrd')
    require(not args.cpu_ovrd or args.stage2, '--cpu-ovrd requires --stage2')
    require(not args.stage2 or args.t6000_kernel, 'Stage 2 needs a matched T6000 pair')
    raw = collection.bounded_file(args.collection)
    pair = None
    if args.t6000_kernel:
        pair = collection.inspect_pair(collection.bounded_file(args.t6000_kernel), raw)
        identity = pair['version'].rsplit('/', 1)[-1]
    else:
        banners = set(re.findall(rb'Darwin Kernel Version [^\0\n]{1,512}\x00', raw))
        require(len(banners) == 1 and next(iter(banners)).endswith(b'/RELEASE_ARM64_VIRT\0'),
                'Expected RELEASE_ARM64_VIRT or use --t6000-kernel with a matching collection')
        identity = 'RELEASE_ARM64_VIRT'
    if args.panel_dir:
        args.panel_dir.mkdir(mode=0o700)
    Stage.setUpClass()
    try:
        test = Stage()
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            test.assertTrue(test.run_c('macho', test.write('truncated', raw[:4096]))[0].startswith('ret -1'))
            parsed = test.run_c('macho', test.write('kc', raw), 'loaded')
            test.assertEqual(parsed[0], 'ret 0 ')
            low, high, entry, count, reference = macho_model(raw)
            test.assertEqual(list(map(int, parsed[1].split())), [low, high, entry, count])
            image = Path('loaded').read_bytes()
            require(image == reference, 'C and Python loaded bytes differ')
            tree = adt_build(sample()).ljust(0x5c284, b'\0')
            base, lay = layout(test, high - low, tree, root_file.stat().st_size if root_file else 384 << 20)
            _, _, cmds = collection.commands(raw)
            text = collection.one([s for s in collection.segments(raw, cmds)
                                   if s.name == '__TEXT_EXEC' and s.prot & 4], 'executable text')
            require(text.vm <= entry <= text.vm + text.length - 4, 'Entry outside executable text')
            delta = (unpack_from('<I', image, entry - low)[0] & 0x3ffffff) << 2
            require(entry + delta <= text.vm + text.length - 4, 'Branch outside executable text')
            observed = execute(image, base, lay, tree, entry - low, args.bootstrap, args.stage2)
            if args.cpu_ovrd:
                vector = int(observed['bootstrap']['vector'], 16) if args.trace_arm_init else None
                observed['cpu_ovrd_model'] = [
                    execute(image, base, lay, tree, entry - low, True, True, reset, vector)['bootstrap']
                    for reset in resets]
            if args.restore_device_type:
                root = sample()
                root.find('/arm-io').set('device_type', RESTORE_DEVICE_TYPE)
                restored = adt_build(root).ljust(len(tree), b'\0')
                require(len(restored) == len(tree), 'Restore fixture exceeds ADT reservation')
                observed['restore_device_type'] = [
                    execute(image, base, lay, restored, entry - low, True, True, reset, vector, corrected=True)['bootstrap']
                    for reset in resets]
            if args.j314s_topology:
                topo = topology_tree().ljust(len(tree), b'\0')
                require(len(topo) == len(tree), 'Topology fixture exceeds ADT reservation')
                observed['j314s_topology'] = [
                    execute(image, base, lay, topo, entry - low, True, True, reset, vector,
                            corrected='topology')['bootstrap'] for reset in resets]
            if args.pmu_init:
                site = int(observed['j314s_topology'][0]['arm_init_trace']['elr'], 16)
                observed['pmu_init'] = [
                    execute(image, base, lay, topo, entry - low, True, True, reset, vector,
                            corrected='pmu', pmu_site=site)['bootstrap'] for reset in resets]
                if args.bp_ret:
                    from vm_fixture import with_dram, with_boot_seed, with_memory_map
                    dram = with_dram(topo, base, 8 << 30)
                    observed['bp_ret'] = [
                        execute(image, base, lay, dram, entry - low, True, True, reset, vector,
                                corrected='bp', pmu_site=site)['bootstrap'] for reset in resets]
                    observed['vm_seed'] = [
                        execute(image, base, lay, with_boot_seed(dram), entry - low, True, True, reset, vector,
                                corrected='seed', pmu_site=site)['bootstrap'] for reset in resets]
                    full = topology_tree(defaults=True).ljust(len(tree), b"\0")
                    require(len(full) == len(tree), "Defaults exceed ADT reservation")
                    from timer_fixture import with_timer
                    mapped = with_timer(with_memory_map(with_dram(full, base, 8 << 30), lay))
                    def run_variant(mode, fixture, disk=None):
                        return [execute(image, base, lay, with_boot_seed(fixture), entry - low, True, True,
                                        reset, vector, corrected=mode, pmu_site=site, root_file=disk,
                                        panel_dir=args.panel_dir if disk else None,
                                        aic_probe=args.aic_probe and disk is not None)['bootstrap']
                                for reset in resets]

                    observed['vm_map'] = run_variant('map', mapped)
                    if args.active_pmc:
                        observed['active_pmc'] = run_variant('active', mapped)
                        if args.iokit:
                            if args.platform:
                                from nvram_fixture import with_options
                                platform = with_options(mapped)
                                if root_file:
                                    from ram_root import describe
                                    require(pair['members'] >= 10 and b'com.apple.kec.pthread' in raw and b'com.apple.filesystems.ext4' in raw,
                                            'Expected ext4 provider collection')
                                    platform = describe(platform, lay, root_file)
                                mode = 'launchd' if args.launchd else 'md0' if root_file else 'platform'
                                if args.trace_amfi:
                                    mode = 'amfi'
                                observed['platform'] = run_variant(mode, platform, root_file)
                                if args.panel_dir:
                                    lay.update(panel_base=base + PANEL_OFFSET, panel_size=PANEL_SIZE)
                            else:
                                observed['iokit'] = run_variant('iokit', mapped)
                    if args.uart:
                        from serial_fixture import with_uart0
                        uart = with_uart0(mapped)
                        observed['uart'] = run_variant('uart', uart)
                        if args.uart_model:
                            from uart import with_uart_clock
                            observed['uart_model'] = run_variant('uart_model', with_uart_clock(uart))
                            if args.console:
                                observed['console'] = run_variant('console', with_uart_clock(uart))
            print(json.dumps(dict(control=identity, verified_pair=pair, collection_sha256=hashlib.sha256(raw).hexdigest(),
                                  linked_entry=hex(entry), segments=count, geometry='J314s 8 GiB fixture',
                                  layout={k: hex(v) for k, v in lay.items()}, qemu_tcg=observed, quick=args.quick,
                                  install_eligible=False, hardware_boot_observed=False), indent=2))
    finally:
        Stage.tearDownClass()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
