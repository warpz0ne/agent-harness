#!/usr/bin/env python3
"""merge-gate: decide whether a pull request may merge, from the required checks of its branch (stdlib + `gh`).

  python3 merge_gate.py check --pr N [--repo OWNER/NAME]
  python3 merge_gate.py wait  --pr N [--repo OWNER/NAME] [--timeout SECONDS] [--interval SECONDS]

It reads the required status checks from the base branch's rulesets (and classic branch protection, where the
token can read it), then looks up each one on the pull request's exact head commit. It is ready only when every
required check has a SUCCESS conclusion there: a check that has not reported yet counts as pending, never as
passed. That matters because a gate job such as `ci-ok` reports only near the end of a run, so a script that
looks only at the checks already reported merges too early.

It never merges. On `ready` it prints the head sha; merge with `gh pr merge N --squash --match-head-commit SHA`,
never with `--admin`. Exit codes: 0 ready, 1 a required check failed or the pull request cannot merge, 2 usage or
API error, 3 still pending (`check`) or timed out (`wait`). It fails closed: no required checks found is exit 1.
"""
import argparse, json, subprocess, sys, time

REPO_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_./")


class GateError(Exception):
    pass


def gh_api(path, paginate=False, jq=None):
    """Call `gh api` and return its stdout. Raises GateError with the HTTP status line on failure."""
    cmd = ["gh", "api", "-H", "Accept: application/vnd.github+json"]
    if paginate:
        cmd.append("--paginate")
    if jq:
        cmd += ["--jq", jq]
    cmd.append(path)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise GateError("gh api %s failed: %s" % (path, (r.stderr.strip().splitlines() or ["no output"])[-1]))
    return r.stdout


def required_checks(rules, protection=None):
    """The required check names, from the branch rules list and the classic protection object (either may be
    None or empty). Sorted and de-duplicated."""
    names = set()
    for rule in rules or []:
        if rule.get("type") == "required_status_checks":
            for c in (rule.get("parameters") or {}).get("required_status_checks") or []:
                if c.get("context"):
                    names.add(c["context"])
    if protection:
        names.update(x for x in protection.get("contexts") or [] if x)
        names.update(c["context"] for c in protection.get("checks") or [] if c.get("context"))
    return sorted(names)


def check_state(name, runs, statuses):
    """`success`, `pending` or `failed` for one required check on the head commit. The newest check run of that
    name wins (a re-run of a failed job adds a newer one); a commit status of that context is used otherwise."""
    mine = [r for r in runs if r.get("name") == name]
    if mine:
        latest = max(mine, key=lambda r: r.get("id") or 0)
        if latest.get("status") != "completed":
            return "pending"
        return "success" if latest.get("conclusion") == "success" else "failed"
    st = [s for s in statuses if s.get("context") == name]
    if st:
        state = st[0].get("state")
        return "success" if state == "success" else "pending" if state == "pending" else "failed"
    return "pending"


def decide(pr, required, runs, statuses):
    """Return (verdict, lines). verdict is `ready`, `pending` or `blocked`."""
    lines = []
    if pr.get("state") != "open" or pr.get("merged"):
        return "blocked", ["pull request is not open"]
    if pr.get("draft"):
        return "blocked", ["pull request is a draft"]
    if pr.get("mergeable") is False:
        return "blocked", ["pull request has merge conflicts"]
    if not required:
        return "blocked", ["no required checks found for the base branch; refusing to merge on nothing"]
    states = {}
    for name in required:
        states[name] = check_state(name, runs, statuses)
        lines.append("%-8s %s" % (states[name], name))
    if any(s == "failed" for s in states.values()):
        return "blocked", lines
    if any(s == "pending" for s in states.values()):
        return "pending", lines
    return "ready", lines


def gather(repo, number, api=gh_api):
    """Fetch the pull request, its base branch's required checks, and the check runs and statuses on its head."""
    pr = json.loads(api("repos/%s/pulls/%d" % (repo, number)))
    base, sha = pr["base"]["ref"], pr["head"]["sha"]
    rules = []
    for line in api("repos/%s/rules/branches/%s" % (repo, base), paginate=True, jq=".[]").splitlines():
        if line.strip():
            rules.append(json.loads(line))
    try:
        protection = json.loads(api("repos/%s/branches/%s/protection/required_status_checks" % (repo, base)))
    except GateError:
        protection = None    # not protected, or the token cannot read classic protection; rulesets still count
    runs = [json.loads(x) for x in api("repos/%s/commits/%s/check-runs?per_page=100" % (repo, sha), paginate=True,
                                         jq=".check_runs[] | {id, name, status, conclusion}").splitlines() if x.strip()]
    statuses = json.loads(api("repos/%s/commits/%s/status" % (repo, sha))).get("statuses") or []
    return pr, required_checks(rules, protection), runs, statuses


def current_repo():
    """OWNER/NAME of the repository in the current directory, from `gh repo view`."""
    r = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise GateError("cannot tell the repository; pass --repo OWNER/NAME")
    return r.stdout.strip()


def evaluate(repo, number, api=gh_api, out=print):
    """Print one line per required check and a final `VERDICT #N head=SHA` line; return the verdict."""
    pr, required, runs, statuses = gather(repo, number, api)
    verdict, lines = decide(pr, required, runs, statuses)
    for line in lines:
        out(line)
    out("%s %s head=%s" % (verdict, "#%d" % number, pr["head"]["sha"]))
    return verdict


def main(argv=None, api=gh_api, sleep=time.sleep, clock=time.monotonic):
    """Command-line entry point for `check` and `wait`; returns the exit code listed in the module docstring."""
    ap = argparse.ArgumentParser(prog="merge_gate", description="Is every required check SUCCESS on the head?")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "wait"):
        p = sub.add_parser(name)
        p.add_argument("--pr", type=int, required=True)
        p.add_argument("--repo", default="")
        if name == "wait":
            p.add_argument("--timeout", type=int, default=3600)
            p.add_argument("--interval", type=int, default=30)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        repo = a.repo or current_repo()
        if not set(repo) <= REPO_CHARS or repo.count("/") != 1:
            raise GateError("--repo must look like OWNER/NAME")
        deadline = clock() + (a.timeout if a.cmd == "wait" else 0)
        while True:
            verdict = evaluate(repo, a.pr, api)
            if verdict == "ready":
                return 0
            if verdict == "blocked":
                return 1
            if a.cmd == "check" or clock() + a.interval > deadline:
                return 3
            sleep(max(a.interval, 5))
    except (GateError, ValueError, KeyError) as e:
        print("merge_gate: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
