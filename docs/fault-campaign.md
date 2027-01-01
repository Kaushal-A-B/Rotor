# Stuck-at faults on the submitted netlist

Every output pin of every logic cell of the netlist of the submitted layout (`docs/gl_data/submitted_netlist.v.xz`, md5 of the uncompressed file in `submitted_netlist.md5`) is
stuck at 0 and at 1 in turn, and the chip is run against the recorded firmware runs to see whether any output pin of the chip differs from the fault-free netlist.
A fault that makes no pin differ is *not detected*. This tells what the recordings *observe*; it is not a manufacturing test.

**33,896 faultable pins, 67,792 faults, all simulated** (not a sample): the clock tree (408 pins) is left out. Tools: `tools/gl_fast/mkfaults.py`, `faultsim.cpp`, `fault_ci.sh`, `fault_deep_ci.sh`; the cloud
jobs are in `.github/workflows/campaign.yaml`; the result of every fault is in [`gl_data/faults/results.txt.xz`](gl_data/faults/results.txt.xz) (line: fault number `2*pin + stuck value`, `detected` with the run and the clock, or `undetected`; a run written `P3:n` .. `P6:n` is the n-th run of the list of stage 5 (`tools/gl_fast/app_traces.lst` at commit f034d25, 90 runs), stage 6 (`round6_traces.lst`), stage 7 (`round7_traces.lst`) and stage 8 (`round8_traces.lst`), `P3b:n` of the 112 of stage 5b;
the pin numbers are those of `gl_data/faults/faults.tsv.xz`).

## Result

| Stage | Faults it saw | Detected |
|---|---|---|
| 1. 15 blind-protocol runs and two random-stimulus runs (run 52010003762) | 67,792 | 24,383 (36.0%) |
| 2. the faults stage 1 missed, against the 58 runs of the chip's own protocol firmware and two blind runs that use the CRC (run 52081069210) | 43,409 | 20,266 (46.7% of these) |
| 3. the faults stages 1 and 2 missed, against the 13 recorded runs of the probes written from them (`test/test_probe.py`, run 52758470221; three of its 20 chunks did not finish, their faults are in stage 4) | 21,072 (the 2,071 that equal the fault-free circuit are not run) | 7,533 (42.4% of the 17,772 that finished) |
| 4. what was left (13,539: 10,239 undetected after stage 3, 3,300 not finished) against 16 recorded runs (the 13, a transmitter-busy probe, an updated CRC probe, a host-link probe and a run in which every system register holds its own value; run 52783833215) | 13,539 | 4,658 (34.4%) |
| 5. the 8,855 that were still undetected and change the circuit (stages 1 to 4 left 10,952; 2,071 are on tie cells at the level they hold anyway, 26 no input can expose, below) against the 90 recorded runs of the chip's own firmware and probes **whose outputs now include MISO**: the runs of stage 2 compared again, the probes of stages 3 and 4, and the new ones of 1 January (run 53039752775; one chunk of 250 was shut down by the time limit and is stage 5b) | 8,855 | 2,869 (33.3% of the 8,605 that finished) |
| 5b. the 250 of that chunk, against all 112 runs then recorded, in chunks of 50 (run 53085229530) | 250 | 167 (66.8%) |
| 6. what was left (5,736) against 8 runs written from the weak groups: the pin registers read back over MISO after every thread has driven every pin, the pins as the timing unit sampled them, eight more random configurations of the serial unit (run 53073032876) | 5,736 | 675 (11.8%) |
| 7. what was left (5,061) against 8 runs: the serial unit in random configurations on threads 0, 2 and 3 (the receiver tests before used thread 1 only, and each thread has hardware of its own), every thread with a STEP, INIT and TCFG of its own, the mailboxes of all four threads (run 53085696519) | 5,061 | 1,793 (35.4%) |
| 8. what was left (3,268) against 5 runs: every pin register of every thread written with random words and read back, the sampled pins with the host link's pins moving too, every transmit count from 1 to 31 in three modes (run 53091316223) | 3,268 | 451 (13.8%) |
| 9. what was left (2,900) against the last three rounds' 22 runs: eight more random programs that use every word of the program memory (the same words hold other instructions, so other bits of them are used) and every pin as the pin that restarts a thread's bit clock (run 53096736860) | 2,900 | 251 (8.7%) |
| 10. the same 2,900 against one more run: every register that reads back, written with random 16-bit words on every thread (run on e19331b; what it detected beyond stage 9 is counted) | 2,900 | 338 more (11.7%) |
| **together** | 67,792 | **63,384 (93.5%)** |

By kind of cell:

| Cell kind | Faults | Detected | Share |
|---|---|---|---|
| multiplexer | 4,796 | 4,690 | 97.8% |
| latch (the program memory) | 5,120 | 4,870 | 95.1% |
| buffer / delay | 22,068 | 21,195 | 96.0% |
| flip-flop | 5,042 | 5,024 | 99.6% |
| gate | 26,036 | 25,052 | 96.2% |
| inverter | 588 | 543 | 92.3% |
| tie cell | 4,142 | 2,010 | 48.5% |

