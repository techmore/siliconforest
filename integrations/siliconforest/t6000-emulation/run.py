"""Exercise the unchanged J314s raw diagnostic on a QEMU virt CPU, without hardware."""
import argparse
from contextlib import chdir
import hashlib
import json
from pathlib import Path
import socket
from struct import pack, pack_into, unpack_from
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent / 't6000-stage'
sys.path.insert(0, str(STAGE))
from test_stage import adt_build, node, sample, words

IMAGE = 0x41000000
PHYS = 0x10000000000
VIRT = 0xfffffe0000000000
RAM = 64 << 20
TREE = 0x800000


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def tables():
    pages = bytearray(3 * 4096)
    # L0 entries 0 and 2 address distinct L1 tables. Map the same block at
    # guest VAs 0x40000000 and 0x10000000000. The VM backs only its first 64 MiB.
    pack_into('<Q', pages, 0, 0x40401003)
    pack_into('<Q', pages, 16, 0x40402003)
    for off in (4096 + 8, 8192):
        pack_into('<Q', pages, off, 0x40000701)
    return pages


def boot_args(size, offset):
    # Offsets from the pinned m1n1 src/xnuboot.h for LP64.
    ba = bytearray(4096)
    pack_into('<HH4xQQQ', ba, 0, 3, 2, VIRT, PHYS, RAM)
    pack_into('<QI', ba, 96, VIRT + offset, size)
    return ba


def packet(stream, cmd):
    data = cmd.encode('ascii')
    stream.write(b'$' + data + b'#%02x' % (sum(data) & 255))
    require(stream.read(1) == b'+' and stream.read(1) == b'$', 'Unexpected GDB response')
    reply = bytearray()
    while True:
        c = stream.read(1)
        require(c and len(reply) < 65536, 'Truncated or oversized GDB response')
        if c == b'#':
            break
        reply.extend(c)
    require(stream.read(1) + stream.read(1) == b'%02x' % (sum(reply) & 255), 'GDB checksum mismatch')
    stream.write(b'+')
    return reply.decode('ascii')


def observe(vm, stop, log, expected, stack):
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
            def registers():
                return bytes.fromhex(packet(stream, 'g'))

            def hit(addr):
                require(packet(stream, f'Z0,{addr:x},4') == 'OK', 'Could not set breakpoint')
                require(packet(stream, 'c').startswith(('T05', 'S05')), 'Unexpected stop')
                regs = registers()
                require(unpack_from('<Q', regs, 32 * 8)[0] == addr, 'Wrong stop PC')
                return regs

            regs = hit(IMAGE + 0x800)
            require(unpack_from('<Q', regs)[0] == 0x40600000, 'Unexpected x0')
            require(packet(stream, f'z0,{IMAGE + 0x800:x},4') == 'OK', 'Could not resume')
            regs = hit(IMAGE + stop)
            sp = unpack_from('<Q', regs, 31 * 8)[0]
            require(IMAGE + stack - 0x20000 <= sp <= IMAGE + stack, 'Stack outside diagnostic')
            result = bytes.fromhex(packet(stream, f'm{IMAGE + log:x},50')).split(b'\0')[0].decode()
            require(result == f'J314S_DIAGNOSTIC {expected} SF_STOPPED', result)
            return result


def execute(tree, offset, expected, stop, log, stack):
    Path('args').write_bytes(boot_args(len(tree), offset))
    Path('tree').write_bytes(tree)
    args = ['qemu-system-aarch64', '-machine', 'virt', '-accel', 'tcg', '-cpu', 'max',
            '-m', '64M', '-smp', '1', '-nodefaults', '-display', 'none', '-nic', 'none',
            '-S', '-gdb', 'unix:debug.sock,server=on,wait=off']
    for filename, address in [('entry', 0x40200000), ('tables', 0x40400000), ('args', 0x40600000),
                              ('tree', 0x40000000 + TREE), ('stage', IMAGE)]:
        cpu = ',cpu-num=0' if filename == 'entry' else ''
        args.extend(['-device', f'loader,file={filename},addr={address:#x},force-raw=on{cpu}'])
    with subprocess.Popen(args) as vm:
        try:
            return observe(vm, stop, log, expected, stack)
        finally:
            vm.kill()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('stage', type=Path)
    ap.add_argument('--stage1', type=Path, help='also check the release size constraint')
    args = ap.parse_args()
    stage = args.stage.resolve()
    subprocess.run([sys.executable, '-B', STAGE / 'verify.py', stage], check=True, stdout=subprocess.PIPE)
    raw = (stage / 'j314s.diag').read_bytes()
    fit = None
    if args.stage1:
        first = args.stage1.stat().st_size
        span = (len(raw) + 512 + 4 + 16383) & ~16383
        require(span + 32768 <= first, 'Insufficient stage 1 space')
        fit = dict(stage1=first, stage2=len(raw), span=span, spare=first - span)
    symbols = {name: int(off, 16) for off, _, name in
               (line.split() for line in (stage / 'symbols.txt').read_text().splitlines())}
    stack = symbols['_stack_bot']
    require(stack == len(raw) and stack in (0x30000, 0x70000), 'Unexpected diagnostic stack')
    loop = pack('<II', 0xd503205f, 0x17ffffff)
    stop = raw.index(loop, symbols['j314_stage'], symbols['memcpy'])
    root = sample()
    missing = adt_build(root)
    chosen = node('chosen', **{'dram-base': words(PHYS), 'dram-size': words(16 << 30)})
    root.children.append(chosen)
    tree = adt_build(root)
    chosen.set('dram-size', words(RAM - 0x4000))
    short = adt_build(root)
    cases = [(tree, TREE, 'LAYOUT_MATCH'), (tree.replace(b'J314s', b'J314c'), TREE, 'TARGET'),
             (tree[:-60], TREE, 'ADT_INVALID'), (tree, RAM - 1, 'BOOT_ARGS'),
             (missing, TREE, 'DRAM'), (short, TREE, 'DRAM')]
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        subprocess.run(['clang', '--target=aarch64-none-elf', '-c', HERE / 'harness.S', '-o', 'entry.o'], check=True)
        subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', 'entry.o', 'entry'], check=True)
        Path('tables').write_bytes(tables())
        Path('stage').write_bytes(raw)
        results = [execute(t, off, label, stop, symbols['j314_log'], stack) for t, off, label in cases]
    print(json.dumps(dict(emulator='QEMU virt TCG', hardware_boot_observed=False,
                          stage_sha256=hashlib.sha256(raw).hexdigest(), synthetic_adt=True, size_check=fit,
                          entry=hex(IMAGE + 0x800), stop=hex(IMAGE + stop), results=results), indent=2))


if __name__ == '__main__':
    main()
