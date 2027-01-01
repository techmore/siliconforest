/* One cold _cpc_counters_resync. Slot 0 is the disabled PMCR0,
 * followed by the ten physical counter slots. No counting or PMIs. */
.Lpmu:
    adr x12, .Lpmu_state
    ldr x13, [x12]
    cmp x13, #20
    b.hs .Lreset
    lsr x13, x13, #1
    cmp x13, x19             // current counter index from XNU
    b.ne .Lblocked
    ldr x13, [x12]
    tbnz x13, #0, .Lcounter
    ldr x13, =PMU_SITE
    cmp x11, x13
    b.ne .Lblocked
    ldr x13, =0x62307ec1     // MRS x22, S3_1_C15_C0_0
    cmp x10, x13
    b.ne .Lblocked
    ldr x22, [x12, #8]
    b .Ladvance
.Lcounter:
    adr x12, .Lcounter_sites
    ldrb w13, [x12, x19]
    ldr x12, =PMU_SITE
    add x13, x13, x12
    cmp x11, x13
    b.ne .Lblocked
    cmp x19, #8             // PMC8 and PMC9 use CRm 9 and 10
    cinc x13, x19, hs
    ldr x12, =0x6230be80    // MSR S3_2_C15_Cm_0, x20
    add x13, x12, x13, lsl #1
    cmp x10, x13
    b.ne .Lblocked
    adr x12, .Lpmu_state
    add x13, x12, #16
    str x20, [x13, x19, lsl #3]
.Ladvance:
    ldr x13, [x12]
    add x13, x13, #1
    str x13, [x12]
    b .Lcomplete
.Lcounter_sites:
    .byte 0x64,0x94,0x7c,0x84,0x6c,0x9c,0xa4,0x8c,0xac,0x74
.balign 8
    .ascii "CPMUINIT"
.Lpmu_state:
    .zero 104
.ltorg

/* One reset control read, two control writes and PMC2..9 clears.
 * After PMCR0 is enabled, no counter reads are accepted. */
.Lreset:
    cmp x13, #31
#ifdef BP_RET
    b.hs .Lbp
#else
    b.hs .Lblocked
#endif
    sub x13, x13, #20
    adr x12, .Lreset_sites
    add x12, x12, x13, lsl #3
    ldr w13, [x12]
    cmp x10, x13
    b.ne .Lblocked
    ldr w13, [x12, #4]
    ldr x12, =PMU_SITE
    add x13, x13, x12
    cmp x11, x13
    b.ne .Lblocked
    adr x12, .Lpmu_state
    ldr x13, [x12]
    cmp x13, #20
    b.ne 1f
    ldr x9, [x12, #8]
    b .Ladvance
1:  cmp x13, #21
    b.ne 2f
    str x17, [x12, #96]
    b .Ladvance
2:  cmp x13, #22
    b.ne 3f
    str x16, [x12, #8]
    b .Ladvance
3:  sub x13, x13, #19       // access 23 clears slot 4 (PMC2)
    str xzr, [x12, x13, lsl #3]
    b .Ladvance
.Lreset_sites:
    .word 0x62307d21,0x67c   // PMCR0 -> x9
    .word 0x62307e22,0x764   // x17 -> PMCR1
    .word 0x62307e00,0x768   // x16 -> PMCR0
    .word 0x6230bfe4,0x69c   // xzr -> PMC2
    .word 0x6230bfe6,0x6a0
    .word 0x6230bfe8,0x6a4
    .word 0x6230bfea,0x6a8
    .word 0x6230bfec,0x6ac
    .word 0x6230bfee,0x6b0
    .word 0x6230bff2,0x6b4
    .word 0x6230bff4,0x6b8
.ltorg

#ifdef BP_RET
// _set_bp_ret reads and updates bits [3:2]. x13 is saved on the EL2 stack.
.Lbp:
    cmp x13, #31
    b.ne .Lbp_write
    ldr x13, =0x62317da9
    cmp x10, x13
    b.ne .Lblocked
    ldr x13, =(PMU_SITE - 0xa174)
    cmp x11, x13
    b.ne .Lblocked
    adr x13, .Lbp_state
    ldr x13, [x13]
    str x13, [sp, #8]
    b .Ladvance
.Lbp_write:
#ifdef ACTIVE_PMC
    cmp x13, #33
    b.hs .Lactive
#endif
#ifdef UART_MODEL
    cmp x13, #33
    b.hs .Luart
#endif
    cmp x13, #32
    b.ne .Lblocked
    ldr x13, =0x62317da8
    cmp x10, x13
    b.ne .Lblocked
    ldr x13, =(PMU_SITE - 0xa164)
    cmp x11, x13
    b.ne .Lblocked
    ldr x13, [sp, #8]
    adr x12, .Lbp_state
    str x13, [x12]
    adr x12, .Lpmu_state
    b .Ladvance
.balign 8
    .ascii "BPRETREG"
.Lbp_state:
    .quad 0x51
.ltorg
#endif

#ifdef ACTIVE_PMC
#include "active.inc"
#endif
#ifdef UART_MODEL
#include "uart.inc"
#endif
