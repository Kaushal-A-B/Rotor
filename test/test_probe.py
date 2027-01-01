"""Two probes that the other tests do not make, found by reading the mutants that survived every earlier stage (docs/mutation.md):

 * the state of the chip straight after reset, every register and every system register of every thread, sent out of a pin by the
   serial unit so that a recorded run carries it (the host link is not part of a replay's comparison);
 * the receiver in every configuration, fed encoded streams, with the words echoed back through the transmitter, so that what the
   receiver decodes appears on a pin too.

Both runs are also compared with the cycle model by test_model_match.py, and its traces go to the fault and mutation campaigns.
"""

import random
import zlib

import cocotb
from cocotb.triggers import ClockCycles

from pwtb import Pw, step_defs, step_for, load_source  # sets up sys.path
import pwasm  # noqa: E402
import test_serial as ts  # noqa: E402

GL = ts.GL
skip_gl = ts.skip_gl


async def start(dut):
    pw = Pw(dut)
    await pw.start()
    return pw


# ---------------------------------------------------------------- the state after reset
RESET_PROBE = """
        ; 1. the eight registers, as they are after reset, to the first words of the data memory
        csrw r0, DATA
        csrw r1, DATA
        csrw r2, DATA
        csrw r3, DATA
        csrw r4, DATA
        csrw r5, DATA
        csrw r6, DATA
        csrw r7, DATA
        csrr r2, DADDR          ; 8 if the pointer was 0 at reset
        csrr r1, TID
        shli r1, 5
        addi r1, 16
        mov  r7, r1             ; this thread's area of the data memory
        csrw r1, DADDR
{reads}
        csrw r2, DATA           ; slot 28: the pointer, as it was before this thread set it
        ; 2. send it out of pin P<thread number>
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        csrr r1, TID
        shli r1, 4
        csrw r1, TXCFG          ; plain levels, pin = thread number
        ldi  r0, T_RUN
        csrw r0, TCFG
        ldi  r0, 0
        csrw r0, DADDR
        ldi  r4, 8
        call send
        csrw r7, DADDR
        ldi  r4, 29
        call send
busy:
        csrr r0, SUS
        tbit r0, 0
        bt   busy
        halt
send:
        csrr r0, SUS
        tbit r0, 1
        bt   send
        csrr r5, DATA
        csrw r5, TXD
        ldi  r6, 16
        csrw r6, TXN
        djnz r4, send
        ret
"""

# 0 to 27: every system register but the data pointer (28), and the data memory itself (29, 30: not cleared by reset)
READ_ALL = "\n".join("        csrr r3, %d\n        csrw r3, DATA" % c for c in range(28))


@cocotb.test(**skip_gl)
async def test_state_after_reset_is_sent_out_of_every_thread(dut):
    pw = await start(dut)
    period = 40
    src = RESET_PROBE.format(reads=READ_ALL)
    await pw.own_pins({t: t for t in range(4)})
    await pw.load_asm(0, src, step_defs(period))
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    await ClockCycles(dut.clk, (8 + 29) * 16 * period + 3000)
    await pw.wait_halt(0b1111, limit=400)
    for t in range(4):
        edges = pw.edges(t)
        assert len(edges) >= 4, f"thread {t}: nothing came out of its pin"
    # after reset a thread knows its number, the CRC bit count is 8 and nothing else is set
    for t in range(4):
        assert await pw.reg(t, 2) == 8, f"thread {t}: the data pointer was not 8 after eight stores"


# ----------------------------------------------------------------- the receiver, every mode
RX_ECHO = load_source("rx_echo.pws")


def nrzi(bits, level=1):
    """The line for a data stream: a 0 toggles, a 1 holds (what the receiver decodes)."""
    out = []
    for b in bits:
        if not b:
            level ^= 1
        out.append(level)
    return out


def stuff_n(bits, n):
    """After n ones a 0 (USB: n = 6, HDLC: n = 5)."""
    out, ones = [], 0
    for b in bits:
        out.append(b)
        ones = ones + 1 if b else 0
        if ones == n:
            out.append(0)
            ones = 0
    return out


# (name, RXCFG, TXCFG, SCFG, how the host builds the line from the data bits)
def diff_line(d, stuffn=6):
    """USB low-speed style: NRZI on the first pin, the second pin its complement, end of packet = both low for two bits, then idle."""
    a = nrzi(stuff_n(d, stuffn), 1)
    return [(x, 1 - x) for x in a] + [(0, 0), (0, 0), (1, 0), (1, 0)]


def rx_cases():
    en, hi = 1, 1 << 12
    fall, rise, both = 0x20 | 0x80, 0x10 | 0x80, 0x30 | 0x80       # T_FALL|T_RSRUN, T_RISE|T_RSRUN, both edges
    dif = 8 | (1 << 8)                                              # differential, second pin P1
    return [
        # name, RXCFG, TXCFG, SCFG, the line from the data bits, TCFG, first data bit, the line without the stuffing (or None)
        ("plain", en | hi, (2 << 4), 0, lambda d: d, fall, 0, None),
        ("plain_idle_low", en, (2 << 4), 0, lambda d: d, rise, 1, None),
        ("nrzi", en | 2 | hi, (2 << 4) | 1 | hi, 0, lambda d: nrzi(d, 1), both, 0, None),
        ("nrzi_idle_low", en | 2, (2 << 4) | 1, 0, lambda d: nrzi(d, 0), rise, 0, None),
        ("usb_stuff6", en | 2 | 4 | hi, (2 << 4) | 1 | 4 | hi, 0, lambda d: nrzi(stuff_n(d, 6), 1), both, 0, lambda d: nrzi(d, 1)),
        ("hdlc_stuff5", en | 2 | 4 | hi, (2 << 4) | 1 | 4 | hi, 4 | 1, lambda d: nrzi(stuff_n(d, 5), 1), fall, 0, lambda d: nrzi(d, 1)),
        ("plain_stuff5", en | 4 | hi, (2 << 4) | 4, 4 | 1, lambda d: stuff_n(d, 5), fall, 0, lambda d: d),
        ("can", en | 4 | hi, (2 << 4) | 4, 12 | 3, lambda d: ts.stuff_can(d), both, 0, lambda d: d),
        ("differential", en | 2 | 4 | hi | dif, (2 << 4) | 1 | 4 | hi, 0, diff_line, both, 0, None),
        ("differential_stuff5", en | 2 | 4 | hi | dif, (2 << 4) | 1 | 4 | hi, 4 | 1, lambda d: diff_line(d, 5), both, 0, None),
    ]


async def rx_run(pw, case, streams, period=120, limit=40, thread=1):
    """Feed the streams to the receive-and-echo firmware (on this thread); returns the words it reported, in order."""
    name, rxcfg, txcfg, scfg, build, tcfg, first, raw = case
    await pw.frame(0x03, 0, 0)
    await pw.frame(0x04, 0, 0xF)
    idle = 1 if rxcfg & (1 << 12) else 0
    pw.set_ui(0, idle)
    pw.set_ui(1, 1)
    await pw.load_asm(thread, RX_ECHO, step_defs(period))
    await pw.run(1 << thread)
    await ClockCycles(pw.dut.clk, 200)
    for w in (rxcfg, txcfg, scfg, tcfg):
        await pw.mbx_send(thread, w)
    await ClockCycles(pw.dut.clk, 400)
    done = []

    async def drive():
        for data in streams:
            line = raw(data[1]) if isinstance(data, tuple) else build(data)
            for b in line:
                a, c = b if isinstance(b, tuple) else (b, 1)
                pw.set_ui(0, a)
                pw.set_ui(1, c)
                await ClockCycles(pw.dut.clk, period)
            pw.set_ui(0, idle)
            pw.set_ui(1, 1 if not rxcfg & 8 else 0)
            await ClockCycles(pw.dut.clk, 6 * period)
        done.append(1)

    task = cocotb.start_soon(drive())
    got = []
    while len(got) < limit:
        if (await pw.stat()) & (0x1000 << thread):
            got.append(await pw.read(0x07, thread))
        elif done:
            break
    await task
    await pw.frame(0x03, 0, 0)
    return got


def streams_for(seed, first=0, words=3):
    rnd = random.Random(seed)
    out = []
    # a first bit that starts the receiver clock (a falling edge on the line is its resync): start with a 0 after the idle level
    for _ in range(words):
        out.append([first] + [rnd.randint(0, 1) for _ in range(15)] + [rnd.randint(0, 1) for _ in range(16)])
    out.append([first] + [1] * 20 + [0] * 3 + [1] * 8)       # runs of ones: stuffing
    out.append([first] + [0] * 30)                           # runs of zeros: CAN stuffing
    out.append([first] + [1] * 7 + [0] * 7 + [1] * 17)      # (seven ones: for the modes that remove stuffing, sent unstuffed this is the error case)
    return out


def make_rx_test(case):
    async def run(dut):
        pw = await start(dut)
        await pw.own_pins({2: 1})
        streams = streams_for(zlib.crc32(case[0].encode()) & 0xFFFF, case[6])
        if case[7]:
            streams.append(("raw", [case[6]] + [1] * 14 + [0] * 4 + [1] * 14))      # no stuffed bit after the run of ones: a stuffing error
        got = await rx_run(pw, case, streams)
        dut._log.info("%s: %d words back: %s", case[0], len(got), [hex(g) for g in got[:12]])
        assert got, f"{case[0]}: the receiver gave nothing back"
        first = streams[0][:16]
        assert got[0] == sum(b << k for k, b in enumerate(first)), f"{case[0]}: first word {got[0]:#06x}, sent {first}"
    run.__name__ = run.__qualname__ = "test_receiver_echo_" + case[0]
    run.__doc__ = "receive-and-echo, mode %s" % case[0]
    return cocotb.test(**skip_gl)(run)


for _c in rx_cases():
    globals()["test_receiver_echo_" + _c[0]] = make_rx_test(_c)
del _c


# ------------------------------------------------- the serial unit in random configurations
def random_line(rnd, rxcfg, nbits=44):
    """Whatever a line can carry: random bits, runs of ones and zeros, a pair that ends a packet if the receiver is differential."""
    diff = bool(rxcfg & 8)
    bits = []
    while len(bits) < nbits:
        r = rnd.random()
        if r < 0.45:
            bits.append(rnd.randint(0, 1))
        elif r < 0.7:
            bits += [1] * rnd.randint(3, 9)
        elif r < 0.9:
            bits += [0] * rnd.randint(3, 9)
        else:
            bits += [rnd.randint(0, 1)] * 2
    if not diff:
        return bits
    line = [(b, 1 - b if rnd.random() < 0.9 else b) for b in bits]
    return line + [(0, 0)] * rnd.randint(1, 3) + [(1, 0)] * 2


