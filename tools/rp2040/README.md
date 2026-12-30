# Loading Rotor from the demo board's RP2040

The chip has no program of its own: its program memory is latches, so **a host has to load it after every power-up**. This is the host side for the Tiny Tapeout demo
board, whose RP2040 runs MicroPython. It is `rotor_host.py` (one file, no dependencies) and `load_and_run.py` (an example that uses it).

**What has been run and what has not.** The driver was run on the RTL: `test/test_loader.py` executes its generators on the chip's pins in simulation (it loads an assembled
program with `WRI` frames, assigns a pin with `PINOWN`, starts the thread, sends a word through the mailbox and reads the answer back, and checks `RAMW`/`RAMR` frames
against the test bench's own). The part that touches the board, class `Board` (the calls `tt.ui_in.value`, `tt.uo_out`, `tt.clock_project_PWM`, `tt.reset_project`, and the
mode `RPMode.ASIC_RP_CONTROL`, as the Tiny Tapeout SDK documents them), **has not been run on a board**: there is no board here. If your firmware version names something
differently, `Board` is the only place to change.

## Use

```
tools/pwasm.py programs/uart_tx.pws -D STEP_LO=... -D STEP_HI=... -o uart_tx.hex     # on your computer
```

Copy `rotor_host.py`, `load_and_run.py` and the `.hex` file to the board (Thonny, `mpremote cp`), then on the board:

```python
import load_and_run          # resets the chip, loads uart_tx.hex, gives pin P0 to thread 0, starts it
```

`rotor_host.py` has the commands of [docs/info.md](../../docs/info.md#host-link) as functions: `load(words)`, `own_pins({pin: thread})`, `start({thread: first_address})`,
`send(thread, word)`, `receive(thread)`, `stat()`, `read(cmd, addr)`, `frame(cmd, addr, wdata)`.

## Speed

SCK has to be slower than the chip's clock divided by ten. The driver counts its waits in system clocks (6 clocks per half period of SCK) and `Board` turns them into
microseconds from `clock_hz`, so with a 1 MHz project clock SCK is at most 83 kHz; MicroPython's own overhead makes it slower, which is allowed. A 160-word program is
160 frames of 32 bits. The example loads at 1 MHz and then calls `board.set_clock(...)` with the clock the program's `STEP` was computed for (`STEP = floor(2^24 / ticks_per_bit)`) before it starts the thread.
