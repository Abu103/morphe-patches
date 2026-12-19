#!/usr/bin/env python3
"""apk.py - stock-APK verify and debuggable-clone helper. Stdlib only (+ openssl for cert, apksigner for signing).
  apk.py info APK                          package, version, minSdk, debuggable, sha256, signer cert sha256, dex count
  apk.py verify APK --package P [--cert SHA256] [--sha SHA256]   exit 0 ok | 1 mismatch (one reason printed)
  apk.py debuggable IN OUT                 set android:debuggable=true in the binary manifest (no apktool), re-zip 4-aligned
  apk.py sign IN OUT [--ks KEYSTORE]       sign with apksigner (PATH, or $APKSIGNER_JAR via java); creates a throwaway debug keystore if none
  .apkm/.xapk/.apks bundles: `info`/`verify` extract base.apk next to the bundle and report the split list.
Does not read or print private keys; the keystore it creates is a disposable debug key."""
import sys, os, re, struct, zipfile, hashlib, subprocess, shutil, argparse, zlib

U = struct.unpack_from

class Axml:
    def __init__(self, data):
        self.raw = data; assert U("<HH", data, 0)[0] == 3, "not binary XML"
        p = 8; self.chunks = []
        while p < len(data):
            t, hs, sz = U("<HHI", data, p); self.chunks.append([t, data[p:p + sz]]); p += sz
        pool = self.chunks[0][1]
        n, ns, fl, ss, ys = U("<5I", pool, 8); self.utf8 = bool(fl & 0x100); self.flags = fl
        cnt, sty = n, ns
        self.strs = []
        offs = U("<%dI" % cnt, pool, 28)
        for o in offs:
            q = U("<I", pool, 20)[0] + o
            if self.utf8:
                l = pool[q]; q += 1 + (1 if l & 0x80 else 0)
                bl = pool[q]
                if bl & 0x80: bl = ((bl & 0x7f) << 8) | pool[q + 1]; q += 2
                else: q += 1
                self.strs.append(pool[q:q + bl].decode("utf-8", "replace"))
            else:
                l = U("<H", pool, q)[0]; q += 2
                if l & 0x8000: l = ((l & 0x7fff) << 16) | U("<H", pool, q)[0]; q += 2
                self.strs.append(pool[q:q + 2 * l].decode("utf-16le", "replace"))
        self.nstyles = sty
        self.res = []
        for c in self.chunks:
            if c[0] == 0x180: self.res = list(U("<%dI" % ((len(c[1]) - 8) // 4), c[1], 8))

    def elements(self):
        for ci, (t, b) in enumerate(self.chunks):
            if t == 0x102:
                ns, name, astart, asize, acnt = U("<iiHHH", b, 16)
                attrs = []
                for k in range(acnt):
                    o = 36 + 20 * k; an, aname, rv, sz, _, dt, dat = U("<iiiHBBI", b, o)
                    attrs.append((an, aname, rv, dt, dat))
                yield ci, self.strs[name], attrs

    def attr_value(self, attr):
        an, aname, rv, dt, dat = attr
        if dt == 3: return self.strs[dat]
        if dt == 0x12: return bool(dat)
        if dt in (0x10, 0x11): return dat
        return self.strs[rv] if rv >= 0 else dat

    def info(self):
        out = {}
        for ci, name, attrs in self.elements():
            for a in attrs:
                an = self.strs[a[1]]
                if name == "manifest" and an in ("package", "versionName", "versionCode"): out[an] = self.attr_value(a)
                if name == "uses-sdk" and an in ("minSdkVersion", "targetSdkVersion"): out[an] = self.attr_value(a)
                if name == "application" and an == "debuggable": out["debuggable"] = self.attr_value(a)
        out.setdefault("debuggable", False); return out

    def _enc_pool(self, strs):
        data = bytearray(); offs = []
        for s in strs:
            offs.append(len(data))
            if self.utf8:
                b = s.encode("utf-8"); cl = len(s)
                data += (bytes([cl]) if cl < 0x80 else struct.pack(">H", cl | 0x8000))
                data += (bytes([len(b)]) if len(b) < 0x80 else struct.pack(">H", len(b) | 0x8000)) + b + b"\0"
            else:
                data += struct.pack("<H", len(s)) + s.encode("utf-16le") + b"\0\0"
        while len(data) % 4: data += b"\0"
        hs = 28; start = hs + 4 * len(strs)
        size = start + len(data)
        return struct.pack("<HHIIIIII", 1, 28, size, len(strs), 0, self.flags, start, 0) + b"".join(struct.pack("<I", o) for o in offs) + bytes(data)

    def set_debuggable(self):
        assert self.nstyles == 0, "manifest string pool has styles: unsupported"
        DBG = 0x0101000f; nres = len(self.res)
        idx = next((i for i, r in enumerate(self.res) if r == DBG), None)
        if idx is not None and self.strs[idx] == "debuggable": new_str = False
        else:
            new_str = True; idx = nres
            self.strs.insert(idx, "debuggable"); self.res.insert(idx, DBG)
        sh = lambda v: v + 1 if (new_str and v != 0xffffffff and v >= nres and v < 0x7fffffff) else v
        android_ns = self.strs.index("http://schemas.android.com/apk/res/android")
        out = []
        for t, b in self.chunks:
            b = bytearray(b)
            if t == 1: b = bytearray(self._enc_pool(self.strs))
            elif t == 0x180: b = bytearray(struct.pack("<HHI", 0x180, 8, 8 + 4 * len(self.res)) + b"".join(struct.pack("<I", r) for r in self.res))
            elif new_str and t in (0x100, 0x101):
                for o in (16, 20): struct.pack_into("<I", b, o, sh(U("<I", b, o)[0]))
            elif new_str and t == 0x103:
                for o in (16, 20): struct.pack_into("<I", b, o, sh(U("<I", b, o)[0]))
            elif t == 0x102:
                if new_str:
                    for o in (16, 20): struct.pack_into("<I", b, o, sh(U("<I", b, o)[0]))
                    cnt = U("<H", b, 28)[0]
                    for k in range(cnt):
                        o = 36 + 20 * k
                        for oo in (0, 4, 8): struct.pack_into("<I", b, o + oo, sh(U("<I", b, o + oo)[0]))
                        if b[o + 15] == 3: struct.pack_into("<I", b, o + 16, sh(U("<I", b, o + 16)[0]))
                nm = U("<i", b, 20)[0]
                if self.strs[nm] == "application":
                    cnt = U("<H", b, 28)[0]; pos = None; found = False
                    for k in range(cnt):
                        o = 36 + 20 * k; an = U("<i", b, o + 4)[0]
                        rid = self.res[an] if an < len(self.res) else 0
                        if an == idx: found = True; struct.pack_into("<I", b, o + 8, 0xffffffff); b[o + 15] = 0x12; struct.pack_into("<I", b, o + 16, 0xffffffff)
                        elif pos is None and rid > DBG: pos = k
                    if not found:
                        pos = cnt if pos is None else pos
                        attr = struct.pack("<iiiHBBI", android_ns, idx, -1, 8, 0, 0x12, 0xffffffff)
                        b[36 + 20 * pos:36 + 20 * pos] = attr
                        struct.pack_into("<H", b, 28, cnt + 1); struct.pack_into("<I", b, 4, len(b))
                        idi = U("<H", b, 30)[0]
                        if idi and idi > pos: struct.pack_into("<H", b, 30, idi + 1)
            elif new_str and t == 0x104:
                struct.pack_into("<I", b, 16, sh(U("<I", b, 16)[0]))
            out.append(bytes(b))
        body = b"".join(out)
        return struct.pack("<HHI", 3, 8, 8 + len(body)) + body

# ---------------------------------------------------------------- zip rewrite (raw copy, 4-aligned stored entries)
def dos(dt):
    y, mo, d, h, mi, s = dt
    return ((y - 1980) << 9 | mo << 5 | d), (h << 11 | mi << 5 | s // 2)

def rezip(src, dst, replace=None, drop=None, align=4):
    replace = replace or {}; drop = drop or (lambda n: False)
    zin = zipfile.ZipFile(src); fp = open(src, "rb"); out = open(dst, "wb"); cd = []
    for zi in zin.infolist():
        if drop(zi.filename): continue
        nb = zi.filename.encode("utf-8")
        if zi.filename in replace:
            raw = replace[zi.filename]; method = zipfile.ZIP_STORED; usize = csize = len(raw); crc = zlib.crc32(raw)
        else:
            fp.seek(zi.header_offset); h = fp.read(30); n, e = struct.unpack("<HH", h[26:30]); fp.seek(zi.header_offset + 30 + n + e)
            raw = fp.read(zi.compress_size); method = zi.compress_type; usize = zi.file_size; csize = zi.compress_size; crc = zi.CRC
        extra = b""
        if method == 0 and not zi.filename.endswith("/"):
            al = 4096 if zi.filename.endswith(".so") else align
            pad = (-(out.tell() + 30 + len(nb))) % al
            if pad: pad = pad if pad >= 4 else pad + al; extra = struct.pack("<HH", 0xd935, pad - 4) + bytes(pad - 4)
        off = out.tell(); dd, dt = dos(zi.date_time)
        out.write(struct.pack("<IHHHHHIIIHH", 0x04034b50, zi.extract_version or 20, zi.flag_bits & ~8 & ~1, method, dt, dd, crc, csize, usize, len(nb), len(extra)) + nb + extra + raw)
        cd.append((zi, nb, method, dd, dt, crc, csize, usize, off))
    cdo = out.tell()
    for zi, nb, method, dd, dt, crc, csize, usize, off in cd:
        out.write(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014b50, zi.create_version | (zi.create_system << 8), zi.extract_version or 20, zi.flag_bits & ~8 & ~1,
                              method, dt, dd, crc, csize, usize, len(nb), 0, 0, 0, zi.internal_attr, zi.external_attr, off) + nb)
    out.write(struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, len(cd), len(cd), out.tell() - cdo, cdo, 0)); out.close()

# ---------------------------------------------------------------- commands
def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""): h.update(b)
    return h.hexdigest()

def block_cert(apk):
    """signer cert sha256 from the APK Signing Block (v2/v3), pure python"""
    d = open(apk, "rb").read(); e = d.rfind(b"PK\x05\x06"); cdo = struct.unpack_from("<I", d, e + 16)[0]
    if d[cdo - 16:cdo] != b"APK Sig Block 42": return None
    size = struct.unpack_from("<Q", d, cdo - 24)[0]; p = cdo - size - 8 + 8; end = cdo - 24
    while p < end:
        ln, i = struct.unpack_from("<QI", d, p)
        if i in (0x7109871a, 0xf05368c0):
            v = p + 12; v += 4 + 0   # signers seq len
            v += 4                    # first signer len
            sd = v; v += 4            # signed data len
            dl = struct.unpack_from("<I", d, v)[0]; v += 4 + dl        # digests
            v += 4                    # certificates seq len
            cl = struct.unpack_from("<I", d, v)[0]; return hashlib.sha256(d[v + 4:v + 4 + cl]).hexdigest()
        p += 8 + ln
    return None

def cert_sha(apk):
    z = zipfile.ZipFile(apk); sig = [n for n in z.namelist() if re.fullmatch(r"META-INF/[^/]+\.(RSA|DSA|EC)", n)]
    if not sig: return block_cert(apk)
    if not shutil.which("openssl"): return "openssl-missing"
    try:
        pem = subprocess.run(["openssl", "pkcs7", "-inform", "DER", "-print_certs"], input=z.read(sig[0]), capture_output=True, timeout=30).stdout
        r = subprocess.run(["openssl", "x509", "-noout", "-fingerprint", "-sha256"], input=pem, capture_output=True, timeout=30).stdout.decode()
        return r.split("=", 1)[1].strip().replace(":", "").lower()
    except Exception as e: return "error:%s" % e

def unbundle(p):
    if p.lower().endswith((".apkm", ".xapk", ".apks")):
        d = os.path.splitext(p)[0] + "_bundle"; z = zipfile.ZipFile(p); os.makedirs(d, exist_ok=True)
        names = [n for n in z.namelist() if n.endswith(".apk")]; z.extract("base.apk", d) if "base.apk" in names else None
        print("bundle: %d apks: %s" % (len(names), ", ".join(names[:8])), file=sys.stderr); return os.path.join(d, "base.apk")
    return p

def info(p):
    p = unbundle(p); z = zipfile.ZipFile(p); m = Axml(z.read("AndroidManifest.xml")).info()
    m.update(sha256=sha256(p), cert_sha256=cert_sha(p), dex=len([n for n in z.namelist() if re.fullmatch(r"classes\d*\.dex", n)]), apk=p)
    return m

def main():
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="c", required=True)
    for c in ("info", "verify", "debuggable", "sign"):
        s = sp.add_parser(c); s.add_argument("a")
        if c in ("debuggable", "sign"): s.add_argument("b")
        if c == "verify": s.add_argument("--package"); s.add_argument("--cert"); s.add_argument("--sha")
        if c == "sign": s.add_argument("--ks")
    a = ap.parse_args()
    if a.c == "info":
        for k, v in info(a.a).items(): print("%-13s %s" % (k, v))
    elif a.c == "verify":
        m = info(a.a)
        bad = [("package", a.package, m.get("package")), ("cert", a.cert, m.get("cert_sha256")), ("sha256", a.sha, m["sha256"])]
        for k, want, got in bad:
            if want and str(want).lower().replace(":", "") != str(got).lower(): print("MISMATCH %s: want %s got %s" % (k, want, got)); sys.exit(1)
        print("VERIFIED %s %s sha256=%s cert=%s" % (m.get("package"), m.get("versionName"), m["sha256"][:16], (m.get("cert_sha256") or "none")[:16]))
    elif a.c == "debuggable":
        z = zipfile.ZipFile(a.a); data = Axml(z.read("AndroidManifest.xml")).set_debuggable()
        assert Axml(data).info()["debuggable"] is True, "debuggable not set after rewrite"
        rezip(a.a, a.b, replace={"AndroidManifest.xml": data}, drop=lambda n: n.startswith("META-INF/") and re.search(r"\.(SF|RSA|DSA|EC)$|MANIFEST\.MF$", n))
        print("wrote %s (debuggable=true, unsigned: run `apk.py sign`)" % a.b)
    elif a.c == "sign":
        ks = a.ks or os.path.join(os.path.dirname(os.path.abspath(a.b)), "debug.keystore")
        if not os.path.exists(ks):
            if not shutil.which("keytool"): sys.exit("MISSING: keytool (JDK) to create a throwaway debug keystore")
            subprocess.run(["keytool", "-genkeypair", "-keystore", ks, "-storepass", "android", "-keypass", "android", "-alias", "debug", "-keyalg", "RSA",
                            "-keysize", "2048", "-validity", "10000", "-dname", "CN=Debug,O=Debug,C=US"], check=True, capture_output=True)
        cmd = [shutil.which("apksigner")] if shutil.which("apksigner") else (["java", "-jar", os.environ["APKSIGNER_JAR"]] if os.environ.get("APKSIGNER_JAR") else None)
        if not cmd: sys.exit("MISSING: apksigner (put build-tools on PATH or set APKSIGNER_JAR)")
        r = subprocess.run(cmd + ["sign", "--ks", ks, "--ks-pass", "pass:android", "--ks-key-alias", "debug", "--key-pass", "pass:android", "--out", a.b, a.a], capture_output=True, text=True)
        if r.returncode: sys.exit("SIGN FAILED (apksigner exit %d): %s" % (r.returncode, (r.stderr or r.stdout).strip().splitlines()[0] if (r.stderr or r.stdout).strip() else "no output"))
        print("signed", a.b)

if __name__ == "__main__": main()
