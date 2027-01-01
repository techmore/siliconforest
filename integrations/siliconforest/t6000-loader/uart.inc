/* Cold initialization, plus optional synchronous console capture. No UART backing address is mapped or dereferenced.
 * Accept exactly the four 32-bit stores in apple_uart_init, twice with UART_TX. */
.Luart:
    cmp x13, #33
    b.ne .Lblocked
#ifdef UART_TX
    ldr x13, =0x93970004
    cmp x10, x13
    b.eq .Lufstat
#endif
    ldr x13, =0x93930044      // lower EL data abort, ISV, STR W19, translation fault
    cmp x10, x13
    b.ne .Lblocked
    ldr x13, =(PMU_SITE - 0x1fd2f4) // pinned ml_io_write32 store
    cmp x11, x13
    b.ne .Lblocked
    mrs x13, far_el2
    cmp x13, x21             // STR W19, [X21]
    b.ne .Lblocked
    mrs x12, hpfar_el2
    ubfx x12, x12, #4, #36
    ldr x10, =0x39b200       // IPA page 0x39b200000
    cmp x12, x10
    b.ne .Lblocked
    and x13, x13, #0xfff
    adr x12, .Luart_state
    ldr x10, [x12]
#ifdef UART_TX
    cmp x10, #8
    b.eq .Lutxh
    b.hi .Lblocked
    and x10, x10, #3
#else
    cmp x10, #4
    b.hs .Lblocked
#endif
    adr x12, .Luart_offsets
    ldrb w12, [x12, x10]
    cmp x12, x13
    b.ne .Lblocked
    adr x12, .Luart_state
    ldr x10, [x12]
    add x10, x10, #1
    add x12, x12, x10, lsl #3
    stp w13, w19, [x12]      // retain actual register offset and value
    adr x12, .Luart_state
    str x10, [x12]
    b .Lcomplete
.Luart_offsets:
    .byte 4, 0, 0x28, 8     // UCON, ULCON, UBRDIV, UFCON
.balign 8
    .ascii "UARTINIT"
.Luart_state:
#ifdef UART_TX
    .zero 72 // PE_init_kprintf calls serial_init a second time
#else
    .zero 40
#endif
.ltorg

#ifdef UART_TX
/* Bounded immediate-drain transmitter. Only UFSTAT and UTXH, no RX or IRQ. */
.Lufstat:
    ldr x13, =(PMU_SITE - 0x1fd7a8)
    cmp x11, x13
    b.ne .Lblocked
    mrs x13, far_el2
    cmp x13, x20              // LDR W23, [X20]
    b.ne .Lblocked
    and x13, x13, #0xfff
    cmp x13, #0x18
    b.ne .Lblocked
    mrs x12, hpfar_el2
    ubfx x12, x12, #4, #36
    ldr x10, =0x39b200
    cmp x12, x10
    b.ne .Lblocked
    adr x12, .Luart_state
    ldr x13, [x12]
    cmp x13, #8
    b.ne .Lblocked
    adr x12, .Ltx
    ldr x13, [x12]
    cmp x13, #4096
    b.hs .Lblocked
    add x13, x13, #1
    str x13, [x12]
    mov w23, wzr              // both FIFOs empty after synchronous drain
    b .Lcomplete
.Lutxh:
    cmp x13, #0x20
    b.ne .Lblocked
    cmp w19, #255
    b.hi .Lblocked
    adr x12, .Ltx
    ldp x10, x13, [x12]
    cmp x13, #1024
    b.hs .Lblocked
    cmp x13, x10             // require a prior ready poll per transmitted byte
    b.hs .Lblocked
    add x10, x12, #16
    strb w19, [x10, x13]
    add x13, x13, #1
    str x13, [x12, #8]
    b .Lcomplete
.ltorg
.balign 8
    .ascii "UARTTX01"
.Ltx:
    .zero 16 + 1024
#endif
