#!/usr/bin/env python3
"""Check the linked pre-MMU checkpoint, without executing kernel code."""
import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 't6000-collection'))
import check_collection as kc

MESSAGE = b'DARWIN_LAB_M1_BRINGUP checkpoint=start_first_cpu next=bootstrap_tables\r\n'
UART0 = 0x39b200000


def inspect(data):
    identity = kc.kernel(data)
    _, _, cmds = kc.commands(data)
    code = kc.one([s for s in kc.segments(data, cmds) if s.name == '__TEXT_EXEC'], 'code')
    pc = identity['entry']
    offset = code.offset + pc - code.vm
    branch, = struct.unpack_from('<I', data, offset)
    kc.require(branch >> 26 == 5, 'Expected immediate B at kernel entry')
    # Sign-extend imm26 before scaling to a byte displacement.
    start = pc + (((branch & 0x3ffffff) ^ 0x2000000) - 0x2000000) * 4
    pos = code.offset + start - code.vm
    kc.require(code.maps(start, 0xe0, pos), 'Startup outside file-backed code')
    words = struct.unpack_from('<56I', data, pos)

    def match(at, expected, label):
        kc.require(words[at // 4:at // 4 + len(expected)] == expected,
                   f'Unexpected {label} at {start + at:#x}')

    # Fixed layout of this lab routine. Include the branch displacements:
    # both rejected MIDRs must jump past all MMIO and inline data to +0xd4.
    match(0, (0xd510109f, 0xd5034fdf, 0xaa0003f4, 0xd2800015,
              0xf0ffffe0, 0x91000000, 0xd518c000), 'pre-MMU prologue')
    match(0x1c, (0xd5380001, 0xd3587c22, 0xf101845f, 0x54000561,
                 0xd3453c22, 0xf100485f, 0x54000501), 'Apple MIDR guard')
    lo, hi = words[14:16]
    kc.require(lo & 0xffe0001f == 0xd2a00001 and hi & 0xffe0001f == 0xf2c00001,
               'Expected MOVZ/MOVK into x1 with shifts 16 and 32')
    uart = ((lo >> 5 & 0xffff) << 16) | ((hi >> 5 & 0xffff) << 32)
    kc.require(uart == UART0, f'Unexpected physical UART {uart:#x}, expected {UART0:#x}')

    # ADR +0x88, postincrement LDRB, CBZ to drain. Each byte gets a new
    # 2^20 budget. UTRSTAT[1] permits UTXH, timeout skips the remaining line.
    match(0x40, (0x10000242, 0x38401443, 0x34000143), 'message reference')
    match(0x4c, (0xd2a00204, 0xb9401025, 0x37080085, 0xf1000484,
                 0x54ffffa1, 0x1400001d), 'bounded TX-ready poll')
    match(0x64, (0xb9002023, 0xd5033f9f, 0x17fffff6), 'UTXH store and loop')
    # UTRSTAT[2] or exhaustion goes to the same boot-argument loads.
    match(0x70, (0xd2a00204, 0xb9401025, 0x371002e5, 0xf1000484,
                 0x54ffffa1, 0x14000014), 'bounded drain poll')
    kc.require(data[pos + 0x88:pos + 0xd4] == MESSAGE.ljust(76, b'\0'),
               'Unexpected checkpoint bytes')
    match(0xd4, (0xf9400696, 0xf9400a97, 0xf9400e98), 'bootstrap continuation')
    return dict(sha256=kc.sha(data), version=identity['version'], entry=hex(pc),
                startup=hex(start), continuation=hex(start + 0xd4),
                implementer='0x61', parts=['0x24', '0x25'],
                uart0=hex(uart), status=hex(uart + 0x10), tx=hex(uart + 0x20),
                polls_per_byte=1 << 20, drain_polls=1 << 20,
                checkpoint=MESSAGE.decode('ascii'), scope='static pre-MMU checkpoint only',
                physical_output='unverified', later_console='undetermined')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    try:
        print(json.dumps(inspect(kc.bounded_file(parser.parse_args().kernel)), indent=2))
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f'UART check failed: {exc}\n')
