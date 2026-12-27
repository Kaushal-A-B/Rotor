# Attribute the faults of a campaign to the register group they feed: python3 tools/gl_fast/attribute_faults.py (edit the three paths: decompressed submitted netlist, faults.tsv, merged results). Not part of the proof, a tool for reading the results.
import re,collections,sys
nl=open('/tmp/nl.v').read()
inst_re=re.compile(r"^\s*(sg13cmos5l_\w+)\s+(\\\S+\s|\w+)\s*\((.*?)\);",re.M|re.S)
conn_re=re.compile(r"\.(\w+)\(\s*([^()]*?)\s*\)",re.S)
OUT={'X','Y','Q','Q_N','Z','L_HI','L_LO','Q'}
cells=[]
for m in inst_re.finditer(nl):
    ct,nm,body=m.groups(); cn=conn_re.findall(body)
    cells.append((ct,nm.strip(),cn))
print(len(cells))
# order in faults.tsv: (pin number, instance, cell type, pin, net) -- load
F=[l.rstrip("\n").split("\t") for l in open('gl/vl/faults.tsv')]
drv={}; fan=collections.defaultdict(list)
seq=lambda c: c.replace('sg13cmos5l_','').startswith(('df','dl')) and not c.startswith('sg13cmos5l_dlygate')
for ci,(ct,nm,cn) in enumerate(cells):
    for p,n in cn:
        n=n.strip()
        if p in OUT: drv[n]=ci
        else: fan[n].append((ci,p))
def base(n):
    n=n.strip().lstrip('\\')
    n=re.sub(r'\[\d+\]','',n).strip()
    return n
def grp(n):
    b=base(n); 
    return b.split('.')[0]+'.'+(b.split('.')[1] if '.' in b else '') if '.' in b else b
cache={}
def fwd(net):
    # first sequential element reached forward (BFS), return named register group
    seen={net}; q=collections.deque([net])
    while q:
        n=q.popleft()
        for ci,p in fan.get(n,[]):
            ct,nm,cn=cells[ci]
            if seq(ct):
                for pp,nn in cn:
                    if pp in('Q','Q_N') : return grp(nn)
            else:
                for pp,nn in cn:
                    if pp in OUT and nn not in seen: seen.add(nn); q.append(nn)
        if len(seen)>300: break
    return 'output/other'
res={}
for l in open('/tmp/faults_merged.txt'):
    p=l.split(); res[int(p[0])]=p[1]=='detected'
tab=collections.defaultdict(lambda:[0,0])
for i,f in enumerate(F):
    net=f[4]
    ct=f[2]
    if seq(ct):
        for ci in [drv.get(net)]:
            g=grp(net) if net.startswith('\\') else None
    else: g=None
    if g is None: g='~'+fwd(net)
    for s in (0,1):
        t=tab[g]; t[0]+=1; t[1]+=res[2*i+s]
for g,(n,d) in sorted(tab.items(),key=lambda x:-x[1][0])[:45]:
    print("%-28s %6d  det %5d  %5.1f%%"%(g,n,d,100*d/n))
