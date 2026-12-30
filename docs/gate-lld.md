# Linking without the Arm toolchain

2026-12-30, LLVM 18.1.3, TickTrace SDK 3a096b3 plus the two fixes below.

    ld.lld -T flash.ld -u _reset --gc-sections --defsym=_zero_end=ZERO \
      --defsym=__heap_base=__bss_end__+8 -Map=fw.map -o fw.elf blood.o libticktrace.a

ZERO is 0x20070000 when the program uses the heap, otherwise `__bss_end__`.

Two SDK changes were needed. Neither changes images built with the Arm linker.

- `.word _reset + 1` became `.word _reset`. The symbol already has the Thumb bit, and `ld.lld` adds
  the 1 on top, giving a start address of 0x1000019e instead of 0x1000019d.
- `. = 0x180` in `flash.ld` became `. = ALIGN(0x80)`. `ld.lld` reads the first as an absolute address.

Results: the 15 emulator tests pass, and the vector table, boot header and symbol addresses match the
Arm-linked image. On a real RP2350 the `crash` image booted and printed exactly the expected output,
trap line included.
