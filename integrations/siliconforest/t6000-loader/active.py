"""Bounded TCG-only _cpc_cycles_instrs_spec trace. No hardware metrics."""
from run import require


def trace_active(stream, trace, slide, memory, inspect, reach, blocked, exception_registers,
                 continuation=None):
    site = 0xfffffe00075bc9d4
    require(memory(slide + site, 8) == bytes.fromhex('13f03ad514f13ad5'), 'Unexpected active PMC pair')
    prior = inspect()
    require(prior[0] == 33, 'Expected completed cold PMU initialization')
    pair = reach('active_pair_return', site + 8)
    first = inspect()
    require(first[0] == 35 and first[2] > prior[2] and first[3] == prior[3] + 1 and
            first[2:4] == pair[19:21] and first[1] == prior[1] and first[4:] == prior[4:],
            'Active sample does not match EL2 state')
    target = 0xfffffe00073ec210
    thread = reach('kernel_bootstrap_thread', target)
    require(thread[20] == slide + target and thread[30] == slide + 0xfffffe00075ad60c,
            'Unexpected bootstrap continuation or link register')
    require(memory(thread[30] - 4, 4) == bytes.fromhex('80023fd6'), 'Expected blr x20')
    require(inspect() == first, 'Unexpected additional PMC accesses before bootstrap thread')
    trace.update(accesses=first[0], active_pairs=1, active_pair_limit=512,
                 pmc0_source='CNTVCT_EL0 virtual ticks', pmc0_ticks=first[2] - prior[2],
                 pmc1_source='synthetic unit per pair', pmc1_units=first[3] - prior[3])
    if continuation is not None:
        return continuation(trace, reach, inspect)
    return dict(trace, stop='KERNEL_BOOTSTRAP_THREAD')
