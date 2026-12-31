# TickTrace for Blood

Write microcontroller firmware in [Blood](https://github.com/anomalyco/blood). TickTrace supplies the start-up code and
drivers, ready built, and one command that turns your program into a file you copy onto the board.

```blood
priv fn tick(n: u32) needs { ticktrace.Board } {
    ticktrace.Board.led_toggle()
    ticktrace.Board.write(b"tick\r\n")
    ticktrace.Board.delay_ms(500)
}
```

This is an early release for one board, the Raspberry Pi Pico 2 (RP2350).

## What you need

- A Pico 2 and a USB cable.
- A Linux PC (x86-64).
- Blood 0.0.28, exactly.
- LLVM 18: `clang`, `llvm` and `lld`.
- To see text output, a 3.3 V USB serial adapter. The LED works without one.

You don't need Python, CMake, the Arm GCC tools or the Pico SDK.

## Start in five minutes

On Ubuntu 24.04:

```sh
sudo apt install clang-18 llvm-18 lld-18
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.28
export PATH="$HOME/.blood/bin:$PATH"
```

Add that last line to your `~/.bashrc` too, so that new terminals find `blood`. Download the [latest TickTrace release](https://github.com/ticktrace-sdk/ticktrace-blood/releases/latest), unpack it, then build the first example:

```sh
tar -xzf ticktrace-blood-0.1.1-linux-x86_64.tar.gz
cd ticktrace-blood-0.1.1-linux-x86_64
bin/ticktrace build examples/blink --board pico2
```

The firmware is `examples/blink/out/blink.uf2`. Hold the board's BOOTSEL button while you plug it in, then copy the file
onto the drive that appears. The LED flashes twice, pauses, and repeats.

For text output, connect the adapter's RX to GP0 (pin 1) and its ground to GND (pin 3), and open it at 115200 baud:

```
*** BLOOD on ticktrace ***
blink 00
blink 01
```

| Example | What it shows |
|---|---|
| `blink` | The LED, delays and serial output |
| `heap` | A growing list, with a checksum of its contents on each line |
| `crash` | What happens when a check fails |

## When it crashes

Blood checks array bounds, overflow and more while your program runs. When a check fails, the board says which check and
which function, then blinks its LED slowly:

```
*** BLOOD TRAP bounds check in crash.read_past_end (expr 6)
```

A hardware fault, such as reading an address that doesn't exist, prints `*** CPU FAULT` with the processor's registers. A
program that runs out of stack prints `*** STACK OVERFLOW` instead of overwriting the heap.

## Without a heap

Growing lists and building text use the heap. To make sure a program never does, build it with `--no-heap`:

```
$ bin/ticktrace build examples/heap --board pico2 --no-heap
ticktrace: the program uses the heap, in heap.list_sum
```

Whether a program passes depends on the finished firmware, so heap code that the optimiser removes doesn't count. If it
fails, the list may include a function whose heap use was removed.

To limit one function instead, put `@budget(max_heap_allocs: 0)` above it. That is checked while the program runs, on
the board and in tests. In a test, output past the first 64 KB counts against the limit too.

## Your own project

Add a folder beside `examples`, here `myapp`, and list it in `workspace.blood`:

```blood
Workspace {
    members: ["ticktrace", "examples/*", "myapp"]
    toolchain: "0.0.28"
}
```

`myapp/package.blood`:

```blood
Package {
    name: "myapp"
    entry: "myapp.main"
    caps: []
    deps: [Dep { name: "ticktrace", caps: [], allow_ffi: true }]
}
```

`allow_ffi: true` lets the `ticktrace` package call its assembly drivers. Blood can't check that code, so it asks you to
say that you trust it. Your own code stays fully checked.

`myapp/main.blood`:

```blood
namespace myapp

/// One pass of the main loop.
priv fn tick() needs { ticktrace.Board } {
    ticktrace.Board.led_toggle()
    ticktrace.Board.write(b"hello\r\n")
    ticktrace.Board.delay_ms(500)
}

pub fn main() {
    provide { ticktrace.Chip, ticktrace.Board.Device } {
        ticktrace.start()
        while true { tick() }
    }
}

test "a tick says hello" {
    provide { ticktrace.Board.Fake } {
        tick()
        assert ticktrace.Board.FakeRecord.output() == b"hello\r\n"
        assert ticktrace.Board.FakeRecord.led_on()
        assert ticktrace.Board.FakeRecord.waited_ms() == 500
    }
}
```

Test it on your PC, with no board, then build it:

```sh
blood test myapp/
bin/ticktrace build myapp --board pico2
```

To print a number, turn text into bytes first: `ticktrace.Board.write(std.bytes.of_str("n = $n\r\n").view_of())`.

`Board.Fake` stands in for the board: it records the LED, the output and the time waited. `blood show ticktrace.Board`
lists everything a program can do with the real one.

## Limits

- Only Blood 0.0.28 works. The build reads the compiler's output, which changes between versions.
- The build command runs on x86-64 Linux only.
- The drivers cover one LED, serial output, delays and the clock speed. There is no input, PWM, I2C, SPI or Wi-Fi yet.
- Text goes out through the serial pins, not over the USB cable.
- `f32` numbers work, but `f64` numbers don't yet. That includes functions that use `f64` inside, such as `sin`. The build
  says so if your program needs them.
- There are no interrupts, and only one of the two cores is used.
- Your program can use 2 MB of flash. The top 64 KB of the 512 KB of RAM is kept for the stack.

## Planned boards

None of these work yet. In order: Arduino UNO Q (STM32U585), RP2040, STM32G4, Teensy 4.0, STM32H7, ESP32.

## Licence

MIT; see [LICENSE](LICENSE). Code from other projects is listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
