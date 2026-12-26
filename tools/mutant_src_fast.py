#!/usr/bin/env python3
"""Write the source files of one mutant of tools/mutate_fast.py, for the equivalence proof (docs/mutation_data/prove_equiv.sh) or for reading.

    mutant_src_fast.py ID OUTDIR       # OUTDIR/src gets the RTL with the mutation applied; the changed line is printed
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.argv, argv = sys.argv[:1], sys.argv[1:]
import mutate_fast as MF  # noqa: E402

muts = MF.enumerate_mutants()
path, n, a, b, new, name = muts[int(argv[0])]
out = argv[1]
shutil.rmtree(os.path.join(out, "src"), ignore_errors=True)
shutil.copytree(os.path.join(MF.ROOT, "src"), os.path.join(out, "src"))
f = os.path.join(out, path)
lines = open(f).readlines()
line = lines[n - 1]
code, sep, comment = line.partition("//")
lines[n - 1] = code[:a] + new + code[b:] + (sep + comment if sep else "")
if not lines[n - 1].endswith("\n"):
    lines[n - 1] += "\n"
open(f, "w").writelines(lines)
print("%s:%d [%s]  %s" % (path, n, name, lines[n - 1].strip()))
