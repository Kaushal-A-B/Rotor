#!/usr/bin/env python3
"""Can any input sequence tell a surviving mutant of src/pw_host.v (the host link) from the original?  Sequential equivalence of the module with a model checker.

    tools/host_equiv.py ID|FILE [ID ...] [--work DIR] [--out FILE] [--timeout S]

The module is small (about 120 flip-flops), so ABC's property-directed reachability (`pdr`, IC3) can decide the question for every input sequence, not only for the ones tried.
Original and mutant are read as two copies of pw_host, joined with the same inputs, started from the all-zero state of the simulations, with reset (rst_n) an input like the others:
any reset, at any time, with any state of the host link's pins. One output, `trigger`, is 1 when the two differ in what the rest of the chip can see:
  * MISO, or the command strobe cmd_pulse (a strobe of command 0 does not count: every use of cmd_pulse in src/pw_core.v is ANDed with a comparison of cmd with a nonzero command); or
  * the command, its address or its data, at a clock where either copy gives a strobe.
rst_n is low for the first two clocks (the chip's reset synchroniser makes it so). rd_valid, the core's answer 'this command reads', is 0 for command 0 (its case has no entry for it). rd_late, the core's late-read strobe, is an input like the others except that it is not allowed more than 5 clocks after a strobe of the original (the core raises it 3 clocks after a RAMR
strobe and never otherwise); a sequence that does, and everything after it, is not counted.
The registers cmd, cmd_addr and cmd_wdata are not compared when there is no strobe, because the core reads them only with a strobe or after one (the program memory's write strobe and
the data memory's access run a clock or two behind it, on the values the strobe carried; the read multiplexer of the core is looked at only when a strobe or the late read strobe of a RAMR
asks for it, which comes three clocks after one). Whoever changes the core must keep that true: it is the one assumption of this proof that is not machine-checked here.
EQUIVALENT: no input sequence from reset separates them. NOT-EQUIVALENT: a sequence does (the clock is printed; a test with that stimulus kills the mutant). UNKNOWN: out of time.
"""
import argparse, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
_argv, sys.argv = sys.argv[1:], sys.argv[:1]
import mutate_fast as mf  # noqa: E402
sys.argv = ["host_equiv.py"] + _argv

WRAP = """module hm(input clk, input rst_n, input sck_i, input mosi_i, input csn_i, input [15:0] rdata, input rd_valid, input rd_late, output trigger);
  wire mg, mm, pg, pm; wire [7:0] cg, ag, cm, am; wire [15:0] wg, wm;
  gold g(.clk(clk), .rst_n(rst_n), .sck_i(sck_i), .mosi_i(mosi_i), .csn_i(csn_i), .miso_o(mg), .cmd_pulse(pg), .cmd(cg), .cmd_addr(ag), .cmd_wdata(wg), .rdata(rdata), .rd_valid(rd_valid), .rd_late(rd_late));
  gate m(.clk(clk), .rst_n(rst_n), .sck_i(sck_i), .mosi_i(mosi_i), .csn_i(csn_i), .miso_o(mm), .cmd_pulse(pm), .cmd(cm), .cmd_addr(am), .cmd_wdata(wm), .rdata(rdata), .rd_valid(rd_valid), .rd_late(rd_late));
  // the environment: the core's late-read strobe (rd_late) comes 3 clocks after a RAMR strobe and at no other time
  reg [3:0] since;
  always @(posedge clk) if (!rst_n) since <= 4'd15; else if (pg) since <= 4'd0; else if (since != 4'd15) since <= since + 4'd1;
  reg viol = 1'b0;
  reg [1:0] up = 2'd0;       // the chip's reset synchroniser holds the link in reset for its first two clocks
  wire now = (rd_late && since > 4'd5) || (up != 2'd2 && rst_n) || (rd_valid && ((pg && cg == 8'h00) || (pm && cm == 8'h00)));
  always @(posedge clk) begin
    if (now) viol <= 1'b1;
    if (up != 2'd2) up <= up + 2'd1;
  end
  wire bad = viol | now;
  wire eg = pg && cg != 8'h00, em = pm && cm != 8'h00;     // a strobe of command 0 does nothing in the core (every use of cmd_pulse is ANDed with a comparison with a nonzero command)
  assign trigger = ((mg != mm) | (eg != em) | ((eg | em) & ((cg != cm) | (ag != am) | (wg != wm)))) & ~bad;
endmodule
"""

