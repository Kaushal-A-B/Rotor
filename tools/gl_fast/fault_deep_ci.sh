#!/bin/sh
# A deeper second look at faults that fault_ci.sh did not detect, for CI.
#   fault_deep_ci.sh LISTFILE CHUNK FAULTS_PER_CHUNK OUTFILE     env: CELLS, WORKERS (default 4), NL (default docs/gl_data/submitted_netlist.v.xz)
# LISTFILE has one fault id per line (2*pin + stuck value, pin as in faults.tsv). Chunk CHUNK takes the lines CHUNK*N .. CHUNK*N+N-1. Each fault is run against
# longer random stimulus compared with the fault-free netlist: three random-program runs of 2,000,000 clocks and three runs with the host frames of recorded
# firmware (qi.1, ho_spiflash.1, usb_request.1) and random pins, 2,000,000 clocks each (faultsim +fuzz). OUTFILE has one line per fault like fault_ci.sh's.
# With FAULT_TRACES=FILE (a list of recorded runs, one per line, e.g. tools/gl_fast/fault_app_traces.lst) it runs those instead of the random stimulus.
set -eu
list=$1; chunk=$2; per=$3; out=$4
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
cd "$root"
W=${WORKERS:-4}
work=$(mktemp -d)
NL=${NL:-$work/netlist.v}
[ -f "$NL" ] || xz -dc docs/gl_data/submitted_netlist.v.xz > "$NL"
python3 tools/gl_fast/mkcells.py "$CELLS" "$NL" > "$work/cells_vl.v"
python3 - "$list" "$chunk" "$per" "$work" <<'P'
import sys
lst, chunk, per, work = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
ids = [int(l) for l in open(lst) if l.strip()][chunk * per:(chunk + 1) * per]
open(work + "/ids.txt", "w").write("\n".join(map(str, ids)) + "\n")
open(work + "/pins.txt", "w").write("\n".join(map(str, sorted({i // 2 for i in ids}))) + "\n")
print(len(ids), "faults on", len({i // 2 for i in ids}), "pins in chunk", chunk)
P
FAULT_LIST="$work/pins.txt" python3 tools/gl_fast/mkfaults.py "$NL" "$work/cells_vl.v" "$work/nf.v" "$work/faults.tsv"
HARNESS=faultsim.cpp tools/gl_fast/build.sh gl "$work/fs" "$work/nf.v" "$work/cells_vl.v"
python3 - "$work" "$W" <<'P'
import sys
work, W = sys.argv[1], int(sys.argv[2])
g = [int(l.split("\t")[0]) for l in open(work + "/faults.tsv")]
loc = {p: k for k, p in enumerate(g)}                      # global pin -> mask bit of this netlist
ids = [int(l) for l in open(work + "/ids.txt") if l.strip()]
for w in range(W):
    open("%s/list%d.txt" % (work, w), "w").write("\n".join(str(2 * loc[i // 2] + i % 2) for n, i in enumerate(ids) if n % W == w) + "\n")
P
i=0
while [ "$i" -lt "$W" ]; do
  if [ -n "${FAULT_TRACES:-}" ]; then
    "$work/fs/replay" +list="$work/list$i.txt" ${FAULT_FLAGS:-} $(cat "$FAULT_TRACES") > "$work/res$i.txt" &
    i=$((i + 1)); continue
  fi
  "$work/fs/replay" +list="$work/list$i.txt" +gen=2 +fuzz=31,2000000 +fuzz=32,2000000 +fuzz=33,2000000 \
    +fuzz=34,2000000,gl/txt/qi.1.txt +fuzz=35,2000000,gl/txt/ho_spiflash.1.txt +fuzz=36,2000000,gl/txt/usb_request.1.txt > "$work/res$i.txt" &
  i=$((i + 1))
done
wait
cat "$work"/res*.txt | python3 -c "
import sys
g = [int(l.split('\t')[0]) for l in open('$work/faults.tsv')]
for l in sys.stdin:
    p = l.split()
    print(2 * g[int(p[0]) // 2] + int(p[0]) % 2, *p[1:])
" > "$out"
echo "$(wc -l < "$out") faults of $(wc -l < "$work/ids.txt")"
