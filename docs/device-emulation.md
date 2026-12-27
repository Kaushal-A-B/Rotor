# The chip as the device, against a real host

[real-recordings.md](real-recordings.md) records and replays real devices' waveforms: the chip *reproduces* a recording. This page is the other direction, the one the
competition is about: the chip is **the device** and a **real host** talks to it.

Two devices and four captures to begin with, then four more devices and six more captures, each from a real host talking to a real device. First, an I2C EEPROM: a public logic-analyser capture of a PC reading a monitor's EDID memory over I2C (the sigrok-dumps collection, two monitors) holds both sides of the conversation on one wire.
`tools/emulate_real.py` takes the host's side of it and plays it into the chip with the bus closed in the simulation: the level the chip sees on SDA is the host's level
AND NOT the chip pulling the line low, as on a real open-drain bus. The chip runs `programs/i2c_eeprom_slave.pws`, a new 7-bit-address-0x50 serial EEPROM (an address pointer
set by a write, sequential reads, repeated start), and its data memory holds the monitor's 128 bytes (the bytes the monitor sent in the capture, as one fills an emulator
from a dump of the device).

Then it checks three things:

1. at every clock pulse of the capture that belongs to the slave (the acknowledge of an address or of a written byte, every data bit of a read) the chip pulls SDA low exactly
   when the capture's SDA is low there;
2. at every other clock pulse the chip leaves the line alone;
3. sigrok decodes the bus the simulation produced to exactly the annotations it gives for the capture.

| Capture | Samples | Clock pulses checked | Bytes served | Differences | sigrok annotations: capture / simulated bus |
|---|---|---|---|---|---|
| `i2c/edid/samsung_syncmaster203b.sr` | 13,400 at 1 MHz | 1,206 | 128 | 0 | 1,351 / 1,351 identical |
| `i2c/edid/samsung_le46b620r3p.sr` | 80,000 at 500 kHz | 1,197 | 128 | 0 | 1,338 / 1,338 identical |

## The second device: an Ethernet PHY on the management bus

`programs/mdio_phy_slave.pws` is a PHY at MDIO address 1 (IEEE 802.3 clause 22): it recognises the preamble, start, operation and addresses, answers a read of any of its 32 registers (turn-around bit, then
16 data bits driven on MDIO, which it releases afterwards) and stores a write. The captures are a real MAC reading the registers of a real LAN8720A:

| Capture | Samples | Bits of frames checked | Registers served | Differences | sigrok annotations: capture / simulated bus |
|---|---|---|---|---|---|
| `mdio/lan8720a/lan8720a_read_all_plugged.sr` | 25,000 at 12 MHz | 1,024 | 32 (the ID registers 0x0007 and 0xC0F1, link status, ...) | 0 | 2,304 / 2,304 identical |
| `mdio/lan8720a/lan8720a_read_write_read.sr` | 2,500 at 12 MHz | 96 | 1 (a read, a write of 0x8000 to register 0, a read) | 0 | 216 / 216 identical |

The check is the same, with the line push-pull and pulled up (the chip's level while it drives MDIO, the MAC's otherwise): the chip drives MDIO at exactly the bits the PHY did, with the PHY's levels, and
leaves it alone at every other bit. The last read of the second capture returns 0x8000, what was written (the real PHY clears the reset bit a little later; this firmware does not).

All four pass on the RTL and on the netlist of the submitted layout (the netlist run is `tools/emulate_real.py [--kind mdio] --bin gl/vl/emul_gl/replay`); the CI job `fastsim` runs the RTL, and the
`gl_fast` job of the `gds` workflow runs the netlist.

## Devices the host writes to as well: an EEPROM, a clock, an I/O expander, a potentiometer

The first captures only read. `programs/i2c_regfile_slave.pws` is a slave with a writable register file: the first byte of a write sets a pointer, the next bytes are stored at it
and the pointer moves on (inside the 16-byte write page of a 24xx EEPROM, or not at all for a register that is written again and again), a read returns the register at the pointer.
Its address, page size, pointer wrap, increment and "this register is read from that one" (an I/O expander whose pins are wired to its output latches) are assembler parameters
(`.default`, overridden with `-D`). It is the same program for all four devices; only the parameters differ. The recordings (sigrok-dumps again, `tools/real_files.txt`) are of real hosts doing
read, write, read-back:

