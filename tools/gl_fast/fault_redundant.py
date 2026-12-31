#!/usr/bin/env python3
"""Which stuck-at faults can no input and no register value ever expose?  (They do not change the circuit: no test can detect them.)

    fault_redundant.py NETLIST.v STDCELL.lib FAULTS.tsv IDS.txt OUT.txt [--inv INV.txt] [--abc yosys-abc]

NETLIST.v is the submitted gate-level netlist, STDCELL.lib the PDK's Liberty file for its cells (the cell functions come from it), FAULTS.tsv the fault
sites of tools/gl_fast/mkfaults.py (pin number, instance, cell, output pin, net), IDS.txt the fault numbers to look at (2*pin + stuck value, as in the
results of the fault campaign), one per line. OUT.txt gets one line per fault that is proved redundant: its number.

How: the netlist is read as a network of gates (a flip-flop's or latch's output is a free input to the logic, its D, enable, reset and clock pins and the
SRAM macro's inputs are outputs of it, and so are the chip's output pins; the SRAM macro's outputs are free inputs). A stuck-at fault forces the net of one
cell output to a constant. Every net that can then change is recomputed; where the logic cancels the change (a constant at a gate, the same function reached by
another path) the cone ends there. If no output of the logic is reached, the fault is redundant by construction. Otherwise the outputs that differ become one
miter output per fault (an OR of XORs of faulty and fault-free function) of one big AIG, and ABC's SAT sweeping (`ifraig`) shows which of them are the constant 0:
the logic of one clock is then the same with the fault as without it, for every value of the inputs and of every register, so it is the same circuit.
A fault that is not proved redundant here may still be undetectable (it may need a register value that no input sequence reaches), and may be redundant under
register invariants (--inv, below).

--inv INV.txt: Verilog-like conditions on register outputs that hold in every reachable state (proved separately); a miter output counts only where all of them
hold. One condition per line, `net_name == value` or `net_a == net_b` or `net_a != net_b`, nets named as in the netlist.
"""
import argparse, collections, os, re, subprocess, sys, tempfile


class Aig:
    def __init__(self):
        self.n_in = 0
        self.nodes = []              # (a, b) fanin literals of AND node k (variable index n_in_total + k + 1 assigned at write time)
        self.table = {}
        self.inputs = []

    def new_input(self):
        # inputs are numbered after all the variables of the AND nodes are known: keep them as negative placeholders resolved at write time
        self.inputs.append(None)
        return -(len(self.inputs))          # placeholder variable id (negative), literal = 2*id with sign trick below

    # literals: even = positive. variable ids: inputs 1..I, ands I+1..: resolved at write; internally ands as ('a', k) are kept as
    # integers 2*(1_000_000 + k) so that they never collide with an input literal 2*(1..I)
    BASE = 1 << 24

    def lit_input(self, k):
        return 2 * (k + 1)

    def AND(self, a, b):
        if a == 0 or b == 0:
            return 0
        if a == 1:
            return b
        if b == 1:
            return a
        if a == b:
            return a
        if a == (b ^ 1):
            return 0
        if a > b:
            a, b = b, a
        key = (a, b)
        v = self.table.get(key)
        if v is None:
            self.nodes.append(key)
            v = 2 * (self.BASE + len(self.nodes) - 1)
            self.table[key] = v
        return v

    def OR(self, a, b):
        return self.AND(a ^ 1, b ^ 1) ^ 1

    def XOR(self, a, b):
        return self.OR(self.AND(a, b ^ 1), self.AND(a ^ 1, b))

    def MUX(self, s, a0, a1):
        return self.OR(self.AND(s ^ 1, a0), self.AND(s, a1))


class L:
    """a literal with Python's operators, for the Liberty functions"""
    def __init__(self, g, v):
        self.g, self.v = g, v

    def __and__(self, o): return L(self.g, self.g.AND(self.v, o.v))
    def __or__(self, o): return L(self.g, self.g.OR(self.v, o.v))
    def __xor__(self, o): return L(self.g, self.g.XOR(self.v, o.v))
    def __invert__(self): return L(self.g, self.v ^ 1)


def load_functions(lib):
    t = open(lib).read()
    out = {}
    for c in re.split(r"\n\s*cell\s*\(", t)[1:]:
        name = re.match(r'\s*"?([A-Za-z0-9_]+)', c).group(1)
        fs = re.findall(r'pin\s*\(\s*"?(\w+)"?\s*\)\s*\{[^{}]*?function\s*:\s*"([^"]*)"', c, re.S)
        if fs and "IQ" not in fs[0][1]:
            out[name] = fs
    return out


CODE = {}


