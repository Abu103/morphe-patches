#!/usr/bin/env python3
"""mre - fast stock-APK reverse-engineering index. Stdlib only, no jadx/apktool.

  mre.py index APK                    build/refresh cache (keyed by APK sha256), ~1 min first time
  mre.py str TEXT [-x] [-r] [-n 20]   strings (substring | -x exact | -r regex) + methods that use them
  mre.py cls TEXT                     classes containing TEXT
  mre.py meth TEXT                    methods; TEXT = name | Lcls;->name | Lcls;->name(sig)
  mre.py refs MEMBER                  callers / accessors / users of a method, field, type or string
  mre.py dis MEMBER [-n 300]          disassembly of method(s) (refs resolved)
  mre.py fp KT_FILE_OR_DIR [-k Name]  validate Kotlin Fingerprint objects against the stock APK

APK arg defaults to $MRE_APK. Cache dir: $MRE_CACHE or ~/.cache/mre. Output is always bounded (-n).
Fingerprint validation mirrors morphe-patcher defaults (type-decl compare, filters in order,
MatchAfterAnywhere/Immediately/Within). custom{} is evaluated three-valued (simple single-expression lambdas only)
(reported PARTIAL), exotic locations (treated as Anywhere, reported approx).
"""
import sys, os, re, struct, hashlib, sqlite3, zipfile, mmap, argparse, json, time
from array import array

# ---------------------------------------------------------------- opcodes
_N = ("nop move move/from16 move/16 move-wide move-wide/from16 move-wide/16 move-object move-object/from16 "
      "move-object/16 move-result move-result-wide move-result-object move-exception return-void return "
      "return-wide return-object const/4 const/16 const const/high16 const-wide/16 const-wide/32 const-wide "
      "const-wide/high16 const-string const-string/jumbo const-class monitor-enter monitor-exit check-cast "
      "instance-of array-length new-instance new-array filled-new-array filled-new-array/range fill-array-data "
      "throw goto goto/16 goto/32 packed-switch sparse-switch cmpl-float cmpg-float cmpl-double cmpg-double "
      "cmp-long if-eq if-ne if-lt if-ge if-gt if-le if-eqz if-nez if-ltz if-gez if-gtz if-lez").split()
_N += ["unused"] * 6
for p in ("aget", "aput"):
    _N += [p] + [p + s for s in ("-wide", "-object", "-boolean", "-byte", "-char", "-short")]
for p in ("iget", "iput", "sget", "sput"):
    _N += [p] + [p + s for s in ("-wide", "-object", "-boolean", "-byte", "-char", "-short")]
_N += ["invoke-virtual", "invoke-super", "invoke-direct", "invoke-static", "invoke-interface", "unused"]
_N += ["invoke-virtual/range", "invoke-super/range", "invoke-direct/range", "invoke-static/range",
       "invoke-interface/range", "unused", "unused"]
_N += ("neg-int not-int neg-long not-long neg-float neg-double int-to-long int-to-float int-to-double long-to-int "
       "long-to-float long-to-double float-to-int float-to-long float-to-double double-to-int double-to-long "
       "double-to-float int-to-byte int-to-char int-to-short").split()
_ar = "add sub mul div rem and or xor shl shr ushr".split()
_N += [o + "-int" for o in _ar] + [o + "-long" for o in _ar] + [o + "-float" for o in _ar[:5]] + \
      [o + "-double" for o in _ar[:5]]
_N += [o + "-int/2addr" for o in _ar] + [o + "-long/2addr" for o in _ar] + \
      [o + "-float/2addr" for o in _ar[:5]] + [o + "-double/2addr" for o in _ar[:5]]
_N += ["add-int/lit16", "rsub-int", "mul-int/lit16", "div-int/lit16", "rem-int/lit16", "and-int/lit16",
       "or-int/lit16", "xor-int/lit16"]
_N += ["add-int/lit8", "rsub-int/lit8", "mul-int/lit8", "div-int/lit8", "rem-int/lit8", "and-int/lit8",
       "or-int/lit8", "xor-int/lit8", "shl-int/lit8", "shr-int/lit8", "ushr-int/lit8"]
_N += ["unused"] * 23
_N += ["invoke-polymorphic", "invoke-polymorphic/range", "invoke-custom", "invoke-custom/range",
       "const-method-handle", "const-method-type"]
assert len(_N) == 256, len(_N)
OPNAME = _N
OPVAL = {n.upper().replace("/", "_").replace("-", "_"): i for i, n in enumerate(_N) if n != "unused"}

W = bytearray([1] * 256)
for r, w in (((0x02, 0x02), 2), ((0x03, 0x03), 3), ((0x05, 0x05), 2), ((0x06, 0x06), 3), ((0x08, 0x08), 2),
             ((0x09, 0x09), 3), ((0x13, 0x13), 2), ((0x14, 0x14), 3), ((0x15, 0x16), 2), ((0x17, 0x17), 3),
             ((0x18, 0x18), 5), ((0x19, 0x19), 2), ((0x1a, 0x1a), 2), ((0x1b, 0x1b), 3), ((0x1c, 0x1c), 2), ((0x1f, 0x20), 2),
             ((0x22, 0x23), 2), ((0x24, 0x26), 3), ((0x29, 0x29), 2), ((0x2a, 0x2c), 3), ((0x2d, 0x3d), 2),
             ((0x44, 0x6d), 2), ((0x6e, 0x72), 3), ((0x74, 0x78), 3), ((0x90, 0xaf), 2), ((0xd0, 0xe2), 2),
             ((0xfa, 0xfb), 4), ((0xfc, 0xfd), 3), ((0xfe, 0xff), 2)):
    for o in range(r[0], r[1] + 1):
        W[o] = w
KIND = {}
for o in (0x1a, 0x1b): KIND[o] = 's'
for o in (0x1c, 0x1f, 0x20, 0x22, 0x23, 0x24, 0x25): KIND[o] = 't'
for o in range(0x52, 0x6e): KIND[o] = 'f'
for o in list(range(0x6e, 0x73)) + list(range(0x74, 0x79)): KIND[o] = 'm'
KC = {'s': 0, 't': 1, 'f': 2, 'm': 3}
PRIM = set("BCDFIJSZV")

def s32(v): return v - (1 << 32) if v & 0x80000000 else v
def s16(v): return v - 65536 if v & 0x8000 else v
def s64(v): return v - (1 << 64) if v & (1 << 63) else v

# ---------------------------------------------------------------- dex
def uleb(d, p):
    r = s = 0
    while True:
        b = d[p]; p += 1
        r |= (b & 0x7f) << s
        if b < 0x80: return r, p
        s += 7

