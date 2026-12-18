#!/usr/bin/env bash
# Offline test for proof.py with a fake adb. Run: bash tools/fast/test/proof.test.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); T=$(mktemp -d); pass=0; fail=0; export FAKE_DIR=$T PATH="$T/bin:$PATH"; mkdir -p "$T/bin"; ln -s "$here/fake-adb" "$T/bin/adb"
printf 'launch\nsleep 0\ntap 10 10\nshot main\n' > "$T/steps.txt"
ck() { if [[ $2 == "$3" ]]; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 (got $2, want $3)"; fi; }
P() { python3 "$here/../proof.py" --pkg com.demo.app --before stock_dbg.apk --after patched_dbg.apk --steps "$T/steps.txt" --out "$T/out" \
      --lease-release "echo released >> $T/lease" "$@" > "$T/log" 2>&1; echo $?; }
rm -f "$T/st.json" "$T/lease"
ck "pass: before dark, after red, region changed" "$(P --pixel after:main:5,5:C82828:3 --pixel before:main:5,5:141414:3 --region-changed 'before:main,after:main@0,0,40,40@0.9')" 0
ck "lease released after pass" "$(cat $T/lease 2>/dev/null)" released
ck "clone uninstalled after run" "$(python3 -c "import json;print(json.load(open('$T/st.json'))['installed'])")" None
rm -f "$T/st.json" "$T/lease"; ck "fail: wrong pixel -> 1" "$(P --pixel after:main:5,5:00FF00:3)" 1
ck "lease still released on check failure" "$(cat $T/lease 2>/dev/null)" released
ck "uninstalled after failure" "$(python3 -c "import json;print(json.load(open('$T/st.json'))['installed'])")" None
rm -f "$T/st.json" "$T/lease"; FAKE_PRE=1 ck "pre-installed pkg refused -> 2" "$(FAKE_PRE=1 P)" 2
ck "no uninstall issued on refusal" "$(python3 -c "import json;print(sum(1 for l in json.load(open('$T/st.json'))['log'] if l.startswith('uninstall')))")" "0"
ck "lease released on refusal" "$(cat $T/lease 2>/dev/null)" released
rm -f "$T/st.json" "$T/lease"; ck "install error -> nonzero + lease released" "$(FAKE_FAIL_INSTALL=1 P | tr -d '\n' ; test -f $T/lease && echo -n released)" "1released"
echo "pass=$pass fail=$fail"; [[ $fail -eq 0 ]]
