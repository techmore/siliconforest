/* SPDX-License-Identifier: MIT */
/*
 * QEMU virt EL2 only. t6000-loader/el2.S with a modeled uart0 in front of its trap handler.
 * Stage 2 leaves uart0's page unmapped, so every guest access arrives here and is emulated.
 * Anything that is not a 32-bit access to a modeled register goes to .Lblocked, which stops.
 */
#define STATE 0x40500000            /* zero RAM below the guest's managed memory */
#define CAPTURE 0x40600000
#define CAPTURE_SIZE 0x100000
#define TX 0                        /* bytes accepted */
#define TRSTAT 8                    /* UTRSTAT reads */
#define FSTAT 16                    /* UFSTAT reads */
#define BUSY 24                     /* status reads until the last byte has left the wire */
#define CONFIG 32                   /* configuration writes, logged at LOG */
#define REGS 48                     /* ULCON, UCON, UFCON */
#define BAUD 60
#define LOG 128
#define CHAR 4                      /* status reads per character */
.text
.global _start
_start:
    mov x1, #0x40400000
    msr vttbr_el2, x1
    ldr x1, =0x80053590
    msr vtcr_el2, x1
    ldr x1, =0x403ff000
    mov sp, x1
    adr x1, .Lfront_vectors
    msr vbar_el2, x1
    ldr x1, =0x80100001             // as el2.S: VM, TIDCP, RW
    msr hcr_el2, x1
    msr cptr_el2, xzr
    mov x1, #3
    msr cnthctl_el2, x1
    /* 115200 8N1, polling, FIFO on: assumed to be what the loader leaves behind. */
    ldr x1, =STATE
    ldr x2, =0x0000040500000003
    str x2, [x1, #REGS]
    ldr x2, =0x0000000c00000001
    str x2, [x1, #REGS + 8]
    isb
    ldr x0, =BOOT_ARGS
    ldr x1, =KERNEL_ENTRY
    msr elr_el2, x1
    mov x1, #0x3c5
    msr spsr_el2, x1
    eret
.ltorg

.balign 2048
.Lfront_vectors:
.rept 8
    b .Lblocked
    .balign 128
.endr
#ifndef NO_UART
    stp x10, x11, [sp, #-16]!
    mrs x10, esr_el2
    lsr x10, x10, #26
    cmp x10, #0x24                  // data abort from EL1 or EL0
    ldp x10, x11, [sp], #16
    b.eq .Ldevice
#endif
    b .Lsync
    .balign 128
.rept 7
    b .Lblocked
    .balign 128
.endr

/* The reused trap handler comes first: check.py expects it within 8 KiB of the entry. */
#include "../t6000-loader/cpu-ovrd.inc"

.macro each_pair op
    \op x0, x1, [sp, #0]
    \op x2, x3, [sp, #16]
    \op x4, x5, [sp, #32]
    \op x6, x7, [sp, #48]
    \op x8, x9, [sp, #64]
    \op x10, x11, [sp, #80]
    \op x12, x13, [sp, #96]
    \op x14, x15, [sp, #112]
    \op x16, x17, [sp, #128]
    \op x18, x19, [sp, #144]
    \op x20, x21, [sp, #160]
    \op x22, x23, [sp, #176]
    \op x24, x25, [sp, #192]
    \op x26, x27, [sp, #208]
    \op x28, x29, [sp, #224]
    \op x30, xzr, [sp, #240]
.endm

.Ldevice:
    sub sp, sp, #256
    each_pair stp                   // the slot after x30 reads as register 31, zero
    mrs x0, esr_el2
    ldr x1, =0xffffffffffe0ffbc     // all but SRT, WnR and the fault level
    and x1, x0, x1
    ldr x2, =0x93800004             // IL, ISV, 32-bit, no sign extension, W register, translation fault
    cmp x1, x2
    b.ne .Lreject
    mrs x1, hpfar_el2
    ubfx x1, x1, #4, #40
    ldr x2, =0x39b200
    cmp x1, x2
    b.ne .Lreject
    mrs x1, far_el2
    and x1, x1, #0xfff
    ubfx x2, x0, #16, #5
    add x2, sp, x2, lsl #3          // the saved source or destination register
    ldr x3, =STATE
    tbnz x0, #6, .Lstore

    cmp x1, #0x10
    b.eq .Lutrstat
    cmp x1, #0x18
    b.eq .Lufstat
    cmp x1, #8                      // ULCON, UCON, UFCON
    b.hi .Lreject
    tst x1, #3
    b.ne .Lreject
    add x4, x3, #REGS
    ldr w5, [x4, x1]
    b .Lload
.Lutrstat:
    ldr x4, [x3, #TRSTAT]
    add x4, x4, #1
    str x4, [x3, #TRSTAT]
    mov w5, wzr
#ifndef UART_STUCK
    ldr x4, [x3, #BUSY]
    cmp x4, #CHAR
    cset w5, ls
    lsl w5, w5, #1                  // bit 1: FIFO empty, the last byte may still be shifting
    cmp x4, #0
    cset w6, eq
    orr w5, w5, w6, lsl #2          // bit 2: transmitter empty
#endif
    b .Ldrain
.Lufstat:
    ldr x4, [x3, #FSTAT]
    add x4, x4, #1
    str x4, [x3, #FSTAT]
    bl .Lqueued
    cmp x6, #16
    cset w5, hs
    lsl w5, w5, #9                  // bit 9: full, count wraps to zero as it has four bits
    and x6, x6, #15
    orr w5, w5, w6, lsl #4
.Ldrain:
#ifndef UART_STUCK
    ldr x4, [x3, #BUSY]
    cbz x4, .Lload
    sub x4, x4, #1
    str x4, [x3, #BUSY]
#endif
.Lload:
    add x4, sp, #248
    cmp x2, x4
    b.eq .Ldone                     // a load to WZR
    str x5, [x2]
    b .Ldone

.Lstore:
    ldr w5, [x2]
    cmp x1, #0x20
    b.eq .Lutxh
    cmp x1, #0x28
    b.eq .Lconfigure
    cmp x1, #8
    b.hi .Lreject
    tst x1, #3
    b.ne .Lreject
    cmp x1, #4
    b.ne .Lconfigure
    mov w4, #0x7a00                 // any interrupt enable: none could be delivered
    tst w5, w4
    b.ne .Lreject
.Lconfigure:
    ldr x4, [x3, #CONFIG]
    cmp x4, #16
    b.hs .Lreject
    add x6, x3, #LOG
    add x6, x6, x4, lsl #3
    stp w1, w5, [x6]
    add x4, x4, #1
    str x4, [x3, #CONFIG]
    cmp x1, #0x28
    b.eq 2f
    cmp x1, #8
    b.ne 1f
    tbz w5, #2, 0f
    str xzr, [x3, #BUSY]            // transmit FIFO reset
0:  and w5, w5, #0xfffffff9         // the reset bits read as zero
1:  add x4, x3, #REGS
    str w5, [x4, x1]
    b .Ldone
2:  str w5, [x3, #BAUD]
    b .Ldone

.Lutxh:
    cmp w5, #255
    b.hi .Lreject
    ldr w4, [x3, #REGS + 4]
    ubfx w4, w4, #2, #2
    cmp w4, #1                      // UCON must select polled transmission
    b.ne .Lreject
    bl .Lqueued
    cmp x6, #16
    b.hs .Lreject                   // the byte would be lost
    ldr x4, [x3, #TX]
    cmp x4, #CAPTURE_SIZE
    b.hs .Lreject
    ldr x6, =CAPTURE
    strb w5, [x6, x4]
    add x4, x4, #1
    str x4, [x3, #TX]
    ldr x4, [x3, #BUSY]
    add x4, x4, #CHAR
    str x4, [x3, #BUSY]
.Ldone:
    mrs x0, elr_el2
    add x0, x0, #4
    msr elr_el2, x0
    each_pair ldp
    add sp, sp, #256
    eret
.Lreject:                           // stop with the guest's registers, x10 ESR and x11 ELR
    each_pair ldp
    add sp, sp, #256
    b .Lblocked

/* x6 = bytes waiting behind the one on the wire */
.Lqueued:
    ldr x6, [x3, #BUSY]
    cbz x6, 1f
    sub x6, x6, #1
    lsr x6, x6, #2
1:  ret
.ltorg