class Dex:
    def __init__(self, path):
        f = open(path, "rb")
        self.d = d = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        (self.ns, so, nt, to, npr, po, nf, fo, nm, mo, nc, co) = struct.unpack_from("<12I", d, 0x38)
        self.strs = []
        for i in range(self.ns):
            p = struct.unpack_from("<I", d, so + 4 * i)[0]
            _, p = uleb(d, p)
            self.strs.append(d[p:d.find(b"\0", p)].decode("utf-8", "replace"))
        self.types = [self.strs[struct.unpack_from("<I", d, to + 4 * i)[0]] for i in range(nt)]
        self.protos = []
        for i in range(npr):
            sh, rt, off = struct.unpack_from("<3I", d, po + 12 * i)
            ps = ""
            if off:
                n = struct.unpack_from("<I", d, off)[0]
                ps = "".join(self.types[t] for t in struct.unpack_from("<%dH" % n, d, off + 4))
            self.protos.append("(" + ps + ")" + self.types[rt])
        self.fields = [struct.unpack_from("<HHI", d, fo + 8 * i) for i in range(nf)]
        self.meths = [struct.unpack_from("<HHI", d, mo + 8 * i) for i in range(nm)]
        self.cdefs = [struct.unpack_from("<8I", d, co + 32 * i) for i in range(nc)]
        self._r = {}

    def ref(self, kind, idx):
        k = (kind, idx)
        v = self._r.get(k)
        if v is None:
            if kind == 's': v = self.strs[idx]
            elif kind == 't': v = self.types[idx]
            elif kind == 'f':
                c, t, n = self.fields[idx]; v = "%s->%s:%s" % (self.types[c], self.strs[n], self.types[t])
            else:
                c, p, n = self.meths[idx]; v = "%s->%s%s" % (self.types[c], self.strs[n], self.protos[p])
            self._r[k] = v
        return v

    def classes(self):
        """yield (type, access, super, [(midx, access, code_off)])"""
        d = self.d
        for cd in self.cdefs:
            ci, acc, sup, _, _, _, cdo, _ = cd
            ms = []
            if cdo:
                sf, p = uleb(d, cdo); inf, p = uleb(d, p); dm, p = uleb(d, p); vm, p = uleb(d, p)
                for _ in range(sf + inf):
                    _, p = uleb(d, p); _, p = uleb(d, p)
                for cnt in (dm, vm):
                    mi = 0
                    for _ in range(cnt):
                        diff, p = uleb(d, p); a, p = uleb(d, p); off, p = uleb(d, p)
                        mi += diff; ms.append((mi, a, off))
            yield self.types[ci], acc, (self.types[sup] if sup != 0xffffffff else ""), ms

    def units(self, off):
        regs, ins, outs, tries, dbg, n = struct.unpack_from("<4HII", self.d, off)
        a = array("H"); a.frombytes(self.d[off + 16: off + 16 + 2 * n])
        if sys.byteorder == "big": a.byteswap()
        return a, n

    def decode(self, off):
        """-> list of (unit_index, op, kind, text, literal)"""
        a, n = self.units(off); out = []; i = 0
        while i < n:
            u = a[i]; op = u & 255
            if op == 0 and u:
                if u == 0x100: w = a[i + 1] * 2 + 4
                elif u == 0x200: w = a[i + 1] * 4 + 2
                else: w = ((a[i + 2] | a[i + 3] << 16) * a[i + 1] + 1) // 2 + 4
                i += w; continue
            k = KIND.get(op); txt = None; lit = None
            if k:
                idx = (a[i + 1] | a[i + 2] << 16) if op == 0x1b else a[i + 1]
                txt = self.ref(k, idx)
            elif op == 0x12: lit = ((u >> 12) & 15) - (16 if (u >> 12) & 8 else 0)
            elif op in (0x13, 0x16): lit = s16(a[i + 1])
            elif op in (0x14, 0x17): lit = s32(a[i + 1] | a[i + 2] << 16)
            elif op in (0x15,): lit = s32(a[i + 1] << 16)
            elif op == 0x19: lit = s64(a[i + 1] << 48)
            elif op == 0x18: lit = s64(a[i + 1] | a[i + 2] << 16 | a[i + 3] << 32 | a[i + 4] << 48)
            elif 0xd0 <= op <= 0xd7: lit = s16(a[i + 1])
            elif 0xd8 <= op <= 0xe2:
                v = a[i + 1] >> 8; lit = v - 256 if v & 128 else v
            out.append((i, op, k, txt, lit))
            i += W[op]
        return out

# ---------------------------------------------------------------- index
def cache_dir(): return os.environ.get("MRE_CACHE") or os.path.expanduser("~/.cache/mre")

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""): h.update(b)
    return h.hexdigest()

def split_params(sig):
    return re.findall(r"\[*(?:[BCDFIJSZV]|L[^;]+;)", sig[1:sig.index(")")])

def strpool(d, p):
    """ResStringPool at p -> list[str]."""
    t, hs, sz = struct.unpack_from("<HHI", d, p)
    assert t == 1, "not a string pool"
    cnt, sty, fl, ss, ys = struct.unpack_from("<5I", d, p + 8)
    utf8 = bool(fl & 0x100); out = []
    for i in range(cnt):
        q = p + ss + struct.unpack_from("<I", d, p + hs + 4 * i)[0]
        if utf8:
            l = d[q]; q += 1
            if l & 0x80: q += 1
            bl = d[q]; q += 1
            if bl & 0x80: bl = ((bl & 0x7f) << 8) | d[q]; q += 1
            out.append(d[q:q + bl].decode("utf-8", "replace"))
        else:
            l = struct.unpack_from("<H", d, q)[0]; q += 2
            if l & 0x8000: l = ((l & 0x7fff) << 16) | struct.unpack_from("<H", d, q)[0]; q += 2
            out.append(d[q:q + 2 * l].decode("utf-16le", "replace"))
    return out

class ResTable:
    """Minimal resources.arsc reader: resource id for a type name + entry name (stdlib only)."""
    def __init__(self, data):
        self.d = data; self.packages = []
        t, hs, sz = struct.unpack_from("<HHI", data, 0)
        assert t == 2, "not an ARSC"
        p = hs
        while p + 8 <= len(data):
            t, hs2, sz2 = struct.unpack_from("<HHI", data, p)
            if sz2 == 0: break
            if t == 0x0200:
                pid = struct.unpack_from("<I", data, p + 8)[0]
                tso, kso = struct.unpack_from("<I", data, p + 268)[0], struct.unpack_from("<I", data, p + 276)[0]
                types = strpool(data, p + tso); keys = strpool(data, p + kso)
                entries = {}
                q = p + hs2
                while q + 8 <= p + sz2:
                    t3, hs3, sz3 = struct.unpack_from("<HHI", data, q)
                    if sz3 == 0: break
                    if t3 == 0x0201:   # RES_TABLE_TYPE_TYPE (0x0202 is the type spec)
                        tid, flags = data[q + 8], data[q + 9]
                        ec, es = struct.unpack_from("<II", data, q + 12)
                        if flags & 1:   # sparse: (uint16 idx, uint16 offset/4) pairs
                            for i in range(ec):
                                idx, off16 = struct.unpack_from("<HH", data, q + hs3 + 4 * i)
                                if off16 == 0xffff: continue
                                e = q + es + off16 * 4
                                k = struct.unpack_from("<I", data, e + 4)[0]
                                entries.setdefault((tid, k), (pid << 24) | (tid << 16) | idx)
                        else:
                            for i in range(ec):
                                off = struct.unpack_from("<I", data, q + hs3 + 4 * i)[0]
                                if off == 0xffffffff: continue
                                e = q + es + off
                                k = struct.unpack_from("<I", data, e + 4)[0]
                                entries.setdefault((tid, k), (pid << 24) | (tid << 16) | i)
                    q += sz3
                self.packages.append((types, keys, entries))
            p += sz2
    def id(self, type_name, entry_name):
        # type ids are 1-based, the type string pool is 0-based; key indexes are the pool index.
        for types, keys, entries in self.packages:
            if type_name not in types or entry_name not in keys: continue
            v = entries.get((types.index(type_name) + 1, keys.index(entry_name)))
            if v is not None: return v
        return None

