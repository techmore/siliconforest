"""Concurrent QEMU virt hold test using the exact linked EL2 release page."""
from pathlib import Path
import socket
from struct import unpack_from
import subprocess
import time

from run import packet, require


def observe(vm, complete, rejected, page, stale):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(12)
        deadline = time.monotonic() + 5
        while True:
            try:
                sock.connect('debug.sock')
                break
            except (FileNotFoundError, ConnectionRefusedError):
                require(vm.poll() is None and time.monotonic() < deadline, 'QEMU startup failed')
                time.sleep(.01)
        with sock.makefile('rwb', buffering=0) as stream:
            for pc in (complete, rejected):
                require(packet(stream, f'Z0,{pc:x},4') == 'OK', 'Breakpoint failed')
            require(packet(stream, 'c').startswith(('T05', 'S05')), 'Unexpected stop')
            registers = bytes.fromhex(packet(stream, 'g'))
            stop = unpack_from('<Q', registers, 256)[0]
            require(stop == (rejected if stale else complete),
                    f'Unexpected stop at {stop:#x} x0={unpack_from("<Q", registers)[0]:#x}')
            if not stale:
                for cpu in range(10):
                    require(packet(stream, f'Hg{cpu+1:x}') == 'OK', 'Missing vCPU')
                    regs = bytes.fromhex(packet(stream, 'g'))
                    pc = unpack_from('<Q', regs, 256)[0]
                    require(unpack_from('<I', regs, 264)[0] & 0xc == 8, f'CPU {cpu} outside EL2')
                    if not cpu:
                        require(pc == complete, 'Primary did not finish')
                        continue
                    # QEMU may interrupt the core anywhere in its hold loop.
                    require(page + 0x240 <= pc <= page + 0x254, f'CPU {cpu} PC {pc:#x}')
                    reset, held = unpack_from('<QQ', regs, 21 * 8)
                    require(reset == 0x40a00080 + 8 * cpu and held == page, 'Wrong held vector')
                    require(unpack_from('<Q', regs, 3 * 8)[0] == 0x50444e4200000000 | cpu,
                            f'Wrong CPU {cpu} magic')
            return b''.join(bytes.fromhex(packet(stream, f'm{page+i:x},400'))
                            for i in range(0, 16384, 1024))


def execute_shared(rows, resident, page, cmdline, stale=False):
    data = bytearray(400)
    data[:320] = bytes(rows)
    data[320:320 + len(cmdline)] = cmdline
    Path('data').write_bytes(data)
    Path('page').write_bytes(resident)
    symbols = subprocess.check_output(['llvm-nm', 'concurrent.elf'], text=True)
    addresses = {name: int(addr, 16) for addr, kind, name in
                 (line.split() for line in symbols.splitlines()) if kind == 'T'}
    args = ['qemu-system-aarch64', '-machine', 'virt,gic-version=3,virtualization=on',
            '-cpu', 'max', '-accel', 'tcg,thread=multi', '-m', '64M', '-smp', '10',
            '-nodefaults', '-display', 'none', '-nic', 'none', '-S',
            '-gdb', 'unix:debug.sock,server=on,wait=off',
            '-device', 'loader,file=concurrent.elf,cpu-num=0',
            '-device', 'loader,file=data,addr=0x40600000,force-raw=on',
            '-device', f'loader,file=page,addr={page:#x},force-raw=on']
    with subprocess.Popen(args) as vm:
        try:
            return observe(vm, addresses['complete'], addresses['rejected'], page, stale)
        finally:
            vm.kill()