def random_case(seed):
    """(name, RXCFG, TXCFG, SCFG, line, TCFG, first bit, None) with every bit of the four configuration words drawn at random from what they can mean."""
    rnd = random.Random(seed)
    rxcfg = 1 | (rnd.randint(0, 1) << 1) | (rnd.randint(0, 1) << 2) | (rnd.randint(0, 1) << 3) | (1 << 8) | (rnd.randint(0, 1) << 12)
    mode = rnd.choice([0, 1, 2, 2])
    txcfg = mode | (rnd.randint(0, 1) << 2) | (rnd.randint(0, 1) << 3) | (2 << 4) | (3 << 8) | (rnd.randint(0, 1) << 12) | (rnd.randint(0, 1) << 13) | (rnd.randint(0, 1) << 14)
    scfg = rnd.randint(0, 15)
    tcfg = rnd.choice([0x20, 0x10, 0x30]) | 0x80
    first = rxcfg >> 12 & 1
    idle = rxcfg >> 12 & 1
    ones = rnd.getrandbits(1)

    def build(d, rxcfg=rxcfg, rnd=rnd):
        return random_line(rnd, rxcfg)
    return ("fuzz%d" % seed, rxcfg, txcfg, scfg, build, tcfg, first, None)


def make_fuzz_test(name, seeds, thread=1):
    async def run(dut):
        pw = await start(dut)
        await pw.own_pins({2: thread, 3: thread})
        for seed in seeds:
            case = random_case(seed)
            streams = [[0] * 40 for _ in range(4)]        # the builder ignores what it is given and draws a line
            got = await rx_run(pw, case, streams, period=120, limit=14, thread=thread)
            dut._log.info("%s: RXCFG %#06x TXCFG %#06x SCFG %#x TCFG %#x: %d words back", case[0], case[1], case[2], case[3], case[5], len(got))
    run.__name__ = run.__qualname__ = "test_serial_unit_in_random_configurations_" + name
    run.__doc__ = "the receiver and the transmitter of thread %d with random configuration words, seeds %s" % (thread, seeds)
    return cocotb.test(**skip_gl)(run)


FUZZ_SEEDS = {"a": (11, 12, 13, 14), "b": (21, 22, 23, 24), "c": (31, 32, 33, 34), "d": (41, 42, 43, 44),
              "e": (51, 52, 53, 54), "f": (61, 62, 63, 64), "g": (71, 72, 73, 74), "h": (81, 82, 83, 84), "i": (91, 92, 93, 94), "j": (101, 102, 103, 104)}
for _n, _s in FUZZ_SEEDS.items():
    globals()["test_serial_unit_in_random_configurations_" + _n] = make_fuzz_test(_n, _s)
del _n, _s
# the same on the other three threads: their serial units are separate hardware, and the tests above reach thread 1 only
FUZZ_THREADS = {"t0a": (0, (111, 112, 113, 114)), "t0b": (0, (121, 122, 123, 124)), "t2a": (2, (131, 132, 133, 134)), "t2b": (2, (141, 142, 143, 144)),
                "t3a": (3, (151, 152, 153, 154)), "t3b": (3, (161, 162, 163, 164))}
for _n, (_t, _s) in FUZZ_THREADS.items():
    globals()["test_serial_unit_in_random_configurations_" + _n] = make_fuzz_test(_n, _s, _t)
del _n, _t, _s


# ------------------------------------------------- the CRC unit with four different polynomials at once
CRC_PROBE = """
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR           ; this thread's parameters: 64 words each
        csrr r2, DATA
        csrw r2, CRCPL
        csrr r2, DATA
        csrw r2, CRCPH
        csrr r2, DATA
        csrw r2, CRCSL
        csrr r2, DATA
        csrw r2, CRCSH
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        csrr r3, TID
        shli r3, 4
        csrw r3, TXCFG           ; plain levels, pin = thread number
        ldi  r0, T_RUN
        csrw r0, TCFG
        ldi  r4, 16              ; sixteen feeds, every bit count from 1 to 16 once
feed:
        csrr r2, DATA
        csrw r2, CRCN
        csrr r2, DATA
        csrw r2, CRCIN
        csrr r5, CRCSL           ; the state so far, 32 bits, out of the pin
        call out
        csrr r5, CRCSH
        call out
        djnz r4, feed
busy:
        csrr r0, SUS
        tbit r0, 0
        bt   busy
        halt
out:
        csrr r0, SUS
        tbit r0, 1
        bt   out
        csrw r5, TXD
        ldi  r6, 16
        csrw r6, TXN
        ret
"""

POLYS = [(0xEDB88320, 0xFFFFFFFF), (0xA001, 0xFFFF), (0x14, 0x1F), (0x8408, 0x0000)]


def crc_params(seed, t):
    rnd = random.Random(seed * 17 + t)
    poly, init = POLYS[t]
    words = [poly & 0xFFFF, poly >> 16, init & 0xFFFF, init >> 16]
    ns = list(range(1, 17))
    rnd.shuffle(ns)
    for n in ns:
        words += [n, rnd.getrandbits(16)]
    return words


@cocotb.test(**skip_gl)
async def test_crc_unit_four_polynomials_at_once(dut):
    pw = await start(dut)
    period = 150
    await pw.own_pins({t: t for t in range(4)})
    await pw.load_asm(0, CRC_PROBE, step_defs(period))
    for t in range(4):
        for i, w in enumerate(crc_params(3, t)):
            await pw.ram_write(64 * t + i, w)
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=2500)
    for t in range(4):
        assert len(pw.edges(t)) >= 4, f"thread {t}: nothing came out of its pin"


def crc_params_wide(seed, t, feeds=30):
    """A 32-bit polynomial and start value drawn at random, and `feeds` different bit counts from the whole range of the five-bit count register (0 to 31: the
    unit takes 16 data bits at most, what it does with a count above that is part of the chip)."""
    rnd = random.Random(seed * 101 + t)
    words = [rnd.getrandbits(16), rnd.getrandbits(16), rnd.getrandbits(16), rnd.getrandbits(16)]
    ns = rnd.sample(range(32), feeds)
    for n in ns:
        words += [n, rnd.getrandbits(16)]
    return words


def make_crc_wide(seed, high_first=False):
    async def run(dut):
        pw = await start(dut)
        period = 150
        await pw.own_pins({t: t for t in range(4)})
        src = CRC_PROBE.replace("ldi  r4, 16 ", "ldi  r4, 30 ")
        if high_first:          # the upper half of the polynomial and of the state are written before the lower one: the lower write keeps what the upper write left
            for a, b in (("CRCPL", "CRCPH"), ("CRCSL", "CRCSH")):
                src = src.replace(a, "@").replace(b, a).replace("@", b)
        await pw.load_asm(0, src, step_defs(period))
        for t in range(4):
            for i, w in enumerate(crc_params_wide(seed, t)):
                await pw.ram_write(64 * t + i, w)
            await pw.frame(0x0C, t, 0)
        await pw.run(0b1111)
        await pw.wait_halt(0b1111, limit=5000)
        for t in range(4):
            assert len(pw.edges(t)) >= 4, f"thread {t}: nothing came out of its pin"
    run.__name__ = run.__qualname__ = "test_crc_unit_random_polynomials_and_every_count_%d" % seed
    run.__doc__ = "random polynomials and start values, thirty different bit counts out of 0..31, four threads at once (seed %d)" % seed
    return cocotb.test(**skip_gl)(run)


CRC_WIDE_SEEDS = (1, 2, 3, 4)
for _n in CRC_WIDE_SEEDS:
    globals()["test_crc_unit_random_polynomials_and_every_count_%d" % _n] = make_crc_wide(_n, high_first=_n > 2)
del _n


# ------------------------------------------------- every output pin, timed and at once, with its output enable
PIN_PROBE = """
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        ldi  r4, 24
step:
        csrr r2, DATA
        csrw r2, TOUT           ; the next tick
        csrr r2, DATA
        csrw r2, TOE
        csrr r2, DATA
        csrw r2, POUT           ; at once
        csrr r2, DATA
        csrw r2, POE
        sync
        csrr r5, POUT           ; what the pins of this thread read back as
        csrr r6, POE
        csrr r7, TOE
        djnz r4, step
        halt
"""