def build(apk):
    sha = sha256(apk); base = os.path.join(cache_dir(), sha[:16]); os.makedirs(base, exist_ok=True)
    dbp = os.path.join(base, "idx.sqlite")
    if os.path.exists(dbp) and os.path.getsize(dbp) > 0:
        try:
            if sqlite3.connect(dbp).execute("select v from meta where k='done'").fetchone(): return base
        except sqlite3.Error: pass
        os.remove(dbp)
    t0 = time.time()
    with zipfile.ZipFile(apk) as z:
        names = sorted((n for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)),
                       key=lambda n: int(re.sub(r"\D", "", n) or 1))
        for n in names: z.extract(n, base)
    db = sqlite3.connect(dbp)
    db.executescript("""pragma journal_mode=off; pragma synchronous=off;
      create table meta(k,v); create table ref(rid integer primary key,kind,text,cls,name);
      create table cls(dex,type,acc,super,n); create table meth(mid integer primary key,dex,cls,name,sig,ret,np,acc,off);
      create table x(rid,mid);""")
    rids = {}; refrows = []; mrows = []; xrows = []; mid = 0
    def rid_of(kind, text, c=None, nm=None):
        r = rids.get((kind, text))
        if r is None:
            r = rids[(kind, text)] = len(rids) + 1; refrows.append((r, kind, text, c, nm))
        return r
    for di, n in enumerate(names):
        dx = Dex(os.path.join(base, n)); res = {}
        crow = []
        for typ, acc, sup, ms in dx.classes():
            crow.append((di, typ, acc, sup, len(ms)))
            for mi, ma, off in ms:
                c, p, nm = dx.meths[mi]; sig = dx.protos[p]; mid += 1
                mrows.append((mid, di, typ, dx.strs[nm], sig, sig[sig.index(")") + 1:], len(split_params(sig)), ma, off))
                if not off: continue
                a, cnt = dx.units(off); i = 0; seen = set()
                while i < cnt:
                    u = a[i]; op = u & 255
                    if op == 0 and u:
                        i += (a[i + 1] * 2 + 4) if u == 0x100 else (a[i + 1] * 4 + 2) if u == 0x200 else \
                             ((a[i + 2] | a[i + 3] << 16) * a[i + 1] + 1) // 2 + 4
                        continue
                    k = KIND.get(op)
                    if k:
                        idx = (a[i + 1] | a[i + 2] << 16) if op == 0x1b else a[i + 1]
                        seen.add(idx << 3 | KC[k])
                    elif op == 0x14:
                        v = a[i + 1] | a[i + 2] << 16
                        if 0x7f000000 <= v < 0x80000000: seen.add(v << 3 | 4)
                    i += W[op]
                for key in seen:
                    r = res.get(key)
                    if r is None:
                        kc = key & 7; idx = key >> 3
                        if kc == 4: r = rid_of('n', "0x%08x" % idx)
                        else:
                            kind = ('s', 't', 'f', 'm')[kc]
                            txt = dx.ref(kind, idx)
                            if kind == 'm': cc, pp, nn = dx.meths[idx]; r = rid_of('m', txt, dx.types[cc], dx.strs[nn])
                            elif kind == 'f': cc, tt, nn = dx.fields[idx]; r = rid_of('f', txt, dx.types[cc], dx.strs[nn])
                            else: r = rid_of(kind, txt)
                        res[key] = r
                    xrows.append((r, mid))
        db.executemany("insert into cls values(?,?,?,?,?)", crow)
        print("  %s: %d classes, %d methods so far, %.0fs" % (n, len(dx.cdefs), mid, time.time() - t0), file=sys.stderr)
    db.executemany("insert into ref values(?,?,?,?,?)", refrows)
    db.executemany("insert into meth values(?,?,?,?,?,?,?,?,?)", mrows)
    db.executemany("insert into x values(?,?)", xrows)
    db.executescript("create index xr on x(rid); create index xm on x(mid); create index rt on ref(text);"
                     "create index mn on meth(name); create index mc on meth(cls); create index rk on ref(kind,name);")
    db.execute("insert into meta values('done',?)", (json.dumps({"dex": names, "apk": os.path.basename(apk), "apk_path": os.path.abspath(apk), "sha": sha}),))
    db.commit(); db.close()
    print("indexed %s in %.0fs -> %s" % (os.path.basename(apk), time.time() - t0, base), file=sys.stderr)
    return base

class Idx:
    def __init__(self, apk):
        self.base = build(apk); self.db = sqlite3.connect(os.path.join(self.base, "idx.sqlite"))
        meta = json.loads(self.db.execute("select v from meta where k='done'").fetchone()[0])
        self.names = meta["dex"]; self.apk_path = meta.get("apk_path") or apk
        self._dex = {}; self._res = None
    def dex(self, i):
        if i not in self._dex: self._dex[i] = Dex(os.path.join(self.base, self.names[i]))
        return self._dex[i]
    def q(self, sql, *a): return self.db.execute(sql, a).fetchall()
    def resource_id(self, type_name, entry_name):
        """Resource id from resources.arsc of the indexed APK, or None."""
        if self._res is None:
            try:
                with zipfile.ZipFile(self.apk_path) as z: self._res = ResTable(z.read("resources.arsc"))
            except (OSError, KeyError, zipfile.BadZipFile, AssertionError): self._res = False
        return self._res.id(type_name, entry_name) if self._res else None

def fmt_m(r): return "%s->%s%s" % (r[2], r[3], r[4])   # row of meth

# ---------------------------------------------------------------- queries
def like(s): return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

def cmd_str(ix, a):
    if a.regex:
        rx = re.compile(a.text); rows = [r for r in ix.q("select rid,text from ref where kind='s'") if rx.search(r[1])]
    elif a.exact: rows = ix.q("select rid,text from ref where kind='s' and text=?", a.text)
    else: rows = ix.q("select rid,text from ref where kind='s' and text like ? escape '\\'", like(a.text))
    print("%d strings" % len(rows))
    for rid, t in rows[:a.n]:
        ms = ix.q("select m.cls,m.name,m.sig from x join meth m using(mid) where x.rid=? limit 6", rid)
        print("%r\n    %s" % (t[:120], "\n    ".join("%s->%s%s" % m for m in ms) or "(no code refs)"))

def cmd_cls(ix, a):
    rows = ix.q("select type,acc,super,n from cls where type like ? escape '\\' limit ?", like(a.text), a.n)
    for t, acc, s, n in rows: print("%s  acc=0x%x super=%s methods=%d" % (t, acc, s, n))

def member_rows(ix, text, limit=50):
    if "->" in text:
        c, rest = text.split("->", 1)
        nm = re.split(r"[(:]", rest)[0]
        rows = ix.q("select * from meth where cls=? and name=?", c, nm)
        if "(" in rest: rows = [r for r in rows if r[4] + "" == rest[len(nm):] or r[4].startswith(rest[len(nm):])]
    else: rows = ix.q("select * from meth where name=? or cls like ? escape '\\' limit ?", text, like(text), limit)
    return rows[:limit]

def cmd_meth(ix, a):
    for r in member_rows(ix, a.text, a.n): print("%s  acc=0x%x dex%d" % (fmt_m(r), r[7], r[1]))

