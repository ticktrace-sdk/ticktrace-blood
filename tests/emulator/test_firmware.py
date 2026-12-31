"""Build the examples with `ticktrace build` and check them in emulation.

usage: RP_ASM=path/to/rp-asm pytest tests/emulator     (blood 0.0.28 on PATH)
"""
import os, pathlib, re, shutil, struct, subprocess, sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import sim

RP = os.environ["RP_ASM"]
READS_BAD_ADDRESS = bytes.fromhex("40f20000" "c6f20000" "0068")    # ldr r0, [0x60000000]
BANNER = "\r\n*** BLOOD on ticktrace ***\r\n"
CRASH_TICKS = "03 tick 00\r\n04 tick 01\r\n"
LLVM = ("llvm-link", "opt", "llc", "ld.lld", "llvm-objcopy", "llvm-nm")
HINT = "Hold BOOTSEL, plug in the board, then copy the .uf2 file onto the drive that appears.\n"


@pytest.fixture(scope="session")
def tool(tmp_path_factory):
    """Runs the command with only Blood, clang and LLVM on its PATH."""
    home = tmp_path_factory.mktemp("home")
    bin_, only = home / "bin", home / "path"
    bin_.mkdir(); only.mkdir(); (home / "chips").symlink_to(ROOT / "chips")
    b = subprocess.run(["blood", "build", "ticktrace_tool.main", "-o", str(bin_ / "ticktrace")], cwd=ROOT,
                       capture_output=True, text=True)
    assert b.returncode == 0, b.stdout + b.stderr
    for t in (*(f"{t}-18" for t in LLVM), "clang-18"):
        (only / t).symlink_to(shutil.which(t))
    blood = os.path.dirname(os.path.realpath(shutil.which("blood")))

    def run(*args, path=None, **env):
        path = path or f"{blood}:{only}"
        return subprocess.run([bin_ / "ticktrace", *map(str, args)], capture_output=True, text=True, cwd=ROOT,
                              env={"HOME": os.environ["HOME"], "PATH": path, **env})
    run.only, run.home = only, home
    return run


@pytest.fixture(scope="session")
def out(tool, tmp_path_factory):
    d = tmp_path_factory.mktemp("fw")
    return d, {e: tool("build", f"examples/{e}", "--board", "pico2", "-o", d / e) for e in ("blink", "heap", "crash")}


@pytest.fixture
def elf(out):
    d, runs = out
    def get(example):
        assert runs[example].returncode == 0, runs[example].stderr
        return str(d / example / f"{example}.elf")
    return get


@pytest.fixture
def project(tool, tmp_path):
    """A user's own project, in a folder with a space in its name."""
    ws = tmp_path / "my project"
    shutil.copytree(ROOT / "ticktrace", ws / "ticktrace")
    (ws / "app").mkdir()
    (ws / "workspace.blood").write_text('Workspace { members: ["ticktrace", "app"] }\n')
    (ws / "app/package.blood").write_text(
        'Package {\n    name: "app"\n    entry: "app.main"\n    caps: []\n'
        '    deps: [Dep { name: "ticktrace", caps: [], allow_ffi: true }]\n}\n')

    def build(source, **env):
        (ws / "app/main.blood").write_text("namespace app\n\n" + source)
        return tool("build", ws / "app", "--board", "pico2", "-o", ws / "my out", **env)
    build.out = ws / "my out"
    return build


def main_with(body):
    return "pub fn main() {\n    provide { ticktrace.Chip, ticktrace.Board.Device } {\n        ticktrace.start()\n" \
           + body + "\n    }\n}\n"


HELLO = main_with('        ticktrace.Board.write(b"hi\\r\\n")\n        while true { ticktrace.Board.delay_ms(1) }')


def names_table(s):
    """{name: address of its entry} from tt_fn_names in a loaded image."""
    at, found = s.symbol("tt_fn_names"), {}
    while True:
        _, ptr, n = struct.unpack("<3I", s.uc.mem_read(at, 12))
        if not ptr:
            return found
        found[bytes(s.uc.mem_read(ptr, n)).decode()] = at
        at += 12


def crash_site(out):
    """(function ID, expression) of the check in crash.read_past_end, read from the IR."""
    for f in (out[0] / "crash/ticktrace-work/ir").glob("*.ll"):
        for body in re.findall(r"^define [^\n]*crash\.read_past_end.*?^}", f.read_text(), re.S | re.M):
            for fn, expr in re.findall(r"@__blood_trap_bounds_check_id\(i32 (-?\d+), i32 (\d+)\)", body):
                return int(fn) & 0xffffffff, int(expr)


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


