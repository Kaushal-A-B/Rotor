"""tools/rp2040/rotor_host.py, the host-link driver of the demo board's RP2040, run on the RTL.

The driver is a set of generators that yield pin operations; here every operation is executed on the pins of the RTL, one system clock per
unit of waiting, which is exactly what `Board` does on the board with microseconds. Nothing else of the test bench (pwtb.Pw.frame) is used to talk to the chip.
"""

import os
import sys

import cocotb
from cocotb.triggers import ClockCycles

from pwtb import Pw, step_defs  # sets up sys.path
import pwasm  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "rp2040"))
import rotor_host as rh  # noqa: E402

GL = os.environ.get("GATES") == "yes"
skip_gl = {"skip": GL}


async def execute(pw, gen):
    """Run a generator of rotor_host on the pins of the RTL."""
    reply = None
    try:
        op = gen.send(None)
        while True:
            if op[0] == "pins":
                pw.set_ui(rh.CSN, op[1])
                pw.set_ui(rh.SCK, op[2])
                pw.set_ui(rh.MOSI, op[3])
                reply = None
            elif op[0] == "wait":
                await ClockCycles(pw.dut.clk, op[1])
                reply = None
            else:
                reply = pw.miso()
            op = gen.send(reply)
    except StopIteration as e:
        return e.value


@cocotb.test(**skip_gl)
async def test_loader_runs_a_program_and_talks_to_it(dut):
    """Load a program with the driver (WRI frames, PINOWN, SETPC, RUN), send it a word through the mailbox and read the answer back."""
    pw = Pw(dut)
    await pw.start()
    src = """
        li   r0, STEP_LO
        csrw r0, STEPL
        ldi  r0, STEP_HI
        csrw r0, STEPH
wait:   csrr r1, MBXS
        tbit r1, 0
        bf   wait
        csrr r1, MBXI
        addi r1, 5
        csrw r1, MBXO
        halt
"""
    words, _ = pwasm.assemble(src, step_defs(100))
    await execute(pw, rh.load(words))
    await execute(pw, rh.own_pins({0: 1}))
    await execute(pw, rh.start({1: 0}))
    await execute(pw, rh.send(1, 0x1234))
    got = await execute(pw, rh.receive(1))
    assert got == 0x1239, f"the program answered {got}"
    pc = await execute(pw, rh.read(rh.RDPC, 1))
    assert pc & 0xFF == len(words), f"the thread halted at {pc & 0xFF}, the program has {len(words)} words"


@cocotb.test(**skip_gl)
async def test_loader_frames_equal_the_testbenchs(dut):
    """The driver's frame and the test bench's frame put the same bits on the pins: a command written by one is read back by the other."""
    pw = Pw(dut)
    await pw.start()
    await execute(pw, rh.frame(rh.RAMW, 7, 0xA55A))
    await execute(pw, rh.frame(rh.RAMW, 8, 0x1234))
    assert await pw.ram_read(7) == 0xA55A
    assert await pw.ram_read(8) == 0x1234
    await pw.ram_write(9, 0x7777)
    assert await execute(pw, rh.read(rh.RAMR, 9)) == 0x7777
    assert await execute(pw, rh.read(rh.RAMR, 7)) == 0xA55A
