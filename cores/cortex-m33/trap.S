@ SPDX-License-Identifier: MIT
@ Copyright (c) 2026 Amken LLC

@ For any Cortex-M33 chip: helper routines LLVM calls, and the fault handler.
@ The handler reaches hardware only through the chip's tt_* functions.
    .syntax unified
    .cpu    cortex-m33
    .thumb

@ Helpers LLVM may call for block copies (TickTrace supplies memcpy).
    .section .text.__aeabi_memcpy, "ax"
    .global __aeabi_memcpy
    .thumb_func
__aeabi_memcpy:
    .global __aeabi_memcpy4
    .thumb_func
__aeabi_memcpy4:
    .global __aeabi_memcpy8
    .thumb_func
__aeabi_memcpy8:
    b       memcpy
    .section .text.__aeabi_memmove, "ax"
    .global __aeabi_memmove
    .thumb_func
__aeabi_memmove:
    .global __aeabi_memmove4
    .thumb_func
__aeabi_memmove4:
    .global __aeabi_memmove8
    .thumb_func
__aeabi_memmove8:
    cmp     r0, r1
    bls     memcpy_fwd              @ dst <= src: ascending copy is safe
1:  subs    r2, #1
    bmi     2f
    ldrb    r3, [r1, r2]
    strb    r3, [r0, r2]
    b       1b
2:  bx      lr
memcpy_fwd:
    push    {r0, lr}
3:  subs    r2, #1
    bmi     4f
    ldrb    r3, [r1], #1
    strb    r3, [r0], #1
    b       3b
4:  pop     {r0, pc}

@ Fills. The Arm order is (dest, length, value), unlike memset's.
    .section .text.__aeabi_memset, "ax"
    .global __aeabi_memset
    .thumb_func
__aeabi_memset:
    .global __aeabi_memset4
    .thumb_func
__aeabi_memset4:
    .global __aeabi_memset8
    .thumb_func
__aeabi_memset8:
    mov     r3, r1
    mov     r1, r2
    mov     r2, r3
    b       memset
    .section .text.__aeabi_memclr, "ax"
    .global __aeabi_memclr
    .thumb_func
__aeabi_memclr:
    .global __aeabi_memclr4
    .thumb_func
__aeabi_memclr4:
    .global __aeabi_memclr8
    .thumb_func
__aeabi_memclr8:
    mov     r2, r1
    movs    r1, #0
    b       memset

@ 64-bit division: r1:r0 / r3:r2 gives quotient r1:r0, remainder r3:r2.
@ Blood checks for a zero divisor first.
    .section .text.__aeabi_uldivmod, "ax"
    .thumb_func
    .global __aeabi_uldivmod
__aeabi_uldivmod:
    orrs    r12, r1, r3
    bne     1f
    udiv    r12, r0, r2             @ both fit in 32 bits
    mls     r2, r12, r2, r0
    mov     r0, r12
    bx      lr                      @ r1 and r3 are already 0
1:  push    {r4, r5, r6, r7}
    movs    r4, #0                  @ r5:r4 = remainder
    movs    r5, #0
    movs    r6, #64
2:  lsls    r0, r0, #1              @ dividend's top bit into the remainder
    adcs    r1, r1
    adcs    r4, r4
    adcs    r5, r5
    cmp     r4, r2
    sbcs    r7, r5, r3
    blo     3f
    subs    r4, r4, r2
    sbcs    r5, r5, r3
    adds    r0, #1                  @ quotient bits fill in from the right
3:  subs    r6, #1
    bne     2b
    mov     r2, r4
    mov     r3, r5
    pop     {r4, r5, r6, r7}
    bx      lr

@ The same, signed: rounds towards zero, and the remainder has the dividend's sign.
    .section .text.__aeabi_ldivmod, "ax"
    .thumb_func
    .global __aeabi_ldivmod
__aeabi_ldivmod:
    push    {r4, r5, r6, lr}
    asrs    r4, r1, #31             @ all ones if the dividend is negative
    asrs    r6, r3, #31             @ and the divisor
    eor     r5, r4, r6              @ and the quotient
    eors    r0, r4                  @ (x ^ m) - m negates x when m is all ones
    eors    r1, r4
    subs    r0, r0, r4
    sbcs    r1, r1, r4
    eors    r2, r6
    eors    r3, r6
    subs    r2, r2, r6
    sbcs    r3, r3, r6
    bl      __aeabi_uldivmod
    eors    r0, r5
    eors    r1, r5
    subs    r0, r0, r5
    sbcs    r1, r1, r5
    eors    r2, r4
    eors    r3, r4
    subs    r2, r2, r4
    sbcs    r3, r3, r4
    pop     {r4, r5, r6, pc}