def cmd_refs(ix, a):
    t = a.text
    rids = ix.q("select rid,kind,text from ref where text=? or (kind in ('m','f') and text like ? escape '\\') limit 20",
                t, like(t) if "->" not in t else t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    shown = 0
    for rid, k, txt in rids:
        ms = ix.q("select m.cls,m.name,m.sig from x join meth m using(mid) where x.rid=? limit ?", rid, a.n)
        print("%s %s (%d shown)" % (k, txt[:110], len(ms)))
        for m in ms: print("    %s->%s%s" % m)
        shown += 1
    if not shown: print("no refs found (note: only const-string, calls, field/type refs and 0x7f resource ids are indexed)")

def cmd_dis(ix, a):
    for r in member_rows(ix, a.text, 3):
        if not r[8]: print("%s: no code" % fmt_m(r)); continue
        print("# %s acc=0x%x" % (fmt_m(r), r[7]))
        ins = ix.dex(r[1]).decode(r[8])
        for i, op, k, txt, lit in ins[:a.n]:
            extra = (txt if txt else "") if k != 's' else repr(txt)
            if lit is not None: extra = "%d (0x%x)" % (lit, lit & 0xffffffffffffffff)
            print("%4d %-22s %s" % (i, OPNAME[op], extra))
        if len(ins) > a.n: print("... %d more" % (len(ins) - a.n))

# ---------------------------------------------------------------- kotlin fingerprint parsing
def strip_comments(s):
    out = []; i = 0; n = len(s)
    while i < n:
        c = s[i]
        if s.startswith('"""', i):
            j = s.find('"""', i + 3); j = n if j < 0 else j + 3; out.append(s[i:j]); i = j
        elif c == '"':
            j = i + 1
            while j < n and s[j] != '"': j += 2 if s[j] == "\\" else 1
            out.append(s[i:j + 1]); i = j + 1
        elif s.startswith("//", i):
            j = s.find("\n", i); i = n if j < 0 else j
        elif s.startswith("/*", i):
            j = s.find("*/", i + 2); i = n if j < 0 else j + 2; out.append(" ")
        else: out.append(c); i += 1
    return "".join(out)

def balanced(s, i):
    """s[i]=='(' -> index of matching ')'"""
    d = 0; n = len(s)
    while i < n:
        c = s[i]
        if c == '"':
            i += 1
            while i < n and s[i] != '"': i += 2 if s[i] == "\\" else 1
        elif c in "([{": d += 1
        elif c in ")]}":
            d -= 1
            if d == 0: return i
        i += 1
    return -1

def split_top(s):
    out = []; d = 0; cur = []; i = 0; n = len(s)
    while i < n:
        c = s[i]
        if c == '"':
            j = i + 1
            while j < n and s[j] != '"': j += 2 if s[j] == "\\" else 1
            cur.append(s[i:j + 1]); i = j + 1; continue
        if c in "([{": d += 1
        elif c in ")]}": d -= 1
        if c == "," and d == 0: out.append("".join(cur).strip()); cur = []
        else: cur.append(c)
        i += 1
    if "".join(cur).strip(): out.append("".join(cur).strip())
    return out


_CONST = re.compile(r'(?:const\s+)?val\s+(\w+)\s*(?::\s*String)?\s*=\s*((?:"(?:[^"\
]|\.)*"\s*\+?\s*|\$\$"(?:[^"\
]|\.)*"\s*\+?\s*)+)')

def file_consts(path, shared=False):
    """string consts declared in one .kt file; shared=True leaves out private ones"""
    src = strip_comments(open(path, encoding="utf-8", errors="replace").read())
    out = {}
    for m in _CONST.finditer(src):
        if shared:
            nl = chr(10)
            line_start = src.rfind(nl, 0, m.start()) + 1
            if any(w == "private" for w in src[line_start:m.start()].split()): continue
        out[m.group(1)] = m.group(2).strip()
    return out
def scope_consts(path, global_consts):
    """Kotlin lookup order for a file: its own consts, then the same package (directory), then global"""
    d, pkg = os.path.dirname(os.path.abspath(path)), {}
    for f in sorted(os.listdir(d)):
        if f.endswith(".kt"): pkg.update(file_consts(os.path.join(d, f), shared=True))
    return {**global_consts, **pkg, **file_consts(path)}

def kconsts(root):
    """consts visible from any file: only names whose
    declarations all agree. A name with
    different private values per file (EXTENSION_CLASS) is resolved by file
    in validate()."""
    seen = {}
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith(".kt"):
                for k, v in file_consts(os.path.join(dp, f)).items(): seen.setdefault(k, set()).add(v)
    return {k: v.pop() for k, v in seen.items() if len(v) == 1}

def kprops(files):
    """Collect single-expression values from .kt files: getter (val X get() = EXPR) and
    lateinit-var assignments (X = EXPR) set in patch execute, as in `modifierType`."""
    getters, assigns = {}, {}
    for p in files:
        src = strip_comments(open(p, encoding="utf-8", errors="replace").read())
        # getter: "val X (...) get() = EXPR" (newlines between name and get() are fine)
        for m in re.finditer(r'\b(?:val|var)\s+(\w+)\b\s*(?::\s*String\s*)?get\(\)\s*=\s*([^\n]+)', src, re.S):
            getters[m.group(1)] = m.group(2).strip()
        # local val in an execute block: "val X = EXPR" (or `lateinit var X` set later).
        # Skip lambda-receiver locals (it.this.) — not resolvable here.
        late = set(re.findall(r'lateinit\s+var\s+(\w+)', src))
        for m in re.finditer(r'^\s*val\s+(\w+)\s*=\s*([^\n]+)\s*$', src, re.M):
            rhs = m.group(2).strip()
            if rhs.startswith(("it.", "this.", "it[")): continue
            if m.group(1) not in assigns:
                assigns[m.group(1)] = rhs
        # lateinit assignments override same-named locals from other files.
        for m in re.finditer(r'^\s*(\w+)\s*=\s*([^\n]+)\s*$', src, re.M):
            if m.group(1) in late:
                assigns[m.group(1)] = m.group(2).strip()
    return getters, assigns

def kstr(e, consts, depth=0):
    """Kotlin string expression -> str | None. Handles "lit", $$"raw" ($ literal, $${x} const interp), + concat."""
    e = e.strip(); parts = split_plus(e); out = ""
    for p in parts:
        p = p.strip()
        if p.startswith('$$"') and p.endswith('"') and len(p) > 3:
            body = p[3:-1]; i = 0
            while i < len(body):
                j = body.find("$${", i)
                if j < 0: out += body[i:]; break
                out += body[i:j]
                k = body.find("}", j + 3)
                if k < 0 or '"' in body[j + 3:k]: return None
                v = kstr(body[j + 3:k], consts, depth + 1)
                if v is None: return None
                out += v; i = k + 1
        elif len(p) >= 2 and p[0] == '"' and p[-1] == '"' and not p.startswith('"""'):
            body = p[1:-1]
            if "$" in body: return None
            out += re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), body)
        elif re.fullmatch(r"\w+", p) and p in consts and depth < 4:
            v = kstr(consts[p], consts, depth + 1)
            if v is None: return None
            out += v
        else: return None
    return out

def split_plus(e):
    out = []; cur = []; i = 0; n = len(e); d = 0
    while i < n:
        c = e[i]
        if c == '"':
            j = i + 1
            while j < n and e[j] != '"': j += 2 if e[j] == "\\" else 1
            cur.append(e[i:j + 1]); i = j + 1; continue
        if c in "([{": d += 1
        elif c in ")]}": d -= 1
        if c == "+" and d == 0: out.append("".join(cur)); cur = []
        else: cur.append(c)
        i += 1
    out.append("".join(cur)); return out

def parse_call(txt):
    m = re.match(r"\s*([\w.]+)\s*\(", txt)
    if not m: return None
    end = balanced(txt, m.end() - 1)
    if end < 0: return None
    pos, named = [], {}
    for a in split_top(txt[m.end():end]):
        nm = re.match(r"(\w+)\s*=(?!=)\s*(.*)", a, re.S)
        if nm: named[nm.group(1)] = nm.group(2).strip()
        else: pos.append(a)
    return m.group(1), pos, named

ACC = dict(PUBLIC=1, PRIVATE=2, PROTECTED=4, STATIC=8, FINAL=0x10, SYNCHRONIZED=0x20, BRIDGE=0x40, VOLATILE=0x40,
           VARARGS=0x80, TRANSIENT=0x80, NATIVE=0x100, INTERFACE=0x200, ABSTRACT=0x400, STRICT=0x800,
           SYNTHETIC=0x1000, ANNOTATION=0x2000, ENUM=0x4000, CONSTRUCTOR=0x10000, DECLARED_SYNCHRONIZED=0x20000)

def kfps(path, consts):
    src = strip_comments(open(path, encoding="utf-8", errors="replace").read()); out = []
    for m in re.finditer(r"(?:object|val)\s+(\w+)\s*(?::\s*Fingerprint\s*\(|=\s*Fingerprint\s*\()", src):
        op = m.end() - 1; cl = balanced(src, op)
        if cl < 0: continue
        pos, named = [], {}
        for a in split_top(src[op + 1:cl]):
            nm = re.match(r"(\w+)\s*=(?!=)\s*(.*)", a, re.S)
            if nm: named[nm.group(1)] = nm.group(2).strip()
            else: pos.append(a)
        out.append(dict(name=m.group(1), file=path, line=src.count("\n", 0, m.start()) + 1, named=named, pos=pos))
    return out

def klist(e):
    e = (e or "").strip()
    m = re.match(r"(?:listOf|arrayOf)\s*\(", e)
    if not m: return None
    return split_top(e[m.end():balanced(e, m.end() - 1)])

def tdecl(decl):
    if len(decl) == 1 and decl in PRIM: return "eq"
    if decl[0] == "L" and decl.endswith(";"): return "eq"
    if decl[0] == "L": return "sw"
    if decl.endswith(";"): return "ew"
    if decl[0] == "[":
        el = decl.lstrip("[")
        return "eq" if len(el) == 1 and el in PRIM else "sw"
    return "ct"

