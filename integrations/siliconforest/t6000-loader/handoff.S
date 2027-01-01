/* QEMU virt EL1 only. TTBR0 maps the test's J314s addresses onto guest RAM.
 * Stop under GDB at XNU's first branch target, before machine setup. */
.text
.global _start
_start:
    mov x1, #0x40400000
    msr ttbr0_el1, x1
    mov x1, #0xff
    msr mair_el1, x1
    ldr x1, =0x200803516
    msr tcr_el1, x1
    isb
    mrs x1, sctlr_el1
    orr x1, x1, #1
    msr sctlr_el1, x1
    isb
    ldr x0, =BOOT_ARGS
    ldr x1, =KERNEL_ENTRY
    br x1
