/* Diagnostic variant of the pinned m1n1 raw image interface. There is no
 * relocation, secondary entry, interrupt handler, serial I/O or next stage. */
#include "chainload.h"
.section .init,"ax"
.balign 2048
.globl _vectors_start
_vectors_start:
.rept 16
    b .Lstop
    .space 124
.endr
.globl _start
_start:
    b .Lcheck
    .long 0
.Lheader:
    .quad CHAINLOAD_HDR_MAGIC
    .long CHAINLOAD_HDR_VERSION
    .long 0 /* no support for relocation */
    .quad 0
    .quad 0
.if _start - _vectors_start != CHAINLOAD_ENTRY_OFFSET
.error "wrong m1n1 entry offset"
.endif
.if .Lheader - _start != CHAINLOAD_HDR_OFFSET - CHAINLOAD_ENTRY_OFFSET
.error "wrong m1n1 header offset"
.endif
.Lcheck:
    adrp x1, _stack_bot
    add x1, x1, :lo12:_stack_bot
    mov sp, x1
    bl j314_stage
.Lstop:
    wfe
    b .Lstop
