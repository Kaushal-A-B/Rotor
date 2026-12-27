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

stages = ["first_pass", "shard16_pieces", "lost_shard_local", "deep_phase", "cocotb_suite", "new_traces_phase3", "deep_tail"] + (["cocotb_tail"] if os.path.exists(os.path.join(here, "cocotb_tail.jsonl.xz")) else [])
rec = {}
for st in stages:
    for r in load(st):
        i = r["id"]
        cur = rec.setdefault(i, {"id": i, "op": r["op"], "file": r["file"], "line": r["line"], "status": "survived", "by": None, "tested": []})
        cur["tested"].append(st)
        if st in ("first_pass", "shard16_pieces", "lost_shard_local") and r["status"] == "invalid":
            cur["status"] = "invalid"
        elif r["status"] == "killed" and cur["status"] != "invalid":
            cur["status"], cur["by"] = "killed", st
c = collections.Counter(r["status"] for r in rec.values())
valid = c["killed"] + c["survived"]
print("mutants %d; invalid (do not build) %d; valid %d; killed %d (%.1f%%); survivors %d" % (len(rec), c["invalid"], valid, c["killed"], 100.0 * c["killed"] / valid, c["survived"]))
print("killed by stage:", dict(collections.Counter(r["by"] for r in rec.values() if r["status"] == "killed")))
eq = {}
for fn in sys.argv[1:]:
    for l in open(fn):
        r = json.loads(l)
        if "id" in r:
            eq[r["id"]] = r["verdict"]
surv = [r for r in rec.values() if r["status"] == "survived"]
if eq:
    v = collections.Counter(eq.get(r["id"], "NOT-RUN") for r in surv)
    print("survivors by equivalence proof:", dict(v))
    byop = collections.defaultdict(collections.Counter)
    for r in surv:
        byop[r["op"]][eq.get(r["id"], "NOT-RUN")] += 1
    for k, x in sorted(byop.items(), key=lambda kv: -sum(kv[1].values()))[:12]:
        print("  %-12s %4d  equivalent %d" % (k, sum(x.values()), x["EQUIVALENT"]))
    byf = collections.defaultdict(collections.Counter)
    for r in surv:
        byf[r["file"]][eq.get(r["id"], "NOT-RUN")] += 1
    print("by file:", {k: dict(v) for k, v in byf.items()})
