#!/usr/bin/env python3
"""stale.py - stale-check for an upstream issue BEFORE any work. Read-only GitHub calls, stdlib only.
  stale.py ISSUE_NUMBER [--repo MorpheApp/morphe-patches] [--words "extra search words"] [--out stale.json]
Checks: issue state/stateReason, maintainer comments, same-title-words issues+PRs (open AND closed), author history,
PRs/commits referencing the issue, our fork branches for the number. Prints a verdict and writes JSON (feeds pr-package.py).
+  stale.py ISSUE_NUMBER --merged   (rerun before device proof: git-only check of upstream dev) Prints a verdict and writes JSON (feeds pr-package.py).
Exit: 0 GO | 10 STOP (park now) | 11 REVIEW (a human must read the listed items) | 2 error.
Auth: $GH_TOKEN/$GITHUB_TOKEN or `gh auth token` if present; works unauthenticated for a few calls (60/h, search 10/min)."""
import sys, os, re, json, subprocess, urllib.request, urllib.parse, argparse

STOP_WORDS = set("the a an and or of to in on for with is are was when not does doesnt cant cannot after before from "
                 "this that it its app bug issue please fix add feature request patch morphe still again".split())
NEG = re.compile(r"won'?t ?fix|not planned|by design|duplicate of|wontfix|out of scope|can'?t (?:be )?(?:fix|patch)|no plans", re.I)

def token():
    t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if t: return t
    try: return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception: return None

def api(path, params=None):
    url = "https://api.github.com" + path + (("?" + urllib.parse.urlencode(params)) if params else "")
    h = {"Accept": "application/vnd.github+json", "User-Agent": "mp-stale"}
    t = token()
    if t: h["Authorization"] = "Bearer " + t
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit("stale: GitHub API %s for %s (set GH_TOKEN if rate limited)" % (e.code, path))

def git(*args):
    r = subprocess.run(["git"] + list(args), capture_output=True, text=True, timeout=120)
    if r.returncode: raise RuntimeError("git %s: %s" % (args[0], r.stderr.strip()[:160]))
    return r.stdout

def upstream_url():
    """origin with the fork owner swapped for MorpheApp, so patches and manager both work"""
    return re.sub(r"([:/])Abu103/", r"MorpheApp/", git("remote", "get-url", "origin").strip())

def merged_upstream(issue, upstream=None, base="dev"):
    """upstream commits mentioning #issue that HEAD does not have. Plain git, no API quota."""
    git("fetch", "-q", upstream or upstream_url(), base)
    out = git("log", "--format=%h %cs %s", "-E", "--grep", "#%d([^0-9]|$)" % issue, "HEAD..FETCH_HEAD")
    return out.splitlines()

def words(title, extra):
    ws = [w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in STOP_WORDS and len(w) > 2]
    seen = []; [seen.append(w) for w in ws if w not in seen]
    return (extra.split() if extra else seen[:5])

