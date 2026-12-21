#!/usr/bin/env bash
# Offline test for pr-package.py. Run: bash tools/fast/test/pr-package.test.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd); T=$(mktemp -d); cd "$T"; git init -q; git config user.email t@t; git config user.name t
printf 'x' > f; git add f; git commit -qm "fix(reddit): keep card text readable in midnight theme" -m "The card used a hard-coded dark text color, so it vanished on the midnight background."
sha=$(git rev-parse HEAD); pass=0; fail=0
U=$(mktemp -d); git clone -q --bare . "$U/up.git"; git -C "$U/up.git" branch dev HEAD
ck() { if [[ $2 == "$3" ]]; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 (got $2, want $3)"; fi; }
P() { python3 "$here/../pr-package.py" --issue 6451 --upstream "$U/up.git" "$@" > out.txt 2>&1; echo $?; }
echo '{"verdict":"GO","stops":[],"review":[]}' > stale.json; mkdir -p ci-out proof
echo "{\"sha\":\"$sha\",\"conclusion\":\"success\",\"url\":\"https://github.com/Abu103/morphe-patches/actions/runs/1\"}" > ci-out/ci.json
echo '{"device":"SM-A035F / Android 13","checks":[{"check":"pixel after","ok":true,"detail":""}],"shots":["after_main.png"]}' > proof/proof.json
ck "all green + visible -> READY(0)" "$(P --visible --before 'text invisible' --after 'text readable')" 0; grep -q "Fixes #6451" pkg/PR.md; ck "PR.md has Fixes line" $? 0
echo '{"verdict":"STOP","stops":["closed NOT_PLANNED"],"review":[]}' > stale.json; ck "stale STOP blocks" "$(P)" 1
echo '{"verdict":"REVIEW","stops":[],"review":["open PR references it"]}' > stale.json; ck "REVIEW blocks without ack" "$(P)" 1; ck "REVIEW ok with --ack-review" "$(P --ack-review)" 0
echo '{"verdict":"GO","stops":[],"review":[]}' > stale.json
echo "{\"sha\":\"deadbeef\",\"conclusion\":\"success\",\"url\":\"u\"}" > ci-out/ci.json; ck "CI for other SHA blocks" "$(P)" 1
echo "{\"sha\":\"$sha\",\"conclusion\":\"failure\",\"url\":\"u\"}" > ci-out/ci.json; ck "red CI blocks" "$(P)" 1
echo "{\"sha\":\"$sha\",\"conclusion\":\"success\",\"url\":\"u\"}" > ci-out/ci.json
echo '{"device":"d","checks":[{"check":"c","ok":false,"detail":""}],"shots":[]}' > proof/proof.json; ck "failed proof blocks visible fix" "$(P --visible)" 1; ck "failed proof ignored for non-visible" "$(P)" 0
git clone -q "$U/up.git" "$U/w"; git -C "$U/w" checkout -q dev; git -C "$U/w" -c user.email=u@u -c user.name=u commit -q --allow-empty -m "fix: cards (#6451) (#6632)"; git -C "$U/w" push -q origin dev
ck "merged upstream blocks" "$(P)" 1; grep -q "already mentions #6451" out.txt; ck "blocker names the issue" $? 0; ck "--ack-upstream overrides" "$(P --ack-upstream)" 0
git commit -q --amend -m "fix: thing" -m "Written with Claude"; ck "AI disclosure blocks" "$(P)" 1
echo "pass=$pass fail=$fail"; [[ $fail -eq 0 ]]
