# ticktrace-blood: design

Status: draft for review, 2026-12-30.

## Goal

Someone with a Pico 2 and Blood installed gets a blinking LED and a readable crash report in five
minutes, with no C SDK and no Arm toolchain. The same source then runs on an Arduino UNO Q by
changing one option.

**Audience:** Blood users who own a microcontroller board, and microcontroller users curious about Blood.

## Releases

| Release | Contents |
|---|---|
| 0.1 | RP2350 (Pico 2): package, build command, three examples, README |
| 0.2 | STM32U585 (Arduino UNO Q), same examples, unchanged source |

Later, each as its own project: USB serial, RP2040, STM32G4, Teensy 4.0, STM32H7, ESP32 (Xtensa).
The README lists them as planned, not supported.

**Not in 0.1 or 0.2:** interrupts written in Blood, the second core, Wi-Fi, register access from Blood,
a Thumb target inside the Blood compiler. If Blood gains a Cortex-M33 target, it replaces the IR
rewrite below, and nothing a user writes should change.

## What the user does

1. Install Blood 0.0.28 and LLVM 18 (with `lld`).
2. Download the ticktrace-blood release, which holds the `ticktrace` command and the chip libraries.
3. Run `ticktrace build examples/blink --board pico2`.
4. Hold BOOTSEL, plug the board in, and copy the UF2 onto the drive.

Serial output is on GP0 at 115200 baud and needs a USB serial adapter until USB serial exists. The
README says so before step 1. Blinking needs no adapter.

## Parts

### 1. The `ticktrace` package (Blood)

One service, `Board`:

| Function | Does |
|---|---|
| `led_set(on: bool)`, `led_toggle()` | The board's main LED |
| `write(bytes: [u8])` | Serial output, blocking |
| `delay_ms(ms: u32)` | Blocking delay |
| `clock_hz() -> u32` | CPU clock after setup |

- `Board.Device` calls the chip library. `ticktrace.start()` sets up clocks, LED and serial.
- `Board.Fake` records LED changes, serial bytes and total delay, so tests can assert on them.
- The package declares FFI for the `tt_*` symbols only, so user projects need `allow_ffi: true` for it.
  It needs no access to files, network or processes.

### 2. Chip libraries

`chips/<chip>/` holds the prebuilt `libticktrace.a`, the linker script, and the source of two small
assembly files: the board adapter and the entry shim.

Every library exports the same symbols: `tt_start`, `tt_led_set`, `tt_led_toggle`, `tt_putc`,
`tt_delay_ms`, `tt_clock_hz`. The board is therefore chosen when linking, and source stays the same.

The drivers come from the TickTrace SDK at a commit recorded beside the library. Maintainers rebuild
with the Arm toolchain. A test rebuilds each library and fails if the bytes differ from the committed one.

### 3. Core profiles

A profile holds what depends on the processor core: target triple, CPU name, data layout, float ABI
and trap handler. A chip names its profile and adds startup, drivers and memory layout. Only the
Cortex-M33 profile is written now. M0+, M4 and M7 are added with their first chip.

### 4. The `ticktrace` command (Blood)

A separate package from the library, because it needs file and process access and firmware does not.

`ticktrace build DIR --board pico2|unoq [-o OUT]`:

1. Check that Blood is exactly the supported version and that LLVM 18's tools are present.
2. Run `blood build --release --target wasm32-unknown-unknown --emit ir`.
3. Rewrite the IR for the core profile. This ports `retarget.py`.
4. Link and optimise with `llvm-link` and `opt`.
5. Add the function name table (below), then compile with `llc`.
6. Link with `ld.lld` and convert with `llvm-objcopy`.
7. Write a UF2 for Pico 2, or a `.bin` for UNO Q, and print its size and how to flash it.

## Crash reports

A failed Blood check prints one line, then the LED blinks slowly for ever:

    *** BLOOD TRAP bounds check in crash.read_past_end (expr 26)

Blood records only a function ID. The build command reads ID and name pairs from the IR, keeps those
whose ID still appears after optimisation, and adds them as a table in flash. If an ID is missing from
the table, the handler prints the raw ID. Hardware faults keep today's `*** CPU FAULT pc .. lr ..` line.

## Memory

- Blood's allocator works in 64 KiB pages and expects untouched memory to read as zero. The entry shim
  clears the heap area before `main`.
- RP2350: the heap ends at `0x20070000`, leaving the top 64 KiB for the stack.
- UNO Q: the heap ends at `0x20020000`, leaving the top 64 KiB of the 192 KiB in SRAM1 for the stack.
- The RP2350 startup does not copy initialised data (`.data`) from flash. The link must fail with a
  clear message if a program has any, unless the shim copies it.

## Errors the build command must explain

Each names the problem and the fix: wrong Blood version, missing LLVM tool or wrong LLVM version,
unknown board, a `blood build` failure (shown as is), IR that still contains wasm-only calls after the
rewrite, and a program too big for flash or RAM. A failed build leaves no firmware file behind.

## Tests

| What | How |
|---|---|
| Library and examples | `blood test` on a PC with `Board.Fake` |
| IR rewrite and name table | `blood test` on small IR samples. During the port, output must equal `retarget.py`'s |
| Firmware | Each example runs from reset in the Unicorn emulator, faults included |
| Boards | All three examples on a real board before each release |

Maintainer helpers are written in Blood. The emulator tests stay in Python, because they reuse the
TickTrace SDK's Unicorn harness. Users never run them.

**Examples:** `blink`, `heap` (a growing list with a checksum per line) and `crash` (reads past the end
of an array on the third tick).

## 0.2: what the UNO Q needs

- In the SDK: MIT headers on the `stm32u5` branch, a millisecond delay, and the branch merged to `main`.
- Here: a chip folder, trap reporting over LPUART1, and the heap limit above.
- Its serial port goes to the board's Linux side, so the README needs its own steps for reading output
  and flashing. The SDK's STM32U5 examples have not run on hardware yet, so that comes first.

## Order of work

1. **Gate:** link today's three firmware packages with `ld.lld` and a prebuilt library, using no Arm
   tools. They must pass the existing emulator tests and boot on the board. If this fails, stop and
   revisit the prebuilt-library choice before building anything else.
2. The `ticktrace` package, chip library and examples.
3. The build command, with the name table.
4. README, followed from scratch on a clean machine or container, then release 0.1.
5. UNO Q, release 0.2.

## Done when

- **0.1:** on a machine with only Blood and LLVM 18, following the README takes a new user to a
  blinking Pico 2 in five minutes or less, not counting downloads. `crash` names the failing function
  on a real board, and `heap` runs for an hour with no wrong checksum.
- **0.2:** the same three example sources, unmodified, pass the same checks on a UNO Q.

## Risks

- **Blood's IR output can change with any release.** The command accepts one Blood version at a time,
  and supporting a new one means passing the emulator tests again.
- **Checked on Linux x86-64 only.** Other systems are not claimed until someone tests them.
