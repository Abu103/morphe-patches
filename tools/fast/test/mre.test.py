#!/usr/bin/env python3
"""Offline tests for mre.py matcher semantics (no APK needed)."""
import importlib.util, os, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("mre", os.path.join(here, "..", "mre.py"))
mre = importlib.util.module_from_spec(spec); spec.loader.exec_module(mre)

def ins(*ops): return [(i, op, None, None, None) for i, op in enumerate(ops)]
def f(op, lk="any", v=0): return dict(kind="opcode", op=op, loc=(lk, v), approx=False, desc="op%d" % op)
ok = lambda fs, code: mre.run_filters(fs, code)[0]
fails = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

code = ins(1, 2, 3, 4, 5)          # indexes 0..4, opcode == index+1
check("after default",            ok([f(2), f(4)], code))
check("after wrong order fails",  not ok([f(4), f(2)], code))
check("before anywhere",          ok([f(4), f(2, "bany")], code))
check("before anywhere not after", not ok([f(2), f(4, "bany")], code))
check("before immediately",       ok([f(4), f(3, "bimm")], code))
check("before immediately gap",   not ok([f(4), f(2, "bimm")], code))
check("before within 1",          ok([f(4), f(2, "bwithin", 1)], code))
check("before within 0 gap",      not ok([f(4), f(2, "bwithin", 0)], code))
check("before first",             ok([f(4), f(1, "bfirst")], code))
check("after immediately",        ok([f(2), f(3, "imm")], code))
check("after within",             ok([f(1), f(3, "within", 1)], code) and not ok([f(1), f(4, "within", 1)], code))
check("after last",               ok([f(1), f(5, "last")], code))
check("first filter within",      ok([f(2, "within", 1)], code) and not ok([f(3, "within", 1)], code))
check("backtracking",             ok([f(1), f(3), f(2, "bany")], code))
# post-unit style: string-like anchor first, earlier filter matched before it
dup = ins(9, 7, 9, 8)
check("before anywhere picks closest, retries", ok([f(8), f(9, "bany"), f(7, "bany")], dup))

def cf(txt, dc): return [dict(kind="call", definingClass=dc, loc=("any", 0), approx=False, desc="c")], [(0, 0x6e, 'm', txt, None)]
fs, code = cf("Lfoo/A;->bar()V", "this")
check("this: same class matches",   mre.run_filters(fs, code, "Lfoo/A;")[0])
check("this: other class rejected", not mre.run_filters(fs, code, "Lfoo/B;")[0])
check("isStatic true needs STATIC bit",  mre.acc_ok(0x9, None, True) and not mre.acc_ok(0x1, None, True))
check("isStatic ignores other bits",     mre.acc_ok(0x1 | 0x8 | 0x10000, None, True) and mre.acc_ok(0x10, None, False))
check("isStatic false rejects static",   not mre.acc_ok(0x9, None, False))
check("exact accessFlags still exact",   mre.acc_ok(0x1, 0x1, None) and not mre.acc_ok(0x9, 0x1, None))

kt = 'val F = Fingerprint(\n    definingClass = "Lx;",\n    isStatic = true,\n    name = "m",\n)\n'
p = os.path.join(tempfile.mkdtemp(), "_mre_fp.kt"); open(p, "w").write(kt)
fps = mre.kfps(p, {})
check("parser keeps isStatic", bool(fps) and fps[0]["named"].get("isStatic", "").strip().startswith("true"))

# class/return type declarations: sw must be prefix%, ew must be %suffix (they were swapped)
import sqlite3
db = sqlite3.connect(":memory:"); db.execute("create table t(v)")
for v in ("Landroidx/compose/ui/graphics/X;", "Lcom/other/Y;", "Ljunk/Landroidx/compose/ui/graphics/"):
    db.execute("insert into t values(?)", (v,))
def rows(arg): return db.execute("select count(*) from t where v like ? escape '\\'", (arg,)).fetchone()[0]
dc = "Landroidx/compose/ui/graphics/"
check("sw is prefixes", rows(mre.like(dc)[1:]) == 1)
check("ew is suffix",   rows(mre.like(dc)[:-1]) == 1)
check("sw/ew are distinct", mre.like(dc)[1:] != mre.like(dc)[:-1])
check("tdecl/tmatch sw", mre.tmatch(dc + "X;", dc) and mre.tdecl(dc) == "sw")

# lambda values, $$ raw strings and getter chains
check("raw $$ keeps $ literal",            mre.kstr('$$"LBlurKt$blur$1;"', {}) == "LBlurKt$blur$1;")
check("raw $$ interp via const",           mre.kstr(r'$$"a$${P}b"', {"P": '"x"'}) == "axb")
check("lambda literal",                    mre.kstr('{ "Lfoo/Bar;" }', {}) is None)
check("const via lambda property lookup",  mre.kstr("modifierType", {"modifierType": '"LX;"'}) == "LX;")