def line(i):
    kind = "PR" if i.get("pull_request") else "issue"
    st = i["state"] + ("/merged" if (i.get("pull_request") or {}).get("merged_at") else "") + \
         ("/" + i["state_reason"] if i.get("state_reason") else "")
    return "#%d %s %s by %s: %s" % (i["number"], kind, st, i["user"]["login"], i["title"][:80])

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("issue", type=int); ap.add_argument("--repo", default="MorpheApp/morphe-patches")
    ap.add_argument("--words"); ap.add_argument("--out", default="stale.json")
    ap.add_argument("--merged", action="store_true", help="only check upstream dev for commits naming the issue")
    ap.add_argument("--upstream"); a = ap.parse_args()

    if a.merged:
        try: hits = merged_upstream(a.issue, a.upstream)
        except RuntimeError as e: print("stale: %s" % e); sys.exit(2)
        print("STOP  upstream already mentions #%d" % a.issue if hits else "GO  no new upstream commit mentions #%d" % a.issue)
        for h in hits[:8]: print("  STOP   " + h)
        sys.exit(10 if hits else 0)
    R = a.repo; N = a.issue
    iss = api("/repos/%s/issues/%d" % (R, N))
    stops, review, info = [], [], {}
    me = "%s #%d %s%s by %s: %s" % ("PR" if iss.get("pull_request") else "issue", N, iss["state"],
                                    ("/" + iss["state_reason"]) if iss.get("state_reason") else "", iss["user"]["login"], iss["title"])
    if iss["state"] == "closed" and iss.get("state_reason") == "not_planned": stops.append("this issue is closed NOT_PLANNED")
    elif iss["state"] == "closed": review.append("issue is closed (%s): confirm it is not already fixed" % (iss.get("state_reason") or "completed"))
    cm = api("/repos/%s/issues/%d/comments" % (R, N), {"per_page": 100})
    maint = [c for c in cm if c["author_association"] in ("OWNER", "MEMBER", "COLLABORATOR")]
    info["maintainer_comments"] = [{"by": c["user"]["login"], "text": c["body"][:300]} for c in maint[-4:]]
    for c in maint:
        if NEG.search(c["body"]): stops.append("maintainer %s said: %r" % (c["user"]["login"], c["body"][:140].replace("\n", " ")))
    ws = words(iss["title"], a.words); info["title_words"] = ws
    q = "repo:%s %s in:title" % (R, " ".join(ws))
    same = [i for i in api("/search/issues", {"q": q, "per_page": 20})["items"] if i["number"] != N]
    info["same_title_words"] = [line(i) for i in same]
    for i in same:
        if i["state"] == "closed" and i.get("state_reason") == "not_planned" and not i.get("pull_request"):
            stops.append("similar issue closed NOT_PLANNED: " + line(i))
        elif i.get("pull_request") and (i["state"] == "open" or (i["pull_request"] or {}).get("merged_at")):
            review.append("similar PR may already cover it: " + line(i))
        elif i["state"] == "open": review.append("possible duplicate open: " + line(i))
    au = api("/search/issues", {"q": "repo:%s author:%s" % (R, iss["user"]["login"]), "per_page": 20})["items"]
    info["author_history"] = [line(i) for i in au if i["number"] != N]
    for i in au:
        if i["number"] != N and i["state"] == "closed" and i.get("state_reason") == "not_planned" and set(w for w in ws) & set(re.findall(r"[a-z0-9]+", i["title"].lower())) >= set(ws[:2]):
            stops.append("same author, similar topic closed NOT_PLANNED: " + line(i))
    refs = [i for i in api("/search/issues", {"q": "repo:%s is:pr %d in:title,body" % (R, N), "per_page": 20})["items"] if i["number"] != N]
    info["referencing_prs"] = [line(i) for i in refs]
    for i in refs:
        if (i.get("pull_request") or {}).get("merged_at"): review.append("merged PR references it: " + line(i))
        elif i["state"] == "open": review.append("open PR references it: " + line(i))
    try:
        br = subprocess.run(["git", "ls-remote", "--heads", "origin", "*%d*" % N], capture_output=True, text=True, timeout=30).stdout
        info["our_fork_branches"] = [l.split("refs/heads/")[1] for l in br.splitlines()]
        if info["our_fork_branches"]: review.append("our fork already has branch(es): " + ", ".join(info["our_fork_branches"]))
    except Exception: info["our_fork_branches"] = None
    verdict = "STOP" if stops else ("REVIEW" if review else "GO")
    out = dict(issue=N, repo=R, subject=me, verdict=verdict, stops=stops, review=review, **info)
    json.dump(out, open(a.out, "w"), indent=1)
    print("%s  %s\nwords: %s | same-title hits: %d | author history: %d | referencing PRs: %d" % (
        verdict, me, " ".join(ws), len(same), len([i for i in au if i["number"] != N]), len(refs)))
    for s in stops: print("  STOP   " + s)
    for s in review[:8]: print("  REVIEW " + s)
    for c in info["maintainer_comments"][-2:]: print("  maint  %s: %s" % (c["by"], c["text"][:140].replace("\n", " ")))
    sys.exit({"GO": 0, "STOP": 10, "REVIEW": 11}[verdict])

if __name__ == "__main__": main()
