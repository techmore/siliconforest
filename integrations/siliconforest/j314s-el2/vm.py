# SPDX-License-Identifier: MIT
"""One QEMU virt EL2 guest under a private GDB socket. TCG only, no device passed through."""
from pathlib import Path
import re
import socket
from struct import unpack_from
import subprocess
import time
import xml.etree.ElementTree as ET

from page import HERE, decode
from run import packet, require

UART = 0x39b200000
M1_PRO_ICESTORM = 0x611f0240


class Guest:
    """RAM at 1 TiB like a J314s, a RAM page where uart0 is, and nothing mapped in between."""

    def __init__(self, loads, defines, midr=M1_PRO_ICESTORM, source='entry.S'):
        subprocess.run(['clang', '--target=aarch64-none-elf', '-march=armv8.5-a', '-c', HERE / source, '-o', 'entry.o',
                        *[f'-D{k}={v:#x}' for k, v in defines.items()]], check=True)
        subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.text', 'entry.o', 'entry'], check=True)
        Path('debug.sock').unlink(missing_ok=True)
        # UTRSTAT: transmit ready and empty. Writes to UTXH are read from the registers.
        Path('uart').write_bytes(bytes(16) + b'\x06' + bytes(15))
        # virt accepts RAM at fixed addresses only when it has a firmware image. This one is
        # all zero and never runs: the loader device below sets the first PC.
        Path('zero').write_bytes(bytes(4096))
        cmd = ['qemu-system-aarch64', '-machine', 'virt,virtualization=on', '-accel', 'tcg', '-smp', '1',
               '-cpu', 'max' + (f',midr={midr:#x}' if midr else ''), '-m', '1G,slots=2,maxmem=1200G',
               '-bios', 'zero', '-nodefaults', '-display', 'none', '-nic', 'none', '-S', '-gdb', 'unix:debug.sock,server=on,wait=off',
               '-object', 'memory-backend-ram,id=dram,size=1G,reserve=off',
               '-device', f'pc-dimm,memdev=dram,addr={1 << 40:#x}',
               '-object', 'memory-backend-ram,id=uart,size=2M', '-device', f'pc-dimm,memdev=uart,addr={UART:#x}',
               '-device', 'loader,file=entry,addr=0x40200000,force-raw=on,cpu-num=0',
               '-device', f'loader,file=uart,addr={UART:#x},force-raw=on']
        for name, (data, addr) in loads.items():
            Path(name).write_bytes(data)
            cmd += ['-device', f'loader,file={name},addr={addr:#x},force-raw=on']
        self.vm = subprocess.Popen(cmd)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(20)
        self.console, self.model, self.accesses = bytearray(), {}, []
        self.breakpoints, self.names = set(), None

    def __enter__(self):
        deadline = time.monotonic() + 10
        try:
            while True:
                try:
                    self.sock.connect('debug.sock')
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    require(self.vm.poll() is None and time.monotonic() < deadline, 'QEMU startup failed')
                    time.sleep(.01)
            self.stream = self.sock.makefile('rwb', buffering=0)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.vm.kill()
        self.vm.wait()
        self.sock.close()

    def ask(self, cmd):
        return packet(self.stream, cmd)

    def regs(self):
        """x0-x30, sp, pc, and the PSTATE word."""
        raw = bytes.fromhex(self.ask('g'))
        return unpack_from('<33Q', raw) + unpack_from('<I', raw, 264)

    def read(self, addr, size, physical=False):
        """Guest memory, through the current translation unless physical."""
        if physical:
            require(self.ask('Qqemu.PhyMemMode:1') == 'OK', 'No physical reads')
        data = self.ask(f'm{addr:x},{size:x}')
        if physical:
            require(self.ask('Qqemu.PhyMemMode:0') == 'OK', 'Cannot restore virtual reads')
        require(len(data) == 2 * size, f'Cannot read {addr:#x}: {data[:8]}')
        return bytes.fromhex(data)

    def write(self, addr, data):
        require(self.ask(f'M{addr:x},{len(data):x}:{data.hex()}') == 'OK', f'Cannot write {addr:#x}')

    def set_reg(self, number, value):
        require(self.ask(f'P{number:x}={value.to_bytes(8, "little").hex()}') == 'OK', 'Cannot set register')

    def arm(self, addr):
        if addr not in self.breakpoints:
            require(self.ask(f'Z0,{addr:x},4') == 'OK', f'No breakpoint at {addr:#x}')
            self.breakpoints.add(addr)

    def system(self):
        """Every system register QEMU describes, by name."""
        if self.names is None:
            xml, last = '', False
            while not last:
                part = self.ask(f'qXfer:features:read:system-registers.xml:{len(xml):x},800')
                require(part[:1] in ('l', 'm'), 'No register description')
                xml, last = xml + part[1:], part[0] == 'l'
            self.names = {r.get('name'): int(r.get('regnum')) for r in ET.fromstring(xml).iter('reg')}
        out = {}
        for name, number in self.names.items():
            value = self.ask(f'p{number:x}')
            if re.fullmatch('(?:[0-9a-f]{8}){1,2}', value):
                out[name] = int.from_bytes(bytes.fromhex(value), 'little')
        return out

    def run(self, stops, service=(), putc=(), limit=60):
        """Continue to one of stops. Serve listed Apple register accesses and note UART bytes."""
        for addr in {*stops, *service, *putc}:
            self.arm(addr)
        deadline = time.monotonic() + limit
        while True:
            require(time.monotonic() < deadline, f'No stop reached, console {bytes(self.console)}')
            pc = self.regs()[32]
            if pc in self.breakpoints:  # leave it armed, but step past it
                require(self.ask(f'z0,{pc:x},4') == 'OK', 'Cannot step off')
                self.ask('s')
                require(self.ask(f'Z0,{pc:x},4') == 'OK', 'Cannot rearm')
            if self.regs()[32] not in self.breakpoints:
                reply = self.ask('c')
                require(reply.startswith(('T05', 'S05')), f'Unexpected stop {reply}')
            regs = self.regs()
            pc = regs[32]
            # Serve every access before looking at stops. PC moves past it here.
            while pc in service and pc not in stops:
                word = int.from_bytes(self.read(pc, 4), 'little')
                access = decode(word)
                require(access, f'No Apple register access at {pc:#x}')
                is_read, name, rt = access
                if is_read:
                    require(name in self.model, f'{name} read without a model value')
                    self.set_reg(rt, self.model[name])
                else:
                    self.model[name] = 0 if rt == 31 else regs[rt]
                self.accesses.append(('read' if is_read else 'write', name, self.model[name], regs[33] >> 2 & 3))
                pc += 4
                self.set_reg(32, pc)
                regs = self.regs()
            if pc in stops:
                return regs
            if pc in putc:
                self.console.append(regs[int.from_bytes(self.read(pc, 4), 'little') & 31] & 255)