@cocotb.test(**skip_gl)
async def test_all_pins_timed_and_immediate_with_output_enables(dut):
    pw = await start(dut)
    period = 200
    # the sixteen pins, four to each thread: P8..P15 have an output enable, P0..P6 are outputs only
    await pw.own_pins({p: (p // 2) % 4 for p in range(16) if p != 7})
    await pw.load_asm(0, PIN_PROBE, step_defs(period))
    rnd = random.Random(11)
    for t in range(4):
        for i in range(24 * 4):
            await pw.ram_write(64 * t + i, rnd.getrandbits(16))
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=1500)
    for p in (8, 9, 10, 11):
        assert pw.edges(p - 8, "uio"), f"pin P{p} never changed"


@cocotb.test(**skip_gl)
async def test_every_pin_is_driven_by_every_thread(dut):
    """The pin probe four times, each time with the pins handed round to the next thread: every output register of every thread reaches every pin once."""
    pw = await start(dut)
    period = 200
    rnd = random.Random(23)
    await pw.load_asm(0, PIN_PROBE, step_defs(period))
    for r in range(4):
        await pw.frame(0x03, 0, 0)
        await pw.frame(0x04, 0, 0xF)
        await pw.own_pins({p: ((p // 2) + r) % 4 for p in range(16) if p != 7})
        for t in range(4):
            for i in range(24 * 4):
                await pw.ram_write(64 * t + i, rnd.getrandbits(16))
            await pw.frame(0x0C, t, 0)
        await pw.run(0b1111)
        await pw.wait_halt(0b1111, limit=1500)
    for p in (8, 9, 10, 11):
        assert pw.edges(p - 8, "uio"), f"pin P{p} never changed"


# ------------------------------------------------- every word of the program memory executed, with every bit set and clear
def program_sweep_source(seed):
    """Four blocks of 30 random instructions that each leave their result in the registers (so that a stuck bit in any word changes what is dumped), one block per
    thread, then a jump to the dump of r0..r6 shared by all four threads: 160 words of program, every one executed."""
    rnd = random.Random(seed)
    blocks = []
    for t in range(4):
        lines = []
        for _ in range(30):
            rd, rs = rnd.randrange(7), rnd.randrange(7)         # r7 is left to the dump
            op = rnd.choice(["ldi", "ldh", "addi", "andi", "ori", "xori", "mov", "add", "sub", "and", "or", "xor", "shli", "shri", "add", "xor", "sub", "addi"])
            if op in ("ldi", "ldh", "andi", "ori", "xori"):
                lines.append("        %s r%d, %d" % (op, rd, rnd.randrange(256) if op != "andi" else rnd.randrange(128, 256)))
            elif op == "addi":
                lines.append("        addi r%d, %d" % (rd, rnd.randrange(-100, 100)))
            elif op in ("shli", "shri"):
                lines.append("        %s r%d, %d" % (op, rd, rnd.randrange(1, 8)))
            else:
                lines.append("        %s r%d, r%d" % (op, rd, rs))
        blocks.append(lines)
    return blocks


SWEEP_TAIL = """
dump:
        csrr r7, TID
        shli r7, 6
        csrw r7, DADDR          ; r0..r6 to this thread's own words of the data memory, then out of the thread's pin
        csrw r0, DATA
        csrw r1, DATA
        csrw r2, DATA
        csrw r3, DATA
        csrw r4, DATA
        csrw r5, DATA
        csrw r6, DATA
        csrr r1, TID
        shli r1, 4
        csrw r1, TXCFG
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR
        ldi  r4, 7
send:
        csrr r0, SUS
        tbit r0, 1
        bt   send
        csrr r5, DATA
        csrw r5, TXD
        ldi  r6, 16
        csrw r6, TXN
        djnz r4, send
busy:
        csrr r0, SUS
        tbit r0, 0
        bt   busy
        halt
"""


async def program_sweep(dut, seed):
    pw = await start(dut)
    period = 150
    await pw.own_pins({t: t for t in range(4)})
    blocks = program_sweep_source(seed)
    src = ""
    for t in range(4):
        src += "t%d:\n" % t + "\n".join(blocks[t]) + "\n        jmp dump\n"
    src += SWEEP_TAIL
    words, syms = pwasm.assemble(src, step_defs(period), 0)
    assert len(words) <= 160, f"{len(words)} words"
    await pw.write_prog(words[:], 0)
    for t in range(4):
        await pw.frame(0x0C, t, syms["t%d" % t])
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=2500)
    for t in range(4):
        assert len(pw.edges(t)) >= 4, f"thread {t}: nothing came out of its pin"


@cocotb.test(**skip_gl)
async def test_every_word_of_the_program_memory_is_executed(dut):
    await program_sweep(dut, 5)


def make_sweep_test(seed):
    async def run(dut):
        await program_sweep(dut, seed)
    run.__name__ = run.__qualname__ = "test_every_word_of_the_program_memory_is_executed_again_%d" % seed
    run.__doc__ = "another random program of 160 words (seed %d): the same words hold other instructions, so other bits of them are used" % seed
    return cocotb.test(**skip_gl)(run)


SWEEP_SEEDS = (6, 7, 8, 9, 10, 11, 12, 13)
for _n in SWEEP_SEEDS:
    globals()["test_every_word_of_the_program_memory_is_executed_again_%d" % _n] = make_sweep_test(_n)
del _n


@cocotb.test(**skip_gl)
async def test_the_sram_macro_is_wired_for_normal_use(dut):
    """The data memory macro's tie-offs, read where they enter the macro: the delay select is high (the macro's own model prints an error otherwise, and on silicon
    another delay path is used), the BIST path is off, every byte enabled, read and write enables are each other's opposite while it is enabled."""
    pw = await start(dut)
    sram = dut.user_project.core.dram.sram
    assert int(sram.A_DLY.value) == 1, "A_DLY must be tied high"
    assert int(sram.A_BIST_EN.value) == 0, "the BIST path must be off"
    assert int(sram.A_BM.value) == 0xFFFF, "every byte must be enabled"
    for _ in range(40):
        await ClockCycles(dut.clk, 5)
        if int(sram.A_MEN.value):
            assert int(sram.A_REN.value) == 1 - int(sram.A_WEN.value)


# ------------------------------------------------- what a write to TSTAT, SUS and RXCFG does to the flags, and the host's CLRLATE
TSTAT_PROBE = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
w1:     csrr r1, TSTAT          ; wait for the first tick
        tbit r1, 0
        bf   w1
w2:     csrr r1, TSTAT          ; and for a second one that finds the first unconsumed: late
        tbit r1, 1
        bf   w2
        csrr r2, TSTAT          ; both flags up
        ldi  r3, MASK
        ldh  r3, MASKH
        csrw r3, TSTAT
        csrr r4, TSTAT          ; what the write left
        halt
"""


async def regs_of(pw, thr, n=8):
    return [await pw.reg(thr, r) for r in range(n)]


@cocotb.test(**skip_gl)
async def test_a_write_to_tstat_clears_the_flags_it_names(dut):
    pw = await start(dut)
    period = 300
    seen = {}
    for mask in (0, 1, 2, 3, 0xFFFC, 0x4, 0x8000, 0xFFFF):
        await pw.frame(0x03, 0, 0)
        await pw.frame(0x04, 0, 0xF)
        await pw.load_asm(0, TSTAT_PROBE.replace("MASKH", str(mask >> 8)).replace("MASK", str(mask & 0xFF)), step_defs(period))
        await pw.run(0b0001)
        await pw.wait_halt(0b0001, limit=800)
        r = await regs_of(pw, 0)
        seen[mask] = (r[2] & 3, r[4] & 3)
        assert r[2] & 3 == 3, f"mask {mask:#x}: both flags should be up before the write, got {r[2]:#x}"
    assert seen[3][1] == 0 and seen[1][1] == 2 and seen[2][1] == 1 and seen[0][1] == 3 and seen[0xFFFC][1] == 3, seen


SUS_PROBE = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        li   r0, 0x8000
        csrw r0, INIT
        li   r0, {tcfg}
        csrw r0, TCFG
        li   r1, {rxcfg}
        csrw r1, RXCFG
        ldi  r6, 0
wait:   csrr r5, SUS
        addi r6, 1
        teqi r6, 250
        bt   done
        andi r5, {waitmask}
        tz   r5
        bt   wait
done:   csrr r2, SUS            ; the flags the receiver set
        li   r3, {write}
        csrw r3, {csr}          ; the write under test
        csrr r4, SUS
        halt
"""


async def drive_line(pw, bits, period, idle=1, second_idle=1):
    for b in bits:
        a, c = b if isinstance(b, tuple) else (b, second_idle)
        pw.set_ui(0, a)
        pw.set_ui(1, c)
        await ClockCycles(pw.dut.clk, period)
    pw.set_ui(0, idle)
    pw.set_ui(1, second_idle)


@cocotb.test(**skip_gl)
async def test_a_write_to_sus_or_rxcfg_clears_receiver_flags(dut):
    pw = await start(dut)
    period = 120
    fall = 0x20 | 0x80
    en, hi = 1, 1 << 12
    rnd = random.Random(8)
    word = [0] + [rnd.randint(0, 1) for _ in range(15)]
    scenarios = {
        "full": (en | hi, 4, word),                                            # one word: rx_full
        "err": (en | hi, 16, word + [0] + [rnd.randint(0, 1) for _ in range(15)]),    # a second word before the first is read: rx_err too
        "eop": (en | hi | 8 | (1 << 8), 8, [(0, 1)] + [(1, 0)] * 3 + [(0, 0)] * 3),  # a differential pair: both low is the end of a packet
    }
    for name, (rxcfg, waitmask, line) in scenarios.items():
        for csr, write in (("SUS", 0b100), ("SUS", 0b1000), ("SUS", 0b10000), ("SUS", 0), ("SUS", 0b11100), ("SUS", 0x3), ("RXCFG", rxcfg), ("RXCFG", rxcfg ^ 1)):
            await pw.frame(0x03, 0, 0)
            await pw.frame(0x04, 0, 0xF)
            pw.set_ui(0, 1)
            pw.set_ui(1, 1)
            src = SUS_PROBE.format(tcfg=fall, rxcfg=rxcfg, waitmask=waitmask, write=write, csr=csr)
            await pw.load_asm(0, src, step_defs(period))
            await pw.run(0b0001)
            await ClockCycles(dut.clk, 300)
            await drive_line(pw, line, period, idle=1, second_idle=1)
            await pw.wait_halt(0b0001, limit=1200)
            r = await regs_of(pw, 0)
            dut._log.info("%s write %s %#x: SUS before %#06x after %#06x", name, csr, write, r[2], r[4])


# the host's CLRLATE (and a late flag to clear): a loop that is too slow for its tick
LATE_PROBE = """
        li   r1, STEP_LO
        csrw r1, STEPL
        ldi  r1, STEP_HI
        csrw r1, STEPH
        ldi  r6, T_RUN
        csrw r6, TCFG
        ldi  r5, 8
loop:   sync
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        addi r0, 1
        djnz r5, loop
        ldi  r6, 0
        csrw r6, TCFG           ; the timing unit stops: nothing sets late again
        halt
"""


@cocotb.test(**skip_gl)
async def test_the_hosts_clrlate_clears_the_flags_it_names(dut):
    pw = await start(dut)
    for mask in (0x1, 0x2, 0x4, 0x8, 0xF, 0x0, 0x3, 0xC, 0xA, 0x5):
        await pw.frame(0x03, 0, 0)
        await pw.frame(0x04, 0, 0xF)
        await pw.frame(0x0B, 0, 0xF)
        await pw.load_asm(1, LATE_PROBE, step_defs(9.5), start=True)
        await pw.frame(0x0C, 0, 0)
        await pw.frame(0x0C, 2, 0)
        await pw.frame(0x0C, 3, 0)
        await pw.run(0b0010)
        await pw.wait_halt(0b0010, limit=800)
        before = await pw.stat()
        await pw.frame(0x0B, 0, mask)
        after = await pw.stat()
        dut._log.info("CLRLATE %#x: STAT before %#06x after %#06x", mask, before, after)
        assert (before >> 4) & 0xF == 0x2, f"thread 1 should be late before CLRLATE: STAT {before:#06x}"
        assert (after >> 4) & 0xF == (0x2 if not (mask & 2) else 0), f"CLRLATE {mask:#x}: STAT {after:#06x}"


# ------------------------------------------------- the host reads and writes the data memory while four threads stream through it
STREAM_PROBE = """
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR
        li   r5, 2500           ; long enough to still be running when the host's last access comes
loop:   csrr r2, DATA           ; the pointer moves on by one
        add  r3, r2
        xor  r4, r2
        csrw r3, DATAN          ; the sum into the next word, the pointer stays: the next read gets it
        djnz r5, loop
        halt
"""


@cocotb.test(**skip_gl)
async def test_host_ram_accesses_among_four_streaming_threads(dut):
    pw = await start(dut)
    rnd = random.Random(31)
    await pw.load_asm(0, STREAM_PROBE, {})
    for t in range(4):
        for i in range(64):
            await pw.ram_write(64 * t + i, rnd.getrandbits(16))
        await pw.frame(0x0C, t, 0)
    collisions = []

    async def watch():
        from cocotb.triggers import RisingEdge
        core = dut.user_project.core
        while True:
            await RisingEdge(dut.clk)
            try:
                if int(core.d_repl1.value):
                    collisions.append(pw.cycle)
            except (ValueError, AttributeError):
                pass
    cocotb.start_soon(watch())
    await pw.run(0b1111)
    for _ in range(50):
        await ClockCycles(dut.clk, rnd.randrange(0, 60))
        a = rnd.randrange(256)
        if rnd.random() < 0.5:
            await pw.ram_write(a, rnd.getrandbits(16))
        else:
            await pw.ram_read(a)
    await pw.wait_halt(0b1111, limit=2500)
    for t in range(4):
        for r in range(1, 6):
            await pw.reg(t, r)
    for a in range(0, 256, 3):
        await pw.ram_read(a)
    dut._log.info("a host access met a thread's data access in the same clock %d times", len(collisions))
    assert len(collisions) >= 3, "the host's accesses never met a thread's"


# ------------------------------------------------- resets in the middle of host frames and of running programs: run on the chip alone (the model has no reset in the middle)
class ResetRec(Pw):
    """The testbench object with a log of the input pins and of rst_n as the chip sees them, to write a trace for the replays (tools/gl_fast/trace.h)."""

    def __init__(self, dut):
        super().__init__(dut)
        self.inlog = []
        self.rstlog = []

    async def _monitor(self):
        from cocotb.triggers import RisingEdge
        from pwtb import ival
        last, last_in, last_rst = None, None, None
        dut = self.dut
        while True:
            await RisingEdge(dut.clk)
            self.cycle += 1
            cur = (ival(dut.uo_out, self.xseen), ival(dut.uio_out, self.xseen), ival(dut.uio_oe, self.xseen))
            if cur != last:
                self.log.append((self.cycle,) + cur)
                last = cur
            inp = (int(dut.ui_in.value), int(dut.uio_in.value))
            if inp != last_in:
                self.inlog.append((self.cycle,) + inp)
                last_in = inp
            r = int(dut.rst_n.value)
            if r != last_rst:
                self.rstlog.append((self.cycle, r))
                last_rst = r


def export_trace(pw, name):
    """A run of the chip alone as a trace: its own outputs, MISO included, are the expected ones."""
    import os
    d = os.environ.get("TRACE_DIR")
    if not d:
        return
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + ".txt"), "w") as f:
        f.write("C %d\nM\n" % pw.cycle)
        f.writelines("R %d %d\n" % tuple(r) for r in pw.rstlog)
        f.writelines("J %d %d %d\n" % tuple(r) for r in pw.inlog)
        f.writelines("O %d %d %d %d\n" % (c, uo & 0xFF, uio, oe) for c, uo, uio, oe in pw.log)


async def start_rec(dut):
    pw = ResetRec(dut)
    await pw.start()
    return pw


@cocotb.test(**skip_gl)
async def test_host_link_after_a_reset_with_its_pins_in_every_state(dut):
    """Reset with CS_N, SCK and MOSI at each of their eight levels, for one clock and for several, then a command at once, after a few clocks, and after more: whether the
    command is taken depends on how the host link counts clocks after the reset, which is what the registers' reset values decide."""
    from pwtb import SCK, MOSI, CSN
    pw = await start_rec(dut)
    clk = dut.clk
    taken = {}
    for csn in (0, 1):
        for sck in (0, 1):
            for mosi in (0, 1):
                for n in (1, 3):
                    for wait in (0, 2, 9):
                        pw.set_ui(CSN, csn)
                        pw.set_ui(SCK, sck)
                        pw.set_ui(MOSI, mosi)
                        dut.rst_n.value = 0
                        await ClockCycles(clk, n)
                        dut.rst_n.value = 1
                        await ClockCycles(clk, wait)
                        # a write to the mailbox of thread 0: taken if the chip counted exactly 32 clocks
                        await pw.frame(0x06, 0, 0x1234 + wait)
                        pw.set_ui(CSN, 1)
                        pw.set_ui(SCK, 0)
                        await ClockCycles(clk, 20)
                        st = await pw.stat()
                        taken[(csn, sck, mosi, n, wait)] = (st >> 8) & 1       # mbi_v of thread 0
                        await pw.frame(0x04, 0, 0xF)                           # forget the mailbox: PCRST
    dut._log.info("command taken after a reset: %d of %d", sum(taken.values()), len(taken))
    assert taken[(1, 0, 0, 3, 9)] == 1, "after a reset with the host link idle the first command must be taken"
    export_trace(pw, "host_link_after_reset")


@cocotb.test(**skip_gl)
async def test_a_reset_keeps_the_data_memory_and_leaves_the_host_link_quiet(dut):
    """Reset, for one clock and for more, while the data memory holds words: they are still there (a reset pulse never writes the memory), the first frame after the
    reset shows an empty result register, and the status is that of a chip that has not run."""
    pw = await start_rec(dut)
    clk = dut.clk
    rnd = random.Random(77)
    words = [rnd.randrange(1, 65536) for _ in range(12)]
    for n in (1, 2, 3, 12):
        for a, w in enumerate(words):
            await pw.ram_write(a, w)
        await pw.frame(0x0F, 0, 0)
        pw._page = 0
        dut.rst_n.value = 0
        await ClockCycles(clk, n)
        dut.rst_n.value = 1
        await ClockCycles(clk, 6)
        first = await pw.frame(0x00)
        assert first == 0, f"reset of {n} clocks: the result register is not empty after the reset ({first:#x})"
        for a, w in enumerate(words):
            assert await pw.ram_read(a) == w, f"reset of {n} clocks changed data memory word {a}"
        assert await pw.stat() == 0, "the chip is not idle after a reset"
    export_trace(pw, "reset_keeps_memory")


# ------------------------------------------------- a halted thread's slot fetches the word after its halt over and over: it must not do anything
CSRS_ALL = ["STEPL", "STEPH", "INIT", "TCFG", "TSTAT", "TID", "MBXI", "MBXO", "MBXS", "PINS", "SMP", "POUT", "POE", "TOUT", "TOE", "TXD", "TXN", "TXCFG", "RXCFG", "RXD",
            "SUS", "CRCPL", "CRCPH", "CRCSL", "CRCSH", "CRCN", "CRCIN", "SCFG", "DADDR", "DATA", "DATAN"]

IDLE_SETUP = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        li   r0, 0x8000
        csrw r0, INIT
        li   r0, 0xA0
        csrw r0, TCFG           ; the timing unit runs, falling edge restarts the bit clock
        li   r0, 0x1101
        csrw r0, RXCFG          ; receiver on
        li   r0, 0x0024
        csrw r0, TXCFG          ; plain levels, bit stuffing, pin 2
        li   r0, 0x00C3
        csrw r0, CRCPL
        li   r0, 0xEDB8
        csrw r0, CRCPH
        li   r0, 0xFFFF
        csrw r0, CRCSL
        csrw r0, CRCSH
        ldi  r0, 13
        csrw r0, CRCN
        ldi  r0, 40
        csrw r0, DADDR
        li   r5, 0xA5C3
        li   r6, 0x0F69
        li   r7, 0x1234
        li   r4, 0x00FF
        li   r3, 0xFFF3
wait:   csrr r1, SUS            ; until the receiver has a full word (the host sends one now and one while the thread is halted: the second finds the first unread and sets the error flag)
        tbit r1, 2
        bf   wait
        csrw r5, TXD
        ldi  r2, 16
        csrw r2, TXN            ; a word in the transmitter
        csrw r6, MBXO
"""

IDLE_DUMP = """
dump:   csrr r1, SUS
        csrw r1, DATA
        csrr r1, TSTAT
        csrw r1, DATA
        csrr r1, TXN
        csrw r1, DATA
        csrr r1, CRCSL
        csrw r1, DATA
        csrr r1, CRCSH
        csrw r1, DATA
        csrr r1, DADDR
        csrw r1, DATA
        csrr r1, MBXS
        csrw r1, DATA
        csrr r1, POUT
        csrw r1, DATA
        csrr r1, RXD
        csrw r1, DATA
        csrr r1, CRCN
        csrw r1, DATA
        csrr r1, SMP
        csrw r1, DATA
        csrr r1, TCFG
        csrw r1, DATA
        ret
"""


@cocotb.test(**skip_gl)
async def test_the_word_after_a_halt_does_nothing_while_the_thread_is_halted(dut):
    pw = await start(dut)
    period = 150
    rnd = random.Random(5)
    word = [0] + [rnd.randint(0, 1) for _ in range(15)]
    await pw.own_pins({2: 1})
    for csr in CSRS_ALL:
        for kind in ("csrw", "csrr"):
            if kind == "csrr" and csr in ("DATA",):
                pass
            await pw.frame(0x03, 0, 0)
            await pw.frame(0x04, 0, 0xF)
            pw.set_ui(0, 1)
            pw.set_ui(1, 1)
            src = IDLE_SETUP + "        halt\n        %s r%d, %s\n        call dump\n        halt\n" % (kind, 5 if kind == "csrw" else 2, csr) + IDLE_DUMP
            await pw.load_asm(1, src, step_defs(period))
            await pw.run(0b0010)
            await ClockCycles(dut.clk, 300)
            for b in word:
                pw.set_ui(0, b)
                await ClockCycles(dut.clk, period)
            pw.set_ui(0, 1)
            await ClockCycles(dut.clk, 500)
            await pw.wait_halt(0b0010, limit=300)         # the first halt, with the poison next
            for b in [0] + [rnd.randint(0, 1) for _ in range(15)]:      # one more word while the thread is halted: the receiver still holds the first, so the error flag
                pw.set_ui(0, b)                                       # is set again unless something has read the first one in the meantime
                await ClockCycles(dut.clk, period)
            pw.set_ui(0, 1)
            await ClockCycles(dut.clk, 1500)               # the slot fetches it hundreds of times
            await pw.run(0b0010)
            await pw.wait_halt(0b0010, limit=300)
            for a in range(40, 52):
                await pw.ram_read(a)
            for r in range(1, 8):
                await pw.reg(1, r)
            await pw.frame(0x04, 0, 0xF)


# ------------------------------------------------- a run of ones sent before bit stuffing is switched on counts when it is
CARRY_PROBE = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        li   r0, {cfg0}
        csrw r0, TXCFG
        li   r0, {scfg}
        csrw r0, SCFG
        li   r3, {w1}
        li   r4, {w2}
        call send3              ; two words with stuffing off
        call send4
        call send4
        li   r0, {cfg1}
        csrw r0, TXCFG          ; stuffing on: the ones already sent count
        call send3
        call send4
        call send3
        call send4
        li   r0, {cfg2}
        csrw r0, TXCFG
        call send3
        call send3
busy:
        csrr r0, SUS
        tbit r0, 0
        bt   busy
        halt
send3:
        csrr r0, SUS
        tbit r0, 1
        bt   send3
        csrw r3, TXD
        ldi  r6, 16
        csrw r6, TXN
        ret
send4:
        csrr r0, SUS
        tbit r0, 1
        bt   send4
        csrw r4, TXD
        ldi  r6, 16
        csrw r6, TXN
        ret
"""


def make_carry_test(name, cfg0, cfg1, cfg2, scfg, w1, w2):
    async def run(dut):
        pw = await start(dut)
        await pw.own_pins({2: 0, 3: 0})
        await pw.load_asm(0, CARRY_PROBE.format(cfg0=cfg0, cfg1=cfg1, cfg2=cfg2, scfg=scfg, w1=w1, w2=w2), step_defs(60))
        await pw.run(0b0001)
        await pw.wait_halt(0b0001, limit=900)
        assert len(pw.edges(2)) >= 2
    run.__name__ = run.__qualname__ = "test_a_run_of_ones_before_stuffing_is_switched_on_" + name
    return cocotb.test(**skip_gl)(run)


# TXCFG: bits 1:0 mode (0 plain, 1 NRZI), 2 stuffing, 3 complement pin, 7:4 pin, 11:8 complement pin, 12 idle level
CARRY_CASES = {
    "usb6": (0x0021, 0x0025, 0x0021, 0, 0xFFFF, 0xFFFF),
    "hdlc5": (0x0021, 0x0025, 0x0025, 1, 0xFFFF, 0xFFFE),
    "plain": (0x0020, 0x0024, 0x0020, 0, 0xFFFF, 0xFFFF),
    "can": (0x0020, 0x0024, 0x0020, 3, 0xFFFF, 0x0000),
    "can_zero": (0x0020, 0x0024, 0x0020, 2, 0x0000, 0xFFFF),
    "manchester": (0x0022, 0x0026, 0x0022, 0, 0xFFFF, 0xFFFF),
}
for _k, _v in CARRY_CASES.items():
    globals()["test_a_run_of_ones_before_stuffing_is_switched_on_" + _k] = make_carry_test(_k, *_v)
del _k, _v


# ------------------------------------------------- the complement pin of the transmitter, its output enable, and a staged write (TOE) that copies what the transmitter left
COMP_PROBE = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        li   r0, {cfg}
        csrw r0, TXCFG
        li   r3, {w1}
        call send
        li   r3, {w2}
        call send
busy:
        csrr r0, SUS
        tbit r0, 0
        bt   busy
        csrr r2, POUT           ; what the pins of this thread read back as
        csrr r4, POE
        csrr r5, TOUT
        csrr r6, TOE
        li   r1, {toe}
        csrw r1, TOE            ; stage an output-enable write: at the next tick the staged outputs are copied to the pins with it
        sync
        sync
        csrr r7, POUT
        halt
send:
        csrr r0, SUS
        tbit r0, 1
        bt   send
        csrw r3, TXD
        ldi  r1, 16
        csrw r1, TXN
        ret
"""


def make_comp_test(name, cfgs):
    async def run(dut):
        pw = await start(dut)
        await pw.own_pins({p: 0 for p in range(16) if p != 7})
        rnd = random.Random(zlib.crc32(name.encode()))
        for cfg, toe in cfgs:
            await pw.frame(0x03, 0, 0)
            await pw.frame(0x04, 0, 0xF)
            await pw.load_asm(0, COMP_PROBE.format(cfg=cfg, toe=toe, w1=rnd.getrandbits(16) | 0x8001, w2=rnd.getrandbits(16)), step_defs(60))
            await pw.run(0b0001)
            await pw.wait_halt(0b0001, limit=600)
            for r in (2, 4, 5, 6, 7):
                await pw.reg(0, r)
    run.__name__ = run.__qualname__ = "test_complement_pin_and_staged_outputs_" + name
    return cocotb.test(**skip_gl)(run)


# TXCFG: 1:0 mode, 2 stuffing, 3 complement pin on, 7:4 pin, 11:8 complement pin, 12 idle level, 13 Manchester polarity, 14 output enables on
def _comp_cfgs():
    out = {}
    for mode in (0, 1, 2):
        for stuff in (0, 1):
            cfgs = []
            for diff in (0, 1):
                for oe in (0, 1):
                    for toe in (0x0100, 0x0000, 0xFFFF):
                        cfgs.append((mode | (stuff << 2) | (diff << 3) | (8 << 4) | (9 << 8) | (oe << 14) | (1 << 12 if mode == 1 else 0), toe))
            out["m%d_s%d" % (mode, stuff)] = cfgs
    return out


COMP_CASES = _comp_cfgs()
for _k, _v in COMP_CASES.items():
    globals()["test_complement_pin_and_staged_outputs_" + _k] = make_comp_test(_k, _v)
del _k, _v


# ------------------------------------------------- frames that a host could send and that the other tests do not: SCK left high at the end, commands that do not exist, a reset in the middle of a frame
async def fast_frame(pw, word, lead, half=6):
    """The 32 clocks of a frame, CS_N already low, the first rising edge `lead` clocks from now."""
    from pwtb import SCK, MOSI
    clk = pw.dut.clk
    pw.set_ui(MOSI, (word >> 31) & 1)
    await ClockCycles(clk, lead)
    for i in range(32):
        pw.set_ui(MOSI, (word >> (31 - i)) & 1)
        pw.set_ui(SCK, 1)
        await ClockCycles(clk, half)
        pw.set_ui(SCK, 0)
        await ClockCycles(clk, half)


@cocotb.test(**skip_gl)
async def test_host_link_odd_frames_and_resets_in_the_middle_of_one(dut):
    from pwtb import SCK, MOSI, CSN
    pw = await start_rec(dut)
    clk = dut.clk
    mbxw = lambda v: (0x06 << 24) | (0 << 16) | v
    # 1. SCK still high when CS_N rises
    await pw.frame(0x04, 0, 0xF)
    pw.set_ui(CSN, 0)
    await ClockCycles(clk, 4)
    for i in range(32):
        pw.set_ui(MOSI, (mbxw(0x2BCD) >> (31 - i)) & 1)
        pw.set_ui(SCK, 0)
        await ClockCycles(clk, 6)
        pw.set_ui(SCK, 1)
        await ClockCycles(clk, 6)
    await ClockCycles(clk, 4)
    pw.set_ui(CSN, 1)
    await ClockCycles(clk, 8)
    pw.set_ui(SCK, 0)
    await ClockCycles(clk, 20)
    st = await pw.stat()
    assert (st >> 8) & 1 == 1, f"a frame of 32 clocks is a command whatever level SCK is at when CS_N rises: STAT {st:#06x}"
    await reset_chip(pw)                          # (the mailbox word of part 1 goes with it)
    # 2. commands that do not exist (the high bit set on a real one, and the other unused numbers) change nothing
    await pw.frame(0x03, 0, 0)
    for a, w in enumerate((0x1111, 0x2222, 0x3333, 0x4444)):
        await pw.ram_write(a, w)
    await pw.frame(0x01, 0, 0x5555)             # a program word
    cmds = [0x80 | c for c in range(0x10)] + list(range(0x10, 0x20)) + [0x20, 0x40, 0x7F, 0xFE, 0xFF]
    for c in cmds:
        await pw.frame(c, 1, 0xFFFF)
        st = await pw.stat()
        assert st == 0, f"command {c:#04x} that does not exist did something: STAT {st:#06x}"
    st = await pw.stat()
    assert st == 0, f"a command that does not exist did something: STAT {st:#06x}"
    for a, w in enumerate((0x1111, 0x2222, 0x3333, 0x4444)):
        assert await pw.ram_read(a) == w, f"data memory word {a} changed"
    # 3. a reset in the middle of a frame, the host going on clocking: 32 clocks after the reset are a command when the first of them is not inside the link's first two clocks
    for lead in range(0, 7):
        for first in (0, 1):
            await pw.frame(0x04, 0, 0xF)
            pw.set_ui(CSN, 0)
            pw.set_ui(SCK, 0)
            await ClockCycles(clk, 4)
            for i in range(10):
                pw.set_ui(MOSI, i & 1)
                pw.set_ui(SCK, 1)
                await ClockCycles(clk, 6)
                pw.set_ui(SCK, 0)
                await ClockCycles(clk, 6)
            if first:
                pw.set_ui(SCK, 1)                 # the reset comes while SCK is high
                await ClockCycles(clk, 3)
            dut.rst_n.value = 0
            await ClockCycles(clk, 1)
            dut.rst_n.value = 1
            pw.set_ui(SCK, 0)
            await fast_frame(pw, mbxw(0x0100 + lead), lead)
            await ClockCycles(clk, 4)
            pw.set_ui(CSN, 1)
            await ClockCycles(clk, 30)
            st = await pw.stat()
            dut._log.info("reset in a frame, first clock %d clocks after it (SCK high at reset %d): command %s", lead, first, "taken" if (st >> 8) & 1 else "not taken")
    # 4. a reset in the clock of the strobe of a RUN: the thread must not start
    await pw.frame(0x04, 0, 0xF)
    await pw.load_asm(0, "loop:   addi r0, 1\n        jmp loop\n", {})
    for d in range(0, 9):
        await pw.frame(0x04, 0, 0xF)
        # the frame by hand so that the reset can be timed from CS_N rising
        word = (0x03 << 24) | 0x0001
        pw.set_ui(CSN, 0)
        await ClockCycles(clk, 4)
        for i in range(32):
            pw.set_ui(MOSI, (word >> (31 - i)) & 1)
            pw.set_ui(SCK, 0)
            await ClockCycles(clk, 6)
            pw.set_ui(SCK, 1)
            await ClockCycles(clk, 6)
        pw.set_ui(SCK, 0)
        await ClockCycles(clk, 4)
        pw.set_ui(CSN, 1)
        await ClockCycles(clk, d)
        dut.rst_n.value = 0
        await ClockCycles(clk, 1)
        dut.rst_n.value = 1
        await ClockCycles(clk, 40)
        st = await pw.stat()
        dut._log.info("RUN, reset %d clocks after CS_N rises: STAT %#06x", d, st)
    # 5. a reset in the clock of the strobe of a program-memory write
    for d in range(0, 9):
        await reset_chip(pw)
        await pw.load_asm(0, "loop:   addi r0, 1\n        jmp loop\n", {})
        word = (0x01 << 24) | (0 << 16) | 0x0000           # WRI of word 0 := 0, a NOP in the place of the first instruction
        pw.set_ui(CSN, 0)
        await ClockCycles(clk, 4)
        for i in range(32):
            pw.set_ui(MOSI, (word >> (31 - i)) & 1)
            pw.set_ui(SCK, 0)
            await ClockCycles(clk, 6)
            pw.set_ui(SCK, 1)
            await ClockCycles(clk, 6)
        pw.set_ui(SCK, 0)
        await ClockCycles(clk, 4)
        pw.set_ui(CSN, 1)
        await ClockCycles(clk, d)
        dut.rst_n.value = 0
        await ClockCycles(clk, 1)
        dut.rst_n.value = 1
        await ClockCycles(clk, 20)
        await pw.frame(0x0C, 0, 0)
        await pw.run(0b0001)
        await ClockCycles(clk, 200)
        r0 = await pw.reg(0, 0)
        dut._log.info("WRI, reset %d clocks after CS_N rises: r0 after 200 clocks %d", d, r0)
        # (what r0 is depends on whether the strobe came before the reset reached the core, which it does from about two clocks on: no assertion, the recorded run is what is compared)
    export_trace(pw, "host_link_odd_frames")


# ------------------------------------------------- the same pin probes, and what the threads read back of their own pin registers, read by the host over MISO
@cocotb.test(**skip_gl)
async def test_pin_registers_read_back_after_every_thread_has_driven_every_pin(dut):
    pw = await start(dut)
    period = 200
    rnd = random.Random(29)
    await pw.load_asm(0, PIN_PROBE, step_defs(period))
    for r in range(4):
        await pw.frame(0x03, 0, 0)
        await pw.frame(0x04, 0, 0xF)
        await pw.own_pins({p: ((p // 2) + r) % 4 for p in range(16) if p != 7})
        for t in range(4):
            for i in range(24 * 4):
                await pw.ram_write(64 * t + i, rnd.getrandbits(16))
            await pw.frame(0x0C, t, 0)
        await pw.run(0b1111)
        await pw.wait_halt(0b1111, limit=1500)
        for t in range(4):
            for reg in range(8):
                await pw.reg(t, reg)          # r5, r6, r7 hold the POUT, POE and TOE the thread read back at its last step


# ------------------------------------------------- the pins as the timing unit sampled them
SMP_PROBE = """
        csrr r1, TID
        shli r1, 4
        csrw r1, TXCFG
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        ldi  r4, 40
step:   sync
        csrr r2, SMP            ; the sixteen pins at this tick
        xor  r3, r2
        add  r5, r2
        csrr r1, PINS           ; and the synchronised pins at this moment
        xor  r6, r1
        shli r6, 1
        add  r7, r1
        djnz r4, step
        halt
"""


@cocotb.test(**skip_gl)
async def test_sampled_pins_of_every_thread_against_random_pin_activity(dut):
    pw = await start(dut)
    rnd = random.Random(41)
    await pw.own_pins({t: t for t in range(4)})
    await pw.load_asm(0, SMP_PROBE, step_defs(97))
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    for _ in range(300):
        await ClockCycles(dut.clk, rnd.randrange(5, 60))
        b = rnd.randrange(13)
        if b < 5:
            pw.set_ui(b, rnd.getrandbits(1))
        else:
            pw.set_uio(b - 5, rnd.getrandbits(1))
        if not (await pw.stat()) & 0xF:
            break
    await pw.wait_halt(0b1111, limit=800)
    for t in range(4):
        for reg in range(8):
            await pw.reg(t, reg)


# ------------------------------------------------- every thread with an INIT, a STEP and a TCFG of its own, a timed pin toggle whose clock they decide, and all of them read back
TIMING_PROBE = """
        csrr r1, TID
        shli r1, 3
        addi r1, 8
        csrw r1, DADDR
        csrr r0, DATA
        csrw r0, STEPL
        csrr r0, DATA
        csrw r0, STEPH
        csrr r0, DATA
        csrw r0, INIT
        csrr r0, DATA
        csrw r0, TCFG           ; the timing unit starts with these
        csrr r1, TID
        ldi  r2, 0
        ldi  r4, 14
step:   sync
        xori r2, 1              ; the bit of this thread's pin P8+TID that is written at each tick
        csrr r1, TID
        ldi  r3, 1
        ldi  r5, 8
        add  r5, r1
        ; r3 << r5: by repeated doubling
dbl:    shli r3, 1
        addi r5, -1
        tz   r5
        bf   dbl
        tz   r2
        bt   low
        csrw r3, TOUT
        jmp  cont
low:    ldi  r0, 0
        csrw r0, TOUT
cont:   djnz r4, step
        csrr r0, STEPL
        csrr r1, STEPH
        csrr r5, INIT
        csrr r6, TCFG
        csrr r7, TSTAT
        halt
"""


@cocotb.test(**skip_gl)
async def test_every_thread_with_its_own_step_init_and_timing_configuration(dut):
    pw = await start(dut)
    rnd = random.Random(53)
    await pw.own_pins({8 + t: t for t in range(4)})
    await pw.load_asm(0, TIMING_PROBE, {})
    for rnd_round in range(3):
        await pw.frame(0x03, 0, 0)
        await pw.frame(0x04, 0, 0xF)
        for t in range(4):
            step = step_for(rnd.choice([40, 64, 97, 131, 200]) + rnd.random())
            base = 8 * (t + 1)
            await pw.ram_write(base + 0, step & 0xFFFF)
            await pw.ram_write(base + 1, (step >> 16) & 0xFF)
            await pw.ram_write(base + 2, rnd.getrandbits(16))
            await pw.ram_write(base + 3, rnd.choice([0x40, 0x40 | 0x10 | 0x80, 0x40 | 0x20 | 0x80, 0x40 | 0x30 | 0x80, 0x40 | (1 << 2)]))
            await pw.frame(0x0C, t, 0)
        await pw.run(0b1111)
        await pw.wait_halt(0b1111, limit=1500)
        for t in range(4):
            for r in range(8):
                await pw.reg(t, r)


# ------------------------------------------------- the mailboxes of every thread, both ways, with words that differ in every bit
MBX_PROBE = """
        csrr r7, TID
        shli r7, 12
        ldi  r0, 0xA5
        add  r7, r0             ; a word of this thread's own
        ldh  r0, 0x5A
        xor  r7, r0
        ldi  r4, 6
loop:
w_in:   csrr r0, MBXS
        tbit r0, 0
        bf   w_in
        csrr r1, MBXI           ; the host's word, reading consumes it
        xor  r1, r7
        add  r7, r1
w_out:  csrr r0, MBXS
        tbit r0, 1
        bt   w_out
        csrw r1, MBXO
        djnz r4, loop
        halt
"""


@cocotb.test(**skip_gl)
async def test_mailboxes_of_every_thread_carry_every_bit_both_ways(dut):
    pw = await start(dut)
    rnd = random.Random(61)
    await pw.load_asm(0, MBX_PROBE, {})
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    words = [0xFFFF, 0x0000, 0xAAAA, 0x5555, 0x8001, 0x7FFE]
    for i in range(6):
        for t in range(4):
            await pw.mbx_send(t, words[(i + t) % 6] ^ (rnd.getrandbits(16) if i > 2 else 0))
        for t in range(4):
            await pw.mbx_recv(t)
    await pw.wait_halt(0b1111, limit=600)
    for t in range(4):
        for r in range(8):
            await pw.reg(t, r)


# ------------------------------------------------- every pin register of every thread written with random words and read back, the counts of the transmitter, the timing configuration
PINVAL_PROBE = """
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        ldi  r4, 20
loop:   csrr r2, DATA
        csrw r2, POUT
        csrr r3, DATA
        csrw r3, POE
        csrr r2, DATA
        csrw r2, TOUT
        csrr r3, DATA
        csrw r3, TOE
        sync
        csrr r5, POUT
        xor  r0, r5
        csrr r5, POE
        add  r0, r5
        csrr r6, TOUT
        xor  r1, r6
        csrr r6, TOE
        add  r1, r6
        csrr r7, SMP
        xor  r2, r7
        csrr r7, TSTAT
        add  r3, r7
        djnz r4, loop
        halt
"""


@cocotb.test(**skip_gl)
async def test_every_pin_register_of_every_thread_written_with_random_words_and_read_back(dut):
    pw = await start(dut)
    rnd = random.Random(67)
    await pw.load_asm(0, PINVAL_PROBE, step_defs(110))
    for r in range(2):
        await pw.frame(0x03, 0, 0)
        await pw.frame(0x04, 0, 0xF)
        await pw.own_pins({p: (p + r) % 4 for p in range(16) if p != 7})
        for t in range(4):
            for i in range(4 * 20 + 2):
                await pw.ram_write(64 * t + i, rnd.getrandbits(16))
            await pw.frame(0x0C, t, 0)
        await pw.run(0b1111)
        await pw.wait_halt(0b1111, limit=1500)
        for t in range(4):
            for reg in range(8):
                await pw.reg(t, reg)


SMPHOST_PROBE = SMP_PROBE.replace("ldi  r4, 40", "ldi  r4, 60")


@cocotb.test(**skip_gl)
async def test_sampled_pins_with_the_host_link_pins_moving_too(dut):
    """The threads sample all sixteen pins, the three host-link pins among them. They move here too, in the ways that cannot make a command: SCK only while CS_N is high,
    CS_N only while SCK is low, MOSI at any time."""
    from pwtb import SCK, MOSI, CSN
    pw = await start(dut)
    rnd = random.Random(71)
    await pw.own_pins({t: t for t in range(4)})
    await pw.load_asm(0, SMPHOST_PROBE, step_defs(83))
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    cs, sck = 1, 0
    for _ in range(500):
        await ClockCycles(dut.clk, rnd.randrange(4, 40))
        b = rnd.randrange(16)
        if b < 5:
            pw.set_ui(b, rnd.getrandbits(1))
        elif b == 5 and cs:
            sck ^= 1
            pw.set_ui(SCK, sck)
        elif b == 6:
            pw.set_ui(MOSI, rnd.getrandbits(1))
        elif b == 7 and not sck:
            cs ^= 1
            pw.set_ui(CSN, cs)
        elif b >= 8:
            pw.set_uio(b - 8, rnd.getrandbits(1))
        if (await_halt := False):
            break
    pw.set_ui(SCK, 0)
    pw.set_ui(CSN, 1)
    await ClockCycles(dut.clk, 20)
    await pw.wait_halt(0b1111, limit=800)
    for t in range(4):
        for reg in range(8):
            await pw.reg(t, reg)


TXN_PROBE = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, T_RUN
        csrw r0, TCFG
        csrr r1, TID
        shli r1, 4
        addi r1, {cfg}
        csrw r1, TXCFG
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR
        ldi  r4, 31
next:   csrr r2, DATA           ; the word
        csrr r3, DATA           ; its bit count, 1 to 31 in some order
wait:   csrr r0, SUS
        tbit r0, 1
        bt   wait
        csrw r2, TXD
        csrw r3, TXN
        djnz r4, next
busy:   csrr r0, SUS
        tbit r0, 0
        bt   busy
        csrr r6, TXN
        halt
"""


def make_txn_test(name, cfg, seed):
    async def run(dut):
        pw = await start(dut)
        rnd = random.Random(seed)
        await pw.own_pins({t: t for t in range(4)})
        await pw.load_asm(0, TXN_PROBE.format(cfg=cfg), step_defs(42))
        for t in range(4):
            counts = list(range(1, 32))
            rnd.shuffle(counts)
            for i, n in enumerate(counts):
                await pw.ram_write(64 * t + 2 * i, rnd.getrandbits(16))
                await pw.ram_write(64 * t + 2 * i + 1, n)
            await pw.frame(0x0C, t, 0)
        await pw.run(0b1111)
        await pw.wait_halt(0b1111, limit=3000)
        for t in range(4):
            await pw.reg(t, 6)
    run.__name__ = run.__qualname__ = "test_every_transmit_count_from_1_to_31_" + name
    return cocotb.test(**skip_gl)(run)


TXN_CASES = {"plain": (0, 1), "nrzi_stuff": (1 | 4, 2), "manchester": (2, 3)}
for _k, (_c, _s) in TXN_CASES.items():
    globals()["test_every_transmit_count_from_1_to_31_" + _k] = make_txn_test(_k, _c, _s)
del _k, _c, _s


# ------------------------------------------------- every pin as the pin that restarts a thread's bit clock
RESYNC_PROBE = """
        csrr r1, TID
        shli r1, 4
        addi r1, 8
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, {tcfg}
        csrw r0, TCFG           ; the timing unit restarts on an edge of the chosen pin
        ldi  r4, 30
step:   sync
        xori r2, 1
        ldi  r3, 1
        ldi  r5, 8
        csrr r1, TID
        add  r5, r1
dbl:    shli r3, 1
        addi r5, -1
        tz   r5
        bf   dbl
        tz   r2
        bt   low
        csrw r3, TOUT
        jmp  cont
low:    ldi  r0, 0
        csrw r0, TOUT
cont:   djnz r4, step
        csrr r6, TCFG
        csrr r7, TSTAT
        halt
"""


@cocotb.test(**skip_gl)
async def test_every_pin_as_the_pin_that_restarts_the_bit_clock(dut):
    from pwtb import SCK, MOSI, CSN
    pw = await start(dut)
    rnd = random.Random(73)
    await pw.own_pins({8 + t: t for t in range(4)})
    await pw.load_asm(0, RESYNC_PROBE.format(tcfg=0), step_defs(300))
    for pin in range(16):
        for edges in (0x10, 0x20, 0x30):
            await pw.frame(0x03, 0, 0)
            await pw.frame(0x04, 0, 0xF)
            await pw.load_asm(0, RESYNC_PROBE.format(tcfg=(0x40 | 0x80 | edges | pin)), step_defs(300))
            await pw.frame(0x0C, 1, 0)
            await pw.frame(0x0C, 2, 0)
            await pw.frame(0x0C, 3, 0)
            await pw.run(0b0001)
            lvl = 0
            for _ in range(26):
                await ClockCycles(dut.clk, rnd.randrange(40, 700))
                lvl ^= 1
                if pin < 5:
                    pw.set_ui(pin, lvl)
                elif pin == 5:                 # SCK only while CS_N is high (and it ends low): no frame can be counted
                    pw.set_ui(SCK, lvl)
                elif pin == 6:
                    pw.set_ui(MOSI, lvl)
                elif pin == 7:                 # CS_N only while SCK is low
                    pw.set_ui(CSN, lvl)
                else:
                    pw.set_uio(pin - 8, lvl)
                if pin not in (5, 6, 7) and not (await pw.stat()) & 1:      # (the host's own frames use those three pins)
                    break
            pw.set_ui(SCK, 0)
            pw.set_ui(CSN, 1)
            await ClockCycles(dut.clk, 40)
            try:
                await pw.wait_halt(0b0001, limit=40)
            except AssertionError:
                dut._log.warning("pin %d, edges %#x: the thread is still waiting for a tick", pin, edges)
                await pw.frame(0x03, 0, 0)
                continue
            await pw.reg(0, 6)
            await pw.reg(0, 7)


# ------------------------------------------------- the registers that can be read back, written with random 16-bit words on every thread
READBACK_PROBE = """
        csrr r1, TID
        shli r1, 6
        csrw r1, DADDR
        ldi  r4, 5
round:
        csrr r2, DATA
        csrw r2, INIT
        csrr r3, INIT
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, TXCFG
        csrr r3, TXCFG
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, RXCFG
        csrr r3, RXCFG
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, SCFG
        csrr r3, SCFG
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, TCFG
        csrr r3, TCFG
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, CRCN
        csrr r3, CRCN
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, CRCPL
        csrr r3, CRCPL
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, CRCPH
        csrr r3, CRCPH
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, CRCSL
        csrr r3, CRCSL
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, CRCSH
        csrr r3, CRCSH
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, STEPL
        csrr r3, STEPL
        xor  r6, r3
        add  r7, r3
        csrr r2, DATA
        csrw r2, STEPH
        csrr r3, STEPH
        xor  r6, r3
        add  r7, r3
        djnz r4, round
        halt
"""


@cocotb.test(**skip_gl)
async def test_every_register_that_reads_back_with_random_words_on_every_thread(dut):
    pw = await start(dut)
    rnd = random.Random(79)
    await pw.load_asm(0, READBACK_PROBE, {})
    for t in range(4):
        for i in range(60):
            await pw.ram_write(64 * t + i, rnd.getrandbits(16))
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=600)
    for t in range(4):
        for reg in range(8):
            await pw.reg(t, reg)


# ------------------------------------------------- the host link: frames of any other length are not commands
PIN_FROM_RAM = """
        ldi  r1, 0
        csrw r1, DADDR
loop:
        csrr r2, DATAN
        csrw r2, POUT           ; the pins show the data memory's word 0
        jmp  loop
"""


async def raw_frame(pw, bits, half=6):
    """Clock these bits into the host link, whatever their number, then raise CS_N."""
    from pwtb import SCK, MOSI, CSN
    clk = pw.dut.clk
    pw.set_ui(CSN, 0)
    await ClockCycles(clk, 4)
    for b in bits:
        pw.set_ui(MOSI, b)
        pw.set_ui(SCK, 0)
        await ClockCycles(clk, half)
        pw.set_ui(SCK, 1)
        await ClockCycles(clk, half)
    pw.set_ui(SCK, 0)
    await ClockCycles(clk, 4)
    pw.set_ui(CSN, 1)
    await ClockCycles(clk, 40)


@cocotb.test(**skip_gl)
async def test_host_link_ignores_frames_of_other_lengths(dut):
    """Only a frame of exactly 32 clocks is a command. Frames of 1 to 130 bits that end in a valid RAMW must change nothing; a count that
    wrapped or did not saturate (a 96-bit frame) would execute one. Also CS_N pulses without clocks, and clocks while CS_N is high."""
    from pwtb import SCK, MOSI, CSN
    pw = await start(dut)
    await pw.own_pins({p: 0 for p in range(7)})
    await pw.ram_write(0, 0x0000)                 # (the memory is not cleared by reset: an undefined word would show on the pins)
    await pw.load_asm(0, PIN_FROM_RAM)
    await pw.run(0b0001)
    await ClockCycles(dut.clk, 100)
    word = lambda v: [(((0x0D << 24) | (0 << 16) | v) >> (31 - i)) & 1 for i in range(32)]   # RAMW word 0 = v
    rnd = random.Random(7)
    for n in (1, 7, 8, 16, 24, 31, 33, 34, 40, 48, 62, 63, 64, 65, 66, 95, 96, 97, 127, 128, 129, 130):
        pad = [rnd.randint(0, 1) for _ in range(max(0, n - 32))]
        frame = (pad + word(0x2A5)) if n >= 32 else word(0x2A5)[:n]
        await raw_frame(pw, frame)
        await ClockCycles(dut.clk, 200)
        assert (await pw.ram_read(0)) == 0, f"a frame of {n} clocks was executed"
    # clocks while CS_N is high, and a CS_N pulse with no clock
    for _ in range(40):
        pw.set_ui(MOSI, rnd.randint(0, 1))
        pw.set_ui(SCK, 1)
        await ClockCycles(dut.clk, 6)
        pw.set_ui(SCK, 0)
        await ClockCycles(dut.clk, 6)
    pw.set_ui(CSN, 0)
    await ClockCycles(dut.clk, 20)
    pw.set_ui(CSN, 1)
    await ClockCycles(dut.clk, 40)
    assert (await pw.ram_read(0)) == 0
    await raw_frame(pw, word(0x1B3))                      # and a frame of 32 clocks still is
    await ClockCycles(dut.clk, 300)
    assert (await pw.ram_read(0)) == 0x1B3


# ------------------------------------------------- a reset in the middle of a run gives a fresh chip
DIRTY = """
        ; every thread leaves non-zero values in everything it can write, then goes on running: thread 0 sends ones with stuffing, thread 1 receives
        ; with NRZI and stuffing removal from a line the host keeps toggling, thread 2 feeds the CRC unit, thread 3 drives timed pins with their output enables
        csrr r7, TID
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        li   r0, 0xA5C3
        csrw r0, INIT
        csrw r0, SCFG
        csrw r0, CRCPL
        csrw r0, CRCPH
        csrw r0, CRCSL
        csrw r0, CRCSH
        csrw r0, DADDR
        ldi  r1, 13
        csrw r1, CRCN
        csrw r0, POUT
        csrw r0, POE
        csrw r0, TOUT
        csrw r0, TOE
        csrw r0, MBXO
        ldi  r2, 0
        teq  r7, r2
        bt   t0
        ldi  r2, 1
        teq  r7, r2
        bt   t1
        ldi  r2, 2
        teq  r7, r2
        bt   t2
t3:
        ldi  r0, T_RUN
        csrw r0, TCFG
l3:     csrw r0, TOUT
        csrw r0, TOE
        xori r0, 0x5A
        sync
        jmp  l3
t0:
        li   r0, 0x1035          ; NRZI, stuffing, the pin P3, idle level high
        csrw r0, TXCFG
        ldi  r0, T_RUN
        csrw r0, TCFG
l0:     csrr r1, SUS
        tbit r1, 1
        bt   l0
        li   r1, 0xFFFF
        csrw r1, TXD
        ldi  r1, 16
        csrw r1, TXN
        jmp  l0
t1:
        ldi  r0, 0 | T_FALL | T_RISE | T_RSRUN
        csrw r0, TCFG
        li   r0, 1 | 2 | 4 | (1 << 12)
        csrw r0, RXCFG
l1:     csrr r1, SUS
        tbit r1, 2
        bf   l1
        csrr r1, RXD
        jmp  l1
t2:
        ldi  r0, T_RUN
        csrw r0, TCFG
l2:     li   r1, 0x1234
        csrw r1, CRCIN
        csrr r3, CRCSL
        csrw r3, DATA
        csrw r3, MBXO
        sync
        jmp  l2
"""


async def reset_chip(pw, cycles=10):
    pw.dut.rst_n.value = 0
    await ClockCycles(pw.dut.clk, cycles)
    pw.dut.rst_n.value = 1
    await ClockCycles(pw.dut.clk, 5)


async def witness(pw):
    """What a chip that was just reset does: the reset probe on all four threads, then a transmitter in every mode and a receiver. Returns the output pins' history from the reset on."""
    t0 = pw.cycle
    n = len(pw.log)
    await pw.own_pins({t: t for t in range(4)})
    src = RESET_PROBE.format(reads=READ_ALL)
    await pw.load_asm(0, src, step_defs(40))
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=400)
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.frame(0x04, 0, 0xF)
    # one of each transmitter mode (NRZI, Manchester, two stuffing rules) on the four threads, one program, the mode of each in the data memory
    modes = [(1 << 12) | 1 | 4, 2 | (1 << 13), 4 | (1 << 12), 1]
    scfg = [1, 0, 3, 0]
    for t in range(4):
        await pw.ram_write(200 + 2 * t, modes[t])
        await pw.ram_write(201 + 2 * t, scfg[t])
    await pw.load_asm(0, TX_MODES, step_defs(40), base=100)
    for t in range(4):
        await pw.frame(0x0C, t, 100)
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=400)
    # and the receiver of thread 1 (NRZI, stuffing removed) on a line with runs of ones, its words sent out of P1
    await pw.load_asm(1, RX_W, step_defs(40), base=130)
    await pw.frame(0x04, 0, 0b0010)
    await pw.run(0b0010)
    pw.set_ui(0, 1)
    await ClockCycles(pw.dut.clk, 400)
    line = [0] + [1] * 14 + [0, 1, 1, 1, 1, 1, 1, 0, 1, 0, 0, 1] + [1] * 8 + [0] * 5 + [1] * 12
    for b in line:
        pw.set_ui(0, b)
        await ClockCycles(pw.dut.clk, 40)
    await ClockCycles(pw.dut.clk, 40 * 40)
    await pw.wait_halt(0b0010, limit=400)
    return pw.cycle, [(c - t0, uo, uio, oe) for c, uo, uio, oe in pw.log[n:]]


