#!/usr/bin/env python3
"""Collect the result lines of a campaign run (.github/workflows/campaign.yaml) from its job logs.

usage: collect_campaign.py RUN_ID OUTDIR
Reads the log of the run with `gh run view RUN_ID --log` (text, not the artifacts), takes every line "R ..." of the jobs "mutation (N)" and "fault (N)", and writes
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
log = subprocess.run(["gh", "run", "view", run, "--log"], capture_output=True, text=True, check=True).stdout
muts, faults = {}, {}
for line in log.splitlines():
    m = re.match(r"^(mutation|fault) \((\d+)\)\tResults\t\S+Z R (.*)$", line)
    if not m:
        continue
    kind, body = m.group(1), m.group(3)
    if kind == "mutation":
        r = json.loads(body)
        muts[r["id"]] = r
    else:
        p = body.split()
        faults[int(p[0])] = body
with open(os.path.join(out, "mutation.jsonl"), "w") as f:
    for i in sorted(muts):
        f.write(json.dumps(muts[i]) + "\n")
with open(os.path.join(out, "faults.txt"), "w") as f:
    for i in sorted(faults):
        f.write(faults[i] + "\n")
print(len(muts), "mutants,", len(faults), "faults")