fr = mre.Resolver(None, [], {})
blur_ins = [(0, 0x1f, 't', "Lgr/Scope;", None), (1, 0x6e, 'm', "Lblur/Eff;-><init>(FFI)V", None)]
fr.matches = {"PositionInParentFingerprint": {"method": ("Lcoord/If;", "p", "(Lfoo/A;)J"), "matches": [], "ins": [], "filter_idxs": []},
              "BlurLayerBlockFingerprint": {"method": ("Lblur/Kt$1;", "invoke", "(Lx;)V"), "matches": [], "ins": blur_ins, "filter_idxs": [0, 1]}}
fr.match = lambda name: fr.matches.get(name)
fr.getters = {"layoutCoordinatesType": "PositionInParentFingerprint.originalMethod.parameterTypes[0].toString()",
              "blurEffectType": "BlurLayerBlockFingerprint.instructionMatches[1].methodReference.definingClass"}
fr.consts = {}; fr.assigns = {}
check("getter originalMethod param",         fr.eval_expr("{ layoutCoordinatesType }") == "Lfoo/A;")
check("getter instruction methodReference",  fr.eval_expr("{ blurEffectType }") == "Lblur/Eff;")
check("getter instruction type ref",         fr.eval_expr("BlurLayerBlockFingerprint.instructionMatches[0].instruction.getReference<TypeReference>()!!.type") == "Lgr/Scope;")
check("listOf lambda params",                fr.eval_expr('{ listOf("L", "Z") }') == ["L", "Z"])
# classFingerprint reads the defining class of a resolved fingerprint's match
cfr = mre.Resolver(None, [], {})
cfr.matches = {"WrapContentHeightFingerprint": {"method": ("Lyqi0;", "y", "(Lx;)Lq7z;"), "matches": [(0, "Lyqi0;", "y", "(Lx;)Lq7z;", 9)], "ins": [], "filter_idxs": []}}
cfr.match = lambda name: cfr.matches.get(name)
check("classFingerprint class_for", cfr.class_for("WrapContentHeightFingerprint") == ["Lyqi0;"])
# local val substitution chain (modifierType <- drawWithContentMethod <- BottomNavBarFingerprint)
ch = mre.Resolver(None, [], {})
ch.assigns = {"drawWithContentMethod": "BottomNavBarFingerprint.instructionMatches[0].methodReference",
              "modifierType": "drawWithContentMethod.parameterTypes[0].toString()"}
ch.getters = {}; ch.consts = {}
ch.matches = {"BottomNavBarFingerprint": {"method": ("Lnav/A;", "a", "(Lmod/If;)V"), "matches": [], "ins": [(0, 0x6e, 'm', "Lcnt/Mod;->drawWithContent(Lq7z;Lkotlin/jvm/functions/Function1;)Lq7z;", None)], "filter_idxs": [0]}}
ch.match = lambda name: ch.matches.get(name)
check("two-hop chain via local val", ch.property("modifierType") == "Lq7z;")

# anyInstruction: OR of its sub-filters; resourceLiteral: literal id from resources.arsc
op_f = dict(kind="opcode", op=0x12, loc=("any",0), approx=False, desc="c4")
op_g = dict(kind="opcode", op=0x13, loc=("any",0), approx=False, desc="c16")
anyf = dict(kind="any", subs=[op_f, op_g], loc=("any",0), approx=False, desc="any")
check("any matches first sub",  mre.fmatch(anyf, (0, 0x12, None, None, 7)))
check("any matches second sub", mre.fmatch(anyf, (0, 0x13, None, None, 300)))
check("any rejects when none",  not mre.fmatch(anyf, (0, 0x0e, 'm', "Lx;->y()V", None)))
never = dict(kind="never", loc=("any",0), approx=False, desc="never")
check("resource missing + exceptionIfResourceNotFound=false never matches", not mre.fmatch(never, (0, 0x14, None, None, 0x7f010000)))
reslit = dict(kind="reslit", v=0x7f010000, loc=("any",0), approx=False, desc="res")
check("resourceLiteral matches its id",  mre.fmatch(reslit, (0, 0x14, None, None, 0x7f010000)))
check("resourceLiteral rejects others",   not mre.fmatch(reslit, (0, 0x14, None, None, 0x7f010001)))

# synthetic resources.arsc: one package, type "string", key "app_name", one entry -> 0x7f010000
import struct
def pool(strs):
    data = b""; offs = []
    for s in strs:
        offs.append(len(data)); data += struct.pack("<H", len(s)) + s.encode("utf-16le") + b"\0\0"
    hs = 28; start = hs + 4 * len(strs)
    return struct.pack("<HHIIIIII", 1, 28, start + len(data), len(strs), 0, 0, start, 0) + \
           b"".join(struct.pack("<I", o) for o in offs) + data
