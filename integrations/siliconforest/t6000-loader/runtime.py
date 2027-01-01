"""Offline T6000 process 1 negative control for rebuilt DEVELOPMENT kernels."""
import argparse
from contextlib import chdir
import json
from pathlib import Path
from struct import unpack_from
import subprocess
import tempfile

from check import (Stage, collection, execute, layout, macho_model, packet, require,
                   topology_tree, RESET_VALUES)
from nvram_fixture import with_options
from timer_fixture import with_timer
from vm_fixture import with_dram, with_memory_map, with_boot_seed
from ram_root import describe, prepare


def observer(symbols, slide, control, require_enforcement, root_size):
    def trace(stream, pc):
        require(pc == slide + symbols['_arm_init'], 'Unexpected arm_init slide')
        seen = {}

        def until(name, addr):
            require(packet(stream, f'Z0,{addr:x},4') == 'OK', 'Cannot arm ' + name)
            require(packet(stream, 'c').startswith(('T05', 'S05')), 'No stop at ' + name)
            regs = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
            require(regs[32] == addr, f'Unexpected PC {regs[32]:#x} at {name}')
            require(packet(stream, f'z0,{addr:x},4') == 'OK', 'Cannot disarm ' + name)
            seen[name] = hex(addr)
            return regs

        def hit(name):
            return until(name, slide + symbols[name])

        def read(addr, n):
            return bytes.fromhex(packet(stream, f'm{addr:x},{n:x}'))

        def providers():
            fields = {}
            for name in ('_g_crypto_funcs', '_img4if', '_amfi', '_libCoreEntitlements'):
                pointer = unpack_from('<Q', read(slide + symbols[name], 8))[0]
                fields[name[1:]] = pointer != 0
                if name == '_g_crypto_funcs' and pointer:
                    # Validate the SHA256_Init load of ccsha256_di at offset 48
                    # against the pinned ARM64 register_crypto.h layout.
                    require(read(slide + symbols['_SHA256_Init'] + 16, 4) == bytes.fromhex('001940f9'),
                            'Unexpected SHA256_Init layout')
                    table = unpack_from('<7Q', read(pointer, 56))
                    fields['sha256_descriptor'] = table[6] != 0
                    fields['digest_init_update_final'] = all(table[:3])
            return fields

        cache = {}
        if '_sf_trusted_module_pins' in symbols:
            # The global runtime entry precedes the static cache load in
            # startup.c. Do not call any guest function from the debugger.
            hit('_trust_cache_runtime_init')
            cache['at_init'] = providers()
            hit('_load_static_trust_cache')
            cache['at_static_load'] = providers()
        mounted = until('mounted', hit('_vfs_mountroot')[30])
        require(mounted[0] == 0, 'Root mount failed')
        hit('_load_init_program')
        for attempt in range(3):
            args = hit('_load_init_program_at_path')
            if read(args[2], 14) == b'/sbin/launchd\0':
                break
            until('advance', args[32] + 4)
        else:
            raise ValueError('No launchd attempt')
        hit('_exec_mach_imgact')
        original = hit('_parse_machfile')
        query_state = {}
        if '_sf_query_entitlement_boolean' in symbols:
            # nc_smr_level_t is uint32_t in the pinned vfs_cache.c. The
            # process callbacks require SMR to hold a process text vnode.
            level, = unpack_from('<I', read(slide + symbols['_nc_smr_enabled'], 4))
            require(level in (0, 1), 'Unknown name-cache SMR setting')
            query_state = dict(nc_smr_enabled=bool(level), amfi_present=providers()['amfi'])
        if cache:
            cache['at_exec'] = providers()
            # sf_tc_state.ready is the first byte of the lab-only state.
            ready = read(slide + symbols['_sf_tc_state'], 1)
            require(ready == b'\0', 'Unexpected active cache without providers')
            cache['runtime_ready'] = False
        # Confirm the exact pinned vfs_flags load before using the mount offset.
        require(read(slide + symbols['_vfs_flags'], 4) == bytes.fromhex('087040b9'),
                'Unknown vfs_flags layout')
        require(read(slide + symbols['_vnode_mount'], 4) == bytes.fromhex('006c40f9'),
                'Unknown vnode_mount layout')
        vnode = unpack_from('<Q', read(slide + symbols['_rootvnode'], 8))[0]
        require(vnode != 0, 'Missing root vnode')
        root = unpack_from('<Q', read(vnode + 0xd8, 8))[0]
        require(root != 0, 'Missing root mount')
        flags = unpack_from('<I', read(root + 0x70, 4))[0]
        # MNT_ROOTFS | MNT_RDONLY, excluding MNT_UNION. This observes the
        # mount only, not vnode writer counts or future remounts.
        readonly = (flags & 0x4021) == 0x4001
        # Pinned bsd/dev/memdev.c, mdev[0]. Check the size against the
        # supplied image before interpreting mdInited and mdRO.
        pages, md_flags = unpack_from('<II', read(slide + symbols['_mdev'] + 8, 8))
        require(pages * 4096 == root_size and md_flags & 1, 'Unexpected md0 layout')
        enforcement = {}
        for flag in ('cs_process_enforcement_enable', 'cs_system_enforcement_enable',
                     'mac_proc_enforce', 'mac_vnode_enforce'):
            value = read(slide + symbols['_' + flag], 4)
            require(len(value) == 4, 'Missing enforcement state: ' + flag)
            enforcement[flag] = int.from_bytes(value, 'little')
        if require_enforcement:
            require(md_flags & 2, 'md0 is writable')
            require(readonly, f'Expected a read-only non-union root, flags {flags:#x}')
            require(all(v == 1 for v in enforcement.values()), f'Enforcement off: {enforcement}')
        for name in ('_amfi', '_libCoreEntitlements'):
            require(read(slide + symbols[name], 8) == bytes(8), 'Unexpected provider ' + name)
        if control:
            hit('_accelerate_entitlement_queries')
            stop = 'UNGUARDED_CONTEXT_ENTRY'
        else:
            message = b'T6000 lab: missing AMFI/CoreEntitlements provider, denying mach_loader request'
            log = hit('_printf')
            require(read(log[0], len(message)) == message, 'Unexpected denial message')
            returned = until('mach_loader_return', original[30])
            require(returned[0] & 0xffffffff == 6, 'Expected LOAD_PROTECT')
            stop = 'LAUNCHD_LOAD_PROTECT'
        return dict(stop=stop, checkpoints=seen, enforcement=enforcement, trust_cache=cache,
                    query_state=query_state, root_flags=hex(flags), readonly_root=readonly,
                    md0_flags=hex(md_flags),
                    mount_status=0, userspace_started=False)
    return trace