def _split_op(e, op):
    """split e at top-level (outside parens/brackets/braces/strings) occurrences of op"""
    out, d, i, last, q = [], 0, 0, 0, None
    while i < len(e):
        ch = e[i]
        if q:
            if ch == "\\": i += 1
            elif ch == q: q = None
        elif ch in "\"'": q = ch
        elif ch in "([{": d += 1
        elif ch in ")]}": d -= 1
        elif d == 0 and e.startswith(op, i):
            out.append(e[last:i]); i += len(op); last = i; continue
        i += 1
    out.append(e[last:]); return out

def custom_pred(text, ev):
    """Compile a simple `{ method, classDef -> expr }` fingerprint lambda into a three-valued
    predicate pred(meth_row, cls_row) -> True / False / None (None = cannot tell).
    Only definite False may drop a candidate, so narrowing stays sound. Returns None when
    the lambda is not a single expression."""
    m = re.match(r"\{\s*(\w+)\s*,\s*(\w+)\s*->(.*)\}\s*$", text.strip(), re.S)
    if not m: return None
    ma, ca, body = m.group(1), m.group(2), m.group(3).strip()
    if re.search(r"\b(return|val|var|for|while)\b", body): return None
    body = re.sub(r"\s+", " ", body)
    E = lambda x: ev(x.strip())
    V = lambda x, row: row[2] if x.strip() == ca + ".type" else E(x)   # value side of a comparison
    def cmp(op, a, b):
        if a is None or b is None: return None
        return (a == b) if op == "==" else (a != b)
    def atom(a, row, crow):
        a = a.strip()
        if a.startswith("(") and a.endswith(")"):
            d, wrapped = 0, True
            for i, ch in enumerate(a):
                d += (ch == "(") - (ch == ")")
                if d == 0 and i < len(a) - 1: wrapped = False; break
            if wrapped: return expr(a[1:-1].strip(), row, crow)
        if a.startswith("!") and not a.startswith("!="):
            r = atom(a[1:], row, crow); return None if r is None else (not r)
        for op in ("&&", "||"):
            if len(_split_op(a, op)) > 1: return expr(a, row, crow)
        mm = re.match(r"%s\.type\s*\.\s*(startsWith|endsWith)\((.+)\)$" % ca, a)
        if mm:
            v = E(mm.group(2))
            if not isinstance(v, str): return None
            return row_cls(row).startswith(v) if mm.group(1) == "startsWith" else row_cls(row).endswith(v)
        mm = re.match(r"%s\.type\s*(==|!=)\s*(.+)$" % ca, a)
        if mm: v = E(mm.group(2)); return cmp(mm.group(1), row_cls(row), v) if isinstance(v, str) else None
        mm = re.match(r"%s\.returnType\s*(==|!=)\s*(.+)$" % ma, a)
        if mm: v = V(mm.group(2), row); return cmp(mm.group(1), row[5], v) if isinstance(v, str) else None
        mm = re.match(r"%s\.name\s*(==|!=)\s*(.+)$" % ma, a)
        if mm: v = E(mm.group(2)); return cmp(mm.group(1), row[3], v) if isinstance(v, str) else None
        mm = re.match(r"%s\.parameterTypes\s*\.\s*(first|firstOrNull)\(\)(?:\.toString\(\))?\s*(==|!=)\s*(.+)$" % ma, a)
        if mm:
            ps = split_params(row[4]); v = E(mm.group(3))
            if not isinstance(v, str): return None
            if not ps: return None if mm.group(1) == "first" else (mm.group(2) == "!=")
            return cmp(mm.group(2), ps[0], v)
        mm = re.match(r"%s\.parameterTypes\s*\[\s*(\d+)\s*\](?:\.toString\(\))?\s*(==|!=)\s*(.+)$" % ma, a)
        if mm:
            ps = split_params(row[4]); i = int(mm.group(1)); v = V(mm.group(3), row)
            return cmp(mm.group(2), ps[i], v) if i < len(ps) and isinstance(v, str) else None
        mm = re.match(r"parametersMatch\(\s*%s\.parameter(?:s|Types)\s*,\s*listOf\((.*)\)\s*,?\s*\)$" % ma, a)
        if mm:
            want = [x.strip() for x in _split_op(mm.group(1), ",") if x.strip()]
            if any(x.startswith("*") for x in want): return None
            ps = split_params(row[4])
            if len(ps) != len(want): return False
            vs = [E(x) for x in want]
            rs = [tmatch(p, v) if isinstance(v, str) and v else None for p, v in zip(ps, vs)]
            return False if False in rs else (None if None in rs else True)
        mm = re.match(r"%s\.parameter(?:s|Types)\.size\s*(>=|<=|==|!=|>|<)\s*(\d+)$" % ma, a)
        if mm:
            n, k = len(split_params(row[4])), int(mm.group(2))
            return {">=": n >= k, "<=": n <= k, "==": n == k, "!=": n != k, ">": n > k, "<": n < k}[mm.group(1)]
        mm = re.match(r"AccessFlags\.(\w+)\.isSet\((\w+)\.accessFlags\)$", a)
        if mm and mm.group(1) in ACC:
            if mm.group(2) == ma: return bool(row[7] & ACC[mm.group(1)])
            if mm.group(2) == ca:
                ci = crow(row); return None if ci is None else bool(ci[0] & ACC[mm.group(1)])
        mm = re.match(r"%s\.superclass\s*(==|!=)\s*(.+)$" % ca, a)
        if mm:
            ci = crow(row); v = E(mm.group(2))
            return None if ci is None or not isinstance(v, str) else cmp(mm.group(1), ci[1], v)
        return None
    def row_cls(row): return row[2]
    def expr(e, row, crow):
        ors = _split_op(e, "||")
        if len(ors) > 1:
            rs = [expr(x, row, crow) for x in ors]
            return True if True in rs else (None if None in rs else False)
        ands = _split_op(e, "&&")
        if len(ands) > 1:
            rs = [expr(x, row, crow) for x in ands]
            return False if False in rs else (None if None in rs else True)
        return atom(e, row, crow)
    return lambda row, crow=lambda r: None: expr(body, row, crow)

def tmatch(target, decl):
    t = tdecl(decl)
    return {"eq": target == decl, "sw": target.startswith(decl), "ew": target.endswith(decl), "ct": decl in target}[t]

def smatch(target, s, comp="EQUALS"):
    return {"EQUALS": target == s, "CONTAINS": s in target, "STARTS_WITH": target.startswith(s),
            "ENDS_WITH": target.endswith(s)}.get(comp, target == s)

