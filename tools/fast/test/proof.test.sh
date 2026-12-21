#!/usr/bin/env bash
# Offline test for proof.py with a fake adb. Run: bash tools/fast/test/proof.test.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); command -v cygpath >/dev/null || cygpath() { echo "${@: -1}"; }; T=$(cygpath -m "$(mktemp -d)"); pass=0; fail=0; export FAKE_DIR=$T PATH="$(cygpath "$T/bin"):$PATH"; mkdir -p "$T/bin" "$T/shim"
# Fake adb as a copied python binary + sitecustomize shim: subprocess(["adb", ...]) needs a real
# executable (a shebang script or .bat is not enough on Windows); the shim runs fake-adb only when
# argv[0] starts with "adb", so the real proof.py process is unaffected. Works on Linux too.
PY=$(py -3 -c "import sys;print(sys.executable)" 2>/dev/null || python3 -c "import sys;print(sys.executable)"); cp "$PY" "$T/bin/adb.exe"; command -v py >/dev/null || ln -sf "$PY" "$T/bin/adb"; cp "$here/fake-adb" "$T/shim/fakebody.py"
printf 'import sys, os\nif os.path.basename(sys.executable).lower().startswith("adb"):\n    sys.argv.insert(0, sys.executable)\n    try:\n        exec(open(os.path.join(os.path.dirname(__file__), "fakebody.py")).read())\n    except SystemExit as e:\n        sys.stdout.buffer.flush(); os._exit(e.code if isinstance(e.code, int) else 0)\n    sys.stdout.buffer.flush(); os._exit(0)\n' > "$T/shim/sitecustomize.py"
export PYTHONPATH="$T/shim"
printf 'launch\nsleep 0\ntap 10 10\nshot main\n' > "$T/steps.txt"
ck() { if [[ $2 == "$3" ]]; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 (got $2, want $3)"; fi; }
P() { python3 "$here/../proof.py" --pkg com.demo.app --before stock_dbg.apk --after patched_dbg.apk --steps "$T/steps.txt" --out "$T/out" \
      --lease-release "echo released >> $T/lease" "$@" > "$T/log" 2>&1; echo $?; }
rm -f "$T/st.json" "$T/lease"
ck "pass: before dark, after red, region changed" "$(P --pixel after:main:5,5:C82828:3 --pixel before:main:5,5:141414:3 --region-changed 'before:main,after:main@0,0,40,40@0.9')" 0
ck "lease released after pass" "$(cat $T/lease 2>/dev/null | tr -d '\r\n ')" released
ck "clone uninstalled after run" "$(python3 -c "import json;print(json.load(open('$T/st.json'))['installed'])")" None
rm -f "$T/st.json" "$T/lease"; ck "fail: wrong pixel -> 1" "$(P --pixel after:main:5,5:00FF00:3)" 1
ck "lease still released on check failure" "$(cat $T/lease 2>/dev/null | tr -d '\r\n ')" released
ck "uninstalled after failure" "$(python3 -c "import json;print(json.load(open('$T/st.json'))['installed'])")" None
rm -f "$T/st.json" "$T/lease"; FAKE_PRE=1 ck "pre-installed pkg refused -> 2" "$(FAKE_PRE=1 P)" 2
ck "no uninstall issued on refusal" "$(python3 -c "import json;print(sum(1 for l in json.load(open('$T/st.json'))['log'] if l.startswith('uninstall')))")" "0"
ck "lease released on refusal" "$(cat $T/lease 2>/dev/null | tr -d '\r\n ')" released
rm -f "$T/st.json" "$T/lease"; ck "install error -> nonzero + lease released" "$(FAKE_FAIL_INSTALL=1 P | tr -d '\n' ; test -f $T/lease && echo -n released)" "1released"
echo "pass=$pass fail=$fail"; [[ $fail -eq 0 ]]
