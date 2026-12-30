#!/usr/bin/env python3
"""Is a surviving mutant of tools/mutate_fast.py the same circuit as the original?  One SAT call per mutant.

    tools/mut_equiv.py ID|FILE [ID ...] [--shard I/N] [--control] [--out FILE]

Writes the RTL of each mutant (the numbering of `tools/mutate_fast.py --list`) and runs docs/mutation_data/prove_equiv.sh on it: original
and mutant go through the same synthesis flow, registers are matched by name and cut out, and one SAT call shows whether the logic between
the cuts is the same for every value of inputs and registers. Prints one JSON line per mutant:
  EQUIVALENT   the mutant is the same circuit (a proof, for every state, reachable or not)
  NOT-PROVEN   the logic differs for some register values; whether the program can reach them is a separate question
With --control the check is first made on cases whose answer is known: the original against itself must be EQUIVALENT, and mutants 176 and 76
(which the tests kill) must be NOT-PROVEN; the tool stops if not.
"""
import argparse, json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import mutate_fast as mf  # noqa: E402

PROVE = os.path.join(ROOT, "docs/mutation_data/prove_equiv.sh")


def write_mutant(d, mut):
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "src"), os.path.join(d, "src"))
    if mut is None:
        return
    path, n, a, b, new, name = mut
    p = os.path.join(d, path)
    lines = open(p).readlines()
    code, sep, comment = lines[n - 1].partition("//")
    lines[n - 1] = code[:a] + new + code[b:] + (sep + comment if sep else "")
    if not lines[n - 1].endswith("\n"):
        lines[n - 1] += "\n"
    open(p, "w").writelines(lines)


def prove(work, tag, mut):
    gold = os.path.join(work, "gold_flat.json")
    w = os.path.join(work, "w" + tag)
    os.makedirs(w, exist_ok=True)
    if os.path.exists(gold):
        shutil.copy(gold, w)
    write_mutant(os.path.join(w, "m"), mut)
    r = subprocess.run([PROVE, os.path.join(w, "m"), w], capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or ["NOT-PROVEN (no output)"])[-1]
    if not os.path.exists(gold) and os.path.exists(os.path.join(w, "gold_flat.json")):
        shutil.copy(os.path.join(w, "gold_flat.json"), gold)
    shutil.rmtree(w, ignore_errors=True)
    return ("EQUIVALENT" if last.startswith("EQUIVALENT") else "NOT-PROVEN"), last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--work", default="/tmp/mut_equiv")
    ap.add_argument("--out")
    ap.add_argument("--control", action="store_true")
    ap.add_argument("--canon", action="store_true", help="with the thread counters of pw_core.v taken as one counter (tools/canon_counters.py); mutants inside the counter block are not proved this way")
    ap.add_argument("--shard", help="I/N: only the ids at positions I modulo N of the list")
    a = ap.parse_args()
    os.chdir(ROOT)
    muts = mf.enumerate_mutants()
    blk = None
    if a.canon:
        os.environ["CANON"] = "1"
        import canon_counters as cc
        blk = cc.block(open(os.path.join(ROOT, "src/pw_core.v")).read().split("\n"))   # 0-based lines of the counter block
    os.makedirs(a.work, exist_ok=True)
    out = open(a.out, "a") if a.out else None

    def emit(rec):
        line = json.dumps(rec)
        print(line, flush=True)
        if out:
            out.write(line + "\n"); out.flush()

    ids = a.ids
    if len(ids) == 1 and os.path.exists(ids[0]):
        ids = open(ids[0]).read().split()
    if a.shard:
        k, n = map(int, a.shard.split("/"))
        ids = ids[k::n]
    if a.control:
        for tag, mut, want in (("orig", None, "EQUIVALENT"), ("176", muts[176], "NOT-PROVEN"), ("76", muts[76], "NOT-PROVEN")):
            v, _ = prove(a.work, "c" + tag, mut)
            emit({"control": tag, "expect": want, "got": v, "ok": v == want})
            if v != want:
                sys.exit("control failed: " + tag)
    for s in ids:
        i = int(s)
        if blk and muts[i][0] == "src/pw_core.v" and cc.is_replaced(os.path.join(ROOT, "src/pw_core.v"), muts[i][1]):
            emit({"id": i, "file": muts[i][0], "line": muts[i][1], "op": muts[i][5], "verdict": "NOT-PROVEN", "note": "a line of the counters that the canonical form replaces"})
            continue
        v, last = prove(a.work, str(i), muts[i])
        rec = {"id": i, "file": muts[i][0], "line": muts[i][1], "op": muts[i][5], "verdict": v}
        if v != "EQUIVALENT":
            rec["note"] = last[:160]
        emit(rec)


if __name__ == "__main__":
    main()
