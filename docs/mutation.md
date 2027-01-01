# Do the tests notice a broken chip? Mutation testing

A test suite that has never failed proves little. `tools/mutate.py` breaks the RTL one small way at a time and
counts how many broken versions the suite catches.

```
SIGROK_PREFIX=... tools/mutate.py --count 60 --seed 3 --jobs 1 --out docs/mutation_data/campaign3.json
tools/mutate.py --retest docs/mutation_data/campaign3.json   # run the survivors again after adding tests
tools/mutate.py --selftest                                   # checks of the harness itself, with a fake simulator
```

A mutant is one changed token (or one removed statement) on one line of `src/pw_core.v`, `src/pw_host.v` or `src/pw_mem.v`. The
operators are the 15 token swaps of the first version (`==` and `!=`, `&&` and `||`, `&` and `|`, `+` and `-`, `<` and `>=`,
an inversion dropped, a ternary condition negated, a constant bit flipped) and 12 more, added for the third campaign:

| Operator | What it does |
|---|---|
| `delete-nba` | removes a nonblocking assignment `reg <= value;` (an `if` in front of it keeps an empty body) |
| `stuck-at-0`, `stuck-at-1` | the value a register is given is replaced by all zeros or all ones |
| `case-label` | a case item is changed: a named constant (`CSR_`, `OP_`, `H_`) to the next one of its family, a number by one |
| `const-ref` | `== CSR_X` or `!= OP_X` compares with the next constant of the family |
| `slice-msb-1` | `x[7:0]` becomes `x[6:0]` |
| `bitsel+1` | `x[3]` becomes `x[4]` |
| `cmpconst+1`, `cmpconst-1` | the number a comparison uses changes by one (modulo its width) |
| `lt-le`, `gt-ge`, `ge-gt` | the boundary of a comparison moves: `<` to `<=`, `>` to `>=`, `>=` to `>` |

Lines of the form `wire [n:0] x = expr;` are logic and are mutated too (the first version skipped them). `--ops basic` draws only from
the first 15 operators and the first version's line filter. The mutants are drawn at random (a seed fixes the draw) from the
synthesisable lines, not from comments, declarations or simulation-only code. Each must compile; the tool first runs the unmodified design,
under the same 3 GB memory cap as every mutant, to be sure the first stage passes (without that check, a broken harness kills every
mutant and looks like a perfect score, which is what the first version of this tool did). The mutant then goes through five stages,
fastest first, and the first failing test kills it: the core tests, memory, serial unit, the full core suite, the protocol suite.

There are three outcomes. A mutant is **killed** when a test fails, or when a stage runs into its time limit (the mutant loops). It
**survived** when all five stages ran to the end and passed. It **did not finish** when a stage ended without a usable result file and
without hitting its time limit (simulator crash, the memory cap, make failing, a result file with no test in it): that says nothing about
the tests and is never counted as a kill. Until the third campaign such a mutant was recorded as killed, the control run did not have the
memory cap, and the result file of the previous stage was not removed, so a stage that crashed could even have counted as passed. The
`--selftest` option drives the stage logic with a fake `make` (crash, crash in the second stage, empty result file, failing test, hang,
passing) and checks that each is classified as above and that a control run with a broken `make` is reported as FAIL.

## First and second campaign: what can and cannot be checked

The raw results of these two campaigns were not kept: the repository's `mutation.json` is a four-entry retest of survivors, not
either campaign. The RTL and the tool have changed since (the candidate pool is not the same, so the seeds no longer draw the same
mutants), so the numbers below are the maintainer's record, not something a reader can audit or regenerate. In both, survivors were
called equivalent or dead by reading the line; none was proved. The control run of that version of the tool had no memory cap, and a
mutant whose simulation did not finish was counted as killed (one in the second campaign is known to be of that kind, see below).
Read the two sections as history. The third campaign is the one with archived data (`docs/mutation_data/`), run after all the changes.

## First campaign: 40 mutants, seed 1

33 were caught (82%). Seven survived. Reading them:

| Survivor | What it was | What was done |
|---|---|---|
| `pw_core.v` host reset sets `rx_eop` | nothing read the serial flags after a host reset of a thread | new test: SUS is 0 after `PCRST` |
| `pw_core.v` reset sets `rx_err` | nothing read the serial flags right after the chip reset | new test: SUS and TSTAT are 0 after reset |
| `pw_core.v` writing a 1 to SUS bit 4 sets the error flag instead of clearing it | nothing cleared the error flag | new test: the flag is set by a stuffing error and cleared by writing a 1 |
| `pw_core.v` TCFG write reloads the bit clock's phase when the clock is already running | nothing rewrote TCFG while the clock ran | new test: the tick grid stays exact across a TCFG rewrite |
| `pw_host.v` command strobe condition `&&` to `||` | equivalent: the count is 32 only in the cycle the chip select rises | none, no behaviour differs |
| `pw_core.v` host page register condition | dead logic: the page register (`RAMP`) has had no effect since the data memory became one 256-word SRAM | none |
| `pw_mem.v` tie of the SRAM macro's BIST clock | equivalent: BIST is disabled | none |

The four test gaps are the real result: before this, a wrong reset value or a wrong flag-clear in the serial unit would not
have failed any test. After the new tests those four mutants are caught: **37 of 40 (92%), and the other three are
equivalent or dead logic**.

## Second campaign: 30 mutants, seed 2

26 were caught (86%). Four survived. Reading them:

| Survivor | What it was | What was done |
|---|---|---|
| `pw_core.v` host command clears the late flag | `h_late = cmd_pulse \| (cmd == H_CLRLATE) & ...`: every host command cleared every thread's late flag. The old late-flag test hid it, because its thread kept running and set the flag again at once | new test: a thread that goes late once and stops its own bit clock keeps the flag through a STAT read, another host command and CLRLATE for other threads, and loses it only to its own CLRLATE |
| `pw_core.v` transmitter sets TOE's bit to 0 | the transmitter switches its pin's output enable on in `POE` and `TOE`; a later `TOUT` write copies `TOE` into `POE` at the next tick, which released the pin. No test wrote `TOUT` after sending | new test: the pin stays driven after a `TOUT` write that follows a transmission |
| `pw_core.v` reset value of the transmit level | equivalent: the level is read only while the transmitter is active, and it is written in the same cycle it becomes active | none |
| `pw_core.v` reset value of the host RAM read strobe | judged equivalent by reading: a one-clock level on a strobe that nothing is waiting for in the cycle after reset (not proven) | none |

After the two new tests those two are caught: **28 of 30 (93%)**, and the other two are equivalent. One of the 26 was caught only because the mutant did not finish: it turned `i = i + 1` in a loop into `i = i - 1`, the simulation never
ended, and its memory grew until the 3 GB cap the tool now gives each mutant stopped it. A runaway mutant of this kind, not proven to be
this one, is the likely cause of three out-of-memory kills of the machine we build on during the first runs of this tool, before it had
the cap (it now also writes no waveform file). It is counted as caught: a design whose tests never finish is a broken design.

Across the first two campaigns: 70 mutants, 59 caught at first, six real test gaps found and closed, and the rest equivalent or dead logic.

## Third campaign (fresh seed, current RTL, nothing adapted afterwards)

Run on the RTL of git commit `9ed6333` (sha256 of the sources in `docs/mutation_data/README.md`), with the tests as they stood, seed 3,
60 mutants, all 27 operators, the memory cap on every simulation including the control run (which passed all five stages, 53 tests).
Nothing was added to the tests or the RTL because of these results: this is the unadapted score. The draw
(`tools/mutate.py --list --count 60 --seed 3`) has 14 `delete-nba`, 11 `stuck-at-0/1`, 5 `case-label`, 3 `const-ref`, 2 `slice-msb-1`,
1 `bitsel+1`, 1 `lt-le` and 23 of the old token swaps. `cmpconst+1`, `cmpconst-1`, `gt-ge` and `ge-gt` (38 of the 1310 candidates)
were not drawn, so they are not measured. Raw data, command lines and checksums: `docs/mutation_data/`.

**Unadapted score: 50 of 60 mutants killed (83.3%; 95% interval about 72% to 91%), 10 survived, 0 did not finish.** This is lower than
the 92 to 93% of the first two campaigns, which was measured after tests were added for the survivors. One survivor is proved equivalent,
so the score of the tests on mutants that change behaviour is 50 of 59 (84.7%); the other nine are not proved equivalent.