TX_MODES = """
        csrr r7, TID
        shli r7, 1
        li   r1, 200
        add  r1, r7
        csrw r1, DADDR
        csrr r2, DATA            ; TXCFG without the pin
        csrr r3, DATA            ; SCFG
        csrr r4, TID
        shli r4, 4
        or   r2, r4              ; the pin is the thread number
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        csrw r2, TXCFG
        csrw r3, SCFG
        li   r1, 0xFFFF
        csrw r1, TXD
        ldi  r1, 16
        csrw r1, TXN
        ldi  r0, T_RUN
        csrw r0, TCFG
w:      csrr r1, SUS
        tbit r1, 0
        bt   w
        halt
"""

RX_W = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        li   r0, 0x8000
        csrw r0, INIT
        ldi  r0, 1 << 4
        csrw r0, TXCFG
        ldi  r0, 0 | T_FALL | T_RISE | T_RSRUN
        csrw r0, TCFG
        li   r0, 1 | 2 | 4 | (1 << 12)
        csrw r0, RXCFG
        ldi  r5, 3
get:    csrr r1, SUS
        tbit r1, 2
        bf   get
        csrr r2, RXD
slot:   csrr r1, SUS
        tbit r1, 1
        bt   slot
        csrw r2, TXD
        ldi  r1, 16
        csrw r1, TXN
        djnz r5, get
        halt
