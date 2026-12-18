#!/usr/bin/env python3
"""proof.py - on-device before/after proof for a debuggable clone pair. adb + stdlib only (tesseract optional).
  proof.py --pkg com.x --before stock_dbg.apk --after patched_dbg.apk --steps steps.txt --out proof/6451 \
           [--serial S] [--lease-acquire CMD] [--lease-release CMD] [--pixel "after:main:540,1200:1A1A1A:12"] \
           [--region-changed "before:main,after:main@0,300,1080,900@0.02"] [--ocr "after:main:Midnight"]
steps.txt (run once per APK, in order; `shot NAME` saves <before|after>_NAME.png):
  launch | sleep 2 | tap X Y | swipe X1 Y1 X2 Y2 [MS] | key BACK | text hello | shell <adb shell args> | shot NAME
Safety: refuses if PKG is already installed (never replaces or uninstalls an app it did not install); cleanup + lease
release always run (finally). Exit: 0 all checks pass | 1 a check failed | 2 setup refused (message names the single reason).
Checks: --pixel PHASE:SHOT:X,Y:RRGGBB:TOL (per-channel) | --region-changed PH:SHOT,PH:SHOT@X,Y,W,H@MIN_FRACTION | --ocr PHASE:SHOT:TEXT."""
import sys, os, re, json, subprocess, argparse, zlib, struct, shutil, time

def adb(a, *args, input=None, binary=False, check=True, timeout=120):
    cmd = ["adb"] + (["-s", a.serial] if a.serial else []) + list(args)
    r = subprocess.run(cmd, capture_output=True, input=input, timeout=timeout)
    if check and r.returncode: raise RuntimeError("adb %s failed: %s" % (" ".join(args[:3]), r.stderr.decode(errors="replace")[:200]))
    return r.stdout if binary else r.stdout.decode(errors="replace")

def read_png(b):
    assert b[:8] == b"\x89PNG\r\n\x1a\n", "not a png"
    p = 8; idat = b""; w = h = bd = ct = 0
    while p < len(b):
        n, t = struct.unpack(">I4s", b[p:p + 8]); d = b[p + 8:p + 8 + n]; p += 12 + n
        if t == b"IHDR": w, h, bd, ct, _, _, il = struct.unpack(">IIBBBBB", d); assert bd == 8 and ct in (2, 6) and il == 0, "png type unsupported"
        elif t == b"IDAT": idat += d
    bpp = 3 if ct == 2 else 4; raw = zlib.decompress(idat); stride = w * bpp; rows = []; prev = bytearray(stride); q = 0
    for _ in range(h):
        f = raw[q]; line = bytearray(raw[q + 1:q + 1 + stride]); q += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0; up = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: line[i] = (line[i] + a) & 255
            elif f == 2: line[i] = (line[i] + up) & 255
            elif f == 3: line[i] = (line[i] + (a + up) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(up - c), abs(a - c), abs(a + up - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else up if pb <= pc else c)) & 255
        rows.append(line); prev = line
    return w, h, bpp, rows

def px(png, x, y):
    w, h, bpp, rows = png; assert 0 <= x < w and 0 <= y < h, "pixel %d,%d outside %dx%d" % (x, y, w, h)
    r = rows[y]; return r[x * bpp], r[x * bpp + 1], r[x * bpp + 2]

def region_changed(pa, pb, x, y, w, h, thr=24):
    n = c = 0
    for yy in range(y, min(y + h, pa[1], pb[1]), 3):
        for xx in range(x, min(x + w, pa[0], pb[0]), 3):
            n += 1; a = px(pa, xx, yy); b = px(pb, xx, yy)
            if max(abs(a[i] - b[i]) for i in range(3)) > thr: c += 1
    return c / max(n, 1)