| Operators | Killed |
|---|---|
| the 15 old token swaps (23 mutants) | 22 of 23 (96%) |
| the 12 new operators (37 mutants) | 28 of 37 (76%) |
| of these `delete-nba` / `stuck-at-1` / `stuck-at-0` | 10 of 14 / 6 of 9 / 2 of 2 |
| `case-label`, `const-ref`, `slice-msb-1` | 5 of 5, 3 of 3, 2 of 2 |
| `bitsel+1`, `lt-le` | 0 of 1, 0 of 1 |

The new operators find more: seven of the ten survivors come from them. Deleted assignments and stuck-at values on reset and flag logic
are what the tests miss; the per-operator table for every operator is in `python3 docs/mutation_data/summarize.py docs/mutation_data/campaign3.json`.

### The survivors

Each was checked with `docs/mutation_data/prove_equiv.sh` (one SAT call over the register-cut miter of original and mutant; see the
README there). `EQUIVALENT` is a proof. `NOT-PROVEN` means the logic differs for some register values, and the "reachable?" column is then
my reading of the RTL, not a proof.

| # | Mutant | Yosys | Verdict |
|---|---|---|---|
| 21 | `pw_core.v:380` reset loop `i < 4` becomes `i <= 4` | `EQUIVALENT` | **equivalent**: the extra pass writes `pc[4]` and `lr[4]`, which do not exist |
| 8 | `pw_core.v:379` reset value of `flag` is 1111 | `NOT-PROVEN`, 4 flag bits differ | **test gap**: a host RDPC after reset returns the flag, and a `BT`/`BF` before any test branches on it. Smallest test: after reset RDPC of each thread has flag 0 |
| 16 | `pw_core.v:713` `rx_prev <= res3[13]` instead of `res3[12]` (the idle level written with RXCFG) | `NOT-PROVEN` | **test gap**: reachable with RXCFG bits 12 and 13 different. Smallest test: receive an NRZI frame after an RXCFG whose bit 12 is 1 and bit 13 is 0 (and the reverse); the first decoded bit depends on the idle level |
| 35 | `pw_core.v:662` the receive-overrun error is never set (`if (rx_full[g])` has no body) | `NOT-PROVEN`, `rx_err` differs | **test gap**: a word arrives while the previous one is unread. Smallest test: receive two words without reading RXD or clearing the flag; SUS bit 4 must be set |
| 42 | `pw_core.v:395` host PCRST no longer clears `lr` | `NOT-PROVEN`, `lr` differs | **test gap**: Smallest test: a thread does CALL, the host PCRSTs it and starts it at a RET; it must return to address 0 |
| 30 | `pw_core.v:204` `v2` has no reset | `NOT-PROVEN` | not provable equivalent without reachability: `v2 <= v1 & ~d_repl1` every cycle and `v1` is reset in the same reset, so `v2` is 0 after the second reset clock. It differs only for a reset pulse of one clock. Equivalent for any reset of two or more clocks (not proved; the chip's reset is not constrained in the proof) |
| 29 | `pw_core.v:446` reset value of `hr_rd1` is 1 | `NOT-PROVEN`, `hr_rd1` differs | not provable equivalent without reachability: it makes `cmd_rdl` pulse two clocks after reset, a read-data strobe the host link is not waiting for (as in the second campaign; still not proved). A test would need to watch `cmd_rdl` right after reset |
| 19 | `pw_core.v:583` reset value of `txlast` is 1 | `NOT-PROVEN`, 4 bits differ | not provable equivalent without reachability: `txlast` is read only under `tx_act` or after a stuffing run (`pw_core.v:532,635`) and is written whenever a bit is sent, so the reset value looks unreachable to the program; a SAT check without reachability cannot show that |
| 18 | `pw_core.v:357` `crc_v5` is not reset | `NOT-PROVEN`, `crc_v5` differs | not provable equivalent: in simulation the unset flop is X and `if (crc_v5 ...)` takes the false branch, so no RTL test can see it; in silicon `crc_v5` powers up with an unknown value for the first clock after reset and may write `crcs` (`pw_core.v:739`). Needs a gate-level or X-aware check, not a test idea |
| 47 | `pw_mem.v:97` the SRAM macro's `A_BIST_MEN` is tied to 1 | `NOT-PROVEN` (the macro is a black box, its pin differs) | not provable in this tool: BIST is off (`A_BIST_EN` is 0), so the pin should have no effect; that is a property of the macro, not of this RTL |

Four real test gaps (8, 16, 35, 42), all in the serial unit and host-command reset paths; the first two campaigns' six gaps were in the same
area (flags and resets of the serial unit). After the campaign was archived (commit `c84dc0e`) three tests were added to `test/test_serial.py`; gaps 8 and 42 share the first (`test_reset_values_and_host_reset_of_flag_and_link_register`, `test_receiver_overrun_flag`,
`test_receiver_idle_level_is_bit_12_of_rxcfg`). They pass on the unmodified RTL and each fails on the mutants it was written for:
I built mutants 8, 16, 35 and 42 with `docs/mutation_data/mutant_src.py` and ran the new tests on each (8 and 42 fail the first,
16 the third, 35 the second). The score of 50 of 60 above is the score before these tests and is the one to quote; the tests were
not run against the other five unproved survivors, which no test idea reaches.

### How much to trust the equivalence check

The check was tested on killed mutants: each must be `NOT-PROVEN`. All of those run (ids 0 to 3, 10 to 12, 20, 40 and any of 13 to 15
that finished, logs in `docs/mutation_data/equiv/`) are. The first version of the check had `-ignore_gold_x` on the miter. With Yosys 0.33's
`sat` that skips every output bit whose original value is 0 (an undefined bit is modelled as 0), and the check called a killed mutant
(`if (rcons) rx_full <= 1'b1`, killed by `test_usb_low_speed_receive`) `EQUIVALENT`, although the unmodified design compared with itself
passed. The comparison with the campaign's kill exposed it. With the option removed all killed mutants tried are `NOT-PROVEN`. Dead
branches of the synthesised logic contain undefined constants; they are identical in original and mutant and are treated as 0 in both.
A mutant that removes a register altogether cannot be matched by name and is reported `NOT-PROVEN`.

## The large campaign: every mutant of the RTL, in the cloud

The campaigns above ran the cocotb tests on hand-drawn samples. This one runs **all 7,190 mutants** that `tools/mutate_fast.py` makes of `src/pw_core.v`, `src/pw_host.v` and `src/pw_mem.v`
(the 27 operators of `tools/mutate.py` plus 15 more: literals, operand replacement, variable replacement, stuck-at values, constant comparisons) as parallel CI jobs
([`campaign.yaml`](../.github/workflows/campaign.yaml); the data is in [`mutation_data/fast/`](mutation_data/fast/), the tally script is `mutation_data/fast/merge.py`). A mutant goes
through the stages below, in order, and is killed by the first that sees a difference in an output pin of the chip:

| Stage | What it runs | Killed |
|---|---|---|
| 1. recorded runs | the 29 blind-protocol runs the fast simulator uses, then random firmware at gen-2 stimulus (3 random-program runs of 1.5M clocks), as in `tools/gl_fast/README.md` | 4,136 of 6,063 valid (68.2%) in the first pass |
| 2. deep random stimulus | 8 random-program runs of 4M clocks and 16 firmware runs of 3M clocks, on the 1,927 survivors | 863 |
| 3. the repository's cocotb suite | `test`, `test_memory`, `test_serial`, `test_protocols` (the five stages of `tools/mutate_cocotb_fast.py`), on the 1,064 survivors | 413 |
| 4. 58 more recorded runs | the chip's own protocol firmware (USB, CAN, HDLC, Ethernet, Modbus, DShot, CRC, bit stuffing, memory, I2C ...), exported from `test/test_model_match.py`, on the 712 survivors that were not yet judged by them | 31 |
| 5. probes written from the survivors (round 1, 30 December) | 13 new recorded runs from `test/test_probe.py`: the receiver in 10 modes (plain, NRZI, stuffing removed with the USB, HDLC and CAN rules, a differential pair with end of packet, errors injected) with every word echoed back by the transmitter (`programs/rx_echo.pws`), the state after reset sent out of every thread, the CRC unit with four polynomials at once, every output pin timed and immediate with its output enable | 84 of the 556 that no stage had killed or proved equivalent |
| 6. probes, round 2 | 3 more runs (the host link with frames of 1 to 130 clocks, the transmitter's busy flag with a stuffed bit still owed in 7 stuffing modes and every tail, the CRC unit with every bit count from 1 to 16) and a test that resets the chip in the middle of a run and compares what it does afterwards with a fresh chip; the comparison of the probes with the model in the cocotb bench also looks at the registers' state at the end | 97 of the 409 left |
| 7. probes, round 3 | a run in which every system register of every thread holds a value of its own and is read back | 21 of the 305 left |
| 8. random runs with resets in the middle (1 January) | the random-stimulus generator of `tools/gl_fast/stim.h` gets a third mode (`gen 3`): a reset every 3,000 to 150,000 clocks, for one clock in three or up to 60, with the host link's pins left in any of their eight states and a frame under way dropped; 10 runs of 1.5M clocks per mutant, against the original | 14 of the 284 left (the reset of `v2`, `v3`, `flag`, the host link's `sck_s` and `shout`) |
| 9. the serial unit in random configurations | four runs (16 configurations) of `test/test_probe.py` with every bit of `RXCFG`, `TXCFG`, `SCFG` and `TCFG` drawn at random and random lines (runs of ones and zeros, a differential pair, end of packet), echoed back; compared with the model | 7 (stuffing together with Manchester coding) |
| 10. the CRC unit with every bit count | random polynomials, start values and 30 different bit counts out of 0 to 31 (the count register is 5 bits wide; the unit takes at most 16), the upper half of the polynomial written before the lower one as well as after | 10 (the clamps of the second and third step, the write of `CRCPL`) |
| 11. MISO compared | the recorded runs now carry the host link's MISO as the RTL drove it (`M` line of the trace format), so that what the host reads back is compared too | 1 |
| 12. flags, host commands and pin registers | what a write to `TSTAT`, `SUS` and `RXCFG` clears; the host's `CLRLATE`; four threads streaming through the data memory while the host reads and writes it; the complement pin of the transmitter, its output enable and a staged `TOE` write after a transmission; odd host frames (SCK still high when CS_N rises, commands that do not exist, a reset in the middle of a frame, a reset in the clock of a program-memory write) | 15 + 8 + 4 |
| 13. a word after a halt | a halted thread's slot keeps fetching the word after its `halt`; 62 runs with every CSR read and written there | 1 (`crcin_c` without its valid flag) |
| 14. deep random runs with resets | the 227 survivors against 24 random-program runs of 3M clocks with resets in the middle and 16 firmware runs of 3M clocks (cloud, phase 2 of `campaign.yaml`) | 2 (the reset of `v1`) |
| the tie-offs of the SRAM macro | `test_the_sram_macro_is_wired_for_normal_use` (cocotb, in the probe stage of `tools/mutate.py`) reads `A_DLY`, `A_BIST_EN` and `A_BM` where they enter the macro | 1 (`A_DLY` tied low) |
| the pieces that CI lost | shard 16 of the first pass and the shard 36 of stage 4 were shut down under the runner (the runner reported "received a shutdown signal", three times, after about 6 minutes); their mutants were run again in small pieces or one by one here, each with the same stages | 169 + 28 + 27 deep + 12 cocotb |

**Result: 5,943 of 6,308 mutants of code that is in the chip killed (94.2%), 211 more proved equivalent, 154 neither killed nor proved equivalent** (on 31 December: 5,880, 93.2%, 144 and 284). 823 mutants do not build and are not counted (815 do not build in Verilator, 8 more in Icarus), and 59 more are in the `PW_BEHAV` branch of `src/pw_mem.v`, the behavioural memory that only the formal flow uses and that no simulation here builds: they cannot be killed and are not counted either. `python3 docs/mutation_data/fast/merge.py` prints all of this from the stage files in `mutation_data/fast/`. (Before the probes of rounds 1 to 3, written from the survivors on 30 December, the figure was 5,679 of 6,316, 89.9%.)

Why the new recorded runs matter less than the earlier stages: they were added after the fault campaign showed that the serial and CRC units were hardly observed by the blind runs
(see [fault-campaign.md](fault-campaign.md)); of the survivors of the first three stages they killed only 31 of 712, so the survivors are not mainly a lack of firmware.

### The survivors, and which of them are the same circuit

Three kinds of proof settle a survivor.

1. **The register-cut proof** (`tools/mut_equiv.py`, `mutation_data/prove_equiv.sh`): original and mutant are synthesised the same way, their registers matched by name and cut out, and one SAT call shows whether the logic between the cuts is the same for every value of inputs and registers. Each CI job first checks the check: the original against itself must come out `EQUIVALENT` and mutants 176 and 76 (killed by the tests) must come out `NOT-PROVEN`. It settled 81 mutants, and 63 more with the thread counters taken as one counter (below).
2. **The model checker, for the host link** (`tools/host_equiv.py`, 1 January): `src/pw_host.v` is small (about 120 flip-flops), so ABC's property-directed reachability decides, for the host link alone, whether *any* input sequence from reset (with a reset at any time, and any levels on the three host pins) makes the original and the mutant differ in what the core can see: MISO, the command strobe, and the command, address and data when there is a strobe. It settled **54 of the 57** host-link survivors as equivalent; the other three it separated from the original (the SCK level when CS_N rises; a command byte with its high bit set; the shift register's top bit), and the host-link test added for exactly that (`test_host_link_odd_frames_and_resets_in_the_middle_of_one`) kills those three. The checker is checked too: a mutant that the tests kill must come out `NOT-EQUIVALENT` (it does, for the eleven host-link mutants that the random resets and the odd-frame test killed), and the tool's one environment assumption is proved in `mutation_data/prove_host_spacing.sh` (the host link never gives two command strobes, or a strobe after a reset, within 32 clocks: the strobe needs a frame of 32 SCK edges). Three more assumptions are listed in the tool: reset is low for the first two clocks (the chip's reset synchroniser does that), the core's late-read strobe comes only within five clocks after a strobe, and a strobe of command 0 does nothing (every use of `cmd_pulse` in `pw_core.v` is ANDed with a comparison with a nonzero command; this one is read from the RTL, not proved).
3. **The SRAM macro's BIST pins** (`mutation_data/prove_macro_tieoffs.sh`): the macro's behavioural model puts a multiplexer on every BIST pin, selected by `A_BIST_EN`, which `src/pw_mem.v` ties low. Yosys folds the multiplexers away and nothing reads the pins any more; 13 mutants of their tie-offs are the same circuit. (With `A_BIST_EN` high the same script fails, as it should.)