def test_blink_reports_and_flashes(elf):
    r = sim.run(RP, elf("blink"), 3)
    assert r.text == BANNER + "blink 00\r\nblink 01\r\nblink 02\r\n"
    assert not r.faults
    assert [on for _, on in r.led_levels[1:9]] == [1, 0] * 4


def test_heap_sums(elf):
    r = sim.run(RP, elf("heap"), 5)
    assert not r.faults
    assert r.text == BANNER + "".join(f"sum {sum(range(n + 40)) & 0xff:02x} tick {n:02x}\r\n" for n in range(5))


TRAP = "\r\n*** BLOOD TRAP "


def test_crash_names_the_check_and_function(out, elf):
    r = sim.run(RP, elf("crash"), 9)
    assert r.text == BANNER + CRASH_TICKS + TRAP + f"bounds check in crash.read_past_end (expr {crash_site(out)[1]})\r\n"
    assert_fault_blink(r)


@pytest.mark.parametrize("wipe", ["this name", "whole table"])
def test_unknown_id_prints_hex(out, elf, wipe):
    def before(s):
        entry = names_table(s)["crash.read_past_end"]
        s.uc.mem_write(*((entry, b"\0" * 4) if wipe == "this name" else (s.symbol("tt_fn_names"), b"\0" * 12)))
    r = sim.run(RP, elf("crash"), 9, before)
    fn, expr = crash_site(out)
    assert r.text == BANNER + CRASH_TICKS + TRAP + f"bounds check in fn 0x{fn:08x} (expr {expr})\r\n"
    assert_fault_blink(r)


def test_no_expression_is_omitted(elf):
    name = b"crash.somewhere"
    def before(s):
        s.uc.mem_write(0x10100000, name + b"JUNK")
        record_then_udf(9, 0xffffffff, 0x10100000, len(name))(s)
    r = sim.run(RP, elf("crash"), 9, before)
    assert r.text == BANNER + TRAP + "assertion failed in crash.somewhere\r\n"
    assert_fault_blink(r)


@pytest.mark.parametrize("kind,text", [(1, "integer overflow"), (21, "deadlock"), (22, "kind 22"),
                                       (99, "kind 99"), (0x80000004, "kind -2147483644")])
def test_check_names_and_unknown_kinds(out, elf, kind, text):
    r = sim.run(RP, elf("crash"), 9, record_then_udf(kind, 1, crash_site(out)[0], 0))
    assert r.text == BANNER + TRAP + text + " in crash.read_past_end (expr 1)\r\n"
    assert_fault_blink(r)


@pytest.mark.parametrize("ptr,length", [(0x60000000, 8), (0x10000000, 0xffffffff), (0x2007fffc, 64)])
def test_corrupt_name_is_not_followed(elf, ptr, length):
    r = sim.run(RP, elf("crash"), 9, record_then_udf(4, 1, ptr, length))
    assert r.text == BANNER + TRAP + f"bounds check in fn 0x{ptr:08x} (expr 1)\r\n"
    assert_fault_blink(r)


def test_corrupt_table_entry_is_not_followed(out, elf):
    def before(s):
        s.uc.mem_write(names_table(s)["crash.read_past_end"] + 4, struct.pack("<I", 0x60000000))
    r = sim.run(RP, elf("crash"), 9, before)
    fn, expr = crash_site(out)
    assert r.text.endswith(TRAP + f"bounds check in fn 0x{fn:08x} (expr {expr})\r\n")
    assert_fault_blink(r)


@pytest.mark.parametrize("pkg", ["blink", "crash"])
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
    r = sim.run(RP, elf("blink"), 9, patch("delay_ms", b"\x00\xde"))
    assert r.text.endswith("cfsr 0x00010000\r\n")
    assert_fault_blink(r)


def test_fault_before_uart_only_blinks(elf):
    r = sim.run(RP, elf("blink"), 9, patch("pll_sys_150_mhz", b"\x00\xde"))
    assert r.text == "" and r.uart_mmio_after_fault == 0
    assert_fault_blink(r)
    late = sim.run(RP, elf("blink"), 9, patch("delay_ms", b"\x00\xde"))
    assert r.blink_delays[0] < late.blink_delays[0]      # slower clock, shorter count