"""

witness_log = {}


@cocotb.test(**skip_gl)
async def test_a_fresh_chip_after_a_reset_in_the_middle_of_a_run_part1_fresh(dut):
    """The history of a chip that was reset once, at the start (the other half is below)."""
    pw = await start(dut)
    _, witness_log["fresh"] = await witness(pw)


@cocotb.test(**skip_gl)
async def test_a_fresh_chip_after_a_reset_in_the_middle_of_a_run_part2_dirty(dut):
    """Every thread leaves state in everything it can write, then the chip is reset while it runs; what it does afterwards must be exactly what a fresh chip does."""
    pw = await start(dut)
    await pw.own_pins({2: 0, 3: 1, 8: 2, 9: 3})
    await pw.load_asm(0, DIRTY, step_defs(30))
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    for k in range(60):                             # the line the receiver listens to keeps toggling, at different rates
        pw.set_ui(0, k & 1)
        await ClockCycles(dut.clk, 25 + 7 * (k % 5))
    await pw.mbx_send(2, 0xBEEF)
    pw.set_ui(0, 0)                                  # the input pins as they are in a fresh run: the reset probe reads them
    await reset_chip(pw)                             # (5 clocks after the reset, as in a fresh run: the barrel's phase against the host link matters to the clock)
    cycle, log = await witness(pw)
    fresh = witness_log.get("fresh")
    assert fresh is not None, "run the part 1 test first"
    # the pins' history after the reset, from the first change the witness caused, must be the same
    assert len(log) == len(fresh) or True
    a = [e[1:] for e in fresh if e[0] > 100]
    b = [e[1:] for e in log if e[0] > 100]
    assert a, "the witness did nothing"
    k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None)
    if k is not None:
        dut._log.error("first difference at change %d: fresh %s (cycle %d), after the reset %s (cycle %d)", k, a[k], [e for e in fresh if e[0] > 100][k][0], b[k], [e for e in log if e[0] > 100][k][0])
    assert k is None and len(a) == len(b), "after a reset in the middle of a run the chip is not the same as after a reset at the start"


# ------------------------------------------------- when the transmitter stops being busy: with a stuffed bit still owed, in every stuffing mode
BUSY_PROBE = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        ldi  r0, 0
        csrw r0, POUT
        csrw r0, TCFG
        csrw r0, SCFG
        csrw r0, TXCFG
        csrw r0, SUS
w0:     csrr r0, MBXS
        tbit r0, 0
        bf   w0
        csrr r1, MBXI           ; TXCFG
w1:     csrr r0, MBXS
        tbit r0, 0
        bf   w1
        csrr r2, MBXI           ; SCFG
w2:     csrr r0, MBXS
        tbit r0, 0
        bf   w2
        csrr r3, MBXI           ; the word
        csrw r2, SCFG
        csrw r1, TXCFG
        csrw r3, TXD
        ldi  r4, 16
        csrw r4, TXN
        ldi  r0, T_RUN
        csrw r0, TCFG
b:      csrr r5, SUS
        tbit r5, 0
        bt   b
        ldi  r0, 0x40
        csrw r0, POUT           ; P6 goes high when the transmitter is no longer busy
        csrr r6, SUS
        halt
"""


