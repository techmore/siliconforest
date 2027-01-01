"""Offline J314s ADT timebase discovery. No timer registers are accessed."""
from struct import pack

from vm_fixture import Node, adt_build, adt_parse

# Aurora ADT collection 95ab72681e49537014eccc4dcb8ae57774313e9b,
# extracted/{26.6.2,27.2,27.3}/t6000-j314s.txt, /arm-io/aic-timebase.
# This subrange is inside the AIC mapping. It is not a separate MMIO device.
TIMER_REG = pack('<QQ', 0x8e148000, 0x1000)
TIMER_HANDLE = pack('<I', 131)


def with_timer(tree):
    """Extend a padded synthetic tree that uses the matching AIC phandle 130."""
    root, used = adt_parse(tree)
    arm = root.find('/arm-io')
    aic = root.find('/arm-io/aic')
    if (any(tree[used:]) or root.get('target-type') != b'J314s\0' or aic is None
            or arm.get('compatible') != b'arm-io,t6000\0'
            or arm.get('ranges') != pack('<QQQ', 0, 0x200000000, 0x400000000)
            or aic.get('compatible') != b'aic,2\0'
            or aic.get('reg') != pack('<QQ', 0x8e100000, 0x50000)
            or aic.get('AAPL,phandle') != pack('<I', 130)
            or aic.get('interrupt-controller') != b'master\0'):
        raise ValueError('Expected padded J314s topology with master AIC 130')
    pending = [root]
    while pending:
        node = pending.pop()
        if (node.name == 'aic-timebase' or node.get('AAPL,phandle') == TIMER_HANDLE
                or (node.get('device_type') or b'').split(b'\0')[0] == b'timer'):
            raise ValueError('Existing timer or conflicting timer phandle')
        pending.extend(node.children)
    timer = Node()
    timer.set('name', b'aic-timebase\0')
    timer.set('reg', TIMER_REG)
    timer.set('AAPL,phandle', TIMER_HANDLE)
    timer.set('device_type', b'timer\0')
    arm.children.insert(arm.children.index(aic) + 1, timer)
    data = adt_build(root)
    if len(data) > len(tree):
        raise ValueError('Timer exceeds ADT reservation')
    return data.ljust(len(tree), b'\0')


if __name__ == '__main__':
    from check import topology_tree
    plain = topology_tree(defaults=True)
    base = plain.ljust(0x5c284, b'\0')
    result = with_timer(base)
    root, used = adt_parse(result)
    timer = root.find('/arm-io/aic-timebase')
    assert len(result) == len(base) and not any(result[used:])
    assert timer.get('device_type') == b'timer\0' and timer.get('reg') == TIMER_REG
    assert timer.get('AAPL,phandle') == TIMER_HANDLE
    bad = [plain, result, topology_tree().ljust(len(base), b'\0'), base[:-1] + b'X']
    for prop, value in [('AAPL,phandle', TIMER_HANDLE), ('device_type', b'timer\0')]:
        collision, _ = adt_parse(base)
        collision.find('/chosen').set(prop, value)
        bad.append(adt_build(collision).ljust(len(base), b'\0'))
    for invalid in bad:
        try:
            with_timer(invalid)
        except ValueError:
            continue
        raise AssertionError('Accepted malformed timer fixture')
    print('J314s timer ADT checks passed')
