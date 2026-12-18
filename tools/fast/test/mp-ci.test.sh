#!/usr/bin/env bash
# Offline test for mp-ci.sh using a fake gh. Run: bash tools/fast/test/mp-ci.test.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); T=$(cygpath -m "$(mktemp -d)"); pass=0; fail=0
git init -q --bare "$T/origin.git"; git init -q "$T/w"; cd "$T/w"; git config user.email t@t; git config user.name t
git remote add origin "$T/origin.git"; echo a > a; git add a; git commit -qm a; git branch -M fix-x; git push -q origin fix-x
export FAKE_DIR=$T/fake PATH="$here:$PATH" MP_ALLOW_ANY_REPO=1; mkdir -p "$FAKE_DIR"; ln -sf "$here/fake-gh" "$here/gh"
git rev-parse HEAD > "$FAKE_DIR/sha"
ck() { if [[ $2 == "$3" ]]; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 (got $2, want $3)"; fi; }
run() { bash "$here/../mp-ci.sh" -p 0 -t 20 "$@" >"$T/out" 2>&1; echo $?; }
rm -f "$FAKE_DIR/runs.json"; FAKE_SCENARIO=green; export FAKE_SCENARIO
ck "green exits 0" "$(run)" 0; grep -q "CI_OK" "$T/out"; ck "green prints CI_OK" $? 0; test -f ci-out/artifact/morphe-test.mpp; ck "artifact fetched" $? 0
ck "green rerun reuses, no 2nd dispatch" "$(run)" 0; ck "runs count stays 1" "$(python3 -c "import json;print(len(json.load(open('$FAKE_DIR/runs.json'))))")" 1
rm -f "$FAKE_DIR/runs.json"; FAKE_SCENARIO=red; ck "red exits 1" "$(run)" 1; grep -q "Unresolved reference" ci-out/ci-fail.txt; ck "red shows compile error" $? 0
ck "same-SHA red blocks redispatch (3)" "$(run)" 3; ck "still one run" "$(python3 -c "import json;print(len(json.load(open('$FAKE_DIR/runs.json'))))")" 1
rm -f "$FAKE_DIR/runs.json"; FAKE_SCENARIO=flake; run >/dev/null; grep -q INFRA_FLAKE "$T/out"; ck "infra flake hint printed" $? 0
echo x >> a; git commit -qam b; git rev-parse HEAD > "$FAKE_DIR/sha"; ck "unpushed branch rejected (2)" "$(run)" 2
rm -f "$here/gh"; echo "pass=$pass fail=$fail"; [[ $fail -eq 0 ]]