def chunk(t, hs, head_body):
    """t/hs plus a body that already includes everything after the 8-byte chunk header."""
    return struct.pack("<HHI", t, hs, 8 + len(head_body)) + head_body
tp = pool(["string"]); kp = pool(["app_name"])
t_body = struct.pack("<BBHII", 1, 0, 0, 1, 88) + bytes(64) + struct.pack("<I", 0) + \
         struct.pack("<HHI", 8, 0, 0) + struct.pack("<HBBI", 8, 0, 3, 0x7f010000)
type_chunk = chunk(0x0201, 84, t_body[8 - 8:])  # header size 84: fields + config, then offsets + entry
pkg_body = tp + kp + type_chunk
pkg_head = struct.pack("<I", 0x7f) + "synthetic".encode("utf-16le").ljust(256, b"\0") + \
           struct.pack("<IIII", 288, 1, 288 + len(tp), 1) + bytes(4) + pkg_body
pkg = chunk(0x0200, 288, pkg_head)
arsc = struct.pack("<HHII", 2, 12, 12 + len(pkg), 1) + pkg
rt = mre.ResTable(arsc)
check("ARSC synthetic lookup", rt.id("string", "app_name") == 0x7f010000)
check("ARSC synthetic missing", rt.id("string", "nope") is None)

# resources.arsc reader vs ids produced by real aapt (R.java) for the same table
fx = os.path.join(here, "fixtures", "aapt-rt.arsc")
rt2 = mre.ResTable(open(fx, "rb").read())
for typ, ent, want in [("string", "app_name", 0x7f040000), ("string", "alpha", 0x7f040001), ("string", "zeta", 0x7f040002),
                       ("dimen", "pad", 0x7f030000), ("dimen", "gap", 0x7f030001), ("layout", "main", 0x7f020000)]:
    check("arsc id %s/%s matches aapt" % (typ, ent), rt2.id(typ, ent) == want)
check("arsc unknown entry is None", rt2.id("string", "nope") is None and rt2.id("color", "alpha") is None)

# custom { } lambda evaluation: three-valued, sound (only a definite False may drop a candidate)
ev0 = lambda e: mre.kstr(e, {})
def cp(txt): return mre.custom_pred(txt, ev0)
row = (1, 0, "Lcom/foo/Bar;", "run", "(ILjava/lang/String;Z)Ljava/util/List;", "Ljava/util/List;", 3, 0x11, 10)  # public final
ci = lambda r: (0x1, "Lcom/foo/Base;")
T = lambda txt: cp(txt)(row, ci)
check("custom: type startsWith true",     T('{ _, classDef -> classDef.type.startsWith("Lcom/foo/") }') is True)
check("custom: negated startsWith",       T('{ _, classDef -> !classDef.type.startsWith("Lapp/morphe/extension") }') is True)
check("custom: type endsWith false",      T('{ _, c -> c.type.endsWith("Baz;") }') is False)
check("custom: returnType !=",            T('{ method, _ -> method.returnType != "Ljava/util/List;" }') is False)
check("custom: name ==",                  T('{ method, _ -> method.name == "run" }') is True)
check("custom: first param ==",           T('{ method, _ -> method.parameterTypes.firstOrNull() == "I" }') is True)
check("custom: first param toString !=",  T('{ method, _ -> method.parameterTypes.first().toString() != "I" }') is False)
check("custom: params size >= 3",         T('{ method, _ -> method.parameters.size >= 3 }') is True and T('{ method, _ -> method.parameters.size > 3 }') is False)
check("custom: method access flag",       T('{ method, _ -> AccessFlags.FINAL.isSet(method.accessFlags) }') is True and T('{ method, _ -> AccessFlags.STATIC.isSet(method.accessFlags) }') is False)
check("custom: class superclass",         T('{ _, classDef -> classDef.superclass == "Lcom/foo/Base;" }') is True)
check("custom: unknown atom is None",     T('{ method, _ -> isHotFeatureFlagAccessor(method) }') is None)
check("custom: false && unknown = False", T('{ method, _ -> method.name == "x" && isHot(method) }') is False)
check("custom: true && unknown = None",   T('{ method, _ -> method.name == "run" && isHot(method) }') is None)
check("custom: true || unknown = True",   T('{ method, _ -> method.name == "run" || isHot(method) }') is True)
check("custom: false || unknown = None",  T('{ method, _ -> method.name == "x" || isHot(method) }') is None)
check("custom: not unknown = None",       T('{ method, _ -> !isHot(method) }') is None)
check("custom: parens and mixed ops",     T('{ method, _ -> (method.name == "x" || method.name == "run") && method.parameters.size == 3 }') is True)
check("custom: && inside string ignored", T('{ method, _ -> method.name == "a&&b" }') is False)
check("custom: multi statement rejected", cp('{ method, _ ->\n val x = 1\n method.name == "run" }') is None)
check("custom: not a 2-arg lambda rejected", cp('{ it.name == "run" }') is None)
# const scope: the same private const name in several patch files must not bleed across files
d = tempfile.mkdtemp()
for fn, v in (("a.kt", "La;"), ("b.kt", "Lb;")):
    open(os.path.join(d, fn), "w").write('private const val EXT = "%s"\nprivate const val SAME = "Ls;"\nval F%s = Fingerprint(definingClass = EXT)\n' % (v, fn[0]))
