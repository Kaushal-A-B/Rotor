#!/usr/bin/env python3
"""The mutants of tools/mutate_fast.py that its fast stages did not kill, against the full cocotb test suite of the repository (the stages of tools/mutate.py:
core tests, memory, serial unit, all core tests, protocol tests with sigrok).

usage: mutate_cocotb_fast.py OUT.jsonl --ids FILE [--shard I/N] [--jobs 4]       (appends one JSON line per mutant, resumes where it stopped)
FILE: mutant numbers, one per line. Each mutant is built in its own copy of src/, test/, tools/ and programs/; a mutant that does not compile is "invalid" (not counted);
a mutant is killed by the first failing test, or by a stage that runs into its time limit; it survives when every stage passes; "did_not_finish" when a stage left no usable result.
"""
import argparse
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
argv = sys.argv[1:]
sys.argv = sys.argv[:1]
import mutate as M          # noqa: E402
import mutate_fast as MF    # noqa: E402


def one(i, mut):
    path, n, a, b, new, name = mut
    t0 = time.time()
    work = M.tempfile.mkdtemp(prefix="mutc%d_" % i)
    M.copy_tree(work)
    f = os.path.join(work, path)
    lines = open(f).readlines()
    code, sep, comment = lines[n - 1].partition("//")
    lines[n - 1] = code[:a] + new + code[b:] + (sep + comment if sep else "")
    if not lines[n - 1].endswith("\n"):
        lines[n - 1] += "\n"
    open(f, "w").writelines(lines)
    rec = {"id": i, "file": path, "line": n, "op": name, "text": lines[n - 1].strip(), "status": "survived", "killed_by": None}
    if not M.compiles(work):
        rec["status"] = "invalid"
    else:
        for mod, flt, limit in M.stage_commands():
            outcome, test, detail = M.run_stage(work, mod, flt, limit)
            if outcome == "timeout":
                rec["status"], rec["killed_by"] = "killed", "%s (timeout: the mutant hangs or loops)" % mod
                break
            if outcome == "no_result":
                rec["status"], rec["detail"] = "did_not_finish", "%s: %s" % (mod, detail)
                break
            if outcome == "fail":
                rec["status"], rec["killed_by"] = "killed", "%s.%s" % (mod, test)
                break
    rec["seconds"] = round(time.time() - t0)
    shutil.rmtree(work, ignore_errors=True)
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--ids", required=True)
    ap.add_argument("--shard")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args(argv)
    muts = MF.enumerate_mutants()
    ids = [int(l) for l in open(a.ids) if l.strip()]
    if a.shard:
        si, sn = (int(x) for x in a.shard.split("/"))
        ids = [i for k, i in enumerate(ids) if k % sn == si]
    done = set()
    if os.path.exists(a.out):
        done = {json.loads(l)["id"] for l in open(a.out)}
    todo = [i for i in ids if i not in done]
    ok, n, detail = M.control(all_stages=False)
    if not ok:
        sys.exit("the unmodified design does not pass the first stage: " + detail)
    print("%d mutants to run, %d done; control: %s" % (len(todo), len(done), detail), flush=True)
    out = open(a.out, "a")
    with ThreadPoolExecutor(a.jobs) as ex:
        for k, rec in enumerate(ex.map(lambda i: one(i, muts[i]), todo)):
            out.write(json.dumps(rec) + "\n")
            out.flush()
            if k % 5 == 0:
                print(k, rec["id"], rec["status"], rec.get("killed_by"), flush=True)


if __name__ == "__main__":
    main()
