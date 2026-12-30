# ticktrace-blood 0.1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and run Blood programs on a Pico 2 with one command, needing only Blood and LLVM 18.

**Architecture:** A Blood library (`ticktrace`) calls six C-named functions that each chip library exports. A Blood command (`ticktrace build`) turns a program into wasm32 LLVM IR, rewrites it for the Cortex-M33, links it with the prebuilt chip library using LLVM's own tools, and writes a UF2.

**Tech Stack:** Blood 0.0.28; LLVM 18 (`llvm-link`, `opt`, `llc`, `ld.lld`, `llvm-objcopy`, `llvm-nm`); TickTrace SDK assembly. Maintainers only: `arm-none-eabi` binutils, Python 3 with unicorn, pyelftools and pytest.

**Spec:** `docs/superpowers/specs/2026-12-30-ticktrace-blood-design.md`

## Global Constraints

- Blood is exactly 0.0.28. LLVM is major version 18.
- Users never need Python, Make or an Arm toolchain.
- New tools and helpers are Blood. Python is only for `tests/emulator/`.
- Triple `thumbv8m.main-none-unknown-eabi`, CPU `cortex-m33`, soft-float ABI.
- Data layout `e-m:e-p:32:32-Fi8-i64:64-v128:64:128-a:0:32-n32-S64`.
- RP2350: flash at `0x10000000` (2 MiB), heap ends at `0x20070000`, serial on GP0 at 115200 baud.
- Same program source for every board. Board choice happens at link time only.
- MIT licensed, copyright Amken LLC. Every library or tool package sets `caps` to the least it needs.
- Checked on Linux x86-64 only. Do not claim other hosts.
- Flashing a board and publishing anything need the owner's go-ahead at that point.

**Starting code:** `/home/hkeni/blood-rp2350` (called OLD below): `build.sh`, `retarget.py`, `shim.S`, `fn_name.py`, `sim.py`, `test_firmware.py`, and the `bloodmcu`, `heapmcu` and `crash` packages. OLD stays unchanged. **SDK:** `/home/hkeni/ticktrace-sdk/rp-asm-mit`, using a commit on `origin/main`. Its Python environment is `OLD/deps/venv`; Blood is `OLD/deps/blood`.

## Review Focus

1. **Project path or output path with spaces:** the build works. (Task 6)
2. **A build that fails after an earlier success:** the old UF2 is gone, so nobody flashes stale firmware. (Task 6)
3. **A program with no failing checks or no heap:** it links, although `__blood_last_trap`, the name table or `__heap_base` may be absent. (Task 6)
4. **LLVM tools installed only as `opt-18` and so on, or an unversioned LLVM of another version:** the right one is found, or the error names what to install. (Task 5)
5. **A crash before serial is up, or with a damaged trap record:** the LED still blinks and nothing faults again. (Task 2)

## Files

| Path | Responsibility |
|---|---|
| `workspace.blood`, `LICENSE`, `README.md` | Workspace, toolchain pin, licence, user guide |
| `ticktrace/{package,board,device,fake,board_tests}.blood` | The library users import |
| `cores/cortex-m33/trap.S` | Fault handler and compiler helper routines, for any M33 chip |
| `chips/rp2350/{board.S,shim.S,flash.ld,SDK_COMMIT,libticktrace.a}` | One chip: adapter, entry, memory, prebuilt library |
| `tool/{package,main,options,toolchain,retarget,names,uf2,chips,build}.blood` and `*_tests.blood` | The `ticktrace` command |
| `dev/{package,main}.blood` | Maintainer helper: rebuild and check chip libraries, make the release archive |
| `examples/{blink,heap,crash}/` | One package each |
| `tests/emulator/{sim,test_firmware}.py` | Emulator tests |

---

### Task 1: Gate: link without the Arm toolchain

Throwaway work in a scratch directory. Nothing from it is committed except the result.

**Interfaces:**
- Consumes: OLD's packages, `shim.S` and `test_firmware.py`.
- Produces: the exact `ld.lld` command later tasks use, recorded in `docs/gate-lld.md`.

