#!/usr/bin/env python3
"""runstatus: one small status file per PR, so "where is #NNN?" has a plain-words answer.

  runstatus.py emit REPO PR STAGE [--head SHA40] [--card ID] [--verdict ROLE=REF]... [--ledger-line N]
                                  [--stop-code N] [--merge-sha SHA40] [--note TEXT] [--strict]
  runstatus.py [show] REPO PR [--json]     read-only, plain words (exit 1 if there is no status file)
  runstatus.py --open                      read-only, runs not yet merged/deployed (stopped ones included)

STAGE: built reviewed tested carded ledgered merged deployed stopped. Files: <root>/<owner>/<name>/<pr>.json (state) and
<pr>.events.jsonl (append-only); modes 600/700. emit is fail-open: it exits 0 and
prints one `runstatus: status not written (reason)` line on any problem (--strict: exit 2 invalid, 1 I/O). Every value is
checked against a strict pattern and a token filter before it is written, so no secret or free text can land in a file. Read-only commands
never create anything.

Settings (each: environment variable, else the key in the harness config file, else the default):
  RUNSTATUS_DIR      runs_dir   status root                     default ~/.harness/runs
  RUNSTATUS_LEDGER   ledger     approvals ledger (read only)    default ~/.harness/approvals/ledger.jsonl
  HARNESS_TZ         tz         IANA zone for times             default UTC
  HARNESS_TZ_LABEL   tz_label   zone label printed after times  default the zone's own abbreviation
Harness config file: $HARNESS_CONFIG, else ~/.harness/config.json if it exists; a JSON object (other keys ignored).
"""
import argparse, datetime as dt, fcntl, json, os, re, sys, tempfile

STAGES = "built reviewed tested carded ledgered merged deployed stopped".split()
REPO_RE, SHA_RE = re.compile(r"[A-Za-z0-9-]+/(?!\.\.?$)[A-Za-z0-9_.-]+"), re.compile(r"[0-9a-f]{40}")
CARD_RE, ROLE_RE, REF_RE = re.compile(r"[A-Za-z0-9-]{1,40}"), re.compile(r"[a-z-]{1,20}"), re.compile(r"[A-Za-z0-9._/:@+=-]{1,300}")
RUN_RE, BAD = re.compile(r"[A-Za-z0-9_+/=-]{32,}"), ("ghp_", "github_pat_", "sk-", "begin", "token", "secret", "password", "key=")
WHY = {2: "usage error", 3: "the PR head moved", 4: "the recorder refused the review", 5: "the recorder refused the approval card",
       6: "the reviewer evidence was refused", 7: "the tester evidence was refused", 8: "the verdict files were not written",
       9: "setup/drift stop", 10: "GitHub refused the merge (card left unused)"}
VERBS = {"reviewer": "APPROVE", "tester": "PASS"}

class V(Exception): pass  # validation problem; the message never contains the refused value
class P(argparse.ArgumentParser):
    def error(self, m): raise V("bad arguments")

LABEL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+-]{0,9}")
_CFG = None
def config():
    """The harness config file as a dict ({} when absent). A malformed file is ignored with one stderr line."""
    global _CFG
    if _CFG is None:
        path = os.environ.get("HARNESS_CONFIG") or os.path.expanduser("~/.harness/config.json")
        try:
            with open(path) as f: _CFG = json.load(f)
            if not isinstance(_CFG, dict): raise ValueError
        except FileNotFoundError: _CFG = {}
        except (OSError, ValueError):
            _CFG = {}; print("runstatus: harness config ignored (not a readable JSON object)", file=sys.stderr)
    return _CFG
def setting(env, key, default):
    v = os.environ.get(env)
    if v: return v
    v = config().get(key)
    return v if isinstance(v, str) and v else default
def root(): return os.path.expanduser(setting("RUNSTATUS_DIR", "runs_dir", "~/.harness/runs"))
def ledger_path(): return os.path.expanduser(setting("RUNSTATUS_LEDGER", "ledger", "~/.harness/approvals/ledger.jsonl"))
def now():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo(setting("HARNESS_TZ", "tz", "UTC"))).isoformat(timespec="seconds")
    except Exception: return dt.datetime.now().astimezone().isoformat(timespec="seconds")
def tz_label(d):
    lab = setting("HARNESS_TZ_LABEL", "tz_label", "")
    return lab if LABEL_RE.fullmatch(lab) else (d.strftime("%Z") or "")
def need(rx, v, what):
    if not isinstance(v, str) or not rx.fullmatch(v): raise V("invalid " + what)
    return v
def nint(v, what, hi=None):
    if not re.fullmatch(r"[0-9]{1,9}", v or "") or (hi is not None and int(v) > hi): raise V("invalid " + what)
    return int(v)
