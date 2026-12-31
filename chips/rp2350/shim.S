@ SPDX-License-Identifier: MIT
@ Copyright (c) 2026 Amken LLC

@ Entry shim between TickTrace's _reset and Blood's main.
@ Copies .data from flash and clears .bss for Blood's globals, but leaves _ram_vectors alone, because
@ _reset has already filled it and pointed VTOR at it. Then installs fault_handler,
@ turns the FPU on and guards the stack.
    .syntax unified
    .cpu    cortex-m33
    .thumb
    .section .text.main, "ax"
    .thumb_func
    .global main
main:
    ldr     r0, =__data_start__
    ldr     r1, =__data_end__
    ldr     r2, =__data_load__
3:  cmp     r0, r1
    bhs     4f
    ldr     r3, [r2], #4
    str     r3, [r0], #4
    b       3b
4:  ldr     r0, =_ram_vectors + 68*4
    ldr     r1, =_zero_end          @ __bss_end__, or 0x20070000 when a heap is linked
    movs    r2, #0
1:  cmp     r0, r1
    bhs     2f
    str     r2, [r0], #4
    b       1b
2:  ldr     r0, =_ram_vectors       @ after the clear, so a stale trap record can't be reported
    ldr     r1, =fault_handler
    str     r1, [r0, #3*4]          @ HardFault
    dsb
    ldr     r0, =0xE000ED88         @ CPACR: LLVM uses the FPU for f32, and it is off at reset
    ldr     r1, [r0]
    orr     r1, #0xF << 20          @ CP10 and CP11
    str     r1, [r0]
    dsb
    isb
    ldr     r0, =0x20070000         @ the heap's ceiling: fault, don't grow into the heap
    msr     msplim, r0
    movs    r0, #0                  @ argc
    movs    r1, #0                  @ argv
    bl      blood_main
    b       _halt                   @ the program is over

@ Only needed once Blood code uses the heap. Blood's allocator counts in 64 KiB
@ pages from address 0; 0x2007 pages puts the ceiling at 0x20070000 and leaves
@ the top 64 KiB for the stack. It also assumes untouched heap reads as zero.
    .section .text.mcu_memory_size, "ax"
    .thumb_func
    .global mcu_memory_size
mcu_memory_size:
    movw    r0, #0x2007
    bx      lr
    .section .text.mcu_memory_grow, "ax"
    .thumb_func
    .global mcu_memory_grow
mcu_memory_grow:
    mov     r0, #-1
    bx      lr

