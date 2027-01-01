#!/usr/bin/env python3
"""Can any input sequence tell a surviving mutant of src/pw_core.v from the original?  Sequential equivalence of the core with a model checker (ABC's PDR).

    tools/core_equiv.py ID|FILE [ID ...] [--work DIR] [--out FILE] [--timeout S]

The core (the barrel processor, the timing units, the serial and CRC units, the command decoder) is read twice, the original and the mutant, with the same inputs, started from
the all-zero state of the simulations. Inputs: the pins, rst_n (any reset at any time) and the host link's command strobe, command, address and data. The program memory's and the
data memory's read data are free inputs too, the same for both: anything a memory could return, which is more than the chip's memories return.
trigger is 1 when the two differ at a clock in what the rest of the chip can see: the output pins and their enables, the late-read strobe, the answer to a host read when there is a
strobe, and what the core asks of the two memories (enable, write, address, data).

Two assumptions about the environment are built in, and are the only things the proof takes from outside the core: rst_n is low for the first two clocks (the chip's reset synchroniser
makes it so), and the host link gives a command strobe only if at least 32 clocks have passed since the last reset and since the last strobe (a frame is 32 SCK edges; proved on the
host link's own RTL by docs/mutation_data/prove_host_spacing.sh). A violation of either is remembered, and from then on trigger stays 0, so a proof holds for every input sequence
the chip's pins can produce.
EQUIVALENT: no such input sequence separates the mutant from the original. NOT-EQUIVALENT: a sequence does (its length is printed; the memories' read data are free, so a sequence may need data the chip's memories would not return: check it on the chip before calling the mutant killable). UNKNOWN: out of time.
Not run on the whole core with success before: with the memories cut out it still has about 4,500 flip-flops and the checker did not finish on the first mutant in 25 minutes; docs/mutation.md says what the cloud runs of it gave.
"""
import argparse, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
_argv, sys.argv = sys.argv[1:], sys.argv[:1]
import mutate_fast as mf  # noqa: E402
sys.argv = ["core_equiv.py"] + _argv

WRAP = """module cm(input clk, input rst_n, input [15:0] pins_raw, input cmd_pulse, input [7:0] cmd, input [7:0] cmd_addr, input [15:0] cmd_wdata, input [15:0] mx_iq, input [15:0] mx_dq, output trigger);
  wire [15:0] gpo, gpe, mpo, mpe, grd, mrd; wire grd_v, mrd_v, grl, mrl;
  wire giwe, miwe; wire [7:0] gia, mia; wire [15:0] gid, mid;
  wire gen, men, gdwe, mdwe; wire [7:0] gda, mda; wire [15:0] gdd, mdd;
  gold g(.clk(clk), .rst_n(rst_n), .pins_raw(pins_raw), .pin_out(gpo), .pin_oe(gpe), .cmd_pulse(cmd_pulse), .cmd(cmd), .cmd_addr(cmd_addr), .cmd_wdata(cmd_wdata),
         .cmd_rdata(grd), .cmd_rd(grd_v), .cmd_rdl(grl), .mx_iwe(giwe), .mx_iaddr(gia), .mx_idin(gid), .mx_iq(mx_iq), .mx_den(gen), .mx_dwe(gdwe), .mx_daddr(gda), .mx_ddin(gdd), .mx_dq(mx_dq));
  gate m(.clk(clk), .rst_n(rst_n), .pins_raw(pins_raw), .pin_out(mpo), .pin_oe(mpe), .cmd_pulse(cmd_pulse), .cmd(cmd), .cmd_addr(cmd_addr), .cmd_wdata(cmd_wdata),
         .cmd_rdata(mrd), .cmd_rd(mrd_v), .cmd_rdl(mrl), .mx_iwe(miwe), .mx_iaddr(mia), .mx_idin(mid), .mx_iq(IZERO), .mx_den(men), .mx_dwe(mdwe), .mx_daddr(mda), .mx_ddin(mdd), .mx_dq(mx_dq));
  // the environment: no command strobe within 32 clocks of a reset or of the last strobe
  reg [6:0] quiet;       // clocks since the last reset or strobe, saturating at 32
  reg viol = 1'b0;
  reg [1:0] up = 2'd0;   // the chip's reset synchroniser holds the core in reset for its first two clocks
  always @(posedge clk) begin
    if (!rst_n || cmd_pulse) quiet <= 7'd0; else if (quiet != 7'd32) quiet <= quiet + 7'd1;
    if ((cmd_pulse && quiet != 7'd32) || (up != 2'd2 && rst_n)) viol <= 1'b1;
    if (up != 2'd2) up <= up + 2'd1;
  end
  wire bad = viol | (cmd_pulse && quiet != 7'd32) | (up != 2'd2 && rst_n);
  wire diff = (gpo != mpo) | (gpe != mpe) | (grl != mrl) | (cmd_pulse & ((grd != mrd) | (grd_v != mrd_v)))
            | (giwe != miwe) | (giwe & ((gia != mia) | (gid != mid))) | (gen != men) | (gen & ((gdwe != mdwe) | (gda != mda) | (gdwe & (gdd != mdd))));
  assign trigger = diff & ~bad;
endmodule
"""