def build_filter(txt, consts=None, ev=None, resid=None):
    """-> dict(kind, ..., loc, desc) or None when unmodelled.
    consts/ev: value source; strings and type args are evaluated through ev (which itself falls back
    to consts for plain literals). resid(type_name, entry_name) -> int|None resolves resourceLiteral."""
    c = parse_call(txt)
    if not c: return dict(kind="unk", desc=txt[:60])
    fn, pos, nm = c; fn = fn.split(".")[-1]
    loc = nm.get("location"); lk = ("any", 0); approx = False
    if loc:
        mm = re.search(r"\((\d+)", loc)
        n = int(mm.group(1)) if mm else 0
        if "MatchAfterAnywhere" in loc: pass
        elif "MatchAfterImmediately" in loc: lk = ("imm", 0)
        elif "MatchAfterWithin" in loc: lk = ("within", n) if mm else ("any", 0)
        elif "MatchAfterAtLeast" in loc: lk = ("atleast", n) if mm else ("any", 0)
        elif "MatchAfterLast" in loc: lk = ("last", 0)
        elif "MatchBeforeAnywhere" in loc: lk = ("bany", 0)
        elif "MatchBeforeFirst" in loc: lk = ("bfirst", 0)
        elif "MatchBeforeImmediately" in loc: lk = ("bimm", 0)
        elif "MatchBeforeWithin" in loc: lk = ("bwithin", n) if mm else ("bany", 0)
        elif re.search(r"MatchFirst\b", loc): lk = ("first", 0)
        else: approx = True
    def arg(i, key):
        return nm.get(key) if key in nm else (pos[i] if len(pos) > i else None)
    def evs(i, key):
        v = arg(i, key)
        if v is None: return None
        if ev: 
            r = ev(v)
            return r if isinstance(r, str) else None
        return kstr(v, consts or {})
    f = dict(loc=lk, approx=approx, desc=txt.strip().replace("\n", " ")[:90])
    if fn == "string":
        s = evs(0, "string")
        if s is None: return dict(kind="unk", desc=f["desc"])
        cmp = re.search(r"StringComparisonType\.(\w+)", txt); f.update(kind="string", s=s, cmp=cmp.group(1) if cmp else "EQUALS")
    elif fn == "opcode":
        mm = re.search(r"Opcode\.(\w+)", arg(0, "opcode") or "")
        if not mm or mm.group(1) not in OPVAL: return dict(kind="unk", desc=f["desc"])
        f.update(kind="opcode", op=OPVAL[mm.group(1)])
    elif fn == "literal":
        v = (arg(0, "literal") or arg(0, "value") or "").replace("_", "").rstrip("Ll")
        try: f.update(kind="literal", v=int(v, 0))
        except ValueError: return dict(kind="unk", desc=f["desc"])
    elif fn in ("methodCall", "fieldAccess"):
        d = {}
        first = arg(0, "smali")
        sm = evs(0, "smali") if first and "->" in (first or "") else None
        if sm:
            cl, rest = sm.split("->", 1)
            nme = re.split(r"[(:]", rest)[0]
            d["definingClass"] = cl; d["name"] = nme
            if fn == "methodCall" and "(" in rest:
                d["parameters"] = split_params(rest[len(nme):]); d["returnType"] = rest[rest.index(")") + 1:]
            if fn == "fieldAccess" and ":" in rest: d["type"] = rest.split(":", 1)[1]
        else:
            keys = ("definingClass", "name", "returnType", "parameters") if fn == "methodCall" else ("definingClass", "name", "type")
            for i, k in enumerate(keys):
                v = arg(i, k)
                if v is None or v == "null": continue
                if k == "parameters":
                    l = None
                    if ev:
                        r = ev(v)
                        if isinstance(r, list): l = r
                    if l is None:
                        kl = v.strip()
                        if kl.startswith("{") and kl.endswith("}"): kl = kl[1:-1].strip()
                        l = klist(kl) and [evs2(x, ev, consts) for x in klist(kl) or []]
                    if l is None or any(x is None for x in l): continue
                    d[k] = l
                else:
                    sv = evs(i, k)
                    if sv is not None: d[k] = sv
        f.update(kind="call" if fn == "methodCall" else "field", **d)
    elif fn in ("checkCast", "newInstance"):
        sv = evs(0, "type") or evs(0, "definingClass")
        f.update(kind="cast" if fn == "checkCast" else "new", t=sv)
    elif fn == "resourceLiteral":
        ty = (arg(0, "type") or "").split(".")[-1].lower(); rn = evs(1, "name")
        if not ty or rn is None: return dict(kind="unk", desc=f["desc"])
        rid = resid(ty, rn) if resid else None
        exc = (arg(2, "exceptionIfResourceNotFound") or "true").strip() != "false"
        if rid is None:
            if exc: return dict(kind="unk", desc=f["desc"] + " [resource not found]")
            return dict(kind="never", desc=f["desc"])
        f.update(kind="reslit", v=rid)
    elif fn == "anyInstruction":
        subs = [build_filter(x, consts, ev, resid) for x in pos]
        if not subs or any(s["kind"] == "unk" for s in subs): return dict(kind="unk", desc=f["desc"])
        f.update(kind="any", subs=subs)
    else: return dict(kind="unk", desc=f["desc"])
    return f

def evs2(x, ev, consts):
    if ev:
        r = ev(x)
        if isinstance(r, str): return r
        return None
    return kstr(x, consts or {})

def dcm(c, decl, cls):
    """definingClass check; "this" means the class of the method being matched (engine rule)."""
    return (cls is None or c == cls) if decl == "this" else tmatch(c, decl)

def fmatch(f, ins, cls=None):
    i, op, k, txt, lit = ins
    kd = f["kind"]
    if kd == "string": return op in (0x1a, 0x1b) and smatch(txt, f["s"], f["cmp"])
    if kd == "opcode": return op == f["op"]
    if kd == "literal": return lit is not None and lit == f["v"]
    if kd == "reslit": return lit is not None and lit == f["v"]
    if kd == "never": return False
    if kd == "any": return any(fmatch(s, ins, cls) for s in f["subs"])
    if kd == "cast": return op == 0x1f and (f["t"] is None or tmatch(txt, f["t"]))
    if kd == "new": return op == 0x22 and (f["t"] is None or tmatch(txt, f["t"]))
    if kd == "call":
        if k != 'm': return False
        c, rest = txt.split("->", 1); nme = rest[:rest.index("(")]; sig = rest[len(nme):]
        if "definingClass" in f and not dcm(c, f["definingClass"], cls): return False
        if "name" in f and nme != f["name"]: return False
        if "returnType" in f and not tmatch(sig[sig.index(")") + 1:], f["returnType"]): return False
        if "parameters" in f:
            ps = split_params(sig)
            if len(ps) != len(f["parameters"]) or not all(tmatch(a, b) for a, b in zip(ps, f["parameters"])): return False
        return True
    if kd == "field":
        if k != 'f': return False
        c, rest = txt.split("->", 1); nme, ty = rest.split(":", 1)
        if "definingClass" in f and not dcm(c, f["definingClass"], cls): return False
        if "name" in f and nme != f["name"]: return False
        if "type" in f and not tmatch(ty, f["type"]): return False
        return True
    return False

def loc_range(lk, v, prev, n):
    """Candidate instruction indexes in the order the engine's InstructionLocation tries them."""
    if lk == "imm": return range(prev + 1, prev + 2) if prev >= 0 else range(n)
    if lk == "within": return range(prev + 1, min(n, prev + v + 2))
    if lk == "atleast": return range(prev + 1 + v, n)
    if lk == "last": return range(n - 1, prev, -1)
    if lk == "first": return range(0, 1) if prev < 0 else range(0)
    if lk == "bany": return range(prev - 1, -1, -1) if prev >= 0 else range(0)
    if lk == "bfirst": return range(0, prev) if prev >= 0 else range(0)
    if lk == "bimm": return range(prev - 1, prev) if prev >= 1 else range(0)
    if lk == "bwithin": return range(prev - 1, max(-1, prev - v - 2), -1) if prev >= 0 else range(0)
    return range(prev + 1, n)

def run_filters(fs, ins, cls=None, want_idx=False):
    """DFS over filters in order, like the engine (backtracking, direction per location);
    returns (matched, deepest_filter_index_matched) or with want_idx (matched, depth, indexes)
    where indexes is the list of matched instruction indexes per filter on success."""
    best = [0]; n = len(ins); idxs = [None] * len(fs)
    def go(fi, prev):
        best[0] = max(best[0], fi)
        if fi == len(fs): return True
        f = fs[fi]; lk, v = f["loc"]
        for j in loc_range(lk, v, prev, n):
            if fmatch(f, ins[j], cls) and go(fi + 1, j):
                idxs[fi] = j; return True
        return False
    m = go(0, -1)
    return (m, best[0]) if not want_idx else (m, best[0], idxs)

def acc_ok(flags, acc, is_static):
    """accessFlags compares all bits (exact); isStatic compares only the static bit (engine rule)."""
    if is_static is not None and (bool(flags & 8) != is_static): return False
    if acc is None: return True
    return (flags & 0x1ffff & ~0x20000) == acc or (flags & 0xffff) == (acc & 0xffff)

_INSTR_TYPE = re.compile(r"(\w+)\.instructionMatches\[(\d+)\]\.instruction\.getReference<TypeReference>\(\)!!\.type", re.S)
_INSTR_MREF = re.compile(r"(\w+)\.instructionMatches\[(\d+)\]\.methodReference\.((?:parameterTypes\[\d+\]|returnType|definingClass))", re.S)

