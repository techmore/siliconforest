/* QEMU virt EL1 only. The guest has RAM starting at 1 GiB. Alias it at
 * the expected J314s physical base for the diagnostic's ADT lookup. */
.text
.global _start
_start:
    mov x1, #0x40400000
    msr ttbr0_el1, x1
    mov x1, #0xff
    msr mair_el1, x1
    ldr x1, =0x200803516  // 40-bit PA, EPD1, 4 KiB TG0, 42-bit VA
    msr tcr_el1, x1
    isb
    mrs x1, sctlr_el1
    orr x1, x1, #1
    msr sctlr_el1, x1
    isb
    mov x0, #0x40600000
    ldr x1, =0x41000800
    br x1