G = mre.kconsts(d)
check("const: conflicting values are not global", "EXT" not in G)
check("const: agreeing values stay global",        mre.kstr("SAME", G) == "Ls;")
sc = mre.Resolver(None, [os.path.join(d, "a.kt"), os.path.join(d, "b.kt")], G)
seen = {}
mre._validate = lambda ix, fp, res=None: seen.__setitem__(fp["name"], res.eval_expr("EXT"))
for n in ("Fa", "Fb"): mre.validate(None, sc.fps[n], sc)
check("const: each fingerprint sees its own file", seen == {"Fa": "La;", "Fb": "Lb;"})
check("const: scope restored after validate",      sc.consts == G)
# same package: an internal const in a sibling file is visible, a sibling's private one is not
os.mkdir(os.path.join(d, "pkg")); os.mkdir(os.path.join(d, "other"))
for fn, txt in (("pkg/Patch.kt", 'internal const val EXT =\n    "Lpkg;"\nprivate const val HID = "Lhid;"\n'),
                ("pkg/Fingerprints.kt", 'val Fp = Fingerprint(definingClass = EXT)\n'),
                ("other/Patch.kt", 'internal const val EXT = "Lother;"\nprivate const val HID = "Lhid2;"\n')):
    open(os.path.join(d, fn), "w").write(txt)
pk = mre.Resolver(None, [os.path.join(d, "pkg", "Fingerprints.kt")], mre.kconsts(d))
got = []
mre._validate = lambda ix, fp, res=None: got.extend([res.eval_expr("EXT"), res.eval_expr("HID")])
mre.validate(None, pk.fps["Fp"], pk)
check("const: internal sibling resolves, private sibling does not", got == ["Lpkg;", None])
# custom{}: parametersMatch, params size/index, class type as a value
L = '{ method, _ -> parametersMatch(method.parameters, %s) }'
check("custom: parametersMatch true",   T(L % 'listOf("I", "Ljava/lang/", "Z")') is True)
check("custom: parametersMatch trailing comma", T(L % 'listOf("I", "L", "Z",)') is True)
check("custom: parametersMatch count differs",  T(L % 'listOf("I", "Z")') is False)
check("custom: parametersMatch type differs",   T(L % 'listOf("I", "I", "Z")') is False)
check("custom: parametersMatch unresolved item", T(L % 'listOf("I", someType, "Z")') is None)
check("custom: unresolved item but count differs", T(L % 'listOf(someType)') is False)
check("custom: parametersMatch spread is unknown", T(L % 'listOf(*HEAD, "Z")') is None)
check("custom: parameterTypes.size",    T('{ method, _ -> method.parameterTypes.size == 3 }') is True)
check("custom: parameterTypes[i]",      T('{ method, _ -> method.parameterTypes[1].toString() == "Ljava/lang/String;" }') is True)
check("custom: index out of range unknown", T('{ method, _ -> method.parameterTypes[7] == "I" }') is None)
check("custom: returnType == class type", T('{ method, c -> method.returnType == c.type }') is False)
check("custom: param == class type",    T('{ method, c -> method.parameterTypes[0].toString() != c.type }') is True)
# same fingerprint name in two packages: each is validated itself, references resolve to the visible one
d = tempfile.mkdtemp()
for pk in ("p1", "p2"):
    os.mkdir(os.path.join(d, pk))
    open(os.path.join(d, pk, "Fingerprints.kt"), "w").write('val Dup = Fingerprint(name = "%s")\nval Ref%s = Fingerprint(classFingerprint = Dup)\n' % (pk, pk))
fl = [os.path.join(d, pk, "Fingerprints.kt") for pk in ("p1", "p2")]
nr = mre.Resolver(None, fl, {})
def fake(ix, fp, res=None):
    if fp["name"] == "Dup": return fp["named"]["name"].strip('"')
    return res.match("Dup")
mre._validate = fake
got = [nr.match_fp(fp) for f in fl for fp in mre.kfps(f, {})]
check("dup names: own result and same-package reference", got == ["p1", "p1", "p2", "p2"])
sys.exit(1 if fails else 0)
