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

from pwtb import Pw, step_defs, load_source  # sets up sys.path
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


async def rx_run(pw, case, streams, period=120, limit=40):
    """Feed the streams to the receive-and-echo firmware; returns the words it reported, in order."""
    name, rxcfg, txcfg, scfg, build, tcfg, first, raw = case
    await pw.frame(0x03, 0, 0)
    await pw.frame(0x04, 0, 0xF)
    idle = 1 if rxcfg & (1 << 12) else 0
    pw.set_ui(0, idle)
    pw.set_ui(1, 1)
    await pw.load_asm(1, RX_ECHO, step_defs(period))
    await pw.run(0b0010)
    await ClockCycles(pw.dut.clk, 200)
    for w in (rxcfg, txcfg, scfg, tcfg):
        await pw.mbx_send(1, w)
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
        if (await pw.stat()) & 0x2000:
            got.append(await pw.read(0x07, 1))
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
        ldi  r4, 12              ; twelve feeds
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
    for _ in range(12):
        words += [rnd.randint(1, 16), rnd.getrandbits(16)]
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
    await pw.wait_halt(0b1111, limit=1500)
    for t in range(4):
        assert len(pw.edges(t)) >= 4, f"thread {t}: nothing came out of its pin"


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
