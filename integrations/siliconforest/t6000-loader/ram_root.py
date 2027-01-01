"""Supply a disposable file-backed image to the lab guest's memory disk."""
from pathlib import Path
from struct import pack
import stat

from vm_fixture import adt_build, adt_parse, PAGE
from run import require


def prepare(path):
    path = Path(path).absolute()
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and ',' not in str(path), 'Expected a regular RAM root file')
    require(0 < info.st_size <= 384 << 20 and info.st_size % PAGE == 0, 'Bad RAM root size')
    with path.open('rb') as image:
        image.seek(1024 + 56)
        require(image.read(2) == b'\x53\xef', 'Expected raw ext4, not a partitioned disk')
    return path


def describe(tree, lay, path):
    root, used = adt_parse(tree)
    entry = root.find('/chosen/memory-map')
    require(entry and entry.get('RAMDisk') is None and not any(tree[used:]), 'Bad RAMDisk node')
    size = path.stat().st_size
    addr = lay['ramdisk']
    require(addr + size <= lay['top'] and addr % PAGE == 0, 'RAMDisk exceeds reservation')
    entry.set('RAMDisk', pack('<QQ', addr, size))
    data = adt_build(root)
    require(len(data) <= len(tree), 'RAMDisk descriptor exceeds ADT reservation')
    return data.ljust(len(tree), b'\0')


def verify_launch(trace, reach, inspect, memory, device, size):
    root = reach('find_root_return', 0xfffffe00078ca6e4)
    require(root[0] == 0 and memory(root[19], 4) == b'md0\0', 'Expected md0 root')
    reach('vfs_mountroot', 0xfffffe0007632e1c)
    mounted = reach('mount_return', 0xfffffe00078ca730)
    require(mounted[0] == 0, f'Failed to mount md0: {mounted[0]}')
    reach('load_init_program', 0xfffffe00078fe41c)
    for index in range(3):
        args = reach(f'init_path_{index}', 0xfffffe00078fe674)
        if memory(args[2], 14) == b'/sbin/launchd\0':
            break
        reach(f"init_path_prologue_{index}", 0xfffffe00078fe678)
    else:
        raise ValueError('Missing /sbin/launchd attempt')
    reach('exec_mach_imgact', 0xfffffe00078f822c)
    return dict(trace, stop='LAUNCHD_EXEC_ATTEMPT', root='md0', root_bytes=size, device=hex(device),
                init_path='/sbin/launchd', mount_status=0, total_active_pairs=(inspect()[0] - 33) // 2)
