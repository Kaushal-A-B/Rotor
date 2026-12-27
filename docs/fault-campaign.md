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
| **together** | 67,792 | **44,649 (65.9%)** |

By kind of cell:

| Cell kind | Faults | Detected | Share |
|---|---|---|---|
| latch (the program memory) | 5,120 | 4,622 | 90.3% |
| multiplexer | 4,796 | 3,685 | 76.8% |
| buffer / delay | 22,068 | 15,418 | 69.9% |
| gate | 26,036 | 16,488 | 63.3% |
| flip-flop | 5,042 | 3,091 | 61.3% |
| inverter | 588 | 360 | 61.2% |
| tie cell | 4,142 | 985 | 23.8% |

**2,071 of the faults are the fault-free circuit.** 2,026 tie-high cells hold the reset of a flip-flop high and 45 tie-low cells hold a constant low; stuck at the value they already have, nothing changes.
None of the 2,071 is detected (checked), so: 44,649 of the 65,721 faults that change the circuit are detected (67.9%).

## The weak spot that the first stage showed, and how it was found

The first stage detected 36.0%, and nearly nothing in the serial unit and the CRC unit. The faults were attributed to the register they feed (`tools/gl_fast/attribute_faults.py`, a forward search of the netlist to a named register):

| Register group (netlist faults feeding it) | Detected after stage 1 | After stage 2 |
|---|---|---|
| `crcs` (CRC state, 9,144) | 0.3% | 68.9% |
| `crcp` (CRC polynomial, 1,890) | 4.8% | 26.1% |
| `regs` (thread registers, 3,886) | 47.1% | 85.9% |
| `phase` (timing accumulators, 2,920) | 23.8% | 87.5% |
| `imem` (program memory, 4,778) | 88.2% | 98.1% |
| `rxd` (receiver data, 892) | 0.7% | 0.9% |
| `rxcfg` (receiver setup, 882) | 1.7% | 3.2% |
| `txd` / `txdn` (transmitter data, 1,114 / 870) | 21% / 24% | 36% / 37% |
| `sout`, `soe`, `poe` (timed pin writes) | 18% / 14% / 19% | 47% / 31% / 37% |

Why: the blind runs (programs written for sigrok protocol decoders) use the CRC unit in 3 firmwares and the serial receiver in 1, and the CRC state is not visible at a pin unless the
firmware sends it. Toggle coverage (Verilator `--coverage-toggle`) showed that the CRC state toggles in every run, so it was *exercised* but not *observable*. The chip's own protocol firmware
(USB, CAN, HDLC, Ethernet, Modbus, DShot, CRC and bit-stuffing tests) sends CRCs and stuffed frames, and it already ran in the RTL tests (`test/test_model_match.py`) but not at gate level. Those 58 runs (5.49
million clocks) are now exported (`TRACE_DIR=... pytest`, `test/traces/app_traces.tar.xz`), agree with the model on the RTL and on the netlist at every clock, and are replayed in CI.

## What is still not detected, honestly

21,072 faults that change the circuit are not detected by these 75 runs. They are not shown to be redundant: undetected is not the same as untestable. The groups where it is worst, from the table above:
the receiver data and setup registers (`rxd`, `rxcfg`: the receiver is run by the protocol-firmware tests but its received word is rarely driven to a pin), the CRC polynomial register,
and the output-enable and timed-write queues. Those are places where a firmware that receives data of many patterns and sends it back out would detect more. That firmware has not been written.

## What this does and does not show

- It shows what the recorded runs would notice if the netlist were wrong in one gate output (two thirds of them), with every number reproducible from the results file.
- It does not show how a physical defect behaves (stuck-at is a model), it does not test scan or manufacturing patterns, and it is not coverage of the *design intent*: a fault the firmware never makes visible is
  not found, which is the point of the weak-spot table.
- Every detected fault is detected against the cycle-exact model's pins at a clock, not against a waveform pattern.