def test_lost_stack_pointer_still_reports(elf):
    # movw r0,#0; movt r0,#0x6000; mov sp,r0; udf
    r = sim.run(RP, elf("blink"), 9, patch("delay_ms", bytes.fromhex("40f20000" "c6f20000" "8546" "00de")))
    assert "*** CPU FAULT pc 0x00000000 lr 0x00000000 cfsr 0x00011000" in r.text
    assert_fault_blink(r)


def test_build_prints_what_to_do_next(out):
    d, runs = out
    uf2 = d / "blink/blink.uf2"
    assert runs["blink"].stdout == f"built {uf2} ({uf2.stat().st_size // 2} bytes of flash)\n{HINT}"
    assert runs["blink"].stderr == ""


def test_own_project_with_spaces_and_no_heap(project):
    b = project(HELLO)
    assert b.returncode == 0, b.stderr
    r = sim.run(RP, str(project.out / "app.elf"), -1)    # stop at the first line
    assert r.text == "hi\r\n" and not r.faults


def test_default_output_folder(tool, project):
    project(HELLO)
    app = project.out.parent / "app"
    assert tool("build", f"{app}/", "--board", "pico2").returncode == 0
    assert (app / "out/app.uf2").exists()


def test_failed_build_leaves_no_firmware(project):
    assert project(HELLO).returncode == 0
    b = project("pub fn main() { nonsense() }\n")
    assert b.returncode == 1 and "nonsense" in b.stderr
    assert not list(project.out.glob("*.uf2")) and not list(project.out.glob("*.elf"))


def test_too_big_for_flash(project):
    # Blood limits one constant to 1 MiB, so use three that differ.
    b = project("".join(f"priv const BIG{i}: [u8; 1048576] = [{i}; 1048576]\n" for i in (7, 8, 9)) + "\n"
                + main_with("        let n = 0u64\n        while true {\n"
                            + "".join(f"            ticktrace.write_hex(BIG{i}[n])\n" for i in (7, 8, 9))
                            + "            n += 1\n        }"))
    assert b.returncode == 1
    assert "does not fit in flash" in b.stderr


def fake_program(d, name, text):
    d.mkdir(exist_ok=True)
    (d / name).write_text(f"#!/bin/sh\necho '{text}'\n"); (d / name).chmod(0o755)


def test_wrong_blood_version(tool, tmp_path):
    fake_program(tmp_path / "b", "blood", "blood 0.0.29 (#0)")
    b = tool("build", "examples/blink", "--board", "pico2", "-o", tmp_path / "o", path=f"{tmp_path / 'b'}:{tool.only}")
    assert b.returncode == 1 and "0.0.28" in b.stderr and "0.0.29" in b.stderr


def test_missing_programs_are_named(tool, tmp_path):
    fake_program(tmp_path / "b", "blood", "blood 0.0.28 (#0)")
    args = ("build", "examples/blink", "--board", "pico2", "-o", tmp_path / "o")
    b = tool(*args, path=str(tmp_path / "b"))
    assert b.returncode == 1 and "from LLVM 18 not found" in b.stderr
    b = tool(*args, path=str(tmp_path))
    assert b.returncode == 1 and "Blood 0.0.28" in b.stderr
    assert "blood-lang.org/install.sh | sh -s -- --version 0.0.28" in b.stderr


def test_not_a_package(tool, tmp_path):
    b = tool("build", tmp_path, "--board", "pico2")
    assert b.returncode == 1 and "package.blood" in b.stderr


def test_missing_chip_library(tool, tmp_path):
    b = tool("build", "examples/blink", "--board", "pico2", "-o", tmp_path / "o", TICKTRACE_HOME=str(tmp_path))
    assert b.returncode == 1 and str(tmp_path / "chips/rp2350") in b.stderr


def test_usage(tool):
    b = tool("build", "examples/blink")
    assert b.returncode == 2 and "missing --board" in b.stderr and "usage: ticktrace build" in b.stderr
    b = tool("--help")
    assert b.returncode == 0 and "usage: ticktrace build" in b.stdout


def run_own(project, source, ticks, before=None):
    b = project(source)
    assert b.returncode == 0, b.stderr
    return sim.run(RP, str(project.out / "app.elf"), ticks, before)


