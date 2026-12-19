#!/usr/bin/env python3
"""proof.py - on-device before/after proof for a debuggable clone pair.
  proof.py --pkg com.x --before stock_dbg.apk --after patched_dbg.apk --steps steps.txt --out proof/6451 \
           [--serial S] [--driver adb|phonedriver] [--lease-acquire CMD] [--lease-release CMD] \
           [--pixel "after:main:540,1200:1A1A1A:12"] \
           [--region-changed "before:main,after:main@0,300,1080,900@0.02"] [--ocr "after:main:Midnight"]
steps.txt (run once per APK, in order; `shot NAME` saves <before|after>_NAME.png):
  launch | sleep 2 | tap X Y | swipe X1 Y1 X2 Y2 [MS] | key BACK | text hello | shell <shell args> | shot NAME
Drivers: `adb` (default, for tests) shells out to adb; `phonedriver` uses the phonedriver CLI with
`--device <serial> --display hidden` (this workspace's rule: device work through phonedriver, hidden display).
Safety: refuses if PKG is already installed (never replaces or uninstalls an app it did not install); cleanup + lease
release always run (finally). Exit: 0 all checks pass | 1 a check failed | 2 setup refused (message names the single reason).
Checks: --pixel PHASE:SHOT:X,Y:RRGGBB:TOL (per-channel) | --region-changed PH:SHOT,PH:SHOT@X,Y,W,H@MIN_FRACTION | --ocr PHASE:SHOT:TEXT."""
import sys, os, re, json, subprocess, argparse, zlib, struct, shutil, time

class Device:
    """One device driver: `adb` (default, tests) or `phonedriver` (real, hidden display).
    Methods keep the exact adb argument shapes (fake-adb tests depend on them) and translate
    per operation for phonedriver."""

    def __init__(self, driver, serial):
        self.driver, self.serial = driver, serial

    def base(self):
        return (["--device", self.serial, "--display", "hidden"] if self.driver == "phonedriver"
                else (["-s", self.serial] if self.serial else []))

    def _run(self, args, input=None, binary=False, check=True, timeout=120):
        cmd = (["phonedriver"] if self.driver == "phonedriver" else ["adb"]) + self.base() + args
        r = subprocess.run(cmd, capture_output=True, input=input, timeout=timeout)
        if check and r.returncode:
            raise RuntimeError("%s %s failed: %s" % (self.driver, " ".join(args[:3]), r.stderr.decode(errors="replace")[:200]))
        return r.stdout if binary else r.stdout.decode(errors="replace")

    def shell(self, cmd, check=True):
        """Works with a plain shell command string (for phonedriver steps)."""
        if self.driver == "phonedriver":
            return self._run(["shell", cmd], check=check).strip()
        return self._run(["shell", *cmd.split()], check=check).strip()

    def pm_packages(self, pkg):
        if self.driver == "phonedriver":
            return self._run(["shell", "pm list packages %s" % pkg])
        return self._run(["shell", "pm", "list", "packages", pkg])

    def getprop(self, key):
        if self.driver == "phonedriver":
            return self._run(["shell", "getprop %s" % key]).strip()
        return self._run(["shell", "getprop", key]).strip()

    def install(self, apk):
        if self.driver == "phonedriver":
            return self._run(["apps", "install", apk], timeout=300)
        return self._run(["install", "-r", apk], timeout=300)

    def uninstall(self, pkg):
        if self.driver == "phonedriver":
            return self._run(["apps", "uninstall", pkg], check=False)
        return self._run(["uninstall", pkg], check=False)

    def force_stop(self, pkg):
        if self.driver == "phonedriver":
            return self._run(["apps", "stop", pkg], check=False)
        return self._run(["shell", "am", "force-stop", pkg], check=False)

    def launch(self, pkg):
        if self.driver == "phonedriver":
            return self._run(["launch", pkg], check=False)
        return self._run(["shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"], check=False)

    def tap(self, xy):
        if self.driver == "phonedriver":
            # phonedriver tap wants "x,y" in points; steps.txt uses "X Y"
            return self._run(["tap", xy.replace(" ", ",")])
        return self._run(["shell", "input", "tap", *xy.split()])

    def swipe(self, rest):
        if self.driver == "phonedriver":
            return self._run(["shell", "input swipe " + rest])
        return self._run(["shell", "input", "swipe", *rest.split()])

    def keyevent(self, key):
        if self.driver == "phonedriver":
            return self._run(["press", key.lower()], check=False)
        return self._run(["shell", "input", "keyevent", key], check=False)

    def type_text(self, text):
        if self.driver == "phonedriver":
            return self._run(["type", text])
        return self._run(["shell", "input", "text", text.replace(" ", "%s")])

    def screencap(self, path):
        if self.driver == "phonedriver":
            return self._run(["screenshot", "-o", path], binary=False, check=True)
        with open(path, "wb") as f:
            f.write(self._run(["exec-out", "screencap", "-p"], binary=True))
        return ""

    def tap_text(self, text, required=True):
        """Tap an element by text; if not visible, scroll down up to 3 times to find it.
        phonedriver only (adb's input has no text targeting)."""
        if self.driver != "phonedriver":
            raise SystemExit("tap_text needs --driver phonedriver")
        for _ in range(4):
            rc = subprocess.run(["phonedriver", "--device", self.serial, "--display", "hidden", "tap", text],
                                capture_output=True).returncode
            if rc == 0: return True
            if not required: return False
            subprocess.run(["phonedriver", "--device", self.serial, "--display", "hidden", "scroll", "down"],
                           capture_output=True)
        if required: raise RuntimeError("tap_text: %r not found after scrolling" % text)
        return False

