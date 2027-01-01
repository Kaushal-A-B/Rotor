# Fast simulation of the chip, RTL and netlist (Verilator)

The gate-level tests of the Tiny Tapeout flow run in Icarus Verilog at about 150 clocks per second. These tools run the same netlist, the one of the
submitted layout, in Verilator at about 150,000 clocks per second (RTL: 800,000), which is what makes billions of clocks of firmware on the netlist possible.

| File | What it is |
|---|---|
| `mkcells.py` | Verilator cannot read the IHP cells' user-defined primitives. This turns the library's own cell models into plain modules (their gate primitives kept as they are; the five primitives, latch, latch with reset, flip-flop with reset and the two multiplexers, written out as small behavioural modules with the function of their tables) for the cells a netlist uses |
| `build.sh` | `build.sh rtl OUT` or `build.sh gl OUT NETLIST.v CELLS.v`: builds a harness (`HARNESS=file.cpp`, default `replay.cpp`) against the RTL or the netlist. The SRAM macro is the IHP behavioural model (`test/sram_model`), the same as in the Icarus tests |
| `export_dump.py`, `trace.h`, `replay.cpp` | a recorded run of the blind bench (host frames, input-pin changes, the Python model's output pins at every change) played into the chip, compared with the model at every clock, as `test/test_blind_replay.py` does in cocotb |
| `test/traces/app_traces.tar.xz` | 120 more recorded runs (20.1 million clocks), of the chip's own protocol firmware (USB, CAN, HDLC, Ethernet, Modbus, DShot, CRC and stuffing tests, ...) and of the probes of `test/test_probe.py` (the receiver in every mode, the serial unit in random configurations on all four threads, the CRC unit with every bit count, every pin from every thread, every program word, the flags the CSR writes clear, the host link's odd frames, ...), written by `test/test_model_match.py` (or by the probe itself, for the three runs that reset the chip in the middle, which the model does not know) when the environment variable `TRACE_DIR` is set. Same file format, plus `J cycle ui uio` lines (the whole input pins as the chip saw them at that clock), `R cycle level` (rst_n), `M` (the `O` lines include uo[7], the host link's MISO, as the RTL drove it) and `O cycle uo uio oe` (the chip's output pins). 0 differences on the RTL and on the submitted netlist (the CI job `gl_fast` replays all of them). They exercise the serial unit and the CRC unit, which the blind runs hardly use (see `docs/fault-campaign.md`) |
| `lockstep.cpp`, `soak.sh`, `soak_one.sh` | random stimulus (random programs and host commands, or the host frames of a recorded run with random input pins; `+gen=3` also resets the chip in the middle of the run, with the host link's pins in any state) run on the RTL build and on the netlist build; each prints a hash of every output pin at every clock, and the two must be identical |
| `mutrun.cpp` | both of the above in one binary, for the mutation campaign (`tools/mutate_fast.py`) |
| `emul.cpp` | a recorded I2C master played against the chip as the slave, with the bus closed in the simulation (`tools/emulate_real.py`) |
| `mkfaults.py`, `faultsim.cpp` | stuck-at faults on every output pin of every logic cell of the netlist, by a mask the harness sets |

```
tools/gl_fast/build.sh rtl gl/vl/rtl                                         # RTL replayer
python3 tools/gl_fast/mkcells.py $PDK/.../sg13cmos5l_stdcell.v test/gate_level_netlist.v > gl/vl/cells_vl.v
tools/gl_fast/build.sh gl gl/vl/gl test/gate_level_netlist.v gl/vl/cells_vl.v # netlist replayer
mkdir -p gl/txt gl/apptr && tar xJf test/traces/run_traces.tar.xz -C gl/txt && tar xJf test/traces/app_traces.tar.xz -C gl/apptr
gl/vl/gl/replay gl/txt/*.txt gl/apptr/*.txt                                   # 236 recorded runs, 104.1 million clocks
```

The harness applies every input just after a clock edge and reads the outputs just before the next one, which is what the cocotb bench sees. Verilator is
two-valued: a flip-flop or latch that nothing has written starts at 0, where the Icarus simulation of the netlist shows X. That is why the one run whose firmware reads a word the host
never wrote (`tdm_audio`, see `docs/gatelevel-replay.md`) needs a named exception in Icarus and none here. The cell models are the IHP ones with zero delay, so this, like the Icarus run,
is functional gate-level simulation, not a timing simulation.
