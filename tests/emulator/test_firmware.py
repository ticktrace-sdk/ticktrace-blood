"""Build the test firmware and check it in emulation.

usage: RP_ASM=path/to/rp-asm pytest tests/emulator     (blood 0.0.28 on PATH)
"""
import os, pathlib, struct, subprocess, sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sim

RP = os.environ["RP_ASM"]
READS_BAD_ADDRESS = bytes.fromhex("40f20000" "c6f20000" "0068")    # ldr r0, [0x60000000]
BANNER = "\r\n*** BLOOD on RP2350 ***\r\n"
CRASH_TICKS = "03 blood tick 00 crc 34\r\n04 blood tick 01 crc 33\r\n"


@pytest.fixture(scope="session")
def out(tmp_path_factory):
    d = tmp_path_factory.mktemp("fw")
    subprocess.run(["sh", str(HERE / "build.sh"), "lib", RP, str(d)], check=True, capture_output=True, text=True)
    jobs = {p: subprocess.Popen(["sh", str(HERE / "build.sh"), "fw", str(HERE / "fw" / p), str(d), str(d / p)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for p in ("plain", "heap", "crash")}
    logs = {p: j.communicate()[0] for p, j in jobs.items()}
    return d, {p: j.returncode for p, j in jobs.items()}, logs


@pytest.fixture
def elf(out):
    d, codes, logs = out
    def get(pkg, names="named"):
        assert codes[pkg] == 0, logs[pkg]
        return str(d / pkg / f"{names}.elf")
    return get


def patch(symbol, code):
    return lambda s: s.uc.mem_write(s.symbol(symbol), code)


def write_record(s, *words):
    s.uc.mem_write(s.symbol("__blood_last_trap"), struct.pack("<4I", *words))


def record_then_udf(*words):
    """Replace delay_ms with udf, and fill the trap record when it is reached."""
    def before(s):
        at = s.symbol("delay_ms")
        s.uc.mem_write(at, b"\x00\xde")
        s._pc_hooks[at] = lambda s: write_record(s, *words)
    return before


def assert_fault_blink(r):
    assert len(r.faults) == 1, r.faults
    assert len(r.blink_delays) == sim.FAULT_BLINKS and len(set(r.blink_delays)) == 1
    assert len(r.led) - r.led_before_fault == sim.FAULT_BLINKS


def test_plain_firmware_still_runs(elf):
    r = sim.run(RP, elf("plain"), 3)
    assert r.text == BANNER + "".join(f"blood tick {n:02x} crc {c}\r\n" for n, c in enumerate(("34", "33", "3a")))
    assert not r.faults


def test_heap_firmware_sums(elf):
    r = sim.run(RP, elf("heap"), 5)
    assert not r.faults
    lines = r.text.splitlines()[2:]
    assert [l[:6] for l in lines] == [f"sum {sum(range(n + 40)) & 0xff:02x}" for n in range(5)]


TRAP = "\r\n*** BLOOD TRAP "


def test_trap_names_check_and_function(elf):
    r = sim.run(RP, elf("crash"), 9)
    assert r.text == BANNER + CRASH_TICKS + TRAP + "bounds check in bloodmcu.tick (expr 26)\r\n"
    assert_fault_blink(r)


@pytest.mark.parametrize("names", ["othernames", "nonames"])
def test_unknown_id_prints_hex(elf, names):
    r = sim.run(RP, elf("crash", names), 9)
    assert r.text == BANNER + CRASH_TICKS + TRAP + "bounds check in fn 0x47aa1ee5 (expr 26)\r\n"
    assert_fault_blink(r)


def test_no_expression_is_omitted(elf):
    name = b"bloodmcu.somewhere"
    def before(s):
        s.uc.mem_write(0x10100000, name + b"JUNK")
        record_then_udf(9, 0xffffffff, 0x10100000, len(name))(s)
    r = sim.run(RP, elf("crash"), 9, before)
    assert r.text == BANNER + TRAP + "assertion failed in bloodmcu.somewhere\r\n"
    assert_fault_blink(r)


@pytest.mark.parametrize("kind,text", [(1, "integer overflow"), (21, "deadlock"), (22, "kind 22"),
                                       (99, "kind 99"), (0x80000004, "kind -2147483644")])
def test_check_names_and_unknown_kinds(elf, kind, text):
    r = sim.run(RP, elf("crash"), 9, record_then_udf(kind, 1, 0x47aa1ee5, 0))
    assert r.text == BANNER + TRAP + text + " in bloodmcu.tick (expr 1)\r\n"
    assert_fault_blink(r)


@pytest.mark.parametrize("ptr,length", [(0x60000000, 8), (0x10000000, 0xffffffff), (0x2007fffc, 64)])
def test_corrupt_name_is_not_followed(elf, ptr, length):
    r = sim.run(RP, elf("crash"), 9, record_then_udf(4, 1, ptr, length))
    assert r.text == BANNER + TRAP + f"bounds check in fn 0x{ptr:08x} (expr 1)\r\n"
    assert_fault_blink(r)


def test_corrupt_table_entry_is_not_followed(elf):
    def before(s):
        s.uc.mem_write(s.symbol("tt_fn_names") + 12 + 4, struct.pack("<I", 0x60000000))
    r = sim.run(RP, elf("crash"), 9, before)
    assert r.text.endswith(TRAP + "bounds check in fn 0x47aa1ee5 (expr 26)\r\n")
    assert_fault_blink(r)


def call(s, name, arg):
    """Patch delay_ms with: movs r0, #arg; b.w name"""
    at = s.symbol("delay_ms")
    off = s.symbol(name) - (at + 2 + 4)
    hi, lo = 0xF000 | (off >> 12) & 0x3FF | ((off >> 24) & 1) << 10, 0x9000 | (off >> 1) & 0x7FF
    sign = (off >> 24) & 1
    j1, j2 = ((off >> 23) & 1) ^ sign ^ 1, ((off >> 22) & 1) ^ sign ^ 1
    s.uc.mem_write(at, struct.pack("<3H", 0x2000 | arg, hi, lo | j1 << 13 | j2 << 11))


@pytest.mark.parametrize("arg,level", [(1, 1), (7, 1), (0, 0)])
def test_led_set_drives_the_level(elf, arg, level):
    r = sim.run(RP, elf("plain"), 1, lambda s: call(s, "tt_led_set", arg))
    assert not r.faults
    assert len(r.led_levels) > 1                        # [0] is gpio_led_init's own clear
    assert set(r.led_levels[1:]) == {(1 << 25, level)}


@pytest.mark.parametrize("pkg", ["plain", "crash"])
def test_bus_fault_reports_registers(elf, pkg):
    r = sim.run(RP, elf(pkg), 9, patch("delay_ms", READS_BAD_ADDRESS))
    pc = r.sim.symbol("delay_ms") + 8
    assert r.faults[0][1] == pc
    head, tail = r.text.split("*** CPU FAULT ")
    assert head == BANNER + "\r\n"
    words = tail.split()
    assert words[:2] == ["pc", f"0x{pc:08x}"] and words[2] == "lr"
    lr = int(words[3], 16)
    assert lr & 1 and r.sim.symbol("blood_main") <= lr < r.sim.symbol("blood_main") + 0x1000
    assert words[4:] == ["cfsr", "0x00008200", "bfar", "0x60000000"]
    assert_fault_blink(r)


def test_undefined_instruction_prints_no_address(elf):
    r = sim.run(RP, elf("plain"), 9, patch("delay_ms", b"\x00\xde"))
    assert r.text.endswith("cfsr 0x00010000\r\n")
    assert_fault_blink(r)


def test_fault_before_uart_only_blinks(elf):
    r = sim.run(RP, elf("plain"), 9, patch("pll_sys_150_mhz", b"\x00\xde"))
    assert r.text == "" and r.uart_mmio_after_fault == 0
    assert_fault_blink(r)
    late = sim.run(RP, elf("plain"), 9, patch("delay_ms", b"\x00\xde"))
    assert r.blink_delays[0] < late.blink_delays[0]      # slower clock, shorter count


def test_lost_stack_pointer_still_reports(elf):
    # movw r0,#0; movt r0,#0x6000; mov sp,r0; udf
    r = sim.run(RP, elf("plain"), 9, patch("delay_ms", bytes.fromhex("40f20000" "c6f20000" "8546" "00de")))
    assert "*** CPU FAULT pc 0x00000000 lr 0x00000000 cfsr 0x00011000" in r.text
    assert_fault_blink(r)