def test_f32_runs_with_the_fpu_on(project):
    seen = []
    def before(s):
        s._pc_hooks[s.symbol("blood_main")] = lambda s: seen.append(struct.unpack("<I", s.uc.mem_read(0xE000ED88, 4))[0])
    r = run_own(project, main_with("""        let x = 1.0f32
        while true {
            x = x * 1.5
            if x > 2.0 { ticktrace.Board.write(b"big\\r\\n") } else { ticktrace.Board.write(b"small\\r\\n") }
        }"""), 0, before)
    assert r.text == "small\r\nbig\r\n"
    r = run_own(project, main_with("""        let x = 1.5f32
        while true {
            ticktrace.Board.write(std.bytes.of_str("$x ${x.sqrt()}\\r\\n").view_of())
            x = x * 1.5
        }"""), 0)
    assert r.text == "1.5 1.2247449\r\n2.25 1.5\r\n"
    assert seen[0] >> 20 & 15 == 15 and seen[0] & 0xC000 == 0xC000   # the emulator doesn't enforce this


def test_numbers_print(project):
    r = run_own(project, main_with("""        let n = 4294967290u32
        let big = 1u64
        let neg = -9000000000i64
        while true {
            ticktrace.Board.write(std.bytes.of_str("n $n big $big neg $neg ${neg / 7} ${neg % 7} ${neg >> 3}\\r\\n").view_of())
            n -= 1
            big = big * 1000003
            neg = neg - 1
        }"""), 1)
    want = []
    for i in range(3):
        neg = -9000000000 - i
        want.append(f"n {4294967290 - i} big {1000003 ** i} neg {neg} {-(-neg // 7)} {-(-neg % 7)} {neg >> 3}\r\n")
    assert r.text == "".join(want) and not r.faults


def test_f64_is_explained(project):
    b = project(main_with("""        let x = 1.0f64
        while true {
            x = x * 1.5
            if x > 2.0 { ticktrace.Board.led_toggle() }
        }"""))
    assert b.returncode == 1 and "f64" in b.stderr and "f32" in b.stderr


def test_stack_overflow_is_reported(project):
    r = run_own(project, """priv fn deeper(n: u32) -> u32 needs { ticktrace.Board } {
    let below = deeper(n.wrapping_add(1))
    ticktrace.Board.led_set(below > n)
    below ^ n
}

""" + main_with("        let _ = deeper(0)"), 9)
    assert r.text.startswith("\r\n*** STACK OVERFLOW pc 0x")
    assert r.faults[0][0] == "stack overflow"
    assert_fault_blink(r)


def test_trap_with_no_room_for_a_frame(elf):
    # movw r1,#8; movt r1,#0x2007; mov sp,r1; udf
    r = sim.run(RP, elf("blink"), 9, patch("delay_ms", bytes.fromhex("40f20801" "c2f20701" "8d46" "00de")))
    assert "*** STACK OVERFLOW pc 0x00000000 lr 0x00000000 cfsr 0x00110000" in r.text
    assert_fault_blink(r)


def test_long_delays_are_not_cut_short(project):
    asked = []
    def before(s):
        at = s.symbol("delay_us")
        s.uc.mem_write(at, bytes.fromhex("7047"))       # bx lr
        s._pc_hooks[at] = lambda s: asked.append(s.uc.reg_read(sim.UC_ARM_REG_R0))
    r = run_own(project, main_with("""        ticktrace.Board.delay_ms(7200000)
        ticktrace.Board.write(b"done\\r\\n")
        while true { ticktrace.Board.led_toggle() }"""), -1, before)
    assert r.text == "done\r\n" and sum(asked) == 7_200_000_000


TICK_WITH_LIST = """@budget(max_heap_allocs: 0)
priv fn tick(n: u32) needs { ticktrace.Board } {
    let xs: Vec<u32> = []
    for i in 0..n { xs.push(i) }
    ticktrace.write_hex((xs.len() & 0xff).to_u8())
    ticktrace.Board.write(b" long\\r\\n")
}

""" + main_with("""        let n = 0u32
        while true { tick(n); n = n.wrapping_add(1); ticktrace.Board.delay_ms(1) }""")


def test_heap_budget_is_enforced(project):
    r = run_own(project, TICK_WITH_LIST, 100)
    assert r.text == "00 long\r\n\r\n*** BLOOD TRAP heap budget in app.tick\r\n"
    assert_fault_blink(r)


