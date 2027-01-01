/* SPDX-License-Identifier: MIT */
/* Offline lab only: inserted into a private copy of pdsf_boot.c by overlay.py, behind the
 * T8103 check. Hold all nine J314s secondaries or refuse. Once a core has started or entered
 * the page, a refusal cannot be retried or undone: it needs a reset. */
#define j314s_refuse(...)                                                                          \
    do {                                                                                           \
        printf("PDSF: J314s hold refused: " __VA_ARGS__);                                          \
        return -1;                                                                                 \
    } while (0)

static int j314s_hold_secondaries(u64 stub)
{
    int held = 0;

    /* Nothing is written until the whole inventory and page have been checked. */
    if (chip_id != T6000)
        j314s_refuse("chip 0x%x\n", chip_id);
    if (has_el3())
        j314s_refuse("unexpected EL3\n");
    if (boot_cpu_idx != 0)
        j314s_refuse("boot cpu %d\n", boot_cpu_idx);
    if (!stub || (stub & (EL2_PAGE - 1)) || (stub & ~RVBAR_ADDR_MASK))
        j314s_refuse("hold page 0x%lx\n", (unsigned long)stub);
    if (smp_has_pending_calls())
        j314s_refuse("a call is already pending\n");
    for (int cpu = 0; cpu < MAX_CPUS; cpu++) {
        if (!!smp_get_impl_reg(cpu) != (cpu < PDSF_J314S_CPUS))
            j314s_refuse("cpu %d does not match the inventory\n", cpu);
        /* A leftover word would pass for an acknowledgement. */
        if (cpu && cpu < PDSF_J314S_CPUS &&
            read64(stub + (u64)pdsf_ack_offset(cpu, PDSF_J314S_CPUS)))
            j314s_refuse("cpu %d has a stale acknowledgement\n", cpu);
    }

    /* Every core must be up before the first one is committed to the page. */
    if (smp_start_secondaries())
        j314s_refuse("not every secondary core started\n");
    for (int cpu = 1; cpu < MAX_CPUS; cpu++)
        if (smp_is_alive(cpu) != (cpu < PDSF_J314S_CPUS))
            j314s_refuse("cpu %d is in the wrong state after startup\n", cpu);

    smp_set_wfe_mode(true);
    for (int cpu = 1; cpu < PDSF_J314S_CPUS; cpu++) {
        u64 reg = smp_get_impl_reg(cpu), magic = 0x50444e4200000000ull | (u64)cpu;
        u64 ack = stub + (u64)pdsf_ack_offset(cpu, PDSF_J314S_CPUS), deadline;

        write64(reg, stub);
        if ((read64(reg) & RVBAR_ADDR_MASK) != stub)
            j314s_refuse("cpu %d did not take the reset vector\n", cpu);
        if (smp_call4(cpu, (void *)(stub + EL2_HOLD_ENTRY), reg, stub, ack, magic))
            j314s_refuse("cpu %d did not take the call\n", cpu);
        deadline = timeout_calculate(3000000);
        while (read64(ack) != magic) {
            if (timeout_expired(deadline))
                j314s_refuse("cpu %d did not acknowledge\n", cpu);
            sysop("dmb sy");
        }
        /* Rechecks the dispatch and the acknowledgement. Never forget a call without both. */
        if (sf_finish_hold(cpu, stub + EL2_HOLD_ENTRY, reg, stub, ack, magic))
            j314s_refuse("cpu %d dispatch mismatch\n", cpu);
        held++;
    }
    if (held != PDSF_J314S_CPUS - 1 || smp_has_pending_calls())
        j314s_refuse("%d secondary cores held, or a call is still pending\n", held);
    printf("PDSF: all %d J314s secondary cores held\n", held);
    return held;
}