def to_py(expr):
    return expr.replace("!", "~").replace("*", "&").replace("+", "|")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist"); ap.add_argument("lib"); ap.add_argument("faults"); ap.add_argument("ids"); ap.add_argument("out")
    ap.add_argument("--inv"); ap.add_argument("--abc", default="yosys-abc")
    ap.add_argument("--maxcone", type=int, default=400, help="a fault whose change reaches more nets than this is left open (it is almost never redundant, and its miter is large)")
    a = ap.parse_args()
    funcs = load_functions(a.lib)
    text = open(a.netlist).read()
    inst_re = re.compile(r"^\s*(sg13cmos5l_\w+|RM_\w+)\s+(\\\S+\s|\w+)\s*\((.*?)\);", re.M | re.S)
    conn_re = re.compile(r"\.(\w+)\(\s*([^()]*?)\s*\)", re.S)
    cells = []
    for m in inst_re.finditer(text):
        ct, nm, body = m.groups()
        conn = {p: n.strip() for p, n in conn_re.findall(body)}
        cells.append((ct, nm.strip(), conn))
    g = Aig()
    src = {}                       # net -> literal for the free inputs
    nin = [0]

    def source(net):
        v = src.get(net)
        if v is None:
            v = g.lit_input(nin[0]); nin[0] += 1
            src[net] = v
        return v

    comb = []                      # (instance, cell type, {pin: net}, [(outpin, outnet, function)])
    sinks = []                     # (what, net)
    seq_out = set()
    drv = {}
    consts = {}
    for ct, nm, conn in cells:
        if ct.startswith("sg13cmos5l_decap") or ct.startswith("sg13cmos5l_fill") or ct.startswith("sg13cmos5l_antenna"):
            continue
        if ct == "sg13cmos5l_tiehi":
            consts[conn["L_HI"]] = 1; drv[conn["L_HI"]] = nm; continue
        if ct == "sg13cmos5l_tielo":
            consts[conn["L_LO"]] = 0; drv[conn["L_LO"]] = nm; continue
        if ct == "sg13cmos5l_dfrbpq_1":
            seq_out.add(conn["Q"]); drv[conn["Q"]] = nm
            for p in ("D", "RESET_B", "CLK"):
                sinks.append((nm + "." + p, conn[p]))
            continue
        if ct == "sg13cmos5l_dlhq_1":
            seq_out.add(conn["Q"]); drv[conn["Q"]] = nm
            for p in ("D", "GATE"):
                sinks.append((nm + "." + p, conn[p]))
            continue
        if ct.startswith("RM_"):
            for p, n in conn.items():
                nets = [x.strip() for x in n.strip("{}").split(",")] if n.startswith("{") else [n]
                for x in nets:
                    if p == "A_DOUT":
                        seq_out.add(x); drv[x] = nm
                    else:
                        sinks.append((nm + "." + p, x))
            continue
        fs = [(p, ex) for p, ex in funcs[ct] if p in conn]          # an output that drives nothing is not connected
        if not fs:
            continue
        comb.append((nm, ct, conn, fs))
        for p, _ in fs:
            drv[conn[p]] = nm
    outs = [n for n in set(re.findall(r"\b(?:uo_out|uio_out|uio_oe)\[\d\]", text))]
    for n in outs:
        sinks.append(("pin " + n, n))

    # topological order of the combinational cells
    byout = {}
    for i, (nm, ct, conn, fs) in enumerate(comb):
        for p, _ in fs:
            byout[conn[p]] = i
    order, state = [], {}
    sys.setrecursionlimit(1000000)

    def visit(i):
        stack = [(i, 0)]
        while stack:
            k, phase = stack.pop()
            if phase == 1:
                order.append(k); state[k] = 2; continue
            if state.get(k):
                continue
            state[k] = 1
            stack.append((k, 1))
            nm, ct, conn, fs = comb[k]
            for p, n in conn.items():
                if p in dict(fs):
                    continue
                j = byout.get(n)
                if j is not None and not state.get(j):
                    stack.append((j, 0))
    for i in range(len(comb)):
        if not state.get(i):
            visit(i)
    pos = {k: r for r, k in enumerate(order)}
    fanout = collections.defaultdict(list)       # net -> comb cells reading it
    for i, (nm, ct, conn, fs) in enumerate(comb):
        outpins = {p for p, _ in fs}
        for p, n in conn.items():
            if p not in outpins:
                fanout[n].append(i)
    sinknets = collections.defaultdict(list)
    for what, n in sinks:
        sinknets[n].append(what)

    good = {}

    def val(net, env):
        v = env.get(net)
        if v is not None:
            return v
        if net in consts:
            return consts[net]
        if net in good:
            return good[net]
        return source(net)

    def evalcell(i, env):
        nm, ct, conn, fs = comb[i]
        pins = {p: L(g, val(n, env)) for p, n in conn.items() if p not in {q for q, _ in fs}}
        res = {}
        for p, ex in fs:
            code = CODE.get(ex)
            if code is None:
                code = CODE[ex] = compile(to_py(ex), "<f>", "eval")
            r = eval(code, {"__builtins__": {}}, pins)
            if isinstance(r, int):
                r = L(g, r)
            res[conn[p]] = r.v
        return res

    for i in order:
        for net, v in evalcell(i, {}).items():
            good[net] = v

    # fault sites
    site = {}
    for l in open(a.faults):
        f = l.rstrip("\n").split("\t")
        site[int(f[0])] = f[4].strip()
    ids = [int(x) for x in open(a.ids).read().split()]
    inv = 1
    if a.inv:
        for l in open(a.inv):
            l = l.strip()
            if not l or l.startswith("#"):
                continue
            m = re.match(r"(\S.*?)\s*(==|!=)\s*(\S+)$", l)
            x = L(g, val(m.group(1).strip(), {}))
            y = L(g, int(m.group(3))) if m.group(3) in ("0", "1") else L(g, val(m.group(3), {}))
            e = ~(x ^ y)
            if m.group(2) == "!=":
                e = ~e
            inv = g.AND(inv, e.v)
    result = {}
    miters = []
    for fid in ids:
        net = site[fid // 2]
        stuck = fid % 2
        env = {net: stuck}
        # a net that is a constant already, driven by a tie cell of the same value: nothing changes
        if net in consts and consts[net] == stuck:
            result[fid] = "same"
            continue
        changed = {net}
        heap = sorted({pos[i] for i in fanout.get(net, []) if i in pos})
        import heapq
        heapq.heapify(heap)
        seen = set(heap)
        while heap:
            r = heapq.heappop(heap)
            i = order[r]
            if len(changed) > a.maxcone:
                break
            for onet, v in evalcell(i, env).items():
                gv = good[onet]
                if v != gv:
                    env[onet] = v
                    changed.add(onet)
                    for j in fanout.get(onet, []):
                        rj = pos[j]
                        if rj not in seen:
                            seen.add(rj); heapq.heappush(heap, rj)
        if len(changed) > a.maxcone:
            result[fid] = "open"
            continue
        diffs = []
        for n in changed:
            if n in sinknets:
                gv = good[n] if n in good else consts[n] if n in consts else src.get(n, source(n))
                fv = env[n]
                if gv != fv:
                    diffs.append(g.XOR(gv, fv))
        if not diffs:
            result[fid] = "structural"
            continue
        o = 0
        for d in diffs:
            o = g.OR(o, d)
        o = g.AND(o, inv)
        if o == 0:
            result[fid] = "structural"
        else:
            miters.append((fid, o))
    # write the AIG and let ABC sweep it
    I, A = nin[0], len(g.nodes)

    def var(l):
        v = l >> 1
        if v >= Aig.BASE:
            v = I + 1 + (v - Aig.BASE)
        return 2 * v + (l & 1)
    tmp = tempfile.mkdtemp(prefix="fr_")
    def varint(x):
        out = bytearray()
        while x & ~0x7F:
            out.append((x & 0x7F) | 0x80); x >>= 7
        out.append(x)
        return bytes(out)
    with open(os.path.join(tmp, "m.aig"), "wb") as f:
        f.write(("aig %d %d 0 %d %d\n" % (I + A, I, len(miters), A)).encode())
        for fid, o in miters:
            f.write(("%d\n" % var(o)).encode())
        for k, (x, y) in enumerate(g.nodes):
            lhs = 2 * (I + 1 + k)
            r0, r1 = var(x), var(y)
            if r0 < r1:
                r0, r1 = r1, r0
            f.write(varint(lhs - r0) + varint(r0 - r1))
    r = subprocess.run([a.abc, "-c", "read_aiger m.aig; strash; ifraig; write_aiger r.aig"], cwd=tmp, capture_output=True, text=True)
    data = open(os.path.join(tmp, "r.aig"), "rb").read()
    hdr, rest = data.split(b"\n", 1)
    parts = hdr.split()
    nl, no = int(parts[3]), int(parts[4])
    lines = rest.split(b"\n", nl + no)
    outlits = [int(x) for x in lines[nl:nl + no]]
    for (fid, o), lit in zip(miters, outlits):
        result[fid] = "proved" if lit == 0 else "open"
    with open(a.out, "w") as f:
        for fid in ids:
            f.write("%d %s\n" % (fid, result.get(fid, "open")))
    c = collections.Counter(result.values())
    print(dict(c), "of", len(ids))


if __name__ == "__main__":
    main()
