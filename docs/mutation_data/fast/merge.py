#!/usr/bin/env python3
"""Final tally of the large mutation campaign from the stage files in this directory.

    python3 merge.py [equiv.jsonl ...]       # the files of the equivalence proofs (tools/mut_equiv.py), if any

A mutant is killed if any stage killed it, invalid if the first pass could not build it, a survivor otherwise. The 18 mutants that the
full cocotb suite could not build ("invalid" in cocotb_suite) stay survivors: they were killed by nothing else.
"""
import collections, json, lzma, os, sys

here = os.path.dirname(os.path.abspath(__file__))
def load(name):
    out = []
    with lzma.open(os.path.join(here, name + ".jsonl.xz"), "rt") as f:
        for l in f:
            if l.strip():
                out.append(json.loads(l))
    return out

STAGES = ["first_pass", "shard16_pieces", "lost_shard_local", "deep_phase", "cocotb_suite", "new_traces_phase3", "deep_tail", "cocotb_tail",
          "probe_round1", "probe_round2", "probe_cocotb", "probe_round3", "probe_cocotb3",
          "probe_round4_resets", "probe_round4_fuzz", "probe_round4_crc", "probe_round4_miso", "probe_round4_flags", "probe_round4_reset_traces",
          "probe_round4_carry", "probe_round4_comp", "probe_round4_poison", "probe_round4_host", "probe_round4_host2", "probe_round4_streaming", "probe_round4_deepresets", "probe_cocotb4"]
stages = [s for s in STAGES if os.path.exists(os.path.join(here, s + ".jsonl.xz"))]
rec = {}
for st in stages:
    for r in load(st):
        i = r["id"]
        cur = rec.setdefault(i, {"id": i, "op": r["op"], "file": r["file"], "line": r["line"], "status": "survived", "by": None, "tested": []})
        cur["tested"].append(st)
        if st in ("first_pass", "shard16_pieces", "lost_shard_local", "probe_cocotb", "probe_cocotb3", "probe_cocotb4") and r["status"] == "invalid":
            cur["status"] = "invalid"
        elif r["status"] == "killed" and cur["status"] != "invalid":
            cur["status"], cur["by"] = "killed", st
c = collections.Counter(r["status"] for r in rec.values())
valid = c["killed"] + c["survived"]
print("mutants %d; invalid (do not build) %d; valid %d; killed %d (%.1f%%); survivors %d" % (len(rec), c["invalid"], valid, c["killed"], 100.0 * c["killed"] / valid, c["survived"]))
print("killed by stage:", dict(collections.Counter(r["by"] for r in rec.values() if r["status"] == "killed")))
eq = {}
files = sys.argv[1:] or [os.path.join(here, f) for f in ("equiv.jsonl.xz", "equiv_macro.jsonl.xz", "equiv_host_model.jsonl.xz") if os.path.exists(os.path.join(here, f))]
for fn in files:
    for l in (lzma.open(fn, "rt") if fn.endswith(".xz") else open(fn)):
        r = json.loads(l)
        if "id" in r and (r["verdict"] == "EQUIVALENT" or r["id"] not in eq):
            eq[r["id"]] = r["verdict"]
# lines 23-29 and 77-83 of src/pw_mem.v are the PW_BEHAV branch (formal flow only): not part of the chip, no build here defines PW_BEHAV
dead = [r for r in rec.values() if r["file"] == "src/pw_mem.v" and (23 <= r["line"] <= 29 or 77 <= r["line"] <= 83)]
print("mutants in the PW_BEHAV branch of pw_mem.v (code that is not in the chip):", len(dead), dict(collections.Counter(r["status"] for r in dead)))
live = [r for r in rec.values() if r not in dead and r["status"] != "invalid"]
k = sum(r["status"] == "killed" for r in live)
print("without them: %d valid mutants, %d killed (%.1f%%), %d survivors" % (len(live), k, 100.0 * k / len(live), len(live) - k))
surv = [r for r in rec.values() if r["status"] == "survived"]
if eq:
    v = collections.Counter(eq.get(r["id"], "NOT-RUN") for r in surv)
    print("survivors by equivalence proof:", dict(v))
    sl = [r for r in surv if r not in dead]
    print("without the PW_BEHAV branch:", dict(collections.Counter(eq.get(r["id"], "NOT-RUN") for r in sl)))
    byop = collections.defaultdict(collections.Counter)
    for r in surv:
        byop[r["op"]][eq.get(r["id"], "NOT-RUN")] += 1
    for k, x in sorted(byop.items(), key=lambda kv: -sum(kv[1].values()))[:12]:
        print("  %-12s %4d  equivalent %d" % (k, sum(x.values()), x["EQUIVALENT"]))
    byf = collections.defaultdict(collections.Counter)
    for r in surv:
        byf[r["file"]][eq.get(r["id"], "NOT-RUN")] += 1
    print("by file:", {k: dict(v) for k, v in byf.items()})