| Recording | Device | Parameters | Clock pulses checked | Differences | sigrok annotations: recording / simulated bus |
|---|---|---|---|---|---|
| `24aa025uid_seqrndread8_pagewrite8_seqrndread8` | Microchip 24AA025UID EEPROM | page 16 | 288 | 0 | 333 / 333 identical |
| `24aa025uid_seqrndread16_pagewrite16_seqrndread16` | the same | page 16 | 504 | 0 | 573 / 573 identical |
| `24aa025uid_seqrndread32_pagewrite16crosspageboundary_seqrndread32` | the same: a 16-byte page written from the middle of the page, so that it wraps | page 16 | 792 | 0 | 893 / 893 identical |
| `rtc_ds1307_200khz` | Dallas DS1307 clock, seven time registers read seven times | 64 registers | 630 | 0 | 735 / 735 identical |
| `ad5258_write_63_read_100bytes_restart` | AD5258 digital potentiometer: write 0x3F, then read the register 100 times over | no increment | 954 | 0 | 1068 / 1068 identical |
| `mcp23017_counter_init_ab_write_read` | MCP23017 I/O expander counting on its outputs: 254 transactions, a write of the latches then a read of the pins | pins read the latches | 7013 | 0 | 8467 / 8467 identical |

How the device's contents are found, so that nothing is made up: `tools/emulate_real.py --rw` first replays the recording through a model of the register file (pointer, page wrap,
increment, aliased registers). A register that a read returns before anything wrote it gives that register's contents at the start of the recording (this is what the data memory is
filled with); a read of a register that was written earlier is a prediction, and the model counts it as agreeing or disagreeing with what the real device returned. All six recordings
give 0 disagreements (8, 16, 32, 42, 100 and 167 predicted reads), so the model is a description of the real parts and not tuned to the chip. Then the same three checks as above are made
on the chip, and they also include what was written: a page written in the middle wraps within the page in the recording, and the chip returns the same bytes after the wrap.

The recordings of the 24AA025UID are 1.25 s of a 4 MHz logic analyser with the bus idle most of the time; stretches in which neither line changes are cut to 20,000 samples
(`--max-idle`, `emulate_real.py` says so); the sigrok annotations of the full recordings and of the shortened ones are identical for the three EEPROM captures.
These also pass on the netlist of the submitted layout (`tools/emulate_rw_devices.sh PATH/TO/emul/replay`; CI jobs `fastsim` and `gl_fast`).

What this adds to the first two devices: writes, a second kind of bus behaviour (page wrap, a register that does not advance, an aliased read) and four more real parts, on top of
the EDID EEPROM and the PHY. What it still does not show is the same as before: the time scale of the recordings is changed to what the polling firmware can follow, and the
internal write cycle of a real EEPROM (which makes it not answer for a few milliseconds) is not modelled; the host in these recordings waits it out.

## How the time scale is chosen

One sample of the capture is `cps` system clocks, chosen so that the shortest half period of SCL is at least 250 clocks (the slave polls the pins; at the chip's 66.7 MHz that is
a 130 kHz SCL at the fastest). The bus in the simulation therefore runs at about 130 kHz whatever the capture's own speed: the first capture's SCL (100 kHz in life) runs 1.3 times faster, the second's (about 12 kHz) ten times faster, and the MDC of the PHY captures (about 2.4 MHz) 18 times slower. When SCL and SDA change in the
same sample the capture cannot say which came first; the bus is specified so that SDA follows SCL's falling edge (data hold) and precedes its rising edge (setup), and that order is used,
ten clocks apart. (Without it the polling firmware would read a data change that coincides with SCL falling as a START: a master that changes SDA within about 200 ns of SCL falling
would do that to this firmware, because it reads SCL and then SDA about that far apart. The I2C specification allows a data hold of 0 ns in standard mode and real masters usually wait longer, but this is a limit of
polling firmware, and it is stated.)

## What this does and does not show

- It shows that the chip, as a slave (an EEPROM and a PHY), gives the real host the answers the real device gave, at the right times, over the whole transaction, including the repeated start and a
  128-byte sequential read, in two captures from two different hosts.
- It does not show that the chip meets the I2C timing of the real bus in nanoseconds (the capture's time is rescaled, see above), nor anything about silicon.
- The device's data comes from the capture, so it shows the protocol and the timing, not that the chip can invent a monitor's EDID.
