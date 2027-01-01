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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 't6000-emulation'))
from run import packet, require, tables
from test_b1 import Stage, align, PAGE, macho_model
from test_stage import adt_build, sample
sys.path.insert(0, str(HERE.parent / 't6000-collection'))
import check_collection as collection


def layout(test, size, tree):
    board = json.loads((HERE.parents[2] / 'fixtures/apple-platform/t6000-j314s.json').read_text())
    hi, lo, shi, slo = board['nodes']['memory@10000000000']['reg']
    base = hi << 32 | lo
    end = base + (shi << 32 | slo)
    require(base == 1 << 40 and end == base + (8 << 30), 'Unexpected fixture geometry')
    # Rebase the existing test_b1 startup high-water mark. Capacities model
    # the launcher's reservations. No firmware or ramdisk is loaded here.
    top, reserve = base + 0x0a123440, 64 << 20
    sizes = (size, len(tree), align(len(tree) + 1024), 0x5d8000, 0x40000, 0x58000, 384 << 20)
    phys = align(top + reserve, 32 << 20)
    for fixed in (0, phys + PAGE):
        actual = test.layout_c(top, reserve, fixed, end, *sizes)
        test.assertEqual(actual, test.layout_model(fixed or phys, end, *sizes))
    result = test.layout_c(top, reserve, 0, end, *sizes)
    test.assertEqual(test.layout_c(top, reserve, 0, result['top'] - 1, *sizes), -2)
    test.assertEqual(test.layout_c(top, reserve, phys + 4, end, *sizes), -3)
    test.assertEqual(test.layout_c(top, reserve, base, end, *sizes), -3)
    return base, result


def observe(vm, pc, target, ba, args, code, barrier, stage2):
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


def execute(image, base, lay, tree, offset, bootstrap, stage2):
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
    machine, assembly, translation = 'virt', 'handoff.S', tables()
    if stage2:
        machine, assembly = 'virt,virtualization=on', 'el2.S'
        translation = bytearray(3 * 4096)
        pack_into('<Q', translation, 16, 0x40401003)
        pack_into('<Q', translation, 4096, 0x40402003)
        for i in range(256):
            pack_into('<Q', translation, 8192 + i*8, (0x40000000 + (i << 21)) | 0x7fd)
    subprocess.run(['clang', '--target=aarch64-none-elf', '-c', HERE / assembly, '-o', 'entry.o',
                    f'-DBOOT_ARGS={ba:#x}', f'-DKERNEL_ENTRY={pc:#x}'], check=True)
    subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', 'entry.o', 'entry'], check=True)
    qemu = ['qemu-system-aarch64', '-machine', machine, '-accel', 'tcg', '-cpu', 'max',
            '-m', '512M', '-smp', '1', '-nodefaults', '-display', 'none', '-nic', 'none',
            '-S', '-gdb', 'unix:debug.sock,server=on,wait=off',
            '-device', 'loader,file=entry,addr=0x40200000,force-raw=on,cpu-num=0']
    for name, data, addr in [('tables', translation, base + 0x400000), ('image', image, lay['guest_base']),
                             ('args', args, ba), ('tree', tree, lay['adt'])]:
        require(base < addr <= base + (512 << 20) - len(data), 'Outside emulated RAM')
        Path(name).write_bytes(data)
        qemu.extend(['-device', f'loader,file={name},addr={0x40000000 + addr - base:#x},force-raw=on'])
    with subprocess.Popen(qemu) as vm:
        try:
            checkpoint = observe(vm, pc, pc + delta, ba, args, image[offset:offset + 4], barrier, stage2)
        finally:
            vm.kill()
    return dict(entry=hex(pc), observed_branch_target=hex(pc + delta), x0=hex(ba), bootstrap=checkpoint)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('collection', type=Path)
    parser.add_argument('--t6000-kernel', type=Path, help='validate a matching standalone T6000 kernel')
    parser.add_argument('--bootstrap', action='store_true', help='also verify XNU builds both early translation tables')
    parser.add_argument('--stage2', action='store_true', help='enter EL1 with the guest MMU initially off')
    args = parser.parse_args()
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
            base, lay = layout(test, high - low, tree)
            _, _, cmds = collection.commands(raw)
            text = collection.one([s for s in collection.segments(raw, cmds)
                                   if s.name == '__TEXT_EXEC' and s.prot & 4], 'executable text')
            require(text.vm <= entry <= text.vm + text.length - 4, 'Entry outside executable text')
            delta = (unpack_from('<I', image, entry - low)[0] & 0x3ffffff) << 2
            require(entry + delta <= text.vm + text.length - 4, 'Branch outside executable text')
            observed = execute(image, base, lay, tree, entry - low, args.bootstrap, args.stage2)
            print(json.dumps(dict(control=identity, verified_pair=pair, collection_sha256=hashlib.sha256(raw).hexdigest(),
                                  linked_entry=hex(entry), segments=count, geometry='J314s 8 GiB fixture',
                                  layout={k: hex(v) for k, v in lay.items()}, qemu_tcg=observed,
                                  install_eligible=False, hardware_boot_observed=False), indent=2))
    finally:
        Stage.tearDownClass()


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
