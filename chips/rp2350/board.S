@ SPDX-License-Identifier: MIT
@ Copyright (c) 2026 Amken LLC

@ RP2350 adapter: the functions every ticktrace-blood chip library exports.
@ Pico 2 wiring: LED on GP25, serial on UART0 (GP0) at 115200 baud.
    .syntax unified
    .cpu    cortex-m33
    .thumb
    .macro  func name
    .section .text.\name, "ax"
    .thumb_func
    .global \name
\name:
    .endm

    .equ    LED_MASK, 1 << 25

@ tt_start(): clocks, LED and serial, in the order TickTrace needs.
func tt_start
    push    {r3, lr}
    bl      xosc_init
    bl      pll_sys_150_mhz
    bl      pll_usb_48_mhz
    bl      clocks_init
    bl      tick_init
    bl      watchdog_disable
    bl      gpio_led_init
    bl      uart0_init
    pop     {r3, lr}
    b       clocks_post_pll_uart_baud_fixup

@ tt_led_set(on)
func tt_led_set
    ldr     r1, =0xD0000018         @ SIO GPIO_OUT_SET; GPIO_OUT_CLR is at +8
    mov     r2, #LED_MASK
    cbnz    r0, 1f                  @ not an IT block: the emulator tests mishandle
    adds    r1, #8                  @ hardware stores inside one
1:  str     r2, [r1]
    bx      lr

func tt_led_toggle
    b       gpio_led_toggle

func tt_putc
    b       uart0_putc

@ tt_delay_ms(ms): in steps, because delay_ms counts microseconds in 32 bits
func tt_delay_ms
    push    {r4, lr}
    mov     r4, r0
1:  ldr     r0, =4000000
    cmp     r0, r4
    it      hi
    movhi   r0, r4
    subs    r4, r0
    bl      delay_ms
    cmp     r4, #0
    bne     1b
    pop     {r4, pc}

func tt_clock_hz
    ldr     r0, =150000000
    bx      lr

@ ---- For cores/cortex-m33/trap.S. These run inside a fault, so they must not
@ ---- touch a peripheral that is still in reset.

func tt_fault_led_init
    b       gpio_led_init

@ tt_fault_can_print(): 1 if UART0 is out of reset and enabled
func tt_fault_can_print
    ldr     r0, =0x40020008         @ RESETS_RESET_DONE
    ldr     r0, [r0]
    ands    r0, r0, #1 << 26        @ uart0
    beq     1f
    ldr     r0, =0x40070030         @ UART0 CR
    ldr     r0, [r0]
    movw    r1, #0x101              @ TXE | UARTEN
    ands    r0, r1
    cmp     r0, r1
    ite     eq
    moveq   r0, #1
    movne   r0, #0
1:  bx      lr

@ tt_fault_blink_count(): loop count for about a second. The timer may not be
@ running, and before clocks_init the core is on a clock near 12 MHz.
func tt_fault_blink_count
    ldr     r0, =0x40010044         @ CLK_SYS_SELECTED: bit 1 = PLL
    ldr     r1, [r0]
    ldr     r0, =4000000
    tst     r1, #2
    it      ne
    ldrne   r0, =50000000
    bx      lr

@ tt_addr_readable(start, end): 1 if start..end lies wholly in flash or in SRAM
func tt_addr_readable
    sub     r2, r0, #0x10000000
    sub     r3, r1, #0x10000000
    cmp     r2, #0x200000           @ flash.ld maps 2 MiB
    bhs     1f
    cmp     r3, #0x200000
    b       2f
1:  sub     r2, r0, #0x20000000
    sub     r3, r1, #0x20000000
    cmp     r2, #0x80000
    bhs     3f
    cmp     r3, #0x80000
2:  bhi     3f
    cmp     r1, r0                  @ an end before the start has wrapped
    blo     3f
    movs    r0, #1
    bx      lr
3:  movs    r0, #0
    bx      lr

@ tt_fault_stack_ok(frame): 1 if the 32-byte frame is in SRAM with 128 bytes
@ free below it for the fault handler. Called without a usable stack.
func tt_fault_stack_ok
    sub     r0, #0x20000000
    sub     r0, #0x80
    ldr     r1, =0x82000 - 0x80 - 32
    cmp     r0, r1
    ite     ls
    movls   r0, #1
    movhi   r0, #0
    bx      lr
    .ltorg
