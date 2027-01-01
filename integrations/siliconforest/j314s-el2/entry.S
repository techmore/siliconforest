/* SPDX-License-Identifier: MIT */
/*
 * QEMU virt EL2 only. Call the resident page as Aura's aura_main calls next_stage.entry:
 * exception_initialize's HCR_EL2 and timers, exception_shutdown's DAIF, MMU and caches off.
 * State the page claims to set itself starts out wrong on purpose.
 */
.text
.global _start
_start:
    mov x9, #0x38
    movk x9, #0x8800, lsl #16
    movk x9, #0x0324, lsl #32
    msr hcr_el2, x9
    isb
    mov x9, #7
    msr cntp_ctl_el0, x9
    msr cntv_ctl_el0, x9
    msr s3_5_c14_c2_1, x9       // CNTP_CTL_EL02
    msr s3_5_c14_c3_1, x9       // CNTV_CTL_EL02
    mov x9, #0x1c0              // msr(DAIF, 7 << 6)
    msr daif, x9
    mrs x9, sctlr_el2
    mov x10, #0x1005
    bic x9, x9, x10
    msr sctlr_el2, x9
#ifdef POISON
    mrs x9, s3_5_c1_c0_0        // SCTLR_EL12: M, C, I, WXN
    orr x9, x9, x10
    orr x9, x9, #(1 << 19)
    msr s3_5_c1_c0_0, x9
    ldr x9, =0xdead0000
    msr s3_5_c12_c0_0, x9       // VBAR_EL12
    msr cntvoff_el2, x9
    msr vttbr_el2, x9
    msr vpidr_el2, x9
    msr vmpidr_el2, x9
    msr cnthctl_el2, xzr
    mov x9, #0x300
    msr mdcr_el2, x9
#endif
    isb
    mov x9, #0x40300000
    mov sp, x9
    ldr x0, =ARG0
    ldr x1, =ARG1
    ldr x2, =ARG2
    ldr x3, =ARG3
    mov x4, #0
    ldr x5, =PAGE_ENTRY
    blr x5
    b .
.ltorg