def adb(a, *args, input=None, binary=False, check=True, timeout=120):
    return a._run(list(args), input=input, binary=binary, check=check, timeout=timeout)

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

def run_steps(a, phase, steps, out, pkg):
    shots = {}
    for ln in open(steps):
        ln = ln.split("#")[0].strip()
        if not ln: continue
        op, _, rest = ln.partition(" ")
        if op == "launch": a.launch(pkg)
        elif op == "sleep": time.sleep(float(rest))
        elif op == "tap": a.tap(rest)
        elif op == "swipe": a.swipe(rest)
        elif op == "key": a.keyevent(rest)
        elif op == "text": a.type_text(rest)
        elif op == "shell": a.shell(rest, check=False)
        elif op == "tap_text": a.tap_text(rest, required=True)
        elif op == "tap_text_opt": a.tap_text(rest, required=False)
        elif op == "shot":
            f = os.path.join(out, "%s_%s.png" % (phase, rest)); a.screencap(f); shots["%s:%s" % (phase, rest)] = f
        else: raise SystemExit("unknown step: " + ln)
    return shots

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--pkg", required=True); ap.add_argument("--before", required=True); ap.add_argument("--after", required=True)
    ap.add_argument("--steps", required=True); ap.add_argument("--out", default="proof"); ap.add_argument("--serial")
    ap.add_argument("--driver", default="adb", choices=["adb", "phonedriver"])
    ap.add_argument("--keep-data", action="store_true",
                    help="the clone is already installed with data to keep (e.g. a chosen theme): skip the "
                         "already-installed refusal and do not uninstall between phases; the final uninstall still runs")
    ap.add_argument("--keep-installed", action="store_true",
                    help="with --keep-data: also keep the clone installed at the end (the caller cleans up)")
    ap.add_argument("--lease-acquire"); ap.add_argument("--lease-release"); ap.add_argument("--pixel", action="append", default=[])
    ap.add_argument("--region-changed", action="append", default=[]); ap.add_argument("--ocr", action="append", default=[])
    ap.add_argument("--color-fraction", action="append", default=[],
                    help="PHASE:SHOT@X,Y,W,H:RRGGBB:TOL@OP, e.g. after:home@0,120,384,600:232323:4@<=0.02 (OP is <= or >=)"); a = ap.parse_args()
    if a.driver == "phonedriver" and not a.serial:
        ap.error("--driver phonedriver needs --serial (e.g. android:192.168.1.2:5555)")
    d = Device(a.driver, a.serial)
    os.makedirs(a.out, exist_ok=True); res = dict(pkg=a.pkg, driver=a.driver, checks=[], installs=[]); installed = False; code = 0
    try:
        if a.lease_acquire and subprocess.run(a.lease_acquire, shell=True).returncode: print("REFUSED: lease not acquired"); sys.exit(2)
        pk = d.pm_packages(a.pkg)
        if re.search(r"package:%s\s*$" % re.escape(a.pkg), pk, re.M) and not a.keep_data:
            print("REFUSED: %s is already installed on the device; not replacing or uninstalling it" % a.pkg); sys.exit(2)
        res["device"] = d.getprop("ro.product.model") + " / Android " + d.getprop("ro.build.version.release")
        shots = {}
        phases = [("before", a.before), ("after", a.after)]
        for n, (phase, apk) in enumerate(phases):
            d.install(apk); installed = True; res["installs"].append(apk)
            shots.update(run_steps(d, phase, a.steps, a.out, a.pkg))
            if not a.keep_data or (n == len(phases) - 1 and not a.keep_installed):
                d.force_stop(a.pkg); d.uninstall(a.pkg); installed = False
        def chk(name, ok, detail): res["checks"].append(dict(check=name, ok=bool(ok), detail=detail)); print("%s %s %s" % ("PASS" if ok else "FAIL", name, detail))
        for spec in a.pixel:
            k, rest = spec.split(":", 1); k2, rest2 = rest.split(":", 1); k = k + ":" + k2; xy, col, tol = rest2.split(":")
            x, y = map(int, xy.split(",")); want = tuple(int(col[i:i + 2], 16) for i in (0, 2, 4)); got = px(read_png(open(shots[k] if k in shots else os.path.join(a.out, k.replace(":", "_") + ".png"), "rb").read()), x, y)
            chk("pixel " + spec, all(abs(g - w) <= int(tol) for g, w in zip(got, want)), "got %02X%02X%02X want %s" % (*got, col))
        for spec in a.region_changed:
            pair, box, minf = spec.split("@"); s1, s2 = pair.split(","); x, y, w, h = map(int, box.split(","))
            fr = region_changed(read_png(open(shots[s1], "rb").read()), read_png(open(shots[s2], "rb").read()), x, y, w, h)
            chk("region-changed " + spec, fr >= float(minf), "%.1f%% of sampled pixels differ" % (100 * fr))
        for spec in a.color_fraction:
            where_part, op = spec.rsplit("@", 1)
            key, rest = where_part.split("@", 1)
            shot, name = key.split(":", 1)
            k = shot + ":" + name
            box, rgb_s, tol_s = rest.rsplit(":", 2); x, y, w, h = map(int, box.split(","))
            want = tuple(int(rgb_s[i:i + 2], 16) for i in (0, 2, 4)); tol = int(tol_s)
            png = read_png(open(shots[k] if k in shots else os.path.join(a.out, k.replace(":", "_") + ".png"), "rb").read())
            n = c = 0
            for yy in range(y, min(y + h, png[1]), 2):
                for xx in range(x, min(x + w, png[0]), 2):
                    n += 1; p = px(png, xx, yy)
                    if all(abs(p[i] - want[i]) <= tol for i in range(3)): c += 1
            frac = c / max(n, 1)
            ok = frac <= float(op[2:]) if op.startswith("<=") else frac >= float(op[2:])
            chk("color-fraction " + spec, ok, "%.3f of pixels near %s (want %s)" % (frac, rgb_s, op))
        for spec in a.ocr:
            k, txt = spec.rsplit(":", 1)
            if not shutil.which("tesseract"): chk("ocr " + spec, False, "tesseract not installed (skip or install)"); continue
            o = subprocess.run(["tesseract", shots[k], "-", "--psm", "6"], capture_output=True, text=True).stdout
            chk("ocr " + spec, txt.lower() in o.lower(), "text %sfound" % ("" if txt.lower() in o.lower() else "NOT "))
        code = 0 if all(c["ok"] for c in res["checks"]) else 1
    finally:
        if installed and not a.keep_installed: d.uninstall(a.pkg)
        if a.lease_release: subprocess.run(a.lease_release, shell=True)
        res["shots"] = sorted(os.listdir(a.out)); json.dump(res, open(os.path.join(a.out, "proof.json"), "w"), indent=1)
    sys.exit(code)

if __name__ == "__main__": main()
