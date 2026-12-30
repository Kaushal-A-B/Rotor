"""Host-link driver for Rotor, for the Tiny Tapeout demo board's RP2040 (MicroPython) and for the testbench (CPython).

The driver is written as generators that yield pin operations instead of touching pins, so that the very same code runs

  * on the board: `Board(tt)` executes the operations on the demo board's pins;
  * in simulation: test/test_loader.py executes them on the RTL, one operation per clock edge.

Operations a generator yields:
    ("pins", csn, sck, mosi)   set the three host-link pins
    ("wait", n)                wait n system clocks (the board converts them to microseconds at its clock, simulation counts clock cycles)
    ("miso",)                  read the host link's MISO; the value is sent back into the generator

The frame format is docs/info.md "Host link": 32 bits, MSB first, SPI mode 0, `cmd[31:24] addr[23:16] wdata[15:0]`, the command runs when CS_N
rises after exactly 32 clocks, and the first 16 bits shifted out on MISO in a frame are the result of the previous read command.
SCK must be slower than the system clock divided by 10.

On the board this has NOT been run (no board here); in simulation it loads and starts programs on the RTL (test/test_loader.py).
"""

WRI, RUN, PCRST, PINOWN, MBXW, MBXR, STAT, RDREG, RDPC, CLRLATE, SETPC, RAMW, RAMR = (
    0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E)

HALF = 6                          # system clocks per half period of SCK (the chip needs at least 5)
CSN, SCK, MOSI = 7, 5, 6          # bit numbers in ui_in
MISO = 7                          # bit number in uo_out


def frame(cmd, addr=0, wdata=0, half=HALF):
    """One 32-bit host frame. Returns the 32 bits that came back on MISO."""
    word = ((cmd & 0xFF) << 24) | ((addr & 0xFF) << 16) | (wdata & 0xFFFF)
    rx = 0
    yield ("pins", 0, 0, 0)
    yield ("wait", half)
    for i in range(32):
        bit = (word >> (31 - i)) & 1
        yield ("pins", 0, 0, bit)
        yield ("wait", half)
        m = yield ("miso",)
        rx = (rx << 1) | (m & 1)
        yield ("pins", 0, 1, bit)
        yield ("wait", half)
    yield ("pins", 0, 0, 0)
    yield ("wait", half)
    yield ("pins", 1, 0, 0)          # CS_N rises: the command runs
    yield ("wait", 4 * half)
    return rx


def read(cmd, addr=0, half=HALF):
    """A read command: its result comes back in the next frame."""
    yield from frame(cmd, addr, 0, half)
    rx = yield from frame(0, 0, 0, half)
    return rx >> 16


def load(words, base=0, half=HALF):
    """Write program words into program memory (WRI)."""
    for i, w in enumerate(words):
        yield from frame(WRI, base + i, w, half)


def own_pins(owners, half=HALF):
    """owners: {pin: thread}; pins that are not listed stay with thread 0."""
    lo = hi = 0
    for pin, t in owners.items():
        if pin < 8:
            lo |= t << (2 * pin)
        else:
            hi |= t << (2 * (pin - 8))
    yield from frame(PINOWN, 0, lo, half)
    yield from frame(PINOWN, 1, hi, half)


def start(thread_pcs, half=HALF):
    """thread_pcs: {thread: first address}. Sets the program counters and runs those threads."""
    mask = 0
    yield from frame(RUN, 0, 0, half)
    for t, pc in thread_pcs.items():
        yield from frame(SETPC, t, pc, half)
        mask |= 1 << t
    yield from frame(RUN, 0, mask, half)


def stat(half=HALF):
    return (yield from read(STAT, 0, half))


def send(thread, value, half=HALF):
    yield from frame(MBXW, thread, value, half)


def receive(thread, tries=200, half=HALF):
    """Wait for a word in the thread's mailbox output and return it, or None."""
    for _ in range(tries):
        s = yield from stat(half)
        if s & (0x1000 << thread):
            return (yield from read(MBXR, thread, half))
    return None


def parse_hex(text):
    """The assembler's output (tools/pwasm.py -o prog.hex): one 16-bit word as four hex digits per line."""
    return [int(l, 16) for l in text.split() if l]


# ------------------------------------------------------------------------------------------- the demo board
class Board:
    """Runs the generators above on a Tiny Tapeout demo board (MicroPython, `ttboard` SDK).

    The calls to the SDK follow its documentation (DemoBoard.get(), tt.shuttle.<project>.enable(), tt.ui_in, tt.uo_out,
    tt.clock_project_PWM, tt.reset_project, RPMode.ASIC_RP_CONTROL); they have not been run on a board, so check them
    against the firmware version on yours.

        from ttboard.demoboard import DemoBoard
        from ttboard.mode import RPMode
        import rotor_host as rh
        tt = DemoBoard.get()
        tt.mode = RPMode.ASIC_RP_CONTROL
        tt.shuttle.tt_um_protocol_emulator.enable()          # the name of the project in the shuttle
        board = rh.Board(tt, clock_hz=1_000_000)
        board.reset()
        board.run(rh.load(rh.parse_hex(open("uart_tx.hex").read())))
    """

    def __init__(self, tt, clock_hz=1000000, other_inputs=0):
        self.tt = tt
        self.other = other_inputs & 0x1F            # P0..P4 (ui_in[4:0]); the host-link pins are ui_in[7:5]
        self.clock_hz = clock_hz
        tt.clock_project_PWM(clock_hz)

    def set_clock(self, clock_hz):
        """Change the project clock (the waits of later operations are scaled to it)."""
        self.clock_hz = clock_hz
        self.tt.clock_project_PWM(clock_hz)

    def reset(self):
        self.tt.reset_project(True)
        self._pins(1, 0, 0)
        self.tt.reset_project(False)

    def set_inputs(self, value):
        """Levels of the protocol input pins P0..P4 while the host link is idle."""
        self.other = value & 0x1F
        self._pins(1, 0, 0)

    def _pins(self, csn, sck, mosi):
        self.tt.ui_in.value = self.other | (sck << SCK) | (mosi << MOSI) | (csn << CSN)

    def run(self, gen):
        """Execute a generator of this module; returns its value."""
        import time
        value = None
        try:
            op = next(gen)
            while True:
                if op[0] == "pins":
                    self._pins(op[1], op[2], op[3])
                    reply = None
                elif op[0] == "wait":
                    time.sleep_us(max(1, op[1] * 1000000 // self.clock_hz))
                    reply = None
                else:
                    reply = (int(self.tt.uo_out.value) >> MISO) & 1
                op = gen.send(reply)
        except StopIteration as e:
            value = e.value
        return value


def run_python(gen, miso=lambda: 0):
    """Execute a generator without any hardware (CPython): returns (result, list of pin operations). `miso` supplies MISO."""
    ops = []
    reply = None
    try:
        op = next(gen)
        while True:
            ops.append(op)
            reply = miso() if op[0] == "miso" else None
            op = gen.send(reply)
    except StopIteration as e:
        return e.value, ops