YS = """read_verilog -sv gold/pw_host.v
hierarchy -top pw_host
proc; flatten
rename pw_host gold
opt -fast
techmap
opt -fast
async2sync
dffunmap
design -stash gdes
read_verilog -sv mut/pw_host.v
hierarchy -top pw_host
proc; flatten
rename pw_host gate
opt -fast
techmap
opt -fast
async2sync
dffunmap
design -copy-from gdes -as gold gold
read_verilog -sv wrap.v
hierarchy -top hm
proc
flatten
opt -fast
techmap
opt -fast
async2sync
dffunmap
setundef -zero -undriven -init
opt_clean -purge
write_blif m.blif
"""


def write_src(d, mut):
    os.makedirs(d, exist_ok=True)
    text = open(os.path.join(ROOT, "src/pw_host.v")).read()
    if mut is not None:
        path, n, a, b, new, name = mut
        assert path.endswith("pw_host.v")
        lines = text.split("\n")
        code, sep, comment = lines[n - 1].partition("//")
        lines[n - 1] = code[:a] + new + code[b:] + (sep + comment if sep else "")
        text = "\n".join(lines)
    open(os.path.join(d, "pw_host.v"), "w").write(text)


def prove(w, mut, timeout):
    write_src(os.path.join(w, "gold"), None)
    write_src(os.path.join(w, "mut"), mut)
    open(os.path.join(w, "wrap.v"), "w").write(WRAP)
    open(os.path.join(w, "run.ys"), "w").write(YS)
    r = subprocess.run(["yosys", "-q", "-l", "yosys.log", "run.ys"], cwd=w, capture_output=True, text=True)
    if r.returncode:
        return "UNKNOWN", "yosys: " + (r.stdout + r.stderr)[-200:]
    t0 = time.time()
    try:
        r = subprocess.run(["yosys-abc", "-c", "read_blif m.blif; strash; ifraig; scorr; dc2; bmc3 -F 120 -T %d; pdr -T %d" % (min(300, timeout), timeout)], cwd=w, capture_output=True, text=True, timeout=timeout + 300)
    except subprocess.TimeoutExpired:
        return "UNKNOWN", "abc timeout"
    out = r.stdout + r.stderr
    open(os.path.join(w, "abc.log"), "w").write(out)
    secs = int(time.time() - t0)
    if "Property proved" in out:
        return "EQUIVALENT", "pdr: no input sequence from reset separates them (%d s)" % secs
    m = re.search(r"was asserted in frame (\d+)", out)
    if m:
        return "NOT-EQUIVALENT", "differ after %s clocks" % m.group(1)
    return "UNKNOWN", "no verdict (%d s)" % secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--work", default="/tmp/host_equiv")
    ap.add_argument("--out")
    ap.add_argument("--shard", help="I/N: only the ids at positions I modulo N of the list")
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    os.chdir(ROOT)
    muts = mf.enumerate_mutants()
    ids = a.ids
    if len(ids) == 1 and os.path.exists(ids[0]):
        ids = [json.loads(l)["id"] if l.lstrip().startswith("{") else int(l) for l in open(ids[0]) if l.strip()]
    if a.shard:
        k, n = map(int, a.shard.split("/"))
        ids = ids[k::n]
    out = open(a.out, "a") if a.out else None
    for i in ids:
        i = None if str(i) == "self" else int(i)
        w = os.path.join(a.work, "w%s" % ("self" if i is None else i))
        shutil.rmtree(w, ignore_errors=True)
        os.makedirs(w)
        v, note = prove(w, None if i is None else muts[i], a.timeout)
        rec = {"id": i, "verdict": v, "note": note}
        if i is not None:
            rec.update(file=muts[i][0], line=muts[i][1], op=muts[i][5])
        print(json.dumps(rec), flush=True)
        if out:
            out.write(json.dumps(rec) + "\n"); out.flush()
        if v == "EQUIVALENT":
            shutil.rmtree(w, ignore_errors=True)


if __name__ == "__main__":
    main()