def leaky(s, hexok=False):  # token filter; refs may hold 40-hex commit ids (verdict file names carry the head sha)
    if hexok: s = re.sub(r"(?<![0-9A-Za-z])[0-9a-f]{40}(?![0-9A-Za-z])", "", s).replace("/", " ")  # a path is judged per segment
    return bool(RUN_RE.search(s)) or any(b in s.lower() for b in BAD)
def target(repo, pr):
    need(REPO_RE, repo, "repo"); n = nint(pr, "pr")
    if any(leaky(x) for x in repo.split("/")): raise V("invalid repo")
    if n < 1: raise V("invalid pr")
    return n, os.path.join(root(), *repo.split("/"), str(n))

def check(a):
    need(REPO_RE, a.repo, "repo"); ev = {"stage": a.stage if a.stage in STAGES else None}
    if ev["stage"] is None: raise V("invalid stage")
    for k, rx in (("head", SHA_RE), ("card", CARD_RE), ("merge_sha", SHA_RE)):
        if getattr(a, k) is not None: ev[k] = need(rx, getattr(a, k), k)
    if leaky(ev.get("card") or ""): raise V("invalid card")
    for k, hi in (("ledger_line", None), ("stop_code", 255)):
        if getattr(a, k) is not None: ev[k] = nint(getattr(a, k), k, hi)
    for v in a.verdict:
        role, _, ref = v.partition("=")
        ev.setdefault("verdicts", {})[need(ROLE_RE, role, "verdict role")] = need(REF_RE, ref, "verdict ref")
        if leaky(ref, True): raise V("invalid verdict ref")
    if a.note is not None:
        if len(a.note) > 160 or not a.note.isprintable() or leaky(a.note): raise V("invalid note")
        ev["note"] = a.note
    return ev

def last_event(path):
    try:
        with open(path, "rb") as f: lines = f.read().splitlines()
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError): return None