- [ ] **Step 1: Make a prebuilt library.** With the Arm tools, assemble the SDK drivers, `startup.S`, `timer.S` and OLD's `shim.S`, and archive them with `llvm-ar` as `libgate.a`.
- [ ] **Step 2: Copy OLD's `build.sh` and replace its last half.** Rename the symbol with `llvm-objcopy --redefine-sym main=blood_main`, then link with:

```sh
ld.lld -T flash.ld -u _reset --gc-sections --defsym=_zero_end=$ZERO \
  --defsym=__heap_base=__bss_end__+8 -Map=fw.map -o blood_blinky.elf blood.o libgate.a
```

  Convert with `llvm-objcopy -O binary`. Run this part with a `PATH` that has no `arm-none-eabi-*` tools.
- [ ] **Step 3: Run OLD's emulator tests against that script.** Expected: `15 passed`. If the linker script needs changes for `ld.lld`, list each one.
- [ ] **Step 4: Compare vectors and `_image_def`.** Expected: `_vectors` at `0x10000000` and `_image_def` at `0x10000180`, as in the old ELF.
- [ ] **Step 5: Ask the owner to flash the `crash` image.** Expected on serial: the banner, two ticks, then `*** BLOOD TRAP kind 4 fn 0x47aa1ee5 expr 26`.
- [ ] **Step 6: Write `docs/gate-lld.md`** with the command, script changes and results. Commit `docs: record the ld.lld gate result`.

**If Step 3, 4 or 5 cannot be made to pass, stop and go back to the owner.**

### Task 2: RP2350 chip library and trap handler

**Files:** Create `cores/cortex-m33/trap.S`, `chips/rp2350/{board.S,shim.S,flash.ld,SDK_COMMIT}`, `tests/emulator/{sim.py,test_firmware.py}`, `LICENSE`.

**Interfaces:**
- Consumes: the link command from Task 1; SDK symbols `xosc_init`, `pll_sys_150_mhz`, `pll_usb_48_mhz`, `clocks_init`, `tick_init`, `watchdog_disable`, `gpio_led_init`, `gpio_led_toggle`, `uart0_init`, `clocks_post_pll_uart_baud_fixup`, `uart0_putc`, `delay_ms`.
- Produces, all AAPCS:
  - For Blood: `tt_start()`, `tt_led_set(u32)`, `tt_led_toggle()`, `tt_putc(u32)`, `tt_delay_ms(u32)`, `tt_clock_hz() -> u32` (150000000).
  - For `trap.S`, from `board.S`: `tt_fault_led_init()`, `tt_fault_can_print() -> u32` (0 while UART0 is in reset or disabled), `tt_fault_blink_count() -> u32`, `tt_addr_readable(start, end) -> u32`.
  - Read weakly by `trap.S`: `__blood_last_trap` = {kind, expr, fn ID or name pointer, name length}; `tt_fn_names`, an array of {ID, name pointer, name length} ended by an entry whose pointer is 0.

- [ ] **Step 1: Port the emulator tests.** Copy `sim.py` and the fault tests from OLD, reading the firmware directory from the `TT_FW` variable. Change the expected text to the new wording and add the tests below. Until Task 6 the fixture builds with the Task 1 script, using OLD's three packages with their `extern` names changed to `tt_*`.

```python
def test_trap_names_check_and_function(elf):      # table holds 0x47aa1ee5 -> "bloodmcu.tick"
    assert "*** BLOOD TRAP bounds check in bloodmcu.tick (expr 26)\r\n" in run(elf("crash")).text
def test_unknown_id_prints_hex(elf):              # table without that ID, and no table at all
    assert "*** BLOOD TRAP bounds check in fn 0x47aa1ee5 (expr 26)\r\n" in text
def test_no_expression_is_omitted(elf):           # record {9, -1, name, len}
    assert "*** BLOOD TRAP assertion failed in bloodmcu.somewhere\r\n" in text
def test_unknown_kind_prints_number(elf):         # record {99, 1, 0x47aa1ee5, 0}
    assert "*** BLOOD TRAP kind 99 in " in text
def test_led_set_drives_the_level(elf):           # tt_led_set(1), (1), (0): on, on, off
```

  Keep OLD's tests for corrupt name pointers, bus fault, undefined instruction, fault before UART, and lost stack pointer. Add one for a corrupt `tt_fn_names` pointer: expect the hex form and exactly one fault.
