/* QEMU virt only. One EL2 primary and nine PSCI secondaries in shared RAM.
 * Test MPIDRs 0..9 are QEMU processor indices, not Apple affinity values. */
.section .text.entry,"ax"
.global _start, complete, rejected
_start:
    mov x19, #0x40600000           // inventory and command line
    mov x20, #0x40800000           // planner output (stack grows below it)
    mov sp, x20
    mov x21, #0x40a00000           // gate, ready words, RAM reset vectors
    mov x22, #0x41000000           // release EL2 page
    mov x23, #1
    mov x0, x22
    mov x1, #16384
    mov w2, wzr
    bl j314s_check_acks            // refuse stale acknowledgement words
    cbnz w0, rejected
1:  mov x0, #3
    movk x0, #0xc400, lsl #16     // PSCI 64-bit CPU_ON
    mov x1, x23
    adr x2, secondary
    mov x3, x23
    smc #0
    cbnz x0, rejected
    add x23, x23, #1
    cmp x23, #10
    b.lo 1b

    mov x23, #1
    mov w3, #1                    // running boot CPU
2:  add x4, x21, x23, lsl #3
3:  ldar x5, [x4]
    cbz x5, 3b
    cmp x5, x23
    b.ne rejected
    mov w6, #1
    lsl w6, w6, w23
    orr w3, w3, w6
    add x23, x23, #1
    cmp x23, #10
    b.lo 2b
    mov x0, x19
    mov w1, #10
    mov w2, #1
    add x4, x19, #320
    mov x5, x20
    bl j314s_plan                 // same plan as the single-CPU trial
    cbnz w0, rejected
    mov w0, #1
    stlr w0, [x21]                // all CPUs ready, publish plan together
    dsb sy
    sev

    mov x23, #1
4:  add x4, x20, x23, lsl #4
    ldp x5, x6, [x4]
    add x5, x22, x5
5:  ldar x7, [x5]
    cbz x7, 5b
    cmp x6, x7
    b.ne rejected
    add x23, x23, #1
    cmp x23, #10
    b.lo 4b
    mov x0, x22
    mov x1, #16384
    mov w2, #0x3fe
    bl j314s_check_acks
    cbnz w0, rejected
complete:
    wfe
    b complete
rejected:
    wfe
    b rejected

secondary:
    mrs x5, mpidr_el1
    and x5, x5, #0xffffff
    cmp x5, x0                    // verify PSCI target and context
    b.ne rejected
    cbz x5, rejected
    cmp x5, #9
    b.hi rejected
    mov x6, #0x40a00000
    add x7, x6, x5, lsl #3
    mov x1, #0x41000000
    add x0, x7, #128              // private RAM word, no real RVBAR access
    str x1, [x0]
    stlr x5, [x7]
    sevl
6:  wfe
    ldar w8, [x6]
    cbz w8, 6b
    mov x4, #0x40800000
    add x4, x4, x5, lsl #4
    ldp x2, x3, [x4]
    add x2, x1, x2
    add x4, x1, #8
    br x4
