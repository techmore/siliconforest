/* Compiled at the end of Aura smp.c for the offline loader link only. */
u64 smp_get_impl_reg(int cpu)
{
    if (cpu < 0 || cpu >= MAX_CPUS || !cpu_info[cpu].valid)
        return 0;
    return cpu_info[cpu].impl_reg;
}

/* A hold never returns. Only retire the specific dispatch after the
 * resident EL2 code wrote this CPU's acknowledgement to the expected slot. */
int sf_finish_hold(int cpu, u64 entry, u64 reg, u64 base, u64 slot, u64 magic)
{
    if (!spin_table || cpu == boot_cpu_idx || !reg || !slot ||
        smp_get_impl_reg(cpu) != reg)
        return -1;
    struct spin_table *call = &spin_table[cpu];
    sysop("dmb sy");
    if (call->target != entry || call->args[0] != reg || call->args[1] != base ||
        call->args[2] != slot || call->args[3] != magic || read64(slot) != magic)
        return -1;
    sysop("dmb sy");
    call->target = 0;
    sysop("dsb sy");
    return 0;
}