def test_initialised_variables_reach_ram(out, elf):
    """No example has any, so give the start-up code some: it must copy up to __data_end__ and no further."""
    d, _ = out
    lib = ROOT / "chips/rp2350"
    src = d / "data.s"
    src.write_text('.section .data.x,"aw"\n.global x\nx: .word 0x11223344, 0x55667788\n'
                   ".text\n.thumb\n.thumb_func\n.global blood_main\nblood_main: ldr r0, =x\n b .\n")
    subprocess.run(["clang-18", "--target=thumbv8m.main-none-eabi", "-mcpu=cortex-m33", "-c", src, "-o", d / "data.o"], check=True)
    subprocess.run(["ld.lld-18", "--defsym=_zero_end=__bss_end__", "-T", lib / "flash.ld", "-u", "_reset", "-u", "x",
                    "--gc-sections", "-o", d / "data.elf", d / "data.o", lib / "libticktrace.a"], check=True)
    seen = []
    def before(s):
        s._pc_hooks[s.symbol("blood_main")] = lambda s: (seen.append(bytes(s.uc.mem_read(s.symbol("x"), 8))),
                                                                s.uc.emu_stop())
    sim.run(RP, str(d / "data.elf"), 0, before)
    assert seen[0] == struct.pack("<2I", 0x11223344, 0x55667788)


def test_merged_heap_calls_keep_their_names(project):
    r = run_own(project, """priv fn add_one(mut xs: Vec<u32>, v: u32) { xs.push(v) }
priv fn add_two(mut xs: Vec<u32>, v: u32) { xs.push(v) }

@budget(max_heap_allocs: 0)
priv fn tick(n: u32) needs { ticktrace.Board } {
    let xs: Vec<u32> = []
    match n % 3 {
        0 => ticktrace.Board.write(b"zero\\r\\n"),
        1 => { ticktrace.Board.led_toggle(); add_one(mut xs, n) }
        2 => { add_two(mut xs, n) }
        _ => ticktrace.Board.write(b"four\\r\\n"),
    }
    ticktrace.write_hex((xs.len() & 0xff).to_u8())
    ticktrace.Board.write(b"\\r\\n")
}

""" + main_with("""        let n = 0u32
        while true { tick(n); n = n.wrapping_add(1); ticktrace.Board.delay_ms(1) }"""), 100)
    assert "*** BLOOD TRAP heap budget in app.add_one\r\n" in r.text, r.text


def test_renamed_package_leaves_no_old_firmware(project):
    assert project(HELLO).returncode == 0
    manifest = project.out.parent / "app/package.blood"
    manifest.write_text(manifest.read_text().replace('name: "app"', 'name: "app2"', 1))
    assert project("nonsense").returncode == 1
    assert not list(project.out.glob("app*.*"))


def test_no_heap_accepts_a_program_without_one(tool, out, tmp_path):
    d, _ = out
    b = tool("build", "examples/blink", "--board", "pico2", "--no-heap", "-o", tmp_path)
    assert b.returncode == 0, b.stderr
    assert (tmp_path / "blink.uf2").read_bytes() == (d / "blink/blink.uf2").read_bytes()


def test_no_heap_names_the_function(tool, tmp_path):
    b = tool("build", "examples/heap", "--board", "pico2", "--no-heap", "-o", tmp_path)
    assert b.returncode == 1
    assert b.stderr == "ticktrace: the program uses the heap, in heap.list_sum\n"
    assert not list(tmp_path.glob("heap.*"))


def test_main_may_return(project):
    r = run_own(project, main_with('        ticktrace.Board.write(b"done\\r\\n")'), 9)
    assert r.text == "done\r\n" and not r.faults


def test_stack_starts_aligned(elf):
    r = sim.run(RP, elf("blink"), 0)
    assert r.sim.symbol("_stack_top") % 8 == 0