def run_steps(a, phase, steps, out):
    shots = {}
    for ln in open(steps):
        ln = ln.split("#")[0].strip()
        if not ln: continue
        op, _, rest = ln.partition(" ")
        if op == "launch": adb(a, "shell", "monkey", "-p", a.pkg, "-c", "android.intent.category.LAUNCHER", "1", check=False)
        elif op == "sleep": time.sleep(float(rest))
        elif op == "tap": adb(a, "shell", "input", "tap", *rest.split())
        elif op == "swipe": adb(a, "shell", "input", "swipe", *rest.split())
        elif op == "key": adb(a, "shell", "input", "keyevent", rest)
        elif op == "text": adb(a, "shell", "input", "text", rest.replace(" ", "%s"))
        elif op == "shell": adb(a, "shell", *rest.split(), check=False)
        elif op == "shot":
            f = os.path.join(out, "%s_%s.png" % (phase, rest)); open(f, "wb").write(adb(a, "exec-out", "screencap", "-p", binary=True)); shots["%s:%s" % (phase, rest)] = f
        else: raise SystemExit("unknown step: " + ln)
    return shots

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--pkg", required=True); ap.add_argument("--before", required=True); ap.add_argument("--after", required=True)
    ap.add_argument("--steps", required=True); ap.add_argument("--out", default="proof"); ap.add_argument("--serial")
    ap.add_argument("--lease-acquire"); ap.add_argument("--lease-release"); ap.add_argument("--pixel", action="append", default=[])
    ap.add_argument("--region-changed", action="append", default=[]); ap.add_argument("--ocr", action="append", default=[]); a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True); res = dict(pkg=a.pkg, checks=[], installs=[]); installed = False; code = 0
    try:
        if a.lease_acquire and subprocess.run(a.lease_acquire, shell=True).returncode: print("REFUSED: lease not acquired"); sys.exit(2)
        pk = adb(a, "shell", "pm", "list", "packages", a.pkg)
        if re.search(r"package:%s\s*$" % re.escape(a.pkg), pk, re.M): print("REFUSED: %s is already installed on the device; not replacing or uninstalling it" % a.pkg); sys.exit(2)
        res["device"] = adb(a, "shell", "getprop", "ro.product.model").strip() + " / Android " + adb(a, "shell", "getprop", "ro.build.version.release").strip()
        shots = {}
        for phase, apk in (("before", a.before), ("after", a.after)):
            adb(a, "install", "-r", apk, timeout=300); installed = True; res["installs"].append(apk)
            shots.update(run_steps(a, phase, a.steps, a.out))
            adb(a, "shell", "am", "force-stop", a.pkg, check=False); adb(a, "uninstall", a.pkg, check=False); installed = False
        def chk(name, ok, detail): res["checks"].append(dict(check=name, ok=bool(ok), detail=detail)); print("%s %s %s" % ("PASS" if ok else "FAIL", name, detail))
        for spec in a.pixel:
            k, rest = spec.split(":", 1); k2, rest2 = rest.split(":", 1); k = k + ":" + k2; xy, col, tol = rest2.split(":")
            x, y = map(int, xy.split(",")); want = tuple(int(col[i:i + 2], 16) for i in (0, 2, 4)); got = px(read_png(open(shots[k] if k in shots else os.path.join(a.out, k.replace(":", "_") + ".png"), "rb").read()), x, y)
            chk("pixel " + spec, all(abs(g - w) <= int(tol) for g, w in zip(got, want)), "got %02X%02X%02X want %s" % (*got, col))
        for spec in a.region_changed:
            pair, box, minf = spec.split("@"); s1, s2 = pair.split(","); x, y, w, h = map(int, box.split(","))
            fr = region_changed(read_png(open(shots[s1], "rb").read()), read_png(open(shots[s2], "rb").read()), x, y, w, h)
            chk("region-changed " + spec, fr >= float(minf), "%.1f%% of sampled pixels differ" % (100 * fr))
        for spec in a.ocr:
            k, txt = spec.rsplit(":", 1)
            if not shutil.which("tesseract"): chk("ocr " + spec, False, "tesseract not installed (skip or install)"); continue
            o = subprocess.run(["tesseract", shots[k], "-", "--psm", "6"], capture_output=True, text=True).stdout
            chk("ocr " + spec, txt.lower() in o.lower(), "text %sfound" % ("" if txt.lower() in o.lower() else "NOT "))
        code = 0 if all(c["ok"] for c in res["checks"]) else 1
    finally:
        if installed: adb(a, "uninstall", a.pkg, check=False)
        if a.lease_release: subprocess.run(a.lease_release, shell=True)
        res["shots"] = sorted(os.listdir(a.out)); json.dump(res, open(os.path.join(a.out, "proof.json"), "w"), indent=1)
    sys.exit(code)

if __name__ == "__main__": main()
