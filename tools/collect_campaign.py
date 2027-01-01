#!/usr/bin/env python3
"""Collect the result lines of a campaign run (.github/workflows/campaign.yaml) from its job logs.

usage: collect_campaign.py RUN_ID OUTDIR
Reads the log of every finished job of the run (`gh api`, text, not the artifacts) and takes its lines "R ..." (jobs mutation, fault, and in phase 2 deep, equiv, fdeep), and writes
OUTDIR/mutation.jsonl (one JSON line per mutant) and OUTDIR/faults.txt (one line per fault: ID detected RUN CLOCK | ID undetected, ID = 2*pin + stuck value, pin as in
the faults.tsv that tools/gl_fast/mkfaults.py writes). Jobs that did not finish before the log was taken just contribute fewer lines.
"""
import json
import os
import re
import subprocess
import sys

run, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
repo = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], capture_output=True, text=True, check=True).stdout.strip()
jobs = [json.loads(l) for l in subprocess.run(["gh", "api", "--paginate", "repos/%s/actions/runs/%s/jobs?per_page=100" % (repo, run), "--jq", ".jobs[]|{id,name,status,conclusion}"],
                                            capture_output=True, text=True, check=True).stdout.splitlines() if l.strip()]
muts, faults, deep, cc, fdeep, eq, ctl, seq = {}, {}, {}, {}, {}, {}, [], {}
done = skipped = 0
for j in jobs:
    m = re.match(r"^(mutation|fault|deep|cocotb|fdeep|equiv|seqeq) \((\d+)\)$", j["name"])
    if not m or j["status"] != "completed" or j["conclusion"] == "skipped":
        skipped += bool(m)
        continue
    done += 1
    kind = m.group(1)
    log = subprocess.run(["gh", "api", "repos/%s/actions/jobs/%s/logs" % (repo, j["id"])], capture_output=True, text=True).stdout
    for line in log.splitlines():
        r = re.match(r"^\S+Z R (.*)$", line)
        if not r:
            continue
        body = r.group(1)
        if kind == "equiv":
            rec = json.loads(body)
            if "id" in rec:
                eq[rec["id"]] = rec
            else:
                ctl.append(rec)
        elif kind == "seqeq":
            rec = json.loads(body)
            if rec.get("id") is not None:
                seq[(rec["file"], rec["id"])] = rec
        elif kind in ("mutation", "deep", "cocotb"):
            rec = json.loads(body)
            {"mutation": muts, "deep": deep, "cocotb": cc}[kind][rec["id"]] = rec
        else:
            faults_d = faults if kind == "fault" else fdeep
            faults_d[int(body.split()[0])] = body
with open(os.path.join(out, "mutation.jsonl"), "w") as f:
    for i in sorted(muts):
        f.write(json.dumps(muts[i]) + "\n")
with open(os.path.join(out, "mutation_deep.jsonl"), "w") as f:
    for i in sorted(deep):
        f.write(json.dumps(deep[i]) + "\n")
with open(os.path.join(out, "mutation_cocotb.jsonl"), "w") as f:
    for i in sorted(cc):
        f.write(json.dumps(cc[i]) + "\n")
with open(os.path.join(out, "equiv.jsonl"), "w") as f:
    for i in sorted(eq):
        f.write(json.dumps(eq[i]) + "\n")
    for c in ctl:
        f.write(json.dumps(c) + "\n")
with open(os.path.join(out, "seq_equiv.jsonl"), "w") as f:
    for k in sorted(seq):
        f.write(json.dumps(seq[k]) + "\n")
with open(os.path.join(out, "faults.txt"), "w") as f:
    for i in sorted(faults):
        f.write(faults[i] + "\n")
with open(os.path.join(out, "faults_deep.txt"), "w") as f:
    for i in sorted(fdeep):
        f.write(fdeep[i] + "\n")
print("%d finished jobs; %d mutants, %d faults, %d deep mutants, %d against the cocotb suite, %d deep faults, %d equivalence verdicts, %d model-checker verdicts" % (done, len(muts), len(faults), len(deep), len(cc), len(fdeep), len(eq), len(seq)))
