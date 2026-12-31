"""Run a firmware ELF from reset in TickTrace's Unicorn harness.

usage: sim.py TICKTRACE_DIR ELF TICKS

Unicorn stops at a fault instead of taking the exception, so run() does what
the core would: stack a frame, set the fault status registers, load EXC_RETURN
and enter the handler that VTOR's HardFault slot names. It also enforces MSPLIM,
which Unicorn ignores: an instruction that would cross it faults instead.
"""
import os, struct, sys
from types import SimpleNamespace

from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_INVALID, UcError
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_R12, UC_ARM_REG_SP)

VTOR, CFSR, MMFAR, BFAR = 0xE000ED08, 0xE000ED28, 0xE000ED34, 0xE000ED38
UART0, TIMERAWL = 0x40070000, 0x400B0028
LED_SET, LED_CLR, LED_XOR = 0xD0000018, 0xD0000020, 0xD0000028
UNDEFINSTR, STKOF, BFARVALID_PRECISERR = 1 << 16, 1 << 20, 0x8200
SET_LIMIT = b"\x80\xf3\x0a\x88"                # msr msplim, r0
GET_LIMIT = b"\xef\xf3\x0a\x85"                # mrs r5, msplim


def find_all(segments, code):
    """Addresses of an instruction in [(address, bytes)]."""
    return {base + i for base, d in segments for i in range(0, len(d) - 3, 2) if d[i:i + 4] == code}
FAULT_BLINKS = 6


def take_hardfault(uc, bad_addr, limit=0, overflow=False):
    """Enter HardFault as a Secure, MSP, no-FPU thread would. False if no handler runs."""
    word = lambda a: struct.unpack("<I", uc.mem_read(a, 4))[0]
    poke = lambda a, v: uc.mem_write(a, struct.pack("<I", v))
    if overflow:
        poke(CFSR, STKOF)
    elif bad_addr is None:
        poke(CFSR, UNDEFINSTR)
    else:
        poke(CFSR, BFARVALID_PRECISERR); poke(BFAR, bad_addr)
    sp = uc.reg_read(UC_ARM_REG_SP)
    frame = (sp - 32) & ~7
    regs = [uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                     UC_ARM_REG_R12, UC_ARM_REG_LR, UC_ARM_REG_PC)]
    xpsr = 0x01000000 | ((sp & 4) << 7)
    if frame < limit:                           # no room: SP stops at the limit, no frame
        poke(CFSR, word(CFSR) | STKOF)
        uc.reg_write(UC_ARM_REG_SP, limit); uc.reg_write(UC_ARM_REG_LR, 0xFFFFFFF9)
        return word(word(VTOR) + 12)
    try:
        uc.mem_write(frame, struct.pack("<8I", *regs, xpsr))
    except UcError:
        poke(CFSR, word(CFSR) | 1 << 12)        # STKERR: no frame, SP still moves
    uc.reg_write(UC_ARM_REG_SP, frame)
    uc.reg_write(UC_ARM_REG_LR, 0xFFFFFFF9)
    return word(word(VTOR) + 12)


