"""Observe the single cold CPU's counter initialization in the matched lab XNU."""
from struct import unpack_from
import time

from run import packet, require


def trace_pmu(stream, trace, slide, counters, memory, monitor, blocked, deadline, mode, exception_registers):
    state = 0x40200000 + monitor.index(b'CPMUINIT') + 8

    def inspect():
        # Physical reads allow access to the EL2-private register file while
        # stopped in XNU. Restore virtual addressing before continuing.
        require(packet(stream, 'Qqemu.PhyMemMode:1') == 'OK', 'Cannot inspect EL2 storage')
        try:
            return unpack_from('<13Q', memory(state, 104))
        finally:
            require(packet(stream, 'Qqemu.PhyMemMode:0') == 'OK', 'Cannot restore virtual reads')

    def reach(name, linked):
        target = slide + linked
        require(packet(stream, f'Z0,{target:x},4') == 'OK', f'Cannot arm {name}')
        require(time.monotonic() < deadline, f'Trace deadline before {name}')
        require(packet(stream, 'c').startswith(('T05', 'S05')), f'Unexpected stop before {name}')
        regs = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
        if regs[32] == blocked:
            raise ValueError(f'EL2 trap before {name}: ESR={regs[10]:#x} ELR={regs[11]:#x}')
        require(regs[32] == target, f'Expected {name} at {target:#x}, stopped at {regs[32]:#x}')
        require(packet(stream, f'z0,{target:x},4') == 'OK', f'Cannot disarm {name}')
        trace['checkpoints'][name] = hex(target)
        return regs

    def snapshots():
        return tuple(unpack_from('<Q', memory(counters + 8 + 24*i, 8))[0] for i in range(10))

    initial = snapshots()
    reach('resync_return', 0xfffffe000756d0d8)
    require(snapshots() == initial and inspect() == (20, 0, *initial, 0), 'Counter resync mismatch')
    # Verify the actual control values just before XNU writes them.
    controls = reach('pmcr1_write', 0xfffffe00075bcc54)
    pmcr0, pmcr1 = controls[16:18]
    require((pmcr0, pmcr1) == (0x3403, 0x30300), 'Unexpected cold control values')
    reach('cpu_init_return', 0xfffffe0007beb9fc)
    require(inspect() == (31, pmcr0, *initial[:2], *([0]*8), pmcr1), 'PMU initialization mismatch')
    reach('processor_bootstrap_return', 0xfffffe0007beba00)
    site = slide + 0xfffffe00075b237c
    before = reach('set_bp_ret_read', 0xfffffe00075b237c)
    require(memory(site, 4) == bytes.fromhex('0df43dd5'), 'Expected MRS x13, S3_5_C15_C4_0')
    if mode != 'pmu':
        after = reach('bp_ret_instruction', 0xfffffe00075b2390)
        expected = 0x51 | ((before[14] & 3) << 2)
        require(after[13] == expected and inspect()[0] == 33, 'Bad BP read/modify/write')
        reach('bp_ret_return', 0xfffffe0007beba7c)

        reach('arm_vm_init', 0xfffffe000759f7c8)
        require(unpack_from('<QQ', memory(slide + 0xfffffe00071a8af8, 16)) == (1 << 40, 8 << 30),
                'XNU DRAM bounds mismatch')
        trace.update(bp_ret=hex(expected), accesses=33, pmcr0=hex(pmcr0), pmcr1=hex(pmcr1))
        if mode == 'bp':
            panic = reach('no_seed_panic', 0xfffffe0007bdedb0)
            require(panic[30] == slide + 0xfffffe0007bb6c3c and
                    memory(panic[0], 14) == b'no random seed', 'Unexpected panic')
            return dict(trace, stop='NO_RANDOM_SEED')
        if mode == 'seed':
            reach('memory_map_exception', 0xfffffe00075a4000)
            fault = exception_registers(stream)
            require(fault['VBAR_EL1'] == slide + 0xfffffe00075a4000 and
                    fault['ESR_EL1'] == 0xf200bffc and fault['ELR_EL1'] == slide + 0xfffffe000759f648,
                    'Expected missing memory-map BRK')
            return dict(trace, stop='MISSING_MEMORY_MAP', elr=hex(fault['ELR_EL1']))
        require(mode == 'map', 'Unknown VM fixture')
        reach('arm_vm_init_return', 0xfffffe0007bebb3c)
        reach('serial_init', 0xfffffe0007bb9010)
        result = reach('serial_init_return', 0xfffffe0007bebb60)
        return dict(trace, stop='SERIAL_INIT_RETURN', serial_x0=hex(result[0]))
    require(packet(stream, 'c').startswith(('T05', 'S05')), 'Expected set_bp_ret trap')
    trapped = unpack_from('<33Q', bytes.fromhex(packet(stream, 'g')))
    require(trapped[32] == blocked and trapped[10:12] == (0x62317da9, site),
            'Unexpected trap after PMU reset')
    return dict(trace, stop='SET_BP_RET_TRAP', pmcr0=hex(pmcr0), pmcr1=hex(pmcr1),
                snapshots=list(map(hex, initial)), accesses=31,
                syndrome=hex(trapped[10]), elr=hex(trapped[11]))
