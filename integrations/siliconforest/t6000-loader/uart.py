"""Offline observation of Apple UART initialization and optional transmit bytes."""
from struct import pack, unpack_from

from run import packet, require
from serial_fixture import UART_PHYS
from vm_fixture import adt_build, adt_parse


def with_uart_clock(tree):
    # pe_identify_machine.c gets the fixed clock from the running CPU.
    # The default timebase alone does not set fix_frequency_hz.
    root, used = adt_parse(tree)
    cpus = root.find('/cpus')
    require(root.get('target-type') == b'J314s\0' and cpus is not None and not any(tree[used:]),
            'Expected a padded J314s fixture')
    running = [c for c in cpus.children if c.get('state') == b'running\0']
    require(len(running) == 1 and running[0].get('cpu-id') == pack('<I', 0)
            and running[0].get('fixed-frequency') is None, 'Unexpected UART clock source')
    running[0].set('fixed-frequency', pack('<I', 24_000_000))
    data = adt_build(root)
    require(len(data) <= len(tree), 'Clock exceeds ADT reservation')
    return data.ljust(len(tree), b'\0')


def trace_uart(stream, trace, slide, memory, inspect, reach, blocked, exception_registers, monitor):
    store = slide + 0xfffffe00073bf1fc
    require(memory(store, 4) == bytes.fromhex('b30200b9'), 'Expected STR W19, [X21]')
    result = reach('serial_init_return', 0xfffffe0007bebb60)
    require(result[0] == 1 and inspect()[0] == 33, 'Unexpected UART selection or PMU state')
    require(monitor.count(b'UARTINIT') == 1, 'Missing or ambiguous UART state')
    state = 0x40200000 + monitor.index(b'UARTINIT') + 8
    require(packet(stream, 'Qqemu.PhyMemMode:1') == 'OK', 'Cannot inspect UART storage')
    try:
        count, *words = unpack_from('<Q8I', memory(state, 40))
    finally:
        require(packet(stream, 'Qqemu.PhyMemMode:0') == 'OK', 'Cannot restore virtual reads')
    writes = list(zip(words[::2], words[1::2]))
    require(count == 4 and writes == [(4, 0x405), (0, 3), (0x28, 12), (8, 7)],
            f'Unexpected UART writes {writes!r}')
    return dict(trace, stop='UART_INIT_RETURN', serial_x0=hex(result[0]),
                store_pc=hex(store), syndrome=hex(0x93930044), fixed_clock_hz=24_000_000,
                writes=[dict(ipa=hex(UART_PHYS + off), value=hex(val)) for off, val in writes])


def trace_console(stream, trace, slide, memory, inspect, reach, blocked, exception_registers, monitor):
    result = trace_uart(stream, trace, slide, memory, inspect, reach, blocked, exception_registers, monitor)
    load = slide + 0xfffffe00073bed48
    require(memory(load, 4) == bytes.fromhex('970240b9'), 'Expected LDR W23, [X20]')
    require(monitor.count(b'UARTTX01') == 1, 'Missing UART transmit buffer')
    reach('startup_initialize_return', 0xfffffe0007bebb6c)
    reach('platform_second_return', 0xfffffe0007bebcd0)
    state = 0x40200000 + monitor.index(b'UARTINIT') + 8
    tx = 0x40200000 + monitor.index(b'UARTTX01') + 8
    require(packet(stream, 'Qqemu.PhyMemMode:1') == 'OK', 'Cannot inspect UART transmit buffer')
    try:
        config = memory(state, 72)
        require(unpack_from('<Q', config)[0] == 8 and config[8:40] == config[40:72],
                'Second UART initialization differs')
        polls, count = unpack_from('<QQ', memory(tx, 16))
        require(0 < count <= 1024 and count <= polls <= 4096, 'Invalid UART capture counts')
        data = memory(tx + 16, count)
        require(b'kprintf initialized' in data and b'found interrupt-controller' in data,
                'Missing early UART milestones')
    finally:
        require(packet(stream, 'Qqemu.PhyMemMode:0') == 'OK', 'Cannot restore virtual reads')
    return dict(result, stop='UART_TX_CAPTURE', uart_bytes=count, uart_polls=polls,
                uart_text=data.decode('ascii', errors='backslashreplace'), uart_hex=data.hex(),
                status_pc=hex(load), status_syndrome=hex(0x93970004))