def run(kernel, kc, root, control, quick, require_enforcement=False):
    root = prepare(root)
    raw = collection.bounded_file(kc)
    pair = collection.inspect_pair(collection.bounded_file(kernel), raw)
    require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000') and pair['members'] == 11,
            'Expected T6000 development storage pair')
    symbols = {}
    for row in subprocess.check_output(['llvm-nm', kernel], text=True).splitlines():
        fields = row.split()
        if len(fields) == 3 and fields[1] in ('S', 's', 'D', 'd'):
            symbols[fields[2]] = int(fields[0], 16)
    if require_enforcement:
        for name in ('_sf_adjust_no_claims', '_sf_trusted_snapshot', '_sf_check_signature',
                     '_sf_mac_receipt_begin', '_sf_mac_receipt_complete', '_sf_mac_receipt_end'):
            require(name in symbols, 'Missing snapshot runtime symbol ' + name)
    Stage.setUpClass()
    try:
        test = Stage()
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            parsed = test.run_c('macho', test.write('kc', raw), 'loaded')
            low, high, entry, _, image = macho_model(raw)
            require(parsed[0] == 'ret 0 ' and image == Path('loaded').read_bytes(), 'KC mapping mismatch')
            tree = topology_tree(defaults=True).ljust(0x5c284, b'\0')
            base, lay = layout(test, high-low, tree, root.stat().st_size)
            tree = with_options(with_timer(with_memory_map(with_dram(tree, base, 8 << 30), lay)))
            tree = describe(tree, lay, root)
            slide = lay['virt_base'] + lay['guest_base'] - lay['phys_base'] - low
            site = slide + symbols['_cpc_counter_set_value'] + 0x20
            require(site - (slide + symbols['_set_bp_ret'] + 12) == 0xa174, 'PMU layout changed')
            runs = []
            for reset in RESET_VALUES[:1] if quick else RESET_VALUES:
                runs.append(execute(image, base, lay, with_boot_seed(tree), entry-low, True, True,
                                    reset, corrected='launchd', pmu_site=site, root_file=root,
                                    observer=observer(symbols, slide, control, require_enforcement,
                                                      root.stat().st_size))['bootstrap'])
            return dict(kernel=pair['kernel_sha256'], collection=pair['collection_sha256'],
                        runs=runs, install_eligible=False, hardware_boot_observed=False)
    finally:
        Stage.tearDownClass()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('kernel', 'kc', 'root'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--control', action='store_true')
    parser.add_argument('--require-enforcement', action='store_true',
                        help='require snapshot symbols, signing, MAC and read-only md0 at Mach-O entry')
    parser.add_argument('--quick', action='store_true')
    print(json.dumps(run(**vars(parser.parse_args())), indent=2))