- [ ] **Step 2: Run them.** Expected: the new wording tests fail; the undefined `tt_*` symbols stop the link.
- [ ] **Step 3: Write the assembly.** Split OLD's `shim.S`: the entry, BSS and heap clearing, vector install and `mcu_memory_*` go to `chips/rp2350/shim.S`; `__aeabi_*` helpers and `fault_handler` go to `trap.S`, which touches hardware only through the functions above. Check names, in kind order 1 to 21: integer overflow, division by zero, shift out of bounds, bounds check, requires violation, ensures violation, arena out of memory, step budget, assertion failed, UTF-8 boundary, heap budget, callback off thread, host memory limit, host depth limit, buffer copy budget, host step limit, empty read, use after free, double free, change under view, deadlock.
- [ ] **Step 4: Copy the SDK's `flash.ld`,** apply Task 1's changes, and add:

```
ASSERT(SIZEOF(.data) == 0, "ticktrace: initialised data is not supported on this chip")
ASSERT(__bss_end__ + 8 <= 0x20070000, "ticktrace: program data does not fit in RAM")
```

- [ ] **Step 5: Run the emulator tests.** Expected: all pass.
- [ ] **Step 6: Commit** `feat: RP2350 chip layer with named crash reports`.

### Task 3: The `ticktrace` library

**Files:** Create `workspace.blood` (`toolchain: "0.0.28"`), `ticktrace/{package,board,device,fake,board_tests}.blood`.

**Interfaces:**
- Consumes: the `tt_*` symbols.
- Produces:

```blood
pub service ticktrace.Board {
    fn led_set(on: bool)
    fn led_toggle()
    fn write(bytes: [u8])
    fn delay_ms(ms: u32)
    fn clock_hz() -> u32
}
```

  `extern service ticktrace.Chip`; `layer ticktrace.Board.Device: Board needs { Chip }`; `pub fn ticktrace.start() needs { Chip }`; `layer ticktrace.Board.Fake`, whose record is read with `Board.Fake` accessors `led_on() -> bool`, `led_changes() -> u32`, `output() -> Vec<u8>`, `waited_ms() -> u64`. `pub fn ticktrace.write_hex(value: u8) needs { Board }`. Package: `caps: []`, `ffi` symbols `["tt_*"]`.

