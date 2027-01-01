/* Single-vCPU early boot only. The default handles only the MRS/MSR
 * pair in XNU common_start. PMU_SITE opts into a bounded cold reset.
 * The EL2 MMU stays off. */
.balign 2048
.Lvectors:
.rept 8
    b .Lblocked
    .balign 128
.endr
    b .Lsync
    .balign 128
.rept 7
    b .Lblocked
    .balign 128
.endr

.Lsync:
    stp x10, x11, [sp, #-16]!
    stp x12, x13, [sp, #-16]!
    mrs x10, esr_el2
    mrs x11, elr_el2
    adr x12, .Lregister
    ldr x13, =0x62317d2b      // EC=SYS64, IL=1, S3_5_C15_C5_0, Rt=9, read
    cmp x10, x13
    b.ne .Lwrite
    ldr x13, [x12, #8]
    cbnz x13, .Lblocked
    str x11, [x12, #8]        // record the one accepted read site
    ldr x9, [x12]
    b .Lcomplete
.Lwrite:
    sub x13, x13, #1          // same encoding, write
    cmp x10, x13
#ifdef PMU_SITE
    b.ne .Lpmu
#else
    b.ne .Lblocked
#endif
    ldr x13, [x12, #8]
    cbz x13, .Lblocked
    add x13, x13, #8
    cmp x13, x11
    b.ne .Lblocked
    ldr x13, [x12]
    and x13, x13, #0xffffffffff0fffff
    cmp x13, x9               // only startup's IRQ/FIQ unmask is modeled
    b.ne .Lblocked
    str x9, [x12]
    mov x13, #-1
    str x13, [x12, #8]
.Lcomplete:
    add x11, x11, #4          // resume after the fully emulated access
    msr elr_el2, x11
    ldp x12, x13, [sp], #16
    ldp x10, x11, [sp], #16
    eret
.Lblocked:
    mrs x10, esr_el2
    mrs x11, elr_el2
    b .
.balign 8
.Lregister:
    .quad CPU_OVRD_RESET, 0
.ltorg
#ifdef PMU_SITE
#include "pmu.inc"
#endif