class Resolver:
    """Resolves fingerprint value chains used in `{ expr }` lambdas and classFingerprint.
    A fingerprint match is computed once and cached; chains like
    `PositionInParentFingerprint.originalMethod.parameterTypes[0]` read from the match record."""
    def __init__(self, ix, files, consts):
        self.ix = ix; self.consts = self.global_consts = consts
        self.getters, self.assigns = kprops(files)
        self.fps = {}; self.by_file = {}; self.here = None
        for p in sorted(set(files)):
            for fp in kfps(p, consts):
                self.fps.setdefault(fp["name"], {**fp, "_file": p})
                self.by_file[(os.path.abspath(p), fp["name"])] = {**fp, "_file": p}
        self._in_progress = set()
        self._cache = {}      # (file, fp name) -> match record (from validate)

    # -- getter resolving ------------------------------------------------------
    def property(self, name, _depth=0):
        if name in self.consts: return kstr(self.consts[name], self.consts)
        if name in self.getters: return self.eval_expr(self.getters[name], _depth + 1)
        if name in self.assigns: return self.eval_expr(self.assigns[name], _depth + 1)
        return None

    def eval_expr(self, e, _depth=1):
        """Evaluate a Kotlin value expression (possibly a { lambda } or listOf) to
        a string | list[str] | None."""
        if _depth > 8: return None
        e = (e or "").strip()
        if e.startswith("{") and e.endswith("}"): e = e[1:-1].strip()
        if re.fullmatch(r"[\w]+", e):
            return self.property(e, _depth)
        if e.startswith("listOf(") and e.endswith(")"):
            inner = e[7:-1]
            out = []
            for part in split_top(inner):
                v = self.eval_expr(part, _depth + 1)
                if v is None: return None
                out.append(v)
            return out
        e = re.sub(r"\.toString\(\)$", "", e).strip()
        # string literal / raw / concat / plain const
        s = kstr(e, self.consts)
        if s is not None: return s
        # substitution: WORD.rest where WORD is a const/getter/assign (e.g. a local val holding
        # a methodReference), re-evaluate with WORD replaced by its expression
        m = re.match(r"(\w+)([.\[])", e)
        if m and (m.group(1) in self.consts or m.group(1) in self.getters or m.group(1) in self.assigns):
            key = m.group(1)
            sub = (self.consts[key] if key in self.consts
                   else self.getters.get(key) or self.assigns.get(key))
            if sub is not None:
                return self.eval_expr(sub + e[m.span(1)[1]:], _depth + 1)
        m = re.match(r"(\w+)\.originalMethod\.(\w+)(?:\[(\d+)\])?", e)
        if m:
            rec = self.match(m.group(1))
            if not rec: return None
            return self._from_method(rec, m.group(2), int(m.group(3)) if m.group(3) else 0)
        m = _INSTR_TYPE.match(e)
        if m:
            rec = self.match(m.group(1))
            if not rec: return None
            ins = self._filtered_ins(rec, int(m.group(2)))
            return ins[3] if ins and ins[2] == 't' else None   # kind 't' -> type ref text
        m = _INSTR_MREF.match(e)
        if m:
            rec = self.match(m.group(1))
            if not rec: return None
            ins = self._filtered_ins(rec, int(m.group(2)))
            if not ins or ins[2] != 'm': return None
            field = m.group(3)
            cls, rest = ins[3].split("->", 1); nm = rest[:rest.index("(")]; sig = rest[len(nm):]
            if field == "definingClass": return cls
            if field == "returnType": return sig[sig.index(")") + 1:]
            mm = re.match(r"parameterTypes\[(\d+)\]", field)
            if mm:
                p = split_params(sig)
                i = int(mm.group(1))
                return p[i] if i < len(p) else None
            return None
        return None

    def _from_method(self, rec, field, i=0):
        if rec is None or not rec.get("method"): return None
        cls, name, sig = rec["method"]
        if field == "returnType": return sig[sig.index(")") + 1:]
        if field == "definingClass": return cls
        if field == "name": return name
        if field == "parameterTypes":
            p = split_params(sig)
            return p[i] if i < len(p) else None
        return None

    def _filtered_ins(self, rec, filter_idx):
        idxs = rec.get("filter_idxs")
        if not idxs or filter_idx >= len(idxs) or idxs[filter_idx] is None: return None
        ins = rec.get("ins")
        return ins[idxs[filter_idx]] if ins else None

    # -- match caching --------------------------------------------------------

    def lookup(self, name):
        """the fingerprint `name` as seen from the file being validated: own file, import, package"""
        if self.here:
            fp = self.by_file.get((self.here, name))
            if fp: return fp
            same = [(f, fp) for (f, n), fp in self.by_file.items() if n == name]
            imp = re.search(r"^import\s+([\w.]+)\.%s\s*$" % name, open(self.here, encoding="utf-8", errors="replace").read(), re.M)
            for want in ([imp.group(1).replace(".", os.sep)] if imp else []) + [os.path.dirname(self.here)]:
                for f, fp in same:
                    if os.path.dirname(f).endswith(want): return fp
        return self.fps.get(name)

    def match(self, name):
        fp = self.lookup(name)
        return self.match_fp(fp) if fp else None

    def match_fp(self, fp):
        here = os.path.abspath(fp["file"]); key = (here, fp["name"])
        if key in self._cache: return self._cache[key]
        if key in self._in_progress: return None
        self._in_progress.add(key); saved = self.here; self.here = here
        try:
            rec = validate(self.ix, fp, self)
        finally:
            self._in_progress.discard(key); self.here = saved
        self._cache[key] = rec
        return rec

        try:
            rec = validate(self.ix, fp, self)
        finally:
            self._in_progress.discard(name)
        self._cache[name] = rec
        return rec

    def class_for(self, name):
        """Class(es) a classFingerprint matched: the set of defining classes of its matches."""
        rec = self.match(name)
        if not rec: return None
        # matches rows are (dex, cls, name, sig, acc); method is (cls, name, sig)
        cs = [m[1] for m in rec.get("matches", [])] or ([rec["method"][0]] if rec.get("method") else [])
        return sorted(set(cs)) or None


def validate(ix, fp, res=None):
    """resolve constants as seen from the fingerprint's own file"""
    if not res or not fp.get("file"): return _validate(ix, fp, res)
    saved = res.consts
    res.consts = scope_consts(fp["file"], res.global_consts)
    try: return _validate(ix, fp, res)
    finally: res.consts = saved

