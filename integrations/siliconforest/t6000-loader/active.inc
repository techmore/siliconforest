/* Single-vCPU TCG only, after the 33 cold accesses. Only accept the two
 * adjacent MRS instructions in this kernel's _cpc_cycles_instrs_spec.
 * PMC0 counts elapsed virtual timer ticks since QEMU's counter epoch.
 * PMC1 advances by one synthetic unit per snapshot, NOT retired instructions.
 * No overflows, PMIs, writes, other read sites or more than 512 pairs. */
#ifdef ACTIVE_PMC
.Lactive:
    cmp x13, #1057
    b.hs .Lblocked
    tbz x13, #0, .Lactive_instructions
    ldr x13, =0x6230be61       // MRS x19, S3_2_C15_C0_0
    cmp x10, x13
    b.ne .Lblocked
    ldr x13, =(PMU_SITE + 0x4e4)
    cmp x11, x13
    b.ne .Lblocked
    isb
    mrs x13, cntvct_el0
    adr x10, .Lactive_last
    ldr x19, [x10]
    subs x19, x13, x19
    b.lo .Lblocked
    str x13, [x10]
    ldr x13, [x12, #16]
    adds x19, x13, x19
    b.cs .Lblocked
    str x19, [x12, #16]
    b .Ladvance
.Lactive_instructions:
    ldr x13, =0x6230be83       // MRS x20, S3_2_C15_C1_0
    cmp x10, x13
    b.ne .Lblocked
    ldr x13, =(PMU_SITE + 0x4e8)
    cmp x11, x13
    b.ne .Lblocked
    ldr x13, [x12, #24]
    adds x20, x13, #1
    b.cs .Lblocked
    str x20, [x12, #24]
    b .Ladvance
.balign 8
.Lactive_last:
    .quad 0
.ltorg
#endif
