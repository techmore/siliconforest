/* QEMU virt EL2 only. Call the real planner, then use ordinary guest RAM
 * for the held reset-vector value. Never release a CPU or touch MMIO. */
.section .text.entry,"ax"
.global _start
_start:
    mov x19, #0x40600000
    mov x20, #0x40800000
    mov sp, x20
    mov x0, x19
    mov w1, #10
    mov w2, #1
    mov w3, #1023
    add x4, x19, #320
    mov x5, x20
    bl j314s_plan
    cbnz w0, reject
    ldr w4, [x19, #384]
    cbz w4, reject
    cmp w4, #9
    b.hi reject
    add x4, x20, x4, lsl #4
    ldp x2, x3, [x4]
    add x0, x19, #392
    ldr x1, [x0]
    add x2, x1, x2
    add x4, x1, #8
    br x4
reject:
    wfe
    b reject
