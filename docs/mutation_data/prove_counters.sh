#!/bin/bash
# The thread counters of src/pw_core.v are one counter (tools/canon_counters.py): proof, by trying every state.
#
# The block of src/pw_core.v that holds the counters ph, c1, c2, c3, c1q_n, c1q_a, c1q_b and c1q_c (eight registers of two bits: 65,536 states) is cut out of
# the file as it is and simulated with Icarus Verilog. The relations that tools/canon_counters.py relies on are
#     ph = c1 + 1, c2 = c1 + 3, c3 = c1 + 2, c1q_n = ~c1, c1q_a = c1 ^ 01, c1q_b = c1 ^ 10, c1q_c = gray(c1)
# and the wires of the block (t0..t3, t1q, t1a, t1b, t1c, t1c_n) are then c1 + 1, c1, c1 + 3 ..., exactly the canonical ones. The script checks that
#   (1) one clock with rst_n = 0, from an arbitrary state, gives a state that satisfies the relations, with c1 = 3;
#   (2) of the 65,536 states, exactly 4 satisfy the relations (one for each value of c1), the wires are the canonical ones in each, and one clock with
#       rst_n = 0 or 1 leads from each to a state that satisfies them (and counts c1 up by one when rst_n = 1).
# Then the relations hold in every state the counters can reach, and the block is the same as the one that replaces it.
# Prints PROVED or the first counter-example.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
python3 "$ROOT/tools/canon_counters.py" --extract "$ROOT/src/pw_core.v" > "$W/block.vh"
cat > "$W/tb.v" <<'V'
module cnt;
  reg tb_clk, tb_rst;
  wire clk = tb_clk;
  wire rst_n = tb_rst;
`include "block.vh"
  function related(input dummy);
    related = (ph == c1 + 2'd1) && (c2 == c1 + 2'd3) && (c3 == c1 + 2'd2) && (c1q_n == ~c1) &&
              (c1q_a == (c1 ^ 2'b01)) && (c1q_b == (c1 ^ 2'b10)) && (c1q_c == {c1[1], c1[1] ^ c1[0]});
  endfunction
  function canonical_wires(input dummy);
    canonical_wires = (t0 == c1 + 2'd1) && (t1 == c1) && (t2 == c1 + 2'd3) && (t3 == c1 + 2'd2) && (t1c == c1) &&
                      (t1c_n == c1 + 2'd1) && (t1q == c1) && (t1a == c1) && (t1b == c1);
  endfunction
  task setall(input [15:0] s);
    begin ph = s[1:0]; c1 = s[3:2]; c2 = s[5:4]; c3 = s[7:6]; c1q_n = s[9:8]; c1q_a = s[11:10]; c1q_b = s[13:12]; c1q_c = s[15:14]; end
  endtask
  task clock(input r);
    begin tb_rst = r; tb_clk = 1'b0; #1 tb_clk = 1'b1; #1 tb_clk = 1'b0; #1; end
  endtask
  integer s, r, bad, n_rel;
  reg [1:0] c1_before;
  initial begin
    bad = 0; n_rel = 0;
    setall(16'h1234);
    clock(1'b0);
    if (!(related(0) && c1 == 2'd3 && canonical_wires(0))) begin bad = bad + 1; $display("COUNTEREXAMPLE: the reset state"); end
    for (s = 0; s < 65536; s = s + 1) begin
      setall(s[15:0]); #1;
      if (related(0)) begin
        n_rel = n_rel + 1;
        if (!canonical_wires(0)) begin bad = bad + 1; $display("COUNTEREXAMPLE: wires differ in state %h", s[15:0]); end
        for (r = 0; r < 2; r = r + 1) begin
          setall(s[15:0]); #1;
          c1_before = c1;
          clock(r[0]);
          if (!related(0) || !canonical_wires(0)) begin bad = bad + 1; $display("COUNTEREXAMPLE: state %h, rst_n = %0d", s[15:0], r[0]); end
          if (r == 1 && c1 != c1_before + 2'd1) begin bad = bad + 1; $display("COUNTEREXAMPLE: c1 does not count"); end
        end
      end
    end
    $display("states that satisfy the relations: %0d of 65536; violations: %0d", n_rel, bad);
    if (bad == 0 && n_rel == 4) $display("PROVED"); else $display("NOT PROVED");
    $finish;
  end
endmodule
V
cd "$W" && iverilog -g2012 -o tb tb.v && vvp tb | grep -v finish
