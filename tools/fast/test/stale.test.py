#!/usr/bin/env python3
"""Offline decision-logic test for stale.py (mocked GitHub API). Run: python3 tools/fast/test/stale.test.py"""
import sys, os, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import stale

def iss(n, title, state="open", reason=None, user="alice", pr=False, merged=False):
    d = dict(number=n, title=title, state=state, state_reason=reason, user={"login": user}, author_association="NONE")
    if pr: d["pull_request"] = {"merged_at": "2026-01-01" if merged else None}
    return d

def run(issue, comments, same, author, refs, name):
    def fake(path, params=None):
        if path.endswith("/comments"): return comments
        if path.startswith("/search"):
            q = params["q"]
            return {"items": same if "in:title" in q and "author:" not in q and "is:pr" not in q else author if "author:" in q else refs}
        return issue
    stale.api = fake; os.chdir(tempfile.mkdtemp()); sys.argv = ["stale", "100"]
    try: stale.main()
    except SystemExit as e: code = e.code
    v = json.load(open("stale.json"))
    return code, v

bad = 0
def ck(name, got, want):
    global bad
    ok = got == want; bad += not ok; print(("ok   " if ok else "FAIL ") + name + ("" if ok else " got=%r want=%r" % (got, want)))

M = lambda body: [dict(body=body, author_association="MEMBER", user={"login": "maint"})]
c, v = run(iss(100, "Reddit midnight cards are unreadable"), [], [], [], [], "go"); ck("clean issue -> GO(0)", c, 0)
c, v = run(iss(100, "Dark mode flicker on feed", "closed", "not_planned"), [], [], [], [], "np"); ck("issue closed NOT_PLANNED -> STOP(10)", c, 10)
c, v = run(iss(100, "Hide shorts shelf on home"), [], [iss(7, "Hide shorts shelf on home page", "closed", "not_planned")], [], [], "sim")
ck("similar title closed NOT_PLANNED -> STOP", c, 10)
c, v = run(iss(100, "Hide shorts shelf on home"), M("This is by design, won't fix."), [], [], [], "maint"); ck("maintainer 'by design' -> STOP", c, 10)
c, v = run(iss(100, "Hide shorts shelf on home"), [], [iss(8, "Hide shorts shelf", "open", pr=True)], [], [], "pr"); ck("open similar PR -> REVIEW(11)", c, 11)
c, v = run(iss(100, "Hide shorts shelf on home"), [], [], [], [iss(9, "fix: shelf (#100)", "closed", pr=True, merged=True)], "merged"); ck("merged PR references -> REVIEW", c, 11)
c, v = run(iss(100, "Hide shorts shelf on home"), [], [iss(10, "Hide shorts shelf", "closed", "completed")], [], [], "done"); ck("similar closed completed alone -> GO", c, 0)
c, v = run(iss(100, "Seekbar color wrong after update", user="bob"), [], [], [iss(11, "Seekbar color wrong", "closed", "not_planned", user="bob")], [], "author")
ck("same author, similar topic NOT_PLANNED -> STOP", c, 10)
print("bad=%d" % bad); sys.exit(1 if bad else 0)
