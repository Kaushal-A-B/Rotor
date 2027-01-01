#!/usr/bin/env python3
"""Sort the mutants that no test killed and no proof settled by why they are (or are thought to be) the same circuit, and print a table.

    python3 docs/mutation_data/classify_open.py [OPEN.json]       (default: the survivors that docs/mutation_data/fast/merge.py leaves open; the classes are my reading of the RTL, not proofs)

Each class below is a reason, given by the line of the RTL the mutant changes. The reasons were checked against the code, not by a tool; a class that a later proof settles drops out of the list.
"""
import collections, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLASSES = [
    # (name, file, lines, reason)
    ("copy of the thread number", "pw_core.v", list(range(139, 200)) + list(range(201, 203)) + list(range(225, 250)),
     "an operand is replaced by another register that holds the thread number of the same stage (the counters count in step, `docs/mutation_data/prove_counters.sh`; `crc_t4` and `crc_t5` follow them one and two clocks behind): the same value once the chip has run two clocks after a reset, and nothing reads it before"),
    ("CRC pipeline", "pw_core.v", list(range(343, 366)) + [738, 739],
     "the valid flags and thread copies of the CRC unit's two later stages: a reset value of 1 updates the CRC state of one thread with a zero polynomial and a zero state (it stays zero); a copy of the thread number is read only under the valid flag, when it equals the counter it is replaced by"),
    ("value that is not used", "pw_core.v", [266, 413, 422, 423, 424, 437, 455, 471, 479],
     "a default value, a gate or a strobe term that cannot matter: `res` and `fval` are used only with `we`/`setf`; `ir1` is used only with `v1`, which `iw_d` clears; `hq` is read one clock after the clock it is captured in; `cmd_rdata` only with a read strobe; `PINOWN` writes the same value again until the next command"),
    ("reset value written or gated before it is read", "pw_core.v", [446, 577, 579, 581, 583, 748, 750],
     "the reset value of a strobe or of a data register of a unit whose state flags are reset too: `hr_*` start a read of data memory word 0 or a late-read strobe with command 0; the serial unit's data registers are overwritten before `tx_act` or `r_en` lets anything use them; the host reset of a thread clears the same registers"),
    ("late flag, tick and pin logic", "pw_core.v", [506, 507, 592, 603, 652, 669],
     "a term that is redundant given what the neighbouring logic guarantees (a halted thread's instruction has no valid flag; the receiver's stuffing check compares with a bit that is 1 in every mode that has the check; `trun` is 1 whenever the branch it guards is reached)"),
    ("stuffing counters", "pw_core.v", [528, 530, 532, 542, 557],
     "the ones counter never passes the stuffing length (a stuffed bit is sent as soon as it is reached and restarts the count) and is cleared while stuffing is off; a condition on Manchester or on the transmitter being active that is redundant with it"),
    ("reset of the pin synchroniser", "pw_core.v", [60, 61, 62, 63],
     "the three flip-flops that carry each input pin are cleared in reset; a different reset value is gone three clocks after the reset is released, and no thread can run before the host has sent a command (32 clocks at the least: `docs/mutation_data/prove_host_spacing.sh`)"),
    ("pointer increment beside a host access", "pw_core.v", [737],
     "the data pointer's increment is held back in a clock where a host access takes the port and the thread's instruction is replayed; the replay of a host access among four streaming threads (19 such clocks in `test_host_ram_accesses_among_four_streaming_threads`) shows no difference at a pin, and the variants replace the thread number by a copy or drop the hold"),
    ("program memory above its last word", "pw_mem.v", [56],
     "returns the word 0, 1, 0xFFFF or 0x8000: a NOP, a NOP, `csrw r7, 31` (CSR 31 does not exist) and `shli r0, 0`; none changes anything"),
]


def find_open():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    sys.argv = [sys.argv[0]]
    import mutate_fast as mf
    here = os.path.join(ROOT, "docs/mutation_data/fast")
    sys.path.insert(0, here)
    import io, contextlib
    g = {"__file__": os.path.join(here, "merge.py"), "__name__": "m"}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(open(os.path.join(here, "merge.py")).read(), "merge.py", "exec"), g)
    rec, eq, dead = g["rec"], g["eq"], g["dead"]
    return [r for r in rec.values() if r["status"] == "survived" and r not in dead and eq.get(r["id"]) != "EQUIVALENT"]


def main():
    opens = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else find_open()
    cnt = collections.Counter()
    other = []
    for r in opens:
        f = os.path.basename(r["file"])
        for name, cf, lines, why in CLASSES:
            if f == cf and r["line"] in lines:
                cnt[name] += 1
                break
        else:
            other.append(r)
    for name, cf, lines, why in CLASSES:
        print("%4d  %-48s %s" % (cnt[name], name, why))
    print("%4d  not classified" % len(other))
    for r in other[:40]:
        print("      ", r["id"], r["file"], r["line"], r["op"])
    print("%4d  open in all" % len(opens))


if __name__ == "__main__":
    main()