YS = """read_verilog -sv gold/pw_core.v
hierarchy -top pw_core
proc; flatten
rename pw_core gold
memory_map
opt -fast
techmap
opt -fast
async2sync
dffunmap
design -stash gdes
read_verilog -sv mut/pw_core.v
hierarchy -top pw_core
proc; flatten
rename pw_core gate
memory_map
opt -fast
techmap
opt -fast
async2sync
dffunmap
design -copy-from gdes -as gold gold
read_verilog -sv wrap.v
hierarchy -top cm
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
    text = open(os.path.join(ROOT, "src/pw_core.v")).read()
    if mut is not None:
        path, n, a, b, new, name = mut
        assert path.endswith("pw_core.v")
        lines = text.split("\n")
        code, sep, comment = lines[n - 1].partition("//")
        lines[n - 1] = code[:a] + new + code[b:] + (sep + comment if sep else "")
        text = "\n".join(lines)
    text, n1 = re.subn(r"pw_imem #\(\.WORDS\(IMEM_WORDS\)\) imem \(\s*\.clk\(clk\), \.we\(iw_go\), \.addr\(iw_go \? cmd_addr : fpc\), \.din\(cmd_wdata\), \.dout\(imem_q\)\s*\);",
                       "assign mx_iwe = iw_go; assign mx_iaddr = iw_go ? cmd_addr : fpc; assign mx_idin = cmd_wdata; assign imem_q = mx_iq;", text)
    text, n2 = re.subn(r"pw_dram #\(\.WORDS\(RAM_WORDS\)\) dram \(\s*\.clk\(clk\), \.en\(d_en\), \.we\(d_we\), \.addr\(d_addr\),\s*\.din\(hr_go \? cmd_wdata : regs\[\{t1, ir1\[10:8\]\}\]\), \.dout\(dram_q\)\s*\);",
                       "assign mx_den = d_en; assign mx_dwe = d_we; assign mx_daddr = d_addr; assign mx_ddin = hr_go ? cmd_wdata : regs[{t1, ir1[10:8]}]; assign dram_q = mx_dq;", text)
    assert n1 == 1 and n2 == 1, "memory instances not found"
    text = text.replace("    output wire        cmd_rdl\n);", """    output wire        cmd_rdl,
    output wire        mx_iwe, output wire [7:0] mx_iaddr, output wire [15:0] mx_idin, input wire [15:0] mx_iq,
    output wire        mx_den, output wire mx_dwe, output wire [RAM_AW-1:0] mx_daddr, output wire [15:0] mx_ddin, input wire [15:0] mx_dq
);""", 1)
    assert "mx_dq" in text
    open(os.path.join(d, "pw_core.v"), "w").write(text)


def prove(w, mut, timeout, izero=None):
    write_src(os.path.join(w, "gold"), None)
    write_src(os.path.join(w, "mut"), mut)
    # izero=C: the mutant's program memory returns C where the original's returns the word 0 (the mutants of the program memory's words above its last one): the same core, the other word
    open(os.path.join(w, "wrap.v"), "w").write(WRAP.replace("IZERO", "(mx_iq == 16'h0 ? 16'h%04x : mx_iq)" % izero if izero is not None else "mx_iq"))
    open(os.path.join(w, "run.ys"), "w").write(YS)
    r = subprocess.run(["yosys", "-q", "-l", "yosys.log", "run.ys"], cwd=w, capture_output=True, text=True)
    if r.returncode:
        return "UNKNOWN", "yosys: " + (r.stdout + r.stderr)[-300:]
    t0 = time.time()
    try:
        r = subprocess.run(["yosys-abc", "-c", "read_blif m.blif; strash; ifraig; scorr; dc2; bmc3 -F 200 -T %d; write_cex -n cex.txt; pdr -T %d" % (min(600, timeout), timeout)], cwd=w, capture_output=True, text=True, timeout=timeout + 600)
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
    ap.add_argument("--work", default="/tmp/core_equiv")
    ap.add_argument("--out")
    ap.add_argument("--shard", help="I/N: only the ids at positions I modulo N of the list")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--izero", type=lambda x: int(x, 16), help="hex word: run the unmodified core against itself with this word in place of the word 0 in the mutant's instruction stream")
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
        v, note = prove(w, None if i is None else muts[i], a.timeout, a.izero)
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
