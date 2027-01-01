# Stuck-at faults on the submitted netlist

Every output pin of every logic cell of the netlist of the submitted layout (`docs/gl_data/submitted_netlist.v.xz`, md5 of the uncompressed file in `submitted_netlist.md5`) is
stuck at 0 and at 1 in turn, and the chip is run against the recorded firmware runs to see whether any output pin of the chip differs from the fault-free netlist.
A fault that makes no pin differ is *not detected*. This tells what the recordings *observe*; it is not a manufacturing test.

**33,896 faultable pins, 67,792 faults, all simulated** (not a sample): the clock tree (408 pins) is left out. Tools: `tools/gl_fast/mkfaults.py`, `faultsim.cpp`, `fault_ci.sh`, `fault_deep_ci.sh`; the cloud
jobs are in `.github/workflows/campaign.yaml`; the result of every fault is in [`gl_data/faults/results.txt.xz`](gl_data/faults/results.txt.xz) (line: fault number `2*pin + stuck value`, `detected` with the run and the clock, or `undetected`;
the pin numbers are those of `gl_data/faults/faults.tsv.xz`).

## Result

| Stage | Faults it saw | Detected |
|---|---|---|
| 1. 15 blind-protocol runs and two random-stimulus runs (run 52010003762) | 67,792 | 24,383 (36.0%) |
| 2. the faults stage 1 missed, against the 58 runs of the chip's own protocol firmware and two blind runs that use the CRC (run 52081069210) | 43,409 | 20,266 (46.7% of these) |
| 3. the faults stages 1 and 2 missed, against the 13 recorded runs of the probes written from them (`test/test_probe.py`, run 52758470221; three of its 20 chunks did not finish, their faults are in stage 4) | 21,072 (the 2,071 that equal the fault-free circuit are not run) | 7,533 (42.4% of the 17,772 that finished) |
| 4. what was left (13,539: 10,239 undetected after stage 3, 3,300 not finished) against 16 recorded runs (the 13, a transmitter-busy probe, an updated CRC probe, a host-link probe and a run in which every system register holds its own value; run 52783833215) | 13,539 | 4,658 (34.4%) |
| 5. the 8,855 that change the circuit and were still undetected (stage 1 to 4 left 10,952; less the 2,071 on tie cells and 26 that no input can expose, below) against the 90 recorded runs of the chip's own firmware and probes, **whose outputs now include MISO**: the runs of stage 2 compared again, the probes of stage 3 and 4 too, and the new ones of 1 January (run 53039752775) | 8,855 | S5DET (S5PCT of those that finished) |
| **together** | 67,792 | **TOTDET (TOTPCT)** |

By kind of cell:

| Cell kind | Faults | Detected | Share |
|---|---|---|---|
| multiplexer | 4,796 | 4,412 | 92.0% |
| latch (the program memory) | 5,120 | 4,659 | 91.0% |
| buffer / delay | 22,068 | 19,348 | 87.7% |
| flip-flop | 5,042 | 4,416 | 87.6% |
| gate | 26,036 | 22,023 | 84.6% |
| inverter | 588 | 470 | 79.9% |
| tie cell | 4,142 | 1,512 | 36.5% |

**2,071 of the faults are the fault-free circuit.** 2,026 tie-high cells hold the reset of a flip-flop high and 45 tie-low cells hold a constant low; stuck at the value they already have, nothing changes.
None of the 2,071 is detected (checked), so: **56,840 of the 65,721 faults that change the circuit are detected (86.5%)**. (After stages 1 and 2 alone it was 44,649, 67.9%; the probes of stages 3 and 4 were written after reading which register groups were weakest, so these two stages are adapted to the weak spots, as the mutation probes are to the survivors.)

## The weak spot that the first stage showed, and how it was found

The first stage detected 36.0%, and nearly nothing in the serial unit and the CRC unit. The faults were attributed to the register they feed (`tools/gl_fast/attribute_faults.py`, a forward search of the netlist to a named register):

| Register group (netlist faults feeding it) | After stage 1 | After stage 2 | After stages 3 and 4 |
|---|---|---|---|
| `crcs` (CRC state, 9,144) | 0.3% | 68.9% | 92.1% |
| `crcp` (CRC polynomial, 1,890) | 4.8% | 26.1% | 73.2% |
| `regs` (thread registers, 3,886) | 47.1% | 85.9% | 92.2% |
| `phase` (timing accumulators, 2,920) | 23.8% | 87.5% | 92.8% |
| `imem` (program memory, 4,778) | 88.2% | 98.1% | 98.1% |
| `rxd` (receiver data, 892) | 0.7% | 0.9% | 50.3% |
| `rxcfg` (receiver setup, 882) | 1.7% | 3.2% | 69.2% |
| `rxones` (receiver ones counter, 328) | | | 25.0% |
| `txd` / `txdn` (transmitter data, 1,114 / 870) | 21% / 24% | 36% / 37% | 93.3% / 91.7% |
| `sout`, `soe`, `poe` (timed pin writes) | 18% / 14% / 19% | 47% / 31% / 37% | 63.7% / 62.6% / 62.9% |
| `smp` (pins at the last tick, 840) | | | 46.9% |

Why: the blind runs (programs written for sigrok protocol decoders) use the CRC unit in 3 firmwares and the serial receiver in 1, and the CRC state is not visible at a pin unless the
firmware sends it. Toggle coverage (Verilator `--coverage-toggle`) showed that the CRC state toggles in every run, so it was *exercised* but not *observable*. The chip's own protocol firmware
(USB, CAN, HDLC, Ethernet, Modbus, DShot, CRC and bit-stuffing tests) sends CRCs and stuffed frames, and it already ran in the RTL tests (`test/test_model_match.py`) but not at gate level. Those 58 runs (5.49
million clocks) are now exported (`TRACE_DIR=... pytest`, `test/traces/app_traces.tar.xz`), agree with the model on the RTL and on the netlist at every clock, and are replayed in CI.

## What is still not detected, honestly

8,881 faults that change the circuit are not detected by the recorded runs (65,721 that change it, less the 56,840 detected). They are not shown to be redundant: undetected is not the same as untestable.
The groups where it is worst after the probes: the receiver's ones counter (`rxones`, 25%), the sampled pins (`smp`, 47%), the receiver data word (`rxd`, 50%) and its bit counter (`rxc`, 55%), the transmitter's ones counter (`txones`, 52%) and the host link's result register
(`host.result`, 55%, because the host reads it over MISO, which a replay does not compare). They are the receiver and transmitter bit-stuffing counters and the registers that only a particular pattern on the pins reaches; the receive-and-echo firmware (`programs/rx_echo.pws`) and the ten modes of `test/test_probe.py` reach
them only partly. More stimulus of those kinds would detect more; I have not written it.

## What this does and does not show

- It shows what the recorded runs would notice if the netlist were wrong in one gate output (two thirds of them), with every number reproducible from the results file.
- It does not show how a physical defect behaves (stuck-at is a model), it does not test scan or manufacturing patterns, and it is not coverage of the *design intent*: a fault the firmware never makes visible is
  not found, which is the point of the weak-spot table.
- Every detected fault is detected against the cycle-exact model's pins at a clock, not against a waveform pattern.