def run(rp, elf, ticks, before=None):
    """Boot `elf` and stop after `ticks` report lines or a few fault blinks.

    `before(sim)` may alter the loaded image, to inject faults.
    """
    sys.path.insert(0, os.path.join(rp, "tests/unicorn"))
    from harness import RP2350Sim
    s = RP2350Sim()
    s.uc.mem_map(0x10000000, 0x400000)          # XIP flash
    with open(elf, "rb") as f:
        e = ELFFile(f)
        flash = e.header.e_entry < 0x20000000
        code = [(g["p_vaddr"], g.data()) for g in e.iter_segments() if g["p_type"] == "PT_LOAD"]
    set_limit, get_limit = find_all(code, SET_LIMIT), find_all(code, GET_LIMIT)    # the harness blanks SET_LIMIT
    base = 0x10000000 if flash else 0x20000000
    set_sp_pc = s._set_initial_sp_pc
    s._set_initial_sp_pc = lambda _: set_sp_pc(base)
    s.load_elf(elf)
    rv = s.symbol("_ram_vectors")
    dirty = 0x20000000 if flash else rv
    s.uc.mem_write(dirty, b"\xde" * (0x20080000 - dirty))    # RAM holds junk at power-on
    s.mock_resets_done(); s.mock_xosc_stable(); s.mock_clk_selected()
    s.mock_pll_locked(0x40050000); s.mock_pll_locked(0x40058000)
    r = SimpleNamespace(sim=s, flash=flash, base=base, led=[], blink_delays=[], faults=[], led_levels=[],
                        low_sp=1 << 32, limit=0, before=(0, 0), overflow=False, tx=[], bad_addr=None, uart_mmio_after_fault=0)
    s.on_write(UART0, 4, lambda a, v, n: r.tx.append(v & 255))
    s.on_write(LED_XOR, 4, lambda a, v, n: r.led.append(v))
    s.on_write(LED_SET, 4, lambda a, v, n: r.led_levels.append((v, 1)))
    s.on_write(LED_CLR, 4, lambda a, v, n: r.led_levels.append((v, 0)))
    clock = [0]

    def now(a, n):
        clock[0] += 50000
        return clock[0] & 0xffffffff
    s.on_read(TIMERAWL, 4, now)

    def uart_seen(*_):
        r.uart_mmio_after_fault += bool(r.faults)
    s.on_write(UART0, 0x4000, uart_seen); s.on_read(UART0, 0x4000, uart_seen)
    if before:
        before(s)
    delay = s.symbols.get("fault_delay")

    def step(uc, a, n, d):
        sp = uc.reg_read(UC_ARM_REG_SP)
        if sp < r.limit:
            r.overflow = True
            uc.reg_write(UC_ARM_REG_SP, r.before[1])    # as if the last instruction hadn't run
            uc.emu_stop()
            return
        r.before = a, sp
        r.low_sp = min(r.low_sp, sp)
        if a in set_limit:
            r.limit = uc.reg_read(UC_ARM_REG_R0)
        elif a - 4 in get_limit:
            uc.reg_write(UC_ARM_REG_R5, r.limit)
        if a == delay and uc.reg_read(UC_ARM_REG_R0) > 1:
            r.blink_delays.append(uc.reg_read(UC_ARM_REG_R0))
            uc.reg_write(UC_ARM_REG_R0, 1)      # don't emulate a second of counting
        if len(r.blink_delays) >= FAULT_BLINKS or (not r.faults and r.tx.count(10) >= ticks + 2):
            uc.emu_stop()
    s.uc.hook_add(UC_HOOK_CODE, step)

    def invalid(uc, access, addr, size, value, d):
        r.bad_addr = addr
        return False
    s.uc.hook_add(UC_HOOK_MEM_INVALID, invalid)

    pc = s._initial_pc
    while True:
        try:
            s.uc.emu_start(pc | 1, 0xffffffff, count=20_000_000)
            if not r.overflow:
                break
            s.uc.reg_write(UC_ARM_REG_PC, r.before[0])
            error = "stack overflow"
        except UcError as e:
            error = str(e)
        r.faults.append((error, s.uc.reg_read(UC_ARM_REG_PC)))
        r.led_before_fault = len(r.led)
        if len(r.faults) > 1:
            break                               # fault inside HardFault: real cores lock up
        pc = take_hardfault(s.uc, r.bad_addr, r.limit, r.overflow)
        r.overflow = False
    r.text = bytes(r.tx).decode(errors="replace")
    return r


def main():
    r = run(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    s = r.sim
    print("boots from", "flash" if r.flash else "SRAM")
    for i, (e, pc) in enumerate(r.faults):
        print("LOCKUP, fault in handler:" if i else "fault:", e, "pc", hex(pc))
    if "__blood_last_trap" in s.symbols:
        k, x, f, n = struct.unpack("<4I", s.uc.mem_read(s.symbol("__blood_last_trap"), 16))
        if k: print("trap record: kind", k, "expr", x, "fn_ptr", hex(f), "len", n)
    print(r.text)
    print("LED toggles:", len(r.led), "mask", hex(r.led[0]) if r.led else None)
    if r.blink_delays: print("fault blink delays:", r.blink_delays)
    print("peak stack:", s.symbol("_stack_top") - r.low_sp, "bytes")
    live = bytearray(s.uc.mem_read(s.symbol("_ram_vectors"), 272))
    hard = struct.unpack_from("<I", live, 12)[0]
    print("HardFault vector:", next((n for n, a in s.symbols.items() if a == hard & ~1 and not n.startswith("$")), hex(hard)))
    live[12:16] = s.uc.mem_read(r.base + 12, 4)
    print("other live vectors intact:", live == s.uc.mem_read(r.base, 272))


if __name__ == "__main__":
    main()
