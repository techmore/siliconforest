/* QEMU virt with virtualization=on. Enter EL1 with its MMU off.
 * Stage 2 translates the modeled IPA range to QEMU guest RAM. */
.text
.global _start
_start:
    mov x1, #0x40400000
    msr vttbr_el2, x1
    ldr x1, =0x80053590
    msr vtcr_el2, x1
#ifdef CPU_OVRD_RESET
    ldr x1, =0x403ff000
    mov sp, x1
    adr x1, .Lvectors
    msr vbar_el2, x1
    ldr x1, =0x80100001  // trap implementation-defined CRn 11 and 15 at EL1
#else
    ldr x1, =0x80000001
#endif
    msr hcr_el2, x1
    msr cptr_el2, xzr
    mov x1, #3
    msr cnthctl_el2, x1
    isb
    ldr x0, =BOOT_ARGS
    ldr x1, =KERNEL_ENTRY
    msr elr_el2, x1
    mov x1, #0x3c5
    msr spsr_el2, x1
    eret
#ifdef CPU_OVRD_RESET
.ltorg
#include "cpu-ovrd.inc"
#endif
