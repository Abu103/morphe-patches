#!/usr/bin/env bash
# mp-ci.sh - fork CI for an exact branch+SHA: dispatch (or reuse a run), wait, fetch artifact.
# Fork-only (refuses non-Abu103 repos). Needs: gh (authenticated), git. No jq (uses gh --jq).
#   mp-ci.sh [-b BRANCH] [-o OUTDIR] [-t TIMEOUT_SEC] [-p POLL_SEC] [-f]
# Exit: 0 green+artifact | 1 red (summary in OUT/ci-fail.txt) | 3 same SHA already red (use -f only for INFRA_FLAKE)
#       4 timeout (run left running) | 2 usage/precondition
# Windows/Git Bash: works as-is; run from the worktree root. Keep MSYS_NO_PATHCONV=1 if you pass /paths to gh.
set -euo pipefail
REPO=${MP_REPO:-Abu103/morphe-patches}; WF=${MP_WORKFLOW:-build_pull_request.yml}
branch=$(git rev-parse --abbrev-ref HEAD); out=ci-out; timeout=1800; poll=15; force=0
while getopts "b:o:t:p:f" o; do case $o in b) branch=$OPTARG;; o) out=$OPTARG;; t) timeout=$OPTARG;; p) poll=$OPTARG;; f) force=1;; *) exit 2;; esac; done
die() { echo "mp-ci: $*" >&2; exit "${2:-2}"; }
[[ $REPO == Abu103/* || -n ${MP_ALLOW_ANY_REPO:-} ]] || die "refusing: $REPO is not an Abu103 fork"
sha=$(git rev-parse "$branch"); mkdir -p "$out"
remote=$(git ls-remote --heads origin "$branch" | cut -f1)
[[ $remote == "$sha" ]] || die "branch not pushed at $sha (remote: ${remote:-none}). Run: git push origin $branch"
find_run() { gh run list -R "$REPO" -w "$WF" -b "$branch" -L 30 --json databaseId,headSha,createdAt \
  --jq "[.[]|select(.headSha==\"$sha\")]|sort_by(.createdAt)|reverse|.[0].databaseId // empty"; }
state() { gh run view "$1" -R "$REPO" --json status,conclusion,url --jq '[.status,.conclusion,.url]|@tsv'; }
fail_report() {
  gh run view "$1" -R "$REPO" --log-failed 2>/dev/null | grep -E "e: |error:|FAILED|Exception|BUILD FAILED|What went wrong|Could not|AssertionError" \
    | sed -E 's/^[^\t]*\t[^\t]*\t[0-9TZ:.-]+ //' | head -25 > "$out/ci-fail.txt" || true
  cat "$out/ci-fail.txt"
  if grep -qiE "Could not resolve|Connection (reset|timed out)|HTTP/1.1 5[0-9][0-9]|rate limit|No space left|runner.*lost" "$out/ci-fail.txt" \
     && ! grep -qE "e: |error:|AssertionError" "$out/ci-fail.txt"; then echo "INFRA_FLAKE: one rerun allowed: mp-ci.sh -f"; fi
}
id=$(find_run || true)
if [[ -n $id ]]; then
  IFS=$'\t' read -r st cc url < <(state "$id")
  if [[ $cc == failure && $force -eq 0 ]]; then echo "CI_RED sha=$sha run=$id url=$url (same SHA already failed; change code or -f for INFRA_FLAKE only)"; fail_report "$id"; exit 3; fi
  [[ $cc == failure ]] && id=""   # -f: dispatch fresh
fi
if [[ -z $id ]]; then
  before=$(find_run || true)
  gh workflow run "$WF" -R "$REPO" --ref "$branch" >/dev/null
  echo "dispatched $WF on $branch@${sha:0:9}"
  for _ in $(seq 1 30); do sleep 3; id=$(find_run || true); [[ -n $id && $id != "$before" ]] && break; id=""; done
  [[ -n $id ]] || die "dispatched but run not visible after 90s (check Actions tab)" 4
else echo "reusing run $id for ${sha:0:9}"; fi
t0=$(date +%s); last=""
while :; do
  IFS=$'\t' read -r st cc url < <(state "$id")
  [[ $st != "$last" ]] && { echo "[$(( $(date +%s) - t0 ))s] run $id $st ${cc:-}"; last=$st; }
  [[ $st == completed ]] && break
  (( $(date +%s) - t0 > timeout )) && { echo "CI_TIMEOUT run=$id url=$url"; exit 4; }
  sleep "$poll"
done
if [[ $cc == success ]]; then
  gh run download "$id" -R "$REPO" -D "$out/artifact" >/dev/null
  art=$(find "$out/artifact" -maxdepth 1 -type f -o -type d | head -5 | tr '\n' ' ' || true)
  printf '{"sha":"%s","branch":"%s","run":%s,"url":"%s","conclusion":"success","artifact_dir":"%s/artifact"}\n' "$sha" "$branch" "$id" "$url" "$out" > "$out/ci.json"
  echo "CI_OK sha=$sha run=$id url=$url artifacts=$art"; exit 0
fi
printf '{"sha":"%s","branch":"%s","run":%s,"url":"%s","conclusion":"%s"}\n' "$sha" "$branch" "$id" "$url" "$cc" > "$out/ci.json"
echo "CI_RED sha=$sha run=$id url=$url conclusion=$cc"; fail_report "$id"; exit 1