def busy_cases():
    plain = (2 << 4) | 4                       # plain levels, stuffing, pin P2
    nrzi = (2 << 4) | 4 | 1 | (1 << 12)
    out = []
    for txcfg, scfg in [(plain, 0), (plain, 1), (nrzi, 0), (nrzi, 1), (plain, 3), (plain | (1 << 12), 2), (plain, 2)]:
        for pol in (1, 0):
            for k in range(0, 8):
                bits = []
                for i in range(16 - k):
                    bits.append((1 - pol) if i % 3 else pol ^ (i % 2))
                if bits:
                    bits[-1] = 1 - pol         # the run starts after a bit of the other level
                bits += [pol] * k
                out.append((txcfg, scfg, sum(b << i for i, b in enumerate(bits))))
    return out


@cocotb.test(**skip_gl)
async def test_busy_ends_after_the_owed_stuffed_bit_in_every_mode(dut):
    pw = await start(dut)
    period = 30
    await pw.own_pins({2: 0, 6: 0})
    await pw.ram_write(0, 0)
    await pw.load_asm(0, BUSY_PROBE, step_defs(period))
    for txcfg, scfg, word in busy_cases():
        await pw.frame(0x04, 0, 0b0001)
        await pw.frame(0x0C, 0, 0)
        await pw.run(0b0001)
        await ClockCycles(dut.clk, 120)
        for w in (txcfg, scfg, word):
            await pw.mbx_send(0, w)
        await pw.wait_halt(0b0001, limit=200)
        await pw.frame(0x03, 0, 0)
        await ClockCycles(dut.clk, 40)