@pytest.fixture(scope="session")
def helpers(tmp_path_factory):
    """Calls a function of the chip library by itself."""
    from elftools.elf.elffile import ELFFile
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R7, UC_ARM_REG_SP)
    names = ["uldivmod", "ldivmod", "lasr", "memset", "memset4", "memset8", "memclr", "memclr4", "memclr8"]
    f = tmp_path_factory.mktemp("h") / "h.elf"
    subprocess.run(["ld.lld-18", "--gc-sections", "--unresolved-symbols=ignore-all", "-Ttext=0x10000000",
                    "-e", "0", *(x for n in names for x in ("-u", f"__aeabi_{n}")), "-o", f,
                    ROOT / "chips/rp2350/libticktrace.a"], check=True, capture_output=True)
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x0, 0x100000); uc.mem_map(0x10000000, 0x100000); uc.mem_map(0x20000000, 0x10000)
    e = ELFFile(open(f, "rb"))
    for g in e.iter_segments():
        if g["p_type"] == "PT_LOAD" and g["p_filesz"]:
            uc.mem_write(g["p_vaddr"], g.data())
    at = {y.name: y["st_value"] for y in e.get_section_by_name(".symtab").iter_symbols()}
    regs = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]

    def call(name, *args):
        for reg, v in zip(regs, args):
            uc.reg_write(reg, v & 0xffffffff)
        uc.reg_write(UC_ARM_REG_R4, 0x44); uc.reg_write(UC_ARM_REG_R7, 0x77)
        uc.reg_write(UC_ARM_REG_SP, 0x20008000); uc.reg_write(UC_ARM_REG_LR, 0x100ff001)
        uc.emu_start(at[f"__aeabi_{name}"] | 1, 0x100ff000, count=100000)
        assert uc.reg_read(UC_ARM_REG_SP) == 0x20008000
        assert (uc.reg_read(UC_ARM_REG_R4), uc.reg_read(UC_ARM_REG_R7)) == (0x44, 0x77)
        return [uc.reg_read(r) for r in regs]
    call.uc = uc
    return call


def words(v):
    return v & 0xffffffff, v >> 32 & 0xffffffff


def test_64_bit_division_and_shift(helpers):
    import random
    rng = random.Random(1)
    edge = [0, 1, 2, 9, 10, 0x7fffffff, 0x80000000, 0xffffffff, 1 << 32, (1 << 63) - 1, 1 << 63, (1 << 64) - 1]
    pairs = [(a, b) for a in edge for b in edge if b]
    pairs += [(rng.getrandbits(rng.randint(1, 64)), rng.getrandbits(rng.randint(1, 64)) or 1) for _ in range(1500)]
    signed = lambda v: v - (1 << 64) if v >> 63 else v
    for a, b in pairs:
        assert helpers("uldivmod", *words(a), *words(b)) == [*words(a // b), *words(a % b)], (a, b)
        x, y = signed(a), signed(b)
        q = abs(x) // abs(y) * (1 if (x < 0) == (y < 0) else -1)
        assert helpers("ldivmod", *words(a), *words(b)) == [*words(q), *words(x - q * y)], (x, y)
        n = b % 64
        assert helpers("lasr", *words(a), n)[:2] == [*words(x >> n)], (x, n)


@pytest.mark.parametrize("name", ["memset", "memset4", "memset8", "memclr", "memclr4", "memclr8"])
def test_fills(helpers, name):
    for n in (0, 1, 3, 4, 8, 31, 64):
        helpers.uc.mem_write(0x20000000, b"\xaa" * 96)
        helpers(name, 0x20000010, n, 0x15c)
        fill = b"\x5c" if "set" in name else b"\0"
        assert helpers.uc.mem_read(0x20000000, 96) == b"\xaa" * 16 + fill * n + b"\xaa" * (80 - n)


ONE_LINE = 'Package { name: "app", entry: "app.main", caps: [], deps: [Dep { name: "ticktrace", caps: [], allow_ffi: true }] }\n'
DEPS_FIRST = """/// A comment { with name: "wrong"
Package {
    deps: [
        Dep {
            name: "ticktrace"
            caps: []
            allow_ffi: true
        }
    ]
    name: "app"
    entry: "app.main"
    caps: []
}
"""


@pytest.mark.parametrize("manifest", [ONE_LINE, DEPS_FIRST])
def test_package_name_is_the_packages_own(project, manifest):
    (project.out.parent / "app/package.blood").write_text(manifest)
    b = project(HELLO)
    assert b.returncode == 0, b.stderr
    assert [f.name for f in project.out.glob("*.uf2")] == ["app.uf2"]


def test_broken_manifest_leaves_no_firmware(project):
    assert project(HELLO).returncode == 0
    (project.out / "mine.uf2").write_text("keep")
    (project.out.parent / "app/package.blood").write_text("Package {}\n")
    assert project(HELLO).returncode == 1
    assert [f.name for f in project.out.iterdir() if f.is_file()] == ["mine.uf2"]
