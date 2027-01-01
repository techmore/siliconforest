"""Optional synthetic J314s ADT serial selection. No MMIO or device emulation."""
from struct import pack
from vm_fixture import adt_build, adt_parse

# A fixture-local reference, not a hardware identifier. XNU matches four bytes
# of /defaults/serial-device to the target's AAPL,phandle.
UART_HANDLE = pack('<I', 0x314)
UART_COMPAT = b'uart-1,samsung\0'
UART_PHYS = 0x39b200000


def with_uart0(tree):
    """Apply before with_boot_seed. Preserve the padded ADT reservation.

    pe_serial.c:apple_uart_setup maps the two 64-bit reg cells relative to
    the SoC base. Selecting this driver requires a separate UART MMIO model
    to make writes and subsequent FIFO polling meaningful.
    """
    root, used = adt_parse(tree)
    arm = root.find('/arm-io')
    defaults = root.find('/defaults')
    uart = root.find('/arm-io/uart0')
    if (any(tree[used:]) or root.get('target-type') != b'J314s\0' or
            defaults is None or uart is None or arm.get('device_type') != b't600x\0' or
            arm.get('ranges') != pack('<QQQ', 0, 0x200000000, 0x400000000) or
            uart.get('reg') != pack('<QQ', UART_PHYS - 0x200000000, 0x4000) or
            uart.get('interrupts') != pack('<I', 1097)):
        raise ValueError('Expected padded J314s topology with defaults and UART0')
    if (defaults.get('serial-device') is not None or uart.get('AAPL,phandle') is not None
            or uart.get('compatible') is not None):
        raise ValueError('Existing serial configuration')
    pending = [root]
    while pending:
        node = pending.pop()
        if node.get('AAPL,phandle') == UART_HANDLE:
            raise ValueError('UART fixture phandle already in use')
        pending.extend(node.children)
    defaults.set('serial-device', UART_HANDLE)
    uart.set('AAPL,phandle', UART_HANDLE)
    uart.set('compatible', UART_COMPAT)
    data = adt_build(root)
    if len(data) > len(tree):
        raise ValueError('UART properties exceed ADT reservation')
    return data.ljust(len(tree), b'\0')


if __name__ == '__main__':
    from check import topology_tree
    from vm_fixture import with_dram
    plain = topology_tree(defaults=True)
    base = with_dram(plain.ljust(0x5c284, b'\0'), 1 << 40, 8 << 30)
    result = with_uart0(base)
    root, used = adt_parse(result)
    uart = root.find('/arm-io/uart0')
    assert len(result) == len(base) and not any(result[used:])
    assert root.find('/defaults').get('serial-device') == uart.get('AAPL,phandle') == UART_HANDLE
    assert uart.get('compatible') == UART_COMPAT
    assert root.find('/chosen').get('dram-base') == pack('<Q', 1 << 40)
    collision, _ = adt_parse(base)
    collision.find('/chosen').set('AAPL,phandle', UART_HANDLE)
    for bad in (plain, result, adt_build(collision).ljust(len(base), b'\0'),
                topology_tree().ljust(len(base), b'\0'), base[:-1] + b'X'):
        try:
            with_uart0(bad)
        except ValueError:
            continue
        raise AssertionError('Accepted invalid fixture')
    print('J314s serial ADT checks passed')
