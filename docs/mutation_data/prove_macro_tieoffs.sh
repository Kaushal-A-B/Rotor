#!/bin/bash
# The BIST pins of the data memory macro (A_BIST_CLK, _MEN, _WEN, _REN, _ADDR, _DIN, _BM) are tied to constants in src/pw_mem.v. With A_BIST_EN tied low they reach nothing: the
# macro's behavioural model puts a multiplexer on every one of them, selected by A_BIST_EN, and Yosys folds it away. So a mutant that changes the constant on one of
# these pins (the mutants of src/pw_mem.v lines 95 and 97-102 in docs/mutation.md) is the same circuit. Prints PROVED if no cell is left that reads any of the seven pins.
#   docs/mutation_data/prove_macro_tieoffs.sh            (needs Yosys; reads test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d); cd "$W"
cat > w.v <<'V'
module w(input [7:0] A_ADDR, input [15:0] A_DIN, input [15:0] A_BM, input A_MEN, input A_WEN, input A_REN, input A_CLK,
         input A_BIST_CLK, input A_BIST_MEN, input A_BIST_WEN, input A_BIST_REN, input [7:0] A_BIST_ADDR, input [15:0] A_BIST_DIN, input [15:0] A_BIST_BM,
         output [15:0] A_DOUT);
  SRAM_1P_behavioral_bm_bist #(.P_DATA_WIDTH(16), .P_ADDR_WIDTH(8)) m (
     .A_ADDR(A_ADDR), .A_DIN(A_DIN), .A_BM(A_BM), .A_MEN(A_MEN), .A_WEN(A_WEN), .A_REN(A_REN), .A_CLK(A_CLK), .A_DLY(1'b1), .A_DOUT(A_DOUT),
     .A_BIST_EN(1'b0), .A_BIST_CLK(A_BIST_CLK), .A_BIST_MEN(A_BIST_MEN), .A_BIST_WEN(A_BIST_WEN), .A_BIST_REN(A_BIST_REN),
     .A_BIST_ADDR(A_BIST_ADDR), .A_BIST_DIN(A_BIST_DIN), .A_BIST_BM(A_BIST_BM));
endmodule
V
cat > p.ys <<YS
read_verilog -sv $ROOT/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
read_verilog -sv w.v
hierarchy -top w
proc
flatten
opt -full
opt_clean -purge
select -set pins w:A_BIST_ADDR w:A_BIST_DIN w:A_BIST_BM w:A_BIST_MEN w:A_BIST_WEN w:A_BIST_REN w:A_BIST_CLK
select -set loads @pins %co1 @pins %d
select -assert-none @loads
YS
if yosys -q p.ys > out.txt 2>&1; then echo PROVED; else echo "NOT PROVED"; cat out.txt; exit 1; fi
