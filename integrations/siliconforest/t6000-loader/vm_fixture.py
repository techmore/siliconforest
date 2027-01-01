"""Offline J314s ADT variants for the single-vCPU VM trace only."""
import os
from pathlib import Path
from struct import pack
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'm1-native-boot/b1'))
from test_b1 import Node, PAGE, adt_build, adt_parse


def _extend(topo, properties, child=None):
    root, used = adt_parse(topo)
    chosen = root.find('/chosen')
    if root.get('target-type') != b'J314s\0' or chosen is None or any(topo[used:]):
        raise ValueError('Expected a zero-padded J314s topology with /chosen')
    if child is not None:
        if chosen.find(child) is not None:
            raise ValueError(f"Unexpected existing {child}")
        entry = Node()
        entry.set("name", child.encode() + b"\0")
        chosen.children.append(entry)
        chosen = entry
    for name, value in properties.items():
        if chosen.get(name) is not None:
            raise ValueError(f'Unexpected existing {name}')
        chosen.set(name, value)
    data = adt_build(root)
    if len(data) > len(topo):
        raise ValueError('Properties exceed reserved ADT size')
    return data.ljust(len(topo), b'\0')


def with_dram(topo, base, size):
    """Extend the padded synthetic topology without changing its reservation.

    osfmk/arm/arm_init.c reads both unsigned longs from /chosen before
    arm_vm_init. These describe the entire fixture DRAM bank, including the
    launcher reserve. They are distinct from the managed boot_args range.
    """
    if (base, size) != (1 << 40, 8 << 30):
        raise ValueError('Expected the complete J314s lab DRAM fixture')
    return _extend(topo, {'dram-base': pack('<Q', base), 'dram-size': pack('<Q', size)})


def with_boot_seed(tree):
    """Call separately for each guest boot. Never save or log the seeded ADT.

    osfmk/prng/prng_random.c requires 4 * SHA512_DIGEST_LENGTH bytes on
    ARM64. pexpert/gen/pe_gen.c consumes and clears /chosen/random-seed.
    """
    return _extend(tree, {'random-seed': os.urandom(256)})


def with_memory_map(tree, lay):
    """Describe only the three payloads actually loaded by the QEMU harness.

    arm_vm_prot_init asserts that chosen/memory-map exists. TrustCache and
    AuxKC are optional. The lab reserves space but supplies neither payload.
    Physical byte ranges mirror b1/src/pdsf_boot.c, including its zero-length
    Kernel-mach_header marker. b1/src/pdsf.c places tc just past ADT capacity.
    """
    kernel, args, adt, limit = (lay[key] for key in ('guest_base', 'bootargs', 'adt', 'tc'))
    if not (lay['phys_base'] <= kernel < args and args + PAGE <= adt and
            adt + len(tree) <= limit <= lay['top'] <= lay['phys_base'] + lay['mem_size']):
        raise ValueError('Invalid or overlapping memory map')
    if any(addr % PAGE for addr in (kernel, args, adt, limit)):
        raise ValueError('Unaligned memory map')
    return _extend(tree, {
        'DeviceTree': pack('<QQ', adt, limit - adt),
        'BootArgs': pack('<QQ', args, PAGE),
        'Kernel-mach_header': pack('<QQ', kernel, 0),
    }, child='memory-map')