**2,071 of the faults are the fault-free circuit.** 2,026 tie-high cells hold the reset of a flip-flop high and 45 tie-low cells hold a constant low; stuck at the value they already have, nothing changes.
None of the 2,071 is detected (checked), so: **63,384 of the 65,721 faults that change the circuit are detected (96.4%)**. (After stages 1 and 2 alone it was 44,649, 67.9%; every later stage was written after reading which register groups were weakest, so stages 3 to 8 are adapted to the weak spots, as the mutation probes are to the survivors. Before stage 5, on 31 December, it was 56,840 of 65,721, 86.5%.)

## The weak spot that the first stage showed, and how it was found

The first stage detected 36.0%, and nearly nothing in the serial unit and the CRC unit. The faults were attributed to the register they feed (`tools/gl_fast/attribute_faults.py`, a forward search of the netlist to a named register):

| Register group (netlist faults feeding it) | After stage 1 | After stage 2 | After stages 3 and 4 | After stage 10 |
|---|---|---|---|---|
| `crcs` (CRC state, 9,144) | 0.3% | 68.9% | 92.1% | 98.2% |
| `crcp` (CRC polynomial, 1,890) | 4.8% | 26.1% | 73.2% | 90.6% |
| `regs` (thread registers, 3,886) | 47.1% | 85.9% | 92.2% | 97.6% |
| `phase` (timing accumulators, 2,920) | 23.8% | 87.5% | 92.8% | 94.7% |
| `imem` (program memory, 4,778) | 88.2% | 98.1% | 98.1% | 98.7% |
| `rxd` (receiver data, 892) | 0.7% | 0.9% | 50.3% | 92.3% |
| `rxcfg` (receiver setup, 882) | 1.7% | 3.2% | 69.2% | 92.0% |
| `rxones` (receiver ones counter, 328) | | | 25.0% | 90.2% |
| `txones` (transmitter ones counter, 352) | | | 52.0% | 96.0% |
| `txd` / `txdn` (transmitter data, 1,114 / 870) | 21% / 24% | 36% / 37% | 93.3% / 91.7% | 93.5% / 91.7% |
| `sout`, `soe`, `poe` (timed pin writes) | 18% / 14% / 19% | 47% / 31% / 37% | 63.7% / 62.6% / 62.9% | 71.7% / 78.3% / 76.2% |
| `smp` (pins at the last tick, 840) | | | 46.9% | 90.6% |
| `init_r` (each thread's INIT, 902) | | | 69.7% | 90.6% |
| `tcfg` (each thread's timing configuration, 488) | | | 75.2% | 90.0% |
| `host.result` (1,414) | | | 55.5% | 98.3% |

Why: the blind runs (programs written for sigrok protocol decoders) use the CRC unit in 3 firmwares and the serial receiver in 1, and the CRC state is not visible at a pin unless the
firmware sends it. Toggle coverage (Verilator `--coverage-toggle`) showed that the CRC state toggles in every run, so it was *exercised* but not *observable*. The chip's own protocol firmware
(USB, CAN, HDLC, Ethernet, Modbus, DShot, CRC and bit-stuffing tests) sends CRCs and stuffed frames, and it already ran in the RTL tests (`test/test_model_match.py`) but not at gate level. Those 58 runs (5.49
million clocks) are now exported (`TRACE_DIR=... pytest`, `test/traces/app_traces.tar.xz`), agree with the model on the RTL and on the netlist at every clock, and are replayed in CI.

## What is still not detected, honestly

2,337 faults that change the circuit are not detected by the recorded runs (65,721 that change it, less the 63,384 detected). 26 of them are proved redundant: `tools/gl_fast/fault_redundant.py` takes the netlist as a network of gates between registers, forces one cell output, follows what changes, and lets ABC's SAT sweeping decide whether any output of the logic of one clock can then differ for any input and any register value; for 26 none can (`gl_data/faults/redundant_round1.txt.xz`; the 2,071 tie-cell faults are the other redundant kind). The remaining 2,311 are not shown to be redundant: undetected is not the same as untestable.
The groups where it is worst now: the timed pin-write staging registers (`sout` 72%, `poe` 76%, `soe` 78%: the bits of pins that no pin of the chip shows and that only a `csrr` of the register reads back, and the tick logic that copies them), the host link's shift-in register (`host.shin`, 84%) and the CRC polynomial (`crcp`, 91%).
Each probe of 1 January found that an earlier one had left something out: the receiver tests used thread 1 only, so the other three threads' receivers, ones counters and bit counters were never exercised (stage 7 detected 35% of the faults it saw); the reads of the pin registers were not sent anywhere (stage 6: the host reads them over MISO, which the replays compare only since 1 January); registers that only a `csrr` sees were never written with a full 16-bit word (stage 10). More of that kind would detect more; the ten stages took it from 86.5% to 96.4% of the faults that change the circuit.

## What this does and does not show

- It shows what the recorded runs would notice if the netlist were wrong in one gate output (93.5% of them), with every number reproducible from the results file.
- It does not show how a physical defect behaves (stuck-at is a model), it does not test scan or manufacturing patterns, and it is not coverage of the *design intent*: a fault the firmware never makes visible is
  not found, which is the point of the weak-spot table.
- Every detected fault is detected against the cycle-exact model's pins at a clock, not against a waveform pattern.