def emit(a):
    ev = check(a); n, base = target(a.repo, a.pr); ts = now()
    os.umask(0o077); os.makedirs(os.path.dirname(base), mode=0o700, exist_ok=True)
    with open(base + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        last = last_event(base + ".events.jsonl")
        try:
            with open(base + ".json") as f: st = json.load(f)
        except (OSError, ValueError): st = {}
        if not isinstance(st, dict): st = {}
        dup = bool(last) and {k: v for k, v in last.items() if k != "at"} == ev
        # skip only if the state file already reflects that last event (a crash may have lost the state write)
        if dup and str(st.get("updated") or "") >= str(last.get("at")) and st.get("stage") in (ev["stage"], "merged" if ev["stage"] == "stopped" else None) \
                and ("head" not in ev or st.get("head") == ev["head"]): return
        head = ev.get("head")
        if head and st and head != st.get("head"):  # new head (even if none was stored): start fresh, keep only what was given
            st = {"prior_head": st.get("head")}
        st = {"repo": a.repo, "pr": n, "stage": None, "head": None, "card": None, "merge_sha": None, "verdicts": {},
              "ledger_line": None, "stop_code": None, "note": None, "stages": {}, "prior_head": None, **st}
        if ev["stage"] == "stopped" and st["stage"] == "merged":  # GitHub already merged: keep it, record the exit
            ev2 = {k: v for k, v in ev.items() if k != "stage"}
            ev2["note"] = ev2.get("note") or "flow exited %s after the merge" % ev.get("stop_code", "?")
        else: ev2 = ev
        st.update({k: v for k, v in ev2.items() if k != "verdicts"}); st["verdicts"].update(ev.get("verdicts", {}))
        st["stages"].setdefault(ev["stage"], ts); st["updated"] = ts
        tfd, tmp = tempfile.mkstemp(dir=os.path.dirname(base), prefix=".tmp-")
        try:
            with os.fdopen(tfd, "w") as f: json.dump(st, f, indent=1, sort_keys=True); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, base + ".json")
        except BaseException:
            try: os.unlink(tmp)
            except OSError: pass
            raise
        if dup: return  # state rebuilt; the event is already logged
        fd = os.open(base + ".events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try: os.write(fd, (json.dumps({**ev, "at": ts}, sort_keys=True) + "\n").encode())
        finally: os.close(fd)

def ledger(st):
    try:
        with open(ledger_path()) as f: rows = f.read().splitlines()
    except OSError:
        return {"line": st["ledger_line"], "status": None, "error": "ledger not readable"} if st.get("ledger_line") else {"error": "ledger not readable"}
    def row(i):
        try: return json.loads(rows[i - 1])
        except (ValueError, IndexError): return {}
    if st.get("ledger_line"): return {"line": st["ledger_line"], "status": row(st["ledger_line"]).get("status")}
    for i in range(len(rows), 0, -1):
        e = row(i)
        if isinstance(e, dict) and e.get("repo") == st["repo"] and str(e.get("pr")) == str(st["pr"]) and (
                (st.get("card") and e.get("card") == st["card"]) or (st.get("head") and e.get("sha7") == st["head"][:7])):
            return {"line": i, "status": e.get("status")}
    return {}

def when(ts, day=True):
    try: d = dt.datetime.fromisoformat(ts)
    except (TypeError, ValueError): return "an unknown time"
    return "%d:%s %s%s" % (d.hour % 12 or 12, d.strftime("%M %p"), tz_label(d), d.strftime(" %a %b ") + str(d.day) if day else "")

def headline(st):
    s, h = st["stage"], (st.get("head") or "?")[:7]
    at = when(st.get("stages", {}).get(s) or st.get("updated"))
    pre = "%s #%s%s: " % (st["repo"], st["pr"], " (card %s)" % st["card"] if st.get("card") else "")
    if s == "merged": body = "merged at %s as merge commit %s; head %s" % (at, (st.get("merge_sha") or "?")[:7], h)
    elif s == "stopped":
        c = st.get("stop_code"); body = "stopped at %s: %s; head %s. Nothing was merged" % (at, WHY.get(c, "exit %s" % c), h)
    else: body = "%s at %s; head %s%s" % (s, at, h, "" if s == "deployed" else ". Not merged yet")
    if st.get("note") and s != "stopped": body += ". " + st["note"]
    return pre + body + "."

def show(st, as_json):
    lg = ledger(st)
    if as_json: return json.dumps({**st, "ledger": lg}, indent=1, sort_keys=True)
    v = "; ".join("%s%s (%s)" % (r.capitalize() if i == 0 else r, " " + VERBS[r] if r in VERBS else "", ref)
                  for i, (r, ref) in enumerate(sorted(st.get("verdicts", {}).items())))
    L = lg.get("line") and lg.get("error") and "Ledger line %s (status not readable)" % lg["line"] or lg.get("error") and lg["error"].capitalize() or ("Ledger line %s%s" % (lg["line"], " (%s)" % lg["status"] if lg.get("status") else "") if lg.get("line") else "No ledger line yet")
    return " ".join(x for x in (headline(st), v + "." if v else "", L + ".", "Updated %s." % when(st.get("updated"), False)) if x)

def load(base):
    with open(base + ".json") as f: return json.load(f)

def main(argv):
    """Command-line entry point for `emit`, `show` and `--open`; returns the exit code described in the module docstring."""
    if argv[:1] == ["emit"]:
        p = P(prog="runstatus emit"); p.add_argument("repo"); p.add_argument("pr"); p.add_argument("stage")
        for k in ("head", "card", "ledger-line", "stop-code", "merge-sha", "note"): p.add_argument("--" + k)
        p.add_argument("--verdict", action="append", default=[]); p.add_argument("--strict", action="store_true")
        strict = "--strict" in argv
        try: emit(p.parse_args(argv[1:]))
        except V as e: print("runstatus: status not written (%s)" % e, file=sys.stderr); return 2 if strict else 0
        except (OSError, ValueError, TypeError) as e:
            print("runstatus: status not written (I/O error %s)" % type(e).__name__, file=sys.stderr); return 1 if strict else 0
        return 0
    a = argv[1:] if argv[:1] == ["show"] else argv
    if "--open" in a:
        runs = []
        def ls(*p):
            try: return os.listdir(os.path.join(root(), *p))
            except OSError: return []
        for o in ls():
            for n in ls(o):
                for fn in ls(o, n):
                    if fn.endswith(".json"):
                        try: st = load(os.path.join(root(), o, n, fn[:-5]))
                        except (OSError, ValueError): continue
                        if st.get("stage") not in ("merged", "deployed"): runs.append(st)
        runs.sort(key=lambda s: s.get("updated") or "", reverse=True)
        print("\n".join(headline(s) for s in runs) or "no open runs"); return 0
    pos = [x for x in a if not x.startswith("--")]
    try:
        if len(pos) != 2: raise V("usage")
        n, base = target(*pos)
    except V: print("usage: runstatus.py [show] REPO PR [--json] | emit ... | --open", file=sys.stderr); return 2
    try: st = load(base)
    except (OSError, ValueError):
        print("no status file for %s #%d (flow.sh has not run for it since RUNSTATUS-1, or it predates it)" % (pos[0], n)); return 1
    print(show(st, "--json" in a)); return 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
