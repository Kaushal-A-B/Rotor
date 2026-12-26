#!/bin/sh
# One chunk of the stuck-at fault campaign on the netlist, for CI (.github/workflows/campaign.yaml).
#   fault_ci.sh CHUNK PINS_PER_CHUNK OUTFILE      env: CELLS (the PDK's sg13cmos5l_stdcell.v), WORKERS (default 4), NL (default: docs/gl_data/submitted_netlist.v.xz, the netlist of the submitted layout)
# The faultable output pins of the netlist (33,896, numbered as in mkfaults.py) are put in a fixed random order (seed 2027); chunk CHUNK takes the pins
# CHUNK*PINS .. (CHUNK+1)*PINS-1 of that order, so that any set of chunks that ran is a random sample of the pins. Each fault is simulated against the
# recorded runs of fault_traces.lst and, if they do not detect it, against two random-stimulus runs compared with the fault-free netlist (faultsim +fuzz).
# OUTFILE gets one line per fault:  GLOBAL_ID detected RUN CLOCK | GLOBAL_ID undetected      (GLOBAL_ID = 2*pin + stuck value, pin as in faults.tsv)
set -eu
chunk=$1; per=$2; out=$3
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root"
W=${WORKERS:-4}
work=$(mktemp -d)
NL=${NL:-$work/netlist.v}
[ -f "$NL" ] || xz -dc docs/gl_data/submitted_netlist.v.xz > "$NL"
python3 tools/gl_fast/mkcells.py "$CELLS" "$NL" > "$work/cells_vl.v"
python3 - "$chunk" "$per" "$work/pins.txt" <<'P'
import random, sys
chunk, per, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
order = list(range(33896))
random.Random(2027).shuffle(order)
sel = sorted(order[chunk * per:(chunk + 1) * per])
open(out, "w").write("\n".join(map(str, sel)) + "\n")
print(len(sel), "pins in chunk", chunk)
P
FAULT_LIST="$work/pins.txt" python3 tools/gl_fast/mkfaults.py "$NL" "$work/cells_vl.v" "$work/nf.v" "$work/faults.tsv"
HARNESS=faultsim.cpp tools/gl_fast/build.sh gl "$work/fs" "$work/nf.v" "$work/cells_vl.v"
n=$(wc -l < "$work/faults.tsv")
# worker w takes the pins k with k mod W = w (both stuck values)
i=0
while [ "$i" -lt "$W" ]; do
  python3 -c "
import sys
n, w, W = $n, $i, $W
print('\n'.join(str(2*k+s) for k in range(n) if k % W == w for s in (0, 1)))" > "$work/list$i.txt"
  "$work/fs/replay" +list="$work/list$i.txt" +gen=2 +fuzz=7,700000 +fuzz=8,700000,gl/txt/qi.1.txt $(cat tools/gl_fast/fault_traces.lst) > "$work/res$i.txt" &
  i=$((i + 1))
done
wait
cat "$work"/res*.txt | python3 -c "
import sys
g = [l.split('\t')[0] for l in open('$work/faults.tsv')]
for l in sys.stdin:
    p = l.split()
    print(2 * int(g[int(p[0]) // 2]) + int(p[0]) % 2, *p[1:])
" > "$out"
echo "$(wc -l < "$out") faults of $((2 * n))"