def _validate(ix, fp, res=None):
    nm = fp["named"]; pos = fp["pos"]; notes = []
    consts = res.consts if res else {}
    ev = (lambda e: res.eval_expr(e)) if res else (lambda e: kstr(e, consts))
    # positional parameters are not used in the repo's style; named only
    def g(k):
        v = nm.get(k)
        return ev(v) if v is not None else None
    dc, name = g("definingClass"), g("name")
    rt = g("returnType")
    if isinstance(rt, list): rt = None; notes.append("returnType-list")
    params = None
    if "parameters" in nm:
        l = ev(nm["parameters"])
        if l is None and (res or '"' in nm["parameters"]):
            inner = nm["parameters"].strip()
            if inner.startswith("{") and inner.endswith("}"): inner = inner[1:-1].strip()
            l = klist(inner) and [ev(x) for x in klist(inner) or []]
        if isinstance(l, list):
            if any(x is None or isinstance(x, list) for x in l): params = None; notes.append("params-unresolved")
            else: params = [str(x) for x in l]
        elif l is not None: notes.append("params-not-list")
    acc = None; is_static = None
    if "isStatic" in nm:
        mm = re.match(r"\s*(true|false)\b", nm["isStatic"])
        if mm: is_static = mm.group(1) == "true"
    if "accessFlags" in nm:
        names = re.findall(r"AccessFlags\.(\w+)", nm["accessFlags"]); acc = 0
        for x in names: acc |= ACC.get(x, 0)
    fl = []
    if "filters" in nm:
        for ft in klist(nm["filters"]) or []:
            fl.append(build_filter(ft, None, ev, res.ix.resource_id if res else None))
    strs = []
    if "strings" in nm:
        for x in klist(nm["strings"]) or []:
            s = ev(x)
            if s is None: notes.append("string-unresolved")
            else: strs.append(str(s))
    cpred = custom_pred(nm["custom"], ev) if "custom" in nm else None
    if "custom" in nm and cpred is None: notes.append("custom{} not evaluated")
    unk = [f for f in fl if f["kind"] == "unk"]
    if unk: notes.append("unmodelled filters skipped: " + "; ".join(f["desc"][:40] for f in unk[:2]))
    if any(f.get("approx") for f in fl): notes.append("approx location")
    fl = [f for f in fl if f["kind"] != "unk"]
    where, args = [], []
    cf_cls = None
    if "classFingerprint" in nm and res:
        cf = nm["classFingerprint"].strip()
        cf_cls = res.class_for(cf)
        dc = None
        if cf_cls: where.append("cls in (%s)" % ",".join("?" * len(cf_cls))); args.extend(cf_cls)
        else: notes.append("classFingerprint %s unresolved" % cf)
    if dc is not None:
        t = tdecl(dc)
        where.append({"eq": "cls=?", "sw": "cls like ? escape '\\'", "ew": "cls like ? escape '\\'", "ct": "instr(cls,?)>0"}[t])
        args.append({"eq": dc, "sw": like(dc)[1:], "ew": like(dc)[:-1], "ct": dc}[t])
    if name is not None: where.append("name=?"); args.append(name)
    if rt is not None:
        t = tdecl(rt)
        where.append({"eq": "ret=?", "sw": "ret like ? escape '\\'", "ew": "ret like ? escape '\\'", "ct": "instr(ret,?)>0"}[t])
        args.append({"eq": rt, "sw": like(rt)[1:], "ew": like(rt)[:-1], "ct": rt}[t])
    if params is not None: where.append("np=?"); args.append(len(params))
    # narrow by exact string xrefs (most selective), else by exact call/field text
    narrow = None
    for s in strs + [str(f["s"]) for f in fl if f["kind"] == "string" and f["cmp"] == "EQUALS"]:
        narrow = ("select x.mid from x join ref r using(rid) where r.kind='s' and r.text=?", s); break
    if not narrow:
        for f in fl:
            if f["kind"] in ("call", "field") and f.get("name") and f.get("definingClass") and tdecl(f["definingClass"]) == "eq":
                narrow = ("select x.mid from x join ref r using(rid) where r.kind=? and r.cls=? and r.name=?",
                          (('m' if f["kind"] == "call" else 'f'), f["definingClass"], f["name"])); break
    if narrow:
        where.append("mid in (%s)" % narrow[0]); args.extend(narrow[1] if isinstance(narrow[1], tuple) else (narrow[1],))
    sql = "select * from meth where off>0" + "".join(" and " + w for w in where) + " limit 1501"
    cands = ix.q(sql, *args)
    if len(cands) > 1500: return dict(status="TOO_BROAD", message="%d+ candidates after narrowing; add class/name/string for a verdict" % 1500, notes=notes)
    if params is not None: cands = [c for c in cands if len(split_params(c[4])) == len(params) and all(tmatch(a, b) for a, b in zip(split_params(c[4]), params))]
    if acc is not None or is_static is not None: cands = [c for c in cands if acc_ok(c[7], acc, is_static)]
    if cpred:
        _ci = {}
        def crow(r):
            if r[2] not in _ci:
                q = ix.q("select acc,super from cls where type=? limit 1", r[2]); _ci[r[2]] = q[0] if q else None
            return _ci[r[2]]
        keep, undecided = [], False
        for c in cands:
            v = cpred(c, crow)
            if v is None: undecided = True
            if v is not False: keep.append(c)
        cands = keep
        if undecided: notes.append("custom{} partly evaluated")
    if not cands: return dict(status="NONE", message="no method with that class/name/return/params/access", notes=notes)
    ok = []; best = (-1, None)
    for c in cands[:1500]:
        ins = ix.dex(c[1]).decode(c[8])
        sset = {t for _, op, k, t, _ in ins if k == 's'}
        if any(s not in sset for s in strs): continue
        m, depth, idxs = run_filters(fl, ins, c[2], want_idx=True) if fl else (True, 0, [])
        if m: ok.append((c, ins, idxs))
        elif depth > best[0]: best = (depth, c, fl[depth]["desc"] if depth < len(fl) else "")
    if len(ok) == 1:
        c, ins, idxs = ok[0]
        return dict(status="OK", message=fmt_m(c), notes=notes, method=(c[2], c[3], c[4]),
                    ins=ins, filter_idxs=idxs, matches=[(c[1], c[2], c[3], c[4], c[7])])
    if len(ok) > 1: return dict(status="AMBIG", message="%d matches e.g. %s" % (len(ok), fmt_m(ok[0][0])), notes=notes,
                                matches=[(c[1], c[2], c[3], c[4], c[7]) for c, _, _ in ok])
    if best[1]: return dict(status="NONE", message="closest %s stuck at filter #%d: %s" % (fmt_m(best[1]), best[0] + 1, best[2]), notes=notes)
    return dict(status="NONE", message="%d candidates, none has all strings" % len(cands), notes=notes)

def cmd_fp(ix, a):
    files = []
    if os.path.isdir(a.text):
        for dp, _, fs in os.walk(a.text): files += [os.path.join(dp, f) for f in fs if f.endswith(".kt")]
    else: files = [a.text]
    root = a.consts or (a.text if os.path.isdir(a.text) else os.path.dirname(os.path.abspath(a.text)))
    # All .kt under the consts root, so cross-file fingerprint getters resolve.
    root_files = []
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.endswith(".kt"): root_files.append(os.path.join(dp, f))
    consts = kconsts(root)
    res = Resolver(ix, root_files or files, consts)
    cnt = {}; shown = 0
    for p in sorted(files):
        for fp in kfps(p, consts):
            if a.k and not re.search(a.k, fp["name"]): continue
            rec = res.match_fp(fp)
            if rec is None: st, msg, notes = "SKIP", "no match record", []
            else: st, msg, notes = rec["status"], rec["message"], rec.get("notes", [])
            if notes and st == "OK": st = "PARTIAL"
            cnt[st] = cnt.get(st, 0) + 1
            if st != "OK" or a.v:
                if shown < a.n:
                    print("%-8s %s  (%s:%d)\n         %s%s" % (st, fp["name"], os.path.relpath(p), fp["line"], msg,
                          ("  [" + "; ".join(notes) + "]") if notes else "")); shown += 1
    print("summary:", ", ".join("%s=%d" % kv for kv in sorted(cnt.items())) or "no fingerprints found")
    sys.exit(2 if cnt.get("NONE") or cnt.get("TOO_BROAD") else 0)

def main():
    ap = argparse.ArgumentParser(prog="mre.py"); ap.add_argument("--apk", default=os.environ.get("MRE_APK"))
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("index", "str", "cls", "meth", "refs", "dis", "fp"):
        s = sp.add_parser(c)
        if c != "index": s.add_argument("text")
        else: s.add_argument("text", nargs="?")
        s.add_argument("-n", type=int, default=20 if c != "dis" else 300)
        if c == "str": s.add_argument("-x", dest="exact", action="store_true"); s.add_argument("-r", dest="regex", action="store_true")
        if c == "fp": s.add_argument("-k"); s.add_argument("-v", action="store_true"); s.add_argument("--consts")
    a = ap.parse_args()
    apk = a.apk or (a.text if a.cmd == "index" else None)
    if a.cmd == "index" and a.text: apk = a.text
    if not apk or not os.path.exists(apk): sys.exit("set --apk or $MRE_APK to an existing APK")
    ix = Idx(apk)
    {"index": lambda *_: print("ok", ix.base), "str": cmd_str, "cls": cmd_cls, "meth": cmd_meth, "refs": cmd_refs,
     "dis": cmd_dis, "fp": cmd_fp}[a.cmd](ix, a)

if __name__ == "__main__":
    main()
