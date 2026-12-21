# tools/fast - issue to ready-to-post in under 60 min

Needs: python 3.9+, git, gh (authed to the fork), adb, openssl (Git Bash ships it), JDK 21 + `apksigner` only for device clones.
Fork-only: mp-ci.sh refuses any repo that is not `Abu103/*`; nothing here posts upstream. Run from the worktree root. `bash tools/fast/run-tests.sh` runs all offline tests (no network/device).

| Phase | Budget | Command | Output |
|---|---|---|---|
| 0 stale-check | 5 | `python tools/fast/stale.py N` | stale.json, verdict GO / REVIEW / STOP |
| 1 stock APK | 5 (parallel with 0) | `python tools/fast/apk.py verify stock.apk --package P --cert SHA256` then `export MRE_APK=stock.apk; python tools/fast/mre.py index` | VERIFIED line, cache |
| 2 locate | 10 | `mre.py str "text"` / `cls` / `meth` / `refs` / `dis` | bounded lines, never a jadx tree |
| 3 patch + fingerprint | 15 | edit, then `mre.py fp patches/src/main/kotlin/<patch dir> -k Name` | OK / AMBIG / NONE with the failing filter |
| 4 CI | 8 wall, 0 attended | commit, `git push origin BR`, `bash tools/fast/mp-ci.sh` | CI_OK + artifact, or CI_RED + 25 error lines |
| 4b recheck | 0 | `python tools/fast/stale.py N --merged` before any device work | GO, or STOP with the upstream commit |
| 5 device (visible fixes only) | 10, parallel with 4 | `apk.py debuggable in.apk out.apk && apk.py sign out.apk clone.apk`, then `proof.py ...` | proof/*.png, proof.json |
| 6 package | 2 | `python tools/fast/pr-package.py --issue N [--visible]` | pkg/PR.md, COMMENT.md, ready.json |

## Park rules (one message naming the single missing input, then stop)
- Minute 5: stale-check STOP (closed NOT_PLANNED, maintainer "by design"/"won't fix"). Do not start.
- Minute 15: no string/class/method for the reported behavior in the stock APK index. Park: "need <exact UI text or repro>".
- Minute 30: fingerprint NONE after two attempts with the closest-candidate output. Park with the closest method.
- CI red twice on different SHAs with the same error class: park with ci-fail.txt. Same SHA red: mp-ci.sh exits 3; change code, never retry. `-f` is for INFRA_FLAKE only, once.
- Device lease not granted in 2 min: ship without device proof only if the fix is not visible, otherwise park.

## Operating model
One lead per issue, at most two workers, only for independent legs: (A) RE + patch, (B) APK verify + device lane prep. CI wait and device proof run in parallel after the first push. No worker spawns workers.
Handoff = `.work/<issue>/README.md`, 10 lines max: issue/verdict, stock apk path+sha, branch@sha, last mre/ci result line, next single action, parked-on.
Worker brief: goal in one sentence, inputs (paths), allowed commands, stop rule, return format `RESULT: ok|park <missing input>` + at most 15 lines of evidence. Route judgement (stale-check, scope) to the strongest model; RE and patching to a mid model with the tools above; scripted legs need no model.

## Anti-bloat
Delete: full-mode jadx/smali trees, per-issue rule files, retry-with-narration loops, manual `gh run list` polling, apktool for the manifest. Merge: read-pack + EpDump refs into `mre.py`. Stop: re-downloading stock APKs per issue (index is cached by sha256).

## Not modelled / verified only offline
`mre.py fp` handles `$$"raw"` strings, `{ lambda }` values (definingClass/returnType/parameters), getter
properties (`val X get() = EXPR`), lateinit/local-val value chains across files, `classFingerprint = X`
computed from the referenced fingerprint's own match, plus `definingClass = "this"`. Still skipped:
`custom{}`, `resourceLiteral`, `anyInstruction` (PARTIAL), and exotic locations (flagged `approx`).
NONE/AMBIG are not proof a patch is broken: `NewBlurEffectFingerprint` is NONE because it targets the
extension class the patch itself adds, which is not in the stock APK. `apk.py sign`, `proof.py` against
a real phone, and live GitHub were not run (no device, no gh auth).
