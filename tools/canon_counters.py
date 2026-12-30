#!/usr/bin/env python3
"""The thread counters of src/pw_core.v as one counter.

src/pw_core.v keeps the thread number of each pipeline stage in several counters that count in step (ph, c1, c2, c3 and four copies of c1 in different
encodings, so that synthesis does not merge them and one net does not drive the whole die). The copies are always the same number: that is a fact
about the reachable states, and it is what makes mutants that swap one copy for another equivalent (a swap that the register-cut SAT proof of
docs/mutation_data/prove_equiv.sh cannot see, because it treats every register as free).

  tools/canon_counters.py FILE            rewrite FILE (a pw_core.v), the counters replaced by one counter c1 and the others as wires of it
  tools/canon_counters.py --block FILE    print the first and last line number of the block
  tools/canon_counters.py --extract FILE  print the original block (for the proof of docs/mutation_data/prove_counters.sh)
  tools/canon_counters.py --canon FILE    print FILE as it would be rewritten

The replacement is sound because docs/mutation_data/prove_counters.sh proves, over all 65,536 states of the eight two-bit counters, that the relations
hold in the reset state and are kept by every clock (with reset or without).
"""
import sys

FIRST = "  reg [1:0] ph;"
LAST = "  wire [1:0] t1b = c1q_b ^ 2'b10;"

# The block is 50 lines, FIRST to LAST. The registers and their always blocks are replaced (ph, c2, c3 and the four encoded copies become wires of c1);
# the wire definitions t0..t3, t1c, t1c_n, t1q, t1a, t1b stay as they are, so that a mutant of one of them is still a mutant of that line.
# (line offsets from FIRST: removed or replaced lines)
REPLACED = [(0, 4), (8, 19), (30, 31), (34, 46)]
C1 = """\
  // (the counters are replaced by tools/canon_counters.py: one counter and the others its values; docs/mutation_data/prove_counters.sh)
  reg [1:0] c1;
  always @(posedge clk) begin
    if (!rst_n) c1 <= 2'd3;
    else c1 <= c1 + 2'd1;
  end
  wire [1:0] ph = c1 + 2'd1;
  wire [1:0] c2 = c1 + 2'd3;
  wire [1:0] c3 = c1 + 2'd2;"""
QS = """\
  wire [1:0] c1q_n = ~c1;
  wire [1:0] c1q_a = c1 ^ 2'b01;
  wire [1:0] c1q_b = c1 ^ 2'b10;
  wire [1:0] c1q_c = {c1[1], c1[1] ^ c1[0]};"""


def block(lines):
    a = next(i for i, l in enumerate(lines) if l.rstrip() == FIRST)
    b = next(i for i, l in enumerate(lines) if l.rstrip() == LAST)
    return a, b          # 0-based, inclusive


def canon(text):
    lines = text.split("\n")
    a, b = block(lines)
    assert b - a == 49, "the counter block has changed: update tools/canon_counters.py"
    out = lines[:a]
    for off in range(50):
        if any(lo <= off <= hi for lo, hi in REPLACED):
            if off == 0:
                out += C1.split("\n")
            elif off == 30:
                out += QS.split("\n")
        else:
            out.append(lines[a + off])
    return "\n".join(out + lines[b + 1:])


def is_replaced(path, n):
    """is line n (1-based) of pw_core.v a line that canon() replaces?"""
    lines = open(path).read().split("\n")
    a, _ = block(lines)
    return any(lo <= n - 1 - a <= hi for lo, hi in REPLACED)


if __name__ == "__main__":
    if sys.argv[1] == "--canon":
        print(canon(open(sys.argv[2]).read()))
    elif sys.argv[1] in ("--block", "--extract"):
        lines = open(sys.argv[2]).read().split("\n")
        a, b = block(lines)
        if sys.argv[1] == "--block":
            print(a + 1, b + 1)
        else:
            print("\n".join(lines[a:b + 1]))
    else:
        t = open(sys.argv[1]).read()
        open(sys.argv[1], "w").write(canon(t))
