#!/usr/bin/env python3
"""Sort the mutants that nothing killed and nothing proved equivalent by where in the RTL the mutation is.

    tools/classify_survivors.py SURVIVORS.json      (a list of [file, line, op, id, verdict] as docs/mutation_data/fast/merge.py can write)

Classes (a line goes into the first that fits):
  reset      the line is inside an `if (!rst_n)` branch: a different value that a register takes in reset. Visible only in the first clocks after reset, and
             only if the register is read before the design writes it (the registers of the host link and of the pipeline are not)
  csr-mux    the read multiplexer of the system registers (CSR_xxx: csr_s1 = ...)
  other      everything else
"""
import collections, json, re, sys

def reset_lines(path):
    """1-based numbers of the lines inside `if (!rst_n)` branches (begin..end blocks or one statement)"""
    L = open(path).read().split("\n")
    out = set()
    i = 0
    while i < len(L):
        m = re.search(r"if\s*\(\s*!\s*rst_n\s*\)", L[i])
        if not m:
            i += 1
            continue
        rest = L[i][m.end():]
        out.add(i + 1)
        # the branch ends at the `end` that brings the begin/end depth back to 0 (an `end else begin` ends it: the else branch is not a reset branch)
        d, j, text = 0, i, rest
        while j < len(L):
            for tok in re.findall(r"\b(begin|end)\b", text):
                d += 1 if tok == "begin" else -1
                if d == 0 and tok == "end":
                    break
            out.add(j + 1)
            if d == 0:
                break
            j += 1
            text = L[j] if j < len(L) else ""
        i = j + 1
        continue
    return out

if __name__ == "__main__":
    S = json.load(open(sys.argv[1]))
    rl = {f: reset_lines(f) for f in {s[0] for s in S}}
    src = {f: open(f).read().split("\n") for f in rl}
    cnt = collections.Counter()
    for f, l, op, i, v in S:
        t = src[f][l - 1]
        c = "reset" if l in rl[f] else "csr-mux" if re.search(r"CSR_\w+:\s+csr_s1", t) else "other"
        cnt[(f, c)] += 1
    for k, v in sorted(cnt.items()):
        print(k[0], k[1], v)