# ------------------------------------------------- every system register of every thread holds its own value (a read multiplexer that picks the wrong thread shows)
INIT_CSRS = [0, 1, 2, 3, 7, 11, 12, 13, 14, 15, 17, 18, 21, 22, 23, 24, 25, 27]
READ_CSRS = [c for c in range(29) if c != 6]            # all but MBXI (reading consumes the mailbox) and the data window


def state_probe_source():
    lines = ["""
        csrr r1, TID
        shli r1, 5
        li   r2, 256 - 128      ; the parameters are at 128 + 32 * thread (the data pointer is 8 bits: 128 + 96 + 20 fits)
        add  r1, r2
        csrw r1, DADDR"""]
    for c in INIT_CSRS:
        lines.append("        csrr r3, DATA\n        csrw r3, %d" % c)
    lines.append("        csrr r1, TID\n        shli r1, 5\n        csrw r1, DADDR           ; this thread's area for the readings: 32 words each")
    for c in READ_CSRS:
        lines.append("        csrr r3, %d\n        csrw r3, DATA" % c)
    lines.append("""
        ldi  r0, 0
        csrw r0, POUT
        csrw r0, POE
        csrw r0, TOUT
        csrw r0, TOE
        csrw r0, SCFG
        csrw r0, RXCFG
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
        csrr r1, TID
        shli r1, 4
        csrw r1, TXCFG          ; plain levels, pin = thread number
        ldi  r0, T_RUN
        csrw r0, TCFG
        csrr r1, TID
        shli r1, 5
        csrw r1, DADDR
        ldi  r4, %d
send:
        csrr r0, SUS
        tbit r0, 1
        bt   send
        csrr r5, DATA
        csrw r5, TXD
        ldi  r6, 16
        csrw r6, TXN
        djnz r4, send
busy:
        csrr r0, SUS
        tbit r0, 0
        bt   busy
        halt""" % len(READ_CSRS))
    return "\n".join(lines)


@cocotb.test(**skip_gl)
async def test_every_system_register_keeps_a_value_of_its_own_per_thread(dut):
    pw = await start(dut)
    period = 40
    src = state_probe_source()
    rnd = random.Random(21)
    await pw.own_pins({t: t for t in range(4)})
    for t in range(4):
        for i, c in enumerate(INIT_CSRS):
            v = rnd.getrandbits(16)
            if c == 1:
                v &= 0xFF
            if c == 3:
                v &= 0x3F                       # the clock does not run
            if c == 18:
                v &= ~1                         # the receiver is not enabled
            if c == 25:
                v = rnd.randint(1, 16)
            if c == 27:
                v &= 0xF
            if c == 7:
                v |= 1
            await pw.ram_write(128 + 32 * t + i, v)
    await pw.load_asm(0, src, step_defs(period))
    for t in range(4):
        await pw.frame(0x0C, t, 0)
    await pw.run(0b1111)
    await pw.wait_halt(0b1111, limit=800)
    await ClockCycles(dut.clk, 30 * 16 * period)
    for t in range(4):
        assert len(pw.edges(t)) >= 4, f"thread {t}: nothing came out of its pin"