| | Survivors | Of which |
|---|---|---|
| `EQUIVALENT` (a proof: the mutant is the same circuit) | **211** (and the 59 in the `PW_BEHAV` branch) | 81 by the register-cut proof, 63 more with the counters as one counter, 54 by the model checker on the host link, 13 for the SRAM macro's BIST pins |
| `NOT-PROVEN` and not killed | **154** | 151 in `pw_core.v` and 3 in `pw_mem.v` (the words the program memory returns above its last word); the host link has none left; the model checker settled none of them (see the correction below) |

Excluding the proven-equivalent ones, **5,943 of 5,943 + 154 = 6,097 mutants that change the circuit or are not proven equal to it are killed (97.5%).**

**A correction about the model checker.** The first runs of the checker reported the core's mutants "equivalent" within two minutes each. They were not: the way the miter was written to a BLIF file left the constant 1 undriven, ABC read it as 0, and a monitor flop (`viol <= 1`, with no initial value) was folded into a constant. A mutant that the tests kill came out equivalent, which is how it showed. With both fixed, the host link's proofs (above) held up and the core's did not exist: `tools/core_equiv.py` (the same miter for `pw_core.v`, memories cut out, about 4,500 flip-flops) was run in the cloud for up to 90 minutes per mutant (`campaign.yaml`, phase 7; `mutation_data/fast/core_model_checker.jsonl.xz`): of the 148 mutants that finished, **125 are `UNKNOWN` (out of time), 23 are `NOT-EQUIVALENT` and none is `EQUIVALENT`**. The 23 are on lines 413, 423, 446, 455, 471 and 479; three of them are mutants that the tests killed (the `iw_go` reset term, the reset of `v1`), so the checker does find real differences. The others differ at the core's interface for input values that I had not restricted (the host link's command registers change between strobes in the checker, which the real link does not do; a spurious read of data memory word 0 after reset is a difference in the request, not in any pin): I have not checked those on the chip, and I count none of the 23 as killed or as equivalent. So the core's 154 survivors rest on reading, as the table below says.

**Counting the four thread-number counters as one.** `pw_core.v` keeps the number of the thread of each pipeline stage in eight 2-bit registers that count in step (so that no single net drives the whole die). A mutant that swaps one copy for another is the same circuit, but the register-cut proof treats every register as free and cannot see it.
`tools/canon_counters.py` rewrites the counters as one counter and wires, `docs/mutation_data/prove_counters.sh` proves (all 65,536 states of the eight registers, in Icarus, in the formal CI job) that the rewritten block gives exactly the same signals every clock, and `tools/mut_equiv.py --canon` repeats the proof of the mutant against the rewritten original. It proved 63 of the 556 equivalent.

**`NOT-PROVEN` is not "a bug the tests miss".** `python3 docs/mutation_data/classify_open.py` sorts the 154 by why they are thought to be the same circuit; these are my reading of the RTL, not proofs:

| Class | Mutants | Reason |
|---|---|---|
| a copy of the thread number | 25 | an operand is replaced by another register that holds the thread number of the same stage (the counters count in step, and `crc_t4` and `crc_t5` follow them one and two clocks behind): the same value from two clocks after a reset, and nothing reads it before |
| the CRC unit's later stages | 22 | a reset value of 1 in a valid flag updates the CRC state of one thread with a zero polynomial and a zero state, which stays zero; a copy of the thread number is read only under the valid flag |
| a value that is not used | 19 | a default or a gate that cannot matter: `res` and `fval` are used only with `we` and `setf`; `ir1` only with `v1`, which `iw_d` clears; `hq` is read one clock after it is captured; `cmd_rdata` only with a read strobe |
| a reset value written or gated before it is read | 22 | a strobe or a data register of a unit whose state flags are reset too; the host reset of a thread clears the same registers a second time |
| the late flag, the tick and the pin logic | 16 | a term that the neighbouring logic makes redundant |
| the stuffing counters | 27 | the ones counter never passes the stuffing length (a stuffed bit is sent as soon as it is reached and restarts the count) and is cleared while stuffing is off |
| the reset of the pin synchroniser | 17 | the three flip-flops that carry an input pin are cleared in reset; a different value is gone three clocks later, and a thread cannot run before a command arrives |
| the data pointer's increment beside a host access | 3 | 19 clocks of such a collision in the streaming probe show no difference at a pin |
| the program memory above its last word | 3 | the word 0, 1, 0xFFFF or 0x8000 is a NOP, a NOP, `csrw r7, 31` (no such CSR) and `shli r0, 0` |

What was done to them besides the probes above: 24 random-program runs of 3M clocks *with resets in the middle of the run* (72M clocks) and 16 firmware runs of 3M clocks against each of the 227 that were left then, in the cloud (phase 2 of `campaign.yaml`); two more died (the reset of `v1`), 225 did not. And the model checker (phase 7), which did not finish on any.

### What a reader should take from this

- The number to quote is "94.2% of 6,308 mutants killed, 211 more proved equivalent, 154 not killed and not proven equivalent" (on 31 December it was 93.2%, 144 and 284).
- It is the first campaign that covers every mutant instead of a sample, so it has no sampling error, but it is the score of *these* 42 operators.
- The stages were added one after another as survivors were looked at, so the later stages are adapted to the survivors, and the probes of rounds 1 to 3 and of 1 January most of all (they were written by reading which lines survived, and the model checker's counterexamples for three of them). The earlier campaigns showed the same effect: 83% unadapted, 92 to 93% after tests were added. It is not a fresh unadapted score; the third campaign's 50 of 60 is, and the unadapted score of this campaign is the 89.9% before the probes.
- The mutants were run on the RTL, and with a few exceptions with the fast simulator, which agrees with the cocotb simulation on every recorded run (`tools/gl_fast/`).
- `src/pw_mem.v` has two implementations (latch array and behavioural); the 59 mutants of the `PW_BEHAV` branch are in code the real chip does not contain, and are left out of the score above.

## What this does not show

Mutation testing measures the tests against small edits of the RTL, not against every possible bug, and it ran
on the RTL simulation, not on the netlist. The operators change one token or one statement; a bug that needs two coordinated changes,
a missing feature or a wrong specification is not a mutant. The score depends on the operators: the same tests score lower on the
12 operators added for the third campaign than on the 15 old ones (see the per-operator table there). Survivors of the first two
campaigns were judged by reading; in the third they are checked with Yosys, and a mutant is called equivalent only when that check
proves it. The formal proofs (`formal/`) cover thread isolation and pin timing separately.
