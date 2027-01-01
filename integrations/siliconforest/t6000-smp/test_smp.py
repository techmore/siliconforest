"""Read only public restore-tree files. Execute solely under QEMU TCG."""
import ctypes as c
from contextlib import chdir
import hashlib
import json
import os
from pathlib import Path
import re
import socket
from struct import pack, pack_into, unpack_from
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
BOOT = HERE.parent / 'm1-native-boot'
SRC = BOOT / 'b1/src'
sys.path[:0] = [str(HERE.parent / 't6000-emulation'), str(HERE.parent / 'j314s-aic'), str(BOOT)]
from run import packet, require
from test_aurora_adt import HASHES, block
from native_stub import STUB_SHA256, STUB_HEX
from shared_el2 import execute_shared

AURA = Path(os.environ['SF_AURA']).resolve()
RESTORE = Path(os.environ['SF_ADT_COLLECTION']).resolve()
PAGE = 0x41000000
ARGS = b'cpus=10 sfcpuheld=1'
U32 = c.c_uint32
U64 = c.c_uint64


class CPU(c.LittleEndianStructure):
    _fields_ = [('id', U32), ('cluster', U32), ('reg', U32), ('mpidr', U32),
                ('impl', U64), ('span', U64)]


def inventory(version):
    data = (RESTORE / 'extracted' / version / 't6000-j314s.txt').read_bytes()
    require(hashlib.sha256(data).hexdigest() == HASHES[version], 'Unknown restore tree')
    text = data.decode()
    require('target-type = J314s\n' in text and 'compatible = [arm-io,t6000]' in text,
            'Wrong restore target')
    nodes = json.loads((HERE.parents[2] / 'fixtures/apple-platform/t6000-j314s.json').read_text())['nodes']
    cpus = sorted((n['reg'][1], n['compatible']) for k, n in nodes.items() if k.startswith('cpus/cpu@'))
    require(len(cpus) == 10, 'Wrong Linux CPU count')
    rows = []
    for i, (mpidr, compatible) in enumerate(cpus):
        cpu = block(text, f'cpu{i}')
        require(compatible == ['apple,icestorm' if i < 2 else 'apple,firestorm'] and
                f'compatible = [{compatible[0]}, ARM,v8]' in cpu, 'Wrong CPU type')
        fields = [int(re.search(r'\n            ' + key + r' = (\d+)\n', cpu)[1])
                  for key in ('cpu-id', 'cluster-id', 'reg')]
        impl = re.search(r'cpu-impl-reg = \[(0x\w+), (0x\w+)\]', cpu)
        rows.append(CPU(*fields, mpidr, int(impl[1], 16), int(impl[2], 16)))
    return (CPU * 10)(*rows)


def compile_inputs():
    common = ['clang', '--target=aarch64-none-elf', '-march=armv8.5-a', '-mgeneral-regs-only',
              '-ffreestanding', '-ffunction-sections', '-fdata-sections', '-O2',
              '-I', SRC, '-I', AURA / 'src', '-I', AURA / 'sysinc', '-I', AURA]
    objects = []
    for path in (HERE / 'enter.S', HERE / 'plan.c', SRC / 'pdsf.c', AURA / 'src/string.c',
                 BOOT / 'stub/el2_drop.S'):
        name = path.stem + '.o'
        subprocess.run(common + ['-c', path, '-o', name], check=True)
        objects.append(name)
    subprocess.run(['ld.lld', '--gc-sections', '-Ttext=0x40200000', '-e', '_start',
                    '-o', 'plan.elf', *objects[:-1]], check=True)
    subprocess.run(common + ['-c', HERE / 'concurrent.S', '-o', 'concurrent.o'], check=True)
    subprocess.run(['ld.lld', '--gc-sections', '-Ttext=0x40200000', '-e', '_start',
                    '-o', 'concurrent.elf', 'concurrent.o', *objects[1:-1]], check=True)
    subprocess.run(['llvm-objcopy', '-O', 'binary', objects[-1], 'resident'], check=True)
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', '-shared', '-fPIC',
                    '-DPDSF_HOST', '-I', SRC, HERE / 'plan.c', SRC / 'pdsf.c', '-o', 'plan.so'], check=True)


