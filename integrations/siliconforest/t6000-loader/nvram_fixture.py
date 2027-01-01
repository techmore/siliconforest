# SPDX-License-Identifier: MIT
"""Empty volatile V3 proxy for the offline AppleARM J314s fixture only."""
from struct import pack, Struct

from vm_fixture import Node, adt_build, adt_parse


# Aurora's 27.3 J314s export gives the proxy length only. All bank contents,
# the single-bank geometry and the equal system/common split are synthetic.
BANK_SIZE = 0x2000
HEADER = Struct('<III4BII')


def with_options(tree):
    """Add /options and a fresh /chosen proxy before generating the boot seed.

    XNU IONVRAM.cpp:getNVRAMProperties/initImageFormat and
    IONVRAMV3Handler.cpp:v3_store_header, unserializeImage, unserializeVariables.
    No backing store, hardware controller, variable records or persistent state.
    """
    root, used = adt_parse(tree)
    chosen = root.find('/chosen')
    if root.get('target-type') != b'J314s\0' or chosen is None or any(tree[used:]):
        raise ValueError('Expected a padded J314s topology with /chosen')
    if root.find('/options') is not None or any(k.startswith('nvram-') for k, _, _ in chosen.props):
        raise ValueError('Existing options or NVRAM data')
    # The native multi-character C constant 'NVV3' is stored as a LE uint32.
    # Common capacity includes the header. Erased bytes terminate the scan.
    image = HEADER.pack(int.from_bytes(b'NVV3', 'big'), BANK_SIZE, 0,
                        0, 0, 1, 0, BANK_SIZE // 2, BANK_SIZE // 2)
    chosen.set('nvram-proxy-data', image.ljust(BANK_SIZE, b'\xff'))
    chosen.set('nvram-bank-size', pack('<I', BANK_SIZE))
    chosen.set('nvram-bank-count', pack('<I', 1))
    chosen.set('nvram-current-bank', pack('<I', 0))
    chosen.set('nvram-raw', pack('<I', 0))
    options = Node()
    options.set('name', b'options\0')
    root.children.append(options)
    result = adt_build(root)
    if len(result) > len(tree):
        raise ValueError('NVRAM proxy exceeds ADT reservation')
    return result.ljust(len(tree), b'\0')


if __name__ == '__main__':
    from check import topology_tree
    raw = topology_tree(defaults=True)
    source = raw.ljust(0x5c284, b'\0')
    padded = with_options(source)
    root, end = adt_parse(padded)
    assert len(source) == len(padded) and not any(padded[end:])
    assert root.find('/options').name == 'options'
    chosen = root.find('/chosen')
    data = chosen.get('nvram-proxy-data')
    assert len(data) == BANK_SIZE and data[:4] == b'3VVN'
    assert HEADER.unpack_from(data) == (0x4e565633, 8192, 0, 0, 0, 1, 0, 4096, 4096)
    assert data[24:] == b'\xff' * (BANK_SIZE - 24)
    for name, val in [('bank-size', BANK_SIZE), ('bank-count', 1), ('current-bank', 0), ('raw', 0)]:
        assert chosen.get('nvram-' + name) == pack('<I', val)
    collision, _ = adt_parse(source)
    collision.find('/chosen').set('nvram-bank-size', pack('<I', BANK_SIZE))
    for bad in (raw, padded, source[:-1] + b'X', adt_build(collision).ljust(len(source), b'\0')):
        try:
            with_options(bad)
        except ValueError:
            continue
        raise AssertionError('Invalid or populated fixture accepted')
    print('Empty V3 proxy verified, invalid inputs rejected')