@ 64-bit shifts, called when optimising for size. r1:r0 value, r2 count 0..63.
    .section .text.__aeabi_llsl, "ax"
    .thumb_func
    .global __aeabi_llsl
__aeabi_llsl:
    subs    r3, r2, #32
    bpl     1f
    rsb     r3, r2, #32
    lsls    r1, r1, r2
    lsr     r3, r0, r3
    orrs    r1, r3
    lsls    r0, r0, r2
    bx      lr
1:  lsl     r1, r0, r3
    movs    r0, #0
    bx      lr
    .section .text.__aeabi_llsr, "ax"
    .thumb_func
    .global __aeabi_llsr
__aeabi_llsr:
    subs    r3, r2, #32
    bpl     1f
    rsb     r3, r2, #32
    lsrs    r0, r0, r2
    lsl     r3, r1, r3
    orrs    r0, r3
    lsrs    r1, r1, r2
    bx      lr
1:  lsr     r0, r1, r3
    movs    r1, #0
    bx      lr

    .section .text.__aeabi_lasr, "ax"
    .thumb_func
    .global __aeabi_lasr
__aeabi_lasr:
    subs    r3, r2, #32
    bpl     1f
    rsb     r3, r2, #32
    lsrs    r0, r0, r2
    lsl     r3, r1, r3
    orrs    r0, r3
    asrs    r1, r1, r2
    bx      lr
1:  asr     r0, r1, r3
    asrs    r1, r1, #31
    bx      lr

@ HardFault. Blood ends a failed check by filling __blood_last_trap and executing
@ udf, which escalates to here. Prints what failed if serial is up, then blinks
@ slowly and evenly for ever. A fault in here locks up the core, so nothing is
@ dereferenced without a check.
@
@ __blood_last_trap: kind, expression (-1: none), function ID, 0
@                or  kind, expression, name pointer, name length
@ tt_fn_names:       {function ID, name pointer, name length}..., pointer 0 ends it
    .weak   __blood_last_trap       @ absent from images that cannot trap
    .weak   tt_fn_names
    .section .text.fault_handler, "ax"
    .thumb_func
    .global fault_handler
