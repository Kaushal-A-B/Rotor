#!/bin/bash
# Is each of these mutants of tools/mutate_fast.py the same circuit as the original RTL? (docs/mutation_data/prove_equiv.sh, one SAT call each)
#   equiv_fast.sh WORKDIR ID...        prints one line per mutant:  ID EQUIVALENT | ID NOT-PROVEN | ID ERROR
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
W=$(realpath -m "$1"); shift
mkdir -p "$W"
for id in "$@"; do
  w="$W/w$id"; mkdir -p "$w"; [ -s "$W/gold_flat.json" ] && cp "$W/gold_flat.json" "$w/"
  if python3 "$ROOT/tools/mutant_src_fast.py" "$id" "$w/m" > "$w/desc.txt" 2>&1; then
    res=$(timeout 1500 "$ROOT/docs/mutation_data/prove_equiv.sh" "$w/m" "$w" 2>&1 | tail -n 1)
    case "$res" in EQUIVALENT*) echo "$id EQUIVALENT";; NOT-PROVEN*) echo "$id NOT-PROVEN";; *) echo "$id ERROR $res";; esac
  else
    echo "$id ERROR source"
  fi
  [ -s "$w/gold_flat.json" ] && [ ! -s "$W/gold_flat.json" ] && cp "$w/gold_flat.json" "$W/gold_flat.json"
  rm -rf "$w"
done
