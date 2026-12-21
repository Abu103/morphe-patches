#!/usr/bin/env python3
"""pr-package.py - assemble the ready-to-post package for the user. Local only, never posts anything.
  pr-package.py --issue N [--visible] [--ack-review] [--before "text"] [--after "text"] [--stale stale.json] [--ci ci-out/ci.json] [--proof proof/proof.json] [--out pkg]
Reads: git HEAD (subject = PR title, body = PR description, written by the user's agent in the user's voice),
stale.json (stale.py), ci.json (mp-ci.sh), proof.json (proof.py). Writes OUT/PR.md, OUT/COMMENT.md (issue reply), OUT/ready.json.
READY only when: stale verdict is GO (or REVIEW with --ack-review), CI is green for exactly HEAD, no AI-disclosure text,
and, for --visible fixes, on-device proof passed. Otherwise prints the single first blocker and exits 1."""
import sys, os, re, json, subprocess, argparse
from stale import merged_upstream

AI = re.compile(r"\b(claude|chatgpt|gpt-?\d|openai|anthropic|copilot|gemini|llm|ai[- ](?:generated|assisted)|generated (?:by|with)|as an ai|co-authored-by)\b", re.I)
def sh(*c): return subprocess.run(c, capture_output=True, text=True).stdout.strip()
def load(p):
    try: return json.load(open(p))
    except Exception: return None

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--issue", type=int, required=True); ap.add_argument("--visible", action="store_true")
    ap.add_argument("--ack-review", action="store_true"); ap.add_argument("--before"); ap.add_argument("--after")
    ap.add_argument("--stale", default="stale.json"); ap.add_argument("--ci", default="ci-out/ci.json"); ap.add_argument("--proof", default="proof/proof.json")
    ap.add_argument("--upstream", help="upstream git URL (default: origin with Abu103 -> MorpheApp)")
    ap.add_argument("--ack-upstream", action="store_true", help="the upstream commit naming the issue is not a fix for it")
    ap.add_argument("--out", default="pkg"); a = ap.parse_args()
    sha = sh("git", "rev-parse", "HEAD"); branch = sh("git", "rev-parse", "--abbrev-ref", "HEAD"); subj = sh("git", "log", "-1", "--format=%s"); body = sh("git", "log", "-1", "--format=%b")
    stale, ci, proof = load(a.stale), load(a.ci), load(a.proof); blockers = []
    if not stale: blockers.append("stale.json missing: run stale.py %d first" % a.issue)
    elif stale["verdict"] == "STOP": blockers.append("stale-check says STOP: " + "; ".join(stale["stops"])[:200])
    elif stale["verdict"] == "REVIEW" and not a.ack_review: blockers.append("stale-check REVIEW items need a human look, then rerun with --ack-review: " + "; ".join(stale["review"])[:200])

    if not a.ack_upstream:
        try:
            hits = merged_upstream(a.issue, a.upstream)
            if hits: blockers.append("upstream dev already mentions #%d: %s" % (a.issue, hits[0]))
        except RuntimeError as e: blockers.append("upstream check failed: %s" % e)
    if not ci: blockers.append("ci.json missing: run mp-ci.sh")
    elif ci.get("sha") != sha: blockers.append("CI ran %s but HEAD is %s: rerun mp-ci.sh" % ((ci.get("sha") or "?")[:9], sha[:9]))
    elif ci.get("conclusion") != "success": blockers.append("CI is %s: %s" % (ci.get("conclusion"), ci.get("url")))
    if AI.search(subj + "\n" + body + "\n" + (a.before or "") + (a.after or "")): blockers.append("AI-disclosure text found in commit message or measurements; remove it")
    if a.visible:
        if not proof: blockers.append("visible fix but no proof.json: run proof.py")
        elif not all(c["ok"] for c in proof["checks"]) or not proof["checks"]: blockers.append("on-device proof has failing or no checks")
    ready = not blockers; os.makedirs(a.out, exist_ok=True)
    m = ["Fixes #%d" % a.issue, "", body or "(write the description in the commit body)", ""]
    m += ["### Testing", "- Build: %s (commit %s)" % ((ci or {}).get("url", "n/a"), sha[:9])]
    if proof: m += ["- Device: %s, clone installed and removed afterwards" % proof.get("device", "?")] + ["- %s: %s" % ("pass" if c["ok"] else "FAIL", c["check"]) for c in proof["checks"]]
    if a.before or a.after: m += ["", "| Before | After |", "|---|---|", "| %s | %s |" % (a.before or "-", a.after or "-")]
    if proof and proof.get("shots"): m += ["", "Screenshots (attach manually): " + ", ".join(s for s in proof["shots"] if s.endswith(".png"))]
    open(os.path.join(a.out, "PR.md"), "w").write("# " + subj + "\n\n" + "\n".join(m) + "\n")
    open(os.path.join(a.out, "COMMENT.md"), "w").write("Fix is up in a PR on my side for #%d (%s). Build is green: %s\n" % (a.issue, branch, (ci or {}).get("url", "n/a")))
    json.dump(dict(ready=ready, blockers=blockers, issue=a.issue, branch=branch, sha=sha, title=subj, ci=ci, stale_verdict=(stale or {}).get("verdict")), open(os.path.join(a.out, "ready.json"), "w"), indent=1)
    print("READY: paste %s/PR.md as the PR (branch %s @ %s) and %s/COMMENT.md on the issue. Attach screenshots manually." % (a.out, branch, sha[:9], a.out) if ready else "NOT READY: " + blockers[0])
    sys.exit(0 if ready else 1)

if __name__ == "__main__": main()
