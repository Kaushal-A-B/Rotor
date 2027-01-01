#!/bin/bash
# The host link (src/pw_host.v) never gives a command strobe within 32 clocks of a reset or of the previous strobe, for any input pins: a frame is 32 SCK edges, a rising SCK
# edge reaches the link two clocks after it happens and two edges cannot come in consecutive clocks. Property-directed reachability (ABC's `pdr`) proves it from the all-zero
# state, with reset and the pins as free inputs. This is the one assumption tools/core_equiv.py takes from outside the core.   Prints PROVED.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d); cd "$W"
cp "$ROOT/src/pw_host.v" .
cat > w.v <<'V'
module hs(input clk, input rst_n, input sck_i, input mosi_i, input csn_i, input [15:0] rdata, input rd_valid, input rd_late, output bad);
  wire pulse; wire [7:0] cmd, addr; wire [15:0] wd; wire miso;
  pw_host h(.clk(clk), .rst_n(rst_n), .sck_i(sck_i), .mosi_i(mosi_i), .csn_i(csn_i), .miso_o(miso), .cmd_pulse(pulse), .cmd(cmd), .cmd_addr(addr), .cmd_wdata(wd), .rdata(rdata), .rd_valid(rd_valid), .rd_late(rd_late));
  reg [6:0] quiet;
  always @(posedge clk) if (!rst_n || pulse) quiet <= 7'd0; else if (quiet != 7'd32) quiet <= quiet + 7'd1;
  assign bad = pulse && quiet != 7'd32;
endmodule
V
cat > p.ys <<'Y'
read_verilog -sv pw_host.v w.v
hierarchy -top hs
proc; flatten; opt -fast; techmap; opt -fast; async2sync; dffunmap
setundef -zero -undriven -init
opt_clean -purge
write_blif m.blif
Y
yosys -q p.ys
out=$(yosys-abc -c "read_blif m.blif; strash; scorr; dc2; pdr -T 600" 2>&1)
if echo "$out" | grep -q "Property proved"; then echo PROVED; else echo "NOT PROVED"; echo "$out" | tail -5; exit 1; fi