fault_handler:
    mrs     r5, msplim
    movs    r0, #0                  @ this handler may use the space below the limit
    msr     msplim, r0
    tst     lr, #4
    ite     eq
    mrseq   r4, msp
    mrsne   r4, psp                 @ r4 = stacked r0-r3, r12, lr, pc, xpsr
    movs    r6, #0                  @ r6 = pc, r7 = lr; 0 if the frame is unreadable
    movs    r7, #0
    mov     r0, r4
    bl      tt_fault_stack_ok
    cbz     r0, 1f
    cmp     r4, r5                  @ no room for a frame: the core stops at the limit
    beq     2f
    ldr     r6, [r4, #24]
    ldr     r7, [r4, #20]
    b       2f
1:  ldr     r0, =_stack_top         @ the stack pointer was lost: take a fresh one
    bic     r0, #7
    msr     msp, r0
2:  bl      tt_fault_led_init
    bl      tt_fault_can_print
    cmp     r0, #0
    beq     fault_blink

    ldr     r5, =__blood_last_trap
    cbz     r5, cpu_fault
    ldr     r0, [r5]
    cbz     r0, cpu_fault
    ldr     r0, =msg_trap
    bl      put_str
    ldr     r0, [r5]
    bl      put_check
    ldr     r0, =msg_in
    bl      put_str
    ldrd    r0, r1, [r5, #8]
    bl      put_function
    ldr     r4, [r5, #4]
    adds    r0, r4, #1
    beq     fault_eol
    ldr     r0, =msg_expr
    bl      put_str
    mov     r0, r4
    bl      put_dec
    movs    r0, #')'
    bl      tt_putc
    b       fault_eol

cpu_fault:
    ldr     r5, =0xE000ED28         @ CFSR; MMFAR is at +12, BFAR at +16
    ldr     r0, =msg_fault
    ldr     r1, [r5]
    tst     r1, #1 << 20            @ STKOF
    beq     1f
    ldr     r0, =msg_stack
1:  bl      put_str
    ldr     r0, =msg_pc
    mov     r1, r6
    bl      put_reg
    ldr     r0, =msg_lr
    mov     r1, r7
    bl      put_reg
    ldr     r6, [r5]
    ldr     r0, =msg_cfsr
    mov     r1, r6
    bl      put_reg
    tst     r6, #1 << 7             @ MMARVALID
    beq     1f
    ldr     r0, =msg_mmfar
    ldr     r1, [r5, #12]
    bl      put_reg
1:  tst     r6, #1 << 15            @ BFARVALID
    beq     fault_eol
    ldr     r0, =msg_bfar
    ldr     r1, [r5, #16]
    bl      put_reg
fault_eol:
    ldr     r0, =msg_eol
    bl      put_str

fault_blink:
    bl      tt_fault_blink_count
    mov     r5, r0
1:  bl      tt_led_toggle
    mov     r0, r5
    .global fault_delay             @ the emulator tests shorten this loop
    .thumb_func
fault_delay:
    subs    r0, #1
    bne     fault_delay
    b       1b

@ put_check(kind): the check's name, or "kind N" if it has none
    .thumb_func
put_check:
    subs    r1, r0, #1
    cmp     r1, #KINDS
    bhs     3f
    ldr     r0, =check_names
1:  cbz     r1, put_str             @ skip r1 strings
2:  ldrb    r2, [r0], #1
    cmp     r2, #0
    bne     2b
    subs    r1, #1
    b       1b
3:  push    {r4, lr}
    mov     r4, r0
    ldr     r0, =msg_kind
    bl      put_str
    mov     r0, r4
    pop     {r4, lr}
    b       put_dec

@ put_str(zero-terminated)
    .thumb_func
put_str:
    push    {r4, lr}
    mov     r4, r0
1:  ldrb    r0, [r4], #1
    cbz     r0, 2f
    bl      tt_putc
    b       1b
2:  pop     {r4, pc}

@ put_function(ID, 0) or (name pointer, length): the name, or "fn 0x..." if there
@ is none or it isn't wholly in readable memory
    .thumb_func
put_function:
    push    {r4, r5, r6, lr}
    mov     r6, r0
    cbnz    r1, 2f
    ldr     r2, =tt_fn_names
    cbz     r2, 4f
1:  ldrd    r0, r3, [r2]            @ ID, name
    cbz     r3, 4f
    ldr     r1, [r2, #8]
    adds    r2, #12
    cmp     r0, r6
    bne     1b
    mov     r0, r3
    cbz     r1, 4f
2:  cmp     r1, #256
    bhi     4f
    mov     r4, r0
    adds    r5, r0, r1
    mov     r1, r5
    bl      tt_addr_readable
    cbz     r0, 4f
3:  ldrb    r0, [r4], #1
    bl      tt_putc
    cmp     r4, r5
    bne     3b
    pop     {r4, r5, r6, pc}
4:  ldr     r0, =msg_fn
    mov     r1, r6
    pop     {r4, r5, r6, lr}

@ put_reg(label, value): label, then value as 0x%08x
    .thumb_func
put_reg:
    push    {r4, r5, r6, lr}
    mov     r4, r1
    bl      put_str
    ldr     r0, =msg_0x
    bl      put_str
    movs    r5, #8
1:  ror     r4, r4, #28             @ next nibble, highest first
    and     r0, r4, #15
    cmp     r0, #10
    ite     lo
    addlo   r0, #'0'
    addhs   r0, #'a' - 10
    bl      tt_putc
    subs    r5, #1
    bne     1b
    pop     {r4, r5, r6, pc}

@ put_dec(value): signed decimal
    .thumb_func
put_dec:
    push    {r4, lr}
    movs    r4, r0
    bpl     1f
    movs    r0, #'-'
    bl      tt_putc
    rsbs    r4, r4, #0
1:  mov     r0, r4
    pop     {r4, lr}
    .thumb_func
put_udec:
    push    {r4, lr}
    movs    r1, #10
    udiv    r2, r0, r1
    mls     r4, r2, r1, r0          @ r4 = last digit
    movs    r0, r2
    beq     1f
    bl      put_udec
1:  add     r0, r4, #'0'
    pop     {r4, lr}
    b       tt_putc
    .ltorg

    .section .rodata.fault_handler, "a"
msg_trap:   .asciz "\r\n*** BLOOD TRAP "
msg_kind:   .asciz "kind "
msg_in:     .asciz " in "
msg_fn:     .asciz "fn "
msg_expr:   .asciz " (expr "
msg_fault:  .asciz "\r\n*** CPU FAULT"
msg_stack:  .asciz "\r\n*** STACK OVERFLOW"
msg_pc:     .asciz " pc "
msg_lr:     .asciz " lr "
msg_cfsr:   .asciz " cfsr "
msg_mmfar:  .asciz " mmfar "
msg_bfar:   .asciz " bfar "
msg_0x:     .asciz "0x"
msg_eol:    .asciz "\r\n"
    .equ    KINDS, 21
check_names:                        @ Blood's trap kinds, from 1
    .asciz  "integer overflow", "division by zero", "shift out of bounds", "bounds check"
    .asciz  "requires violation", "ensures violation", "arena out of memory", "step budget"
    .asciz  "assertion failed", "UTF-8 boundary", "heap budget", "callback off thread"
    .asciz  "host memory limit", "host depth limit", "buffer copy budget", "host step limit"
    .asciz  "empty read", "use after free", "double free", "change under view", "deadlock"
