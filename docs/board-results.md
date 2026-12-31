# Board results

Release 0.1, checked on 2026-12-30.

- **Board:** Raspberry Pi Pico 2 (RP2350), serial on UART0 at 115200 baud
- **Source:** commit `9baf581`
- **Chip library:** `chips/rp2350/libticktrace.a`, sha256 `1b324dcf25f110489d9a5dfb0af130ee934cf7473c19a58ea003d72d1ad5f5f5`

Serial output was read by a script. The LED was watched by a person.

| Image | What it checks | Serial output | LED |
|---|---|---|---|
| `blink` | LED, serial, delays | 37 lines in 40 s, none wrong | not recorded |
| `crash` | A failed Blood check is named | two ticks, then `*** BLOOD TRAP bounds check in crash.read_past_end (expr 6)` | slow blink |
| `fault` (test only) | A read of `0x60000000` is reported | `*** CPU FAULT pc 0x10000684 lr 0x10000473 cfsr 0x00008200 bfar 0x60000000` | slow blink |
| `numbers` (test only) | `f32`, 64-bit arithmetic, printing, returning from `main` | as expected, below | not checked |
| `deep` (test only) | Running out of stack is caught | `*** STACK OVERFLOW pc 0x00000000 lr 0x00000000 cfsr 0x00100000` | slow blink |
| `heap` | An hour of allocating and freeing | 3272 lines in one hour, none wrong, no restarts | two short flashes, then a pause |

`deep` reports zero for `pc` and `lr` because the full stack leaves the chip no room to save them.

`numbers` printed:

```
0 x 1.5 root 1.2247449 big 1 neg -9000000000 -1285714285 -5
1 x 2.25 root 1.5 big 1000003 neg -9000000001 -1285714285 -6
2 x 3.375 root 1.8371173 big 1000006000009 neg -9000000002 -1285714286 0
main returns
```

## Release 0.1.1

Checked on 2026-12-30 on the same board, because the start-up code changed. Chip library sha256
`e3d7d4a4a8102e0ec0eb1e9b9936b6546cf606c848cab8fce435d97f75a31878`.

| Image | What it checks | Serial output | LED |
|---|---|---|---|
| `budget` (test only) | A heap limit is enforced, and lifted afterwards | `00 limited, empty`, `c8 unlimited`, then `*** BLOOD TRAP heap budget in app.list_len` | slow blink |
| `crash` | As before | two ticks, then `*** BLOOD TRAP bounds check in crash.read_past_end (expr 6)` | slow blink |
| `heap` | As before, for one minute | 55 lines, none wrong | two short flashes, then a pause |