- [ ] **Step 1: Look up how a stateful test layer exposes its record** with `blood guide effects` and an existing `*.Fake` layer in the Blood repo. If the accessors must take another shape, keep these names and note the change here.
- [ ] **Step 2: Write tests:** `led_set(true)` twice counts one change; `led_toggle` flips `led_on`; two `write` calls append in order; `delay_ms(100)` then `delay_ms(700)` gives `waited_ms() == 800`; `clock_hz() == 150000000`; `write_hex(0x0f)` writes `0f`.
- [ ] **Step 3: Run `blood test ticktrace/`.** Expected: fails, names not defined.
- [ ] **Step 4: Implement, then run `blood test ticktrace/ && blood check ticktrace/ && blood lint ticktrace/`.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: Board service with device and fake layers`.

### Task 4: Examples

**Files:** Create `examples/{blink,heap,crash}/{package,main}.blood`.

**Interfaces:**
- Consumes: `ticktrace.start`, `Board`, `Board.Device`, `Board.Fake`, `write_hex`.
- Produces: packages `blink`, `heap`, `crash`, each with `entry: "<name>.main"` and a `tick(n: u32) needs { Board }` tested on a PC. Each depends on `ticktrace` with `caps: []` and `allow_ffi: true`.

- [ ] **Step 1: Write inline tests with `Board.Fake`.** Each starts with the banner `*** BLOOD on ticktrace ***`, which `main` prints.
  - `blink.tick(7)`: four LED changes, LED ends as it began, output `blink 07\r\n`, 1100 ms waited.
  - `heap.tick(n)` for n = 0 to 4: output `sum 0c`, `sum 34`, `sum 5d`, `sum 87`, `sum b2`, each followed by ` tick NN\r\n`. The sum is `sum(range(n + 40)) & 0xff`.
  - `crash.tick(0)` and `(1)`: output `03 tick 00\r\n`, `04 tick 01\r\n`. The out-of-range read is in `crash.read_past_end(n: u32) -> u8`.
- [ ] **Step 2: Run `blood test examples/`.** Expected: fails.
- [ ] **Step 3: Implement.** Flash the LED on for 100 ms and off for 100 ms twice, then wait 700 ms. Keep each `main.blood` under 60 lines, since people will copy them.
- [ ] **Step 4: Run `blood test examples/ && blood lint examples/`.** Expected: all pass.
- [ ] **Step 5: Commit** `feat: blink, heap and crash examples`.

### Task 5: Build command, pure parts

**Files:** Create `tool/{package,options,toolchain,retarget,names,uf2,chips}.blood` with a `*_tests.blood` beside each. Package `ticktrace_tool`, `caps: [.Env, .Fs, .Process, .Stdio]`.

**Interfaces (Produces):**

```blood
pub struct Core { triple: str, cpu: str, data_layout: str }
pub struct Chip { name: str, core: Core, flash_base: u64, heap_end: u64, uf2_family: u32 }
pub fn chip_for_board(board: str) -> Option<Chip>                 // "pico2" only
pub fn parse_options(args: Vec<str>) -> Options fails { Usage }   // Options { dir, chip, out }
pub fn retarget(ir: str, core: Core) -> str fails { WasmLeft }    // WasmLeft names the first leftover call
pub fn trap_names(ir: str) -> Map<u32, str>                       // from every *_id trap call
pub fn names_module(names: Map<u32, str>, optimised_ir: str, core: Core) -> str
pub fn uf2(image: [u8], base: u32, family: u32) -> Vec<u8>
pub fn llvm_major(version_output: str) -> Option<u32>
pub fn find_llvm(tool: str) -> str needs { std.sys.Process } fails { ToolMissing }
```

- [ ] **Step 1: Tests for `options` and `chips`.** `build examples/blink --board pico2` gives `out` = `examples/blink/out`; `-o` overrides it; a missing `--board`, unknown option or extra argument is `Usage`; `--board pico` says `unknown board "pico"; supported: pico2`. Implement, run, commit.
- [ ] **Step 2: Tests for `retarget`.** One small IR sample per rule in OLD's `retarget.py`, plus: a leftover `@llvm.wasm.` call fails and is named. Implement without regexes if Blood's `std` has none; do not add a dependency for it.
- [ ] **Step 3: Compare with the original.** Run both on the full IR of all three examples. Expected: byte-identical files. Record the comparison in the commit message; do not add `retarget.py` to this repo. Commit.
- [ ] **Step 4: Tests for `names`.** `blood$crash_crash.tick_<32 hex>$<hash>` becomes `crash.tick`; negative IDs map to their unsigned value; an ID absent from the optimised IR is dropped; an empty map still gives a table with only its end entry; names are cut at 200 bytes. Kept names sort by ID so builds repeat exactly. Implement, run, commit.
- [ ] **Step 5: Tests for `uf2`.** Output for 1, 256 and 257 byte images equals the SDK's `tools/uf2.py` output, checked in as SHA-256 values; family `0xE48BFF59`. Implement, run, commit.
- [ ] **Step 6: Tests for `toolchain`** with a fake `std.sys.Process`: `opt-18` is preferred over `opt`; `opt` is accepted only when it reports version 18; otherwise the message is `opt from LLVM 18 not found. On Ubuntu or Debian: sudo apt install llvm-18 lld-18`. Implement, run, commit.

### Task 6: Build command, end to end

**Files:** Create `tool/{main,build}.blood`, `tool/build_tests.blood`. Modify `tests/emulator/test_firmware.py` to build with this command.

**Interfaces:**
- Consumes: everything in Task 5; `chips/<chip>/{libticktrace.a,flash.ld}`.
- Produces: `ticktrace build DIR --board pico2 [-o OUT]`, writing `OUT/<package>.uf2` and `OUT/<package>.elf`. Chip files are found beside the program at `../chips`, or in `$TICKTRACE_HOME/chips` when that is set. Exit codes: 0 built, 1 build failed, 2 wrong usage.

- [ ] **Step 1: Point the emulator fixture at the command** and at `examples/`. Expected text now comes from Task 4, and the crash line is `*** BLOOD TRAP bounds check in crash.read_past_end (expr N)`, with N read from the IR. Add tests: a directory and an output path with spaces; a program with no checks and no heap; a failing program after a good build leaves no `.uf2`; a program with a 3 MiB constant fails with a message that contains `does not fit in flash`; the wrong Blood version is named along with 0.0.28.
- [ ] **Step 2: Run them.** Expected: fail, no command yet.
- [ ] **Step 3: Implement `build`** in the spec's order. Intermediate files go in `OUT/work`. Delete the old `.uf2` and `.elf` first. Pass `-passes=internalize,globaldce,default<Oz>,globaldce` and `-internalize-public-api-list=main,__blood_last_trap` to `opt -S`. Set `_zero_end` to the chip's `heap_end` when `llvm-nm` shows `__heap_base` in the program object, otherwise to `__bss_end__`. On success print the file, its size and:

```
Hold BOOTSEL, plug in the board, then copy the .uf2 file onto the drive that appears.
```

- [ ] **Step 4: Run the emulator tests and `blood test tool/`** with no `arm-none-eabi-*` tool and no Python on the command's `PATH`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: ticktrace build`.

