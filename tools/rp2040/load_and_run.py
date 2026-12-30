"""Load a program into Rotor from the Tiny Tapeout demo board (MicroPython). See README.md; the part that talks to the board has not been run on one.

Edit PROGRAM, THREAD, PINS and CLOCK_HZ, put the assembled program (tools/pwasm.py -o ...) on the board's file system next to this file.
"""
from ttboard.demoboard import DemoBoard
from ttboard.mode import RPMode
import rotor_host as rh

PROGRAM = "uart_tx.hex"
THREAD = 0
PINS = {0: 0}                    # pin P0 belongs to thread 0 (pins that are not listed stay with thread 0)
LOAD_CLOCK_HZ = 1000000          # the chip's clock while the program is loaded
CLOCK_HZ = 1000000               # the clock the program was assembled for (STEP_LO / STEP_HI)

tt = DemoBoard.get()
tt.mode = RPMode.ASIC_RP_CONTROL
tt.shuttle.tt_um_protocol_emulator.enable()      # the project's name in the shuttle: check tt.shuttle on your board
board = rh.Board(tt, clock_hz=LOAD_CLOCK_HZ)
board.reset()
words = rh.parse_hex(open(PROGRAM).read())
board.run(rh.load(words))
board.run(rh.own_pins(PINS))
board.set_clock(CLOCK_HZ)                         # the program's own clock, from here on
board.run(rh.start({THREAD: 0}))
print("loaded", len(words), "words; status", hex(board.run(rh.stat())))