def execute(rows, cpu, resident):
    data = bytearray(400)
    data[:320] = bytes(rows)
    data[320:320 + len(ARGS)] = ARGS
    pack_into('<I4xQ', data, 384, cpu, PAGE)
    Path('data').write_bytes(data)
    Path('page').write_bytes(resident)
    args = ['qemu-system-aarch64', '-machine', 'virt,virtualization=on', '-cpu', 'max',
            '-accel', 'tcg', '-m', '64M', '-smp', '1', '-nodefaults', '-display', 'none',
            '-nic', 'none', '-S', '-gdb', 'unix:debug.sock,server=on,wait=off',
            '-device', 'loader,file=plan.elf,cpu-num=0',
            '-device', 'loader,file=data,addr=0x40600000,force-raw=on',
            '-device', f'loader,file=page,addr={PAGE:#x},force-raw=on']
    with subprocess.Popen(args) as vm, socket.socket(socket.AF_UNIX) as sock:
        try:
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
                for address in (PAGE + 8, PAGE + 0x250):
                    require(packet(stream, f'Z0,{address:x},4') == 'OK', 'Breakpoint failed')
                    require(packet(stream, 'c').startswith(('T05', 'S05')), 'Unexpected stop')
                    regs = bytes.fromhex(packet(stream, 'g'))
                    require(unpack_from('<Q', regs, 32 * 8)[0] == address, 'Wrong PC')
                    require(unpack_from('<I', regs, 33 * 8)[0] & 0xc == 8, 'Expected EL2')
                    require(packet(stream, f'z0,{address:x},4') == 'OK', 'Cannot resume')
                return b''.join(bytes.fromhex(packet(stream, f'm{PAGE + i:x},400'))
                                for i in range(0, 16384, 1024))
        finally:
            vm.kill()


class SMP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compile_inputs()
        cls.lib = c.CDLL('./plan.so')
        cls.lib.j314s_plan.argtypes = [c.POINTER(CPU), U32, U32, U32, c.c_char_p, c.POINTER(U64)]
        cls.lib.j314s_check_acks.argtypes = [c.c_char_p, U64, U32]
        cls.page = Path('resident').read_bytes()
        require(hashlib.sha256(cls.page).hexdigest() == STUB_SHA256 and
                cls.page == bytes.fromhex(STUB_HEX), 'Changed EL2 page')
        require(cls.page[0x250:0x254] == pack('<I', 0xd503205f), 'Changed WFE location')

    def plan(self, rows, count=10, running=1, alive=1023, args=ARGS, valid=True):
        out = (U64 * 20)(*([123] * 20))
        rc = self.lib.j314s_plan(rows, count, running, alive, args, out)
        if not valid:
            self.assertLess(rc, 0)
            self.assertEqual(list(out), [123] * 20)
        else:
            self.assertEqual(rc, 0)
            self.assertEqual(list(out[:2]), [0, 0])
            for i in range(1, 10):
                self.assertEqual(out[2*i:2*i+2], [0x3f40 + 8*i, 0x50444e4200000000 | i])
        return out

    def test_restore_layout(self):
        for version in HASHES:
            rows = inventory(version)
            self.plan(rows)
            self.plan((CPU * 10)(*reversed(rows)))

    def test_refusal(self):
        rows = inventory('27.3')
        for k, v in [('count', 9), ('running', 2), ('running', 3), ('alive', 0x1ff), ('alive', 0x7ff)]:
            self.plan(rows, valid=False, **{k: v})
        for args in (b'cpus=10', b'cpus=8 sfcpuheld=1', b'cpus=1 ' + ARGS, ARGS + b' sfcpuheld=0'):
            self.plan(rows, valid=False, args=args)
        for k, v in [('id', 8), ('id', 10), ('reg', 0x10203), ('mpidr', 515), ('cluster', 1),
                     ('impl', rows[8].impl), ('span', 0)]:
            broken = (CPU * 10).from_buffer_copy(rows)
            setattr(broken[9], k, v)
            self.plan(broken, valid=False)

    def test_shared_el2(self):
        rows = inventory('27.3')
        slots = self.plan(rows)
        expected = bytearray(self.page)
        for cpu in range(1, 10):
            pack_into('<Q', expected, slots[2*cpu], slots[2*cpu+1])
        actual = execute_shared(rows, self.page, PAGE, ARGS)
        self.assertTrue(actual == expected, 'Unexpected shared page write')
        self.assertEqual(self.lib.j314s_check_acks(actual, len(actual), 0x3fe), 0)
        self.assertTrue(execute_shared(rows, actual, PAGE, ARGS, stale=True) == actual)

    def test_el2(self):
        page = self.page
        slots = self.plan(inventory('27.3'))
        check = self.lib.j314s_check_acks
        self.assertEqual(check(page, len(page), 0), 0)
        self.assertLess(check(page, len(page) - 1, 0), 0)
        self.assertLess(check(page, len(page), 1), 0)
        for cpu in range(1, 10):
            result = execute(inventory('27.3'), cpu, page)
            expected = bytearray(page)
            pack_into('<Q', expected, slots[2*cpu], slots[2*cpu+1])
            self.assertTrue(result == expected, f'Unexpected EL2 page change for CPU {cpu}')
            self.assertEqual(check(result, len(result), (2 << cpu) - 2), 0)
            self.assertLess(check(result, len(result), 0), 0)
            page = result
        self.assertEqual(check(page, len(page), 0x3fe), 0)
        self.assertLess(check(page, len(page), 0x1fe), 0)
        for index in (0, 1, 8, 9):
            damaged = bytearray(page)
            damaged[0x3f40 + index * 8] ^= 1
            self.assertLess(check(bytes(damaged), len(page), 0x3fe), 0)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        unittest.main()