### Task 7: Maintainer helper

**Files:** Create `dev/{package,main}.blood`, `chips/rp2350/libticktrace.a`.

**Interfaces:**
- Consumes: the `SDK_COMMIT` files and the assembly from Task 2.
- Produces: `blood run dev.main -- chips --sdk PATH [--check]` and `blood run dev.main -- release VERSION`, writing `dist/ticktrace-blood-VERSION-linux-x86_64.tar.gz` with `bin/ticktrace`, `chips/`, `ticktrace/`, `examples/`, `workspace.blood`, `README.md` and `LICENSE`.

- [ ] **Step 1: Implement `chips`.** It refuses an SDK checkout that is not at `SDK_COMMIT` or has local changes. Build the archive in deterministic mode with members in sorted order.
- [ ] **Step 2: Run it twice, then with `--check`.** Expected: identical SHA-256 both times, and `--check` exits 0. Change one byte of the library: `--check` exits 1 and names the file. Restore it.
- [ ] **Step 3: Implement `release`** with the workspace trimmed to `ticktrace` and `examples/*`. Unpack it in an empty directory and build `examples/blink` from there. Expected: a UF2 identical to the one built in the repo.
- [ ] **Step 4: Commit** `feat: rebuild chip libraries and package releases`, including the library.

### Task 8: README and a clean-machine run

**Files:** Create `README.md`.

- [ ] **Step 1: Write it in this order:** what it is, in two sentences; what you need (Pico 2, Blood 0.0.28, LLVM 18, and a USB serial adapter only if you want text output); five-minute start; a real crash report; starting your own project, with the `Dep` entry including `allow_ffi: true` and why; testing on a PC with `Board.Fake`; limits (one Blood version, Linux x86-64, no USB serial, no interrupts); planned boards, marked as not supported yet; licence.
- [ ] **Step 2: Follow it literally in a clean Ubuntu 24.04 container** with only the release archive. Expected: a UF2 identical to the repo's. Time it, not counting downloads: five minutes or less.
- [ ] **Step 3: Fix whatever the run got stuck on, and repeat until it runs clean.** Commit `docs: README`.

### Task 9: Board check and release

- [ ] **Step 1: With the owner's go-ahead, flash each example.** `blink`: two short flashes, then a pause. `crash`: the named crash line, then a slow, even blink, timed at about one second on and one second off. `heap`: OLD's `heap_soak.py` with its pattern changed to the new line format, one hour, no bad lines.
- [ ] **Step 2: Provoke a hardware fault on the board** with a test-only image that reads `0x60000000`. Expected: `*** CPU FAULT pc .. lr .. cfsr 0x00008200 bfar 0x60000000`. This has only been seen in the emulator so far.
- [ ] **Step 3: Record all results in `docs/board-results.md`** with the date, board and library checksum. Commit.
- [ ] **Step 4: Run every test once more, then ask the owner** before creating the GitHub repository, pushing or publishing the release.
