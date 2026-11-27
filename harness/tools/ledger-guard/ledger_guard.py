#!/usr/bin/env python3
"""ledger-guard: WARN-ONLY integrity check of the approvals ledger (JSONL). Never blocks, never writes the ledger.

usage: ledger_guard.py check [--ledger PATH] [--state PATH]
  ledger: $LEDGER_GUARD_LEDGER or ~/.harness/approvals/ledger.jsonl
  state:  $LEDGER_GUARD_STATE  or ~/.harness/ledger-guard/state.json
The ledger is append-only (status changes are appended kind:"status" events). First run seeds a baseline silently
(one line printed). Later runs warn once on stderr when lines disappeared, any previously seen line changed (hash of
its raw bytes incl. CRLF/LF; an unterminated last line gaining exactly one "\n" is fine), or a new grant line reuses a card name of an earlier one (status events, proxy_grant and record lines
may reuse names; duplicates seen at seeding are known and ignored).
Output never contains field values, only line numbers and card names. Every error: one "guard error <Class>" line.
The exit status is always 0.
"""
import argparse, fcntl, hashlib, json, os, re, stat, sys, tempfile

NAME_RE = re.compile(r"[A-Za-z0-9._:-]{1,80}")
def parse(raw):
    try: return json.loads(raw)
    except ValueError: return None
def card_of(raw):
    """Card name of a grant line, else None (status events, proxy_grant and record lines may reuse names)."""
    o = parse(raw)
    if not isinstance(o, dict) or not isinstance(o.get("card"), str): return None
    if o.get("kind") == "status" or o.get("type") in ("proxy_grant", "record") or str(o.get("value")).startswith("record:"): return None
    return o["card"]
def name(c): return c if NAME_RE.fullmatch(c) else "<card?>"
def scan(path):
    with open(path, "rb") as f:
        fcntl.flock(f, fcntl.LOCK_SH)  # the recorder holds LOCK_EX while it appends
        lines = f.read().splitlines(keepends=True)
    hashes, cards, dups = [], {}, set()
    for i, raw in enumerate(lines):
        hashes.append(hashlib.sha256(raw).hexdigest())
        if (c := card_of(raw)) is not None:
            if c in cards: dups.add(c)
            cards.setdefault(c, i)
    tail = hashlib.sha256(lines[-1] + b"\n").hexdigest() if lines and not lines[-1].endswith((b"\n", b"\r")) else None
    return lines, hashes, cards, dups, tail  # tail: what an unterminated last line hashes to once an append gives it its "\n"
class UnsafeStateDir(Exception): pass
class StateIsLedger(Exception): pass
def safe_state(path):
    """Create the state dir (700) if needed; refuse a symlinked / foreign / group-or-world-accessible dir or a foreign state file."""
    d = os.path.dirname(os.path.abspath(path)); os.makedirs(d, mode=0o700, exist_ok=True)
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077: raise UnsafeStateDir()
    try: st = os.lstat(path)
    except FileNotFoundError: return
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid(): raise UnsafeStateDir()
def save(path, state):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".state-")
    try:
        with os.fdopen(fd, "w") as t: json.dump(state, t); t.flush(); os.fsync(t.fileno())
        os.chmod(tmp, 0o600); os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise
def check(ledger, state_path):
    if os.path.realpath(state_path) == os.path.realpath(ledger) or (os.path.exists(state_path) and os.path.samefile(state_path, ledger)): raise StateIsLedger()
    lines, hashes, cards, dups, tail = scan(ledger)
    safe_state(state_path)
    try:
        with open(state_path) as fh: old = json.load(fh)
    except FileNotFoundError:
        save(state_path, {"count": len(lines), "hashes": hashes, "cards": cards, "known_dups": sorted(dups), "tail_ok": tail})
        print(f"ledger-guard: seeded {len(lines)} lines, {len(dups)} known duplicate cards"); return
    oldn, oldh, known = old["count"], old["hashes"], set(old["known_dups"])
    if not (isinstance(oldn, int) and isinstance(oldh, list) and len(oldh) == oldn): raise ValueError("bad state")
    w = []
    if len(lines) < oldn: w.append(f"{oldn - len(lines)} line(s) disappeared (was {oldn}, now {len(lines)})")
    w += [f"line {i + 1} changed" for i in range(min(oldn, len(lines))) if hashes[i] != oldh[i] and not (i == oldn - 1 and hashes[i] == old.get("tail_ok"))]
    for i in range(oldn, len(lines)):
        c = card_of(lines[i])
        if c is not None and cards[c] < i and c not in known: w.append(f"line {i + 1} reuses card {name(c)}")
    for m in w: print("ledger-guard WARN: " + m, file=sys.stderr)
    save(state_path, {"count": len(lines), "hashes": hashes, "cards": cards, "known_dups": sorted(known), "tail_ok": tail})
def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0]); p.add_argument("cmd", choices=["check"])
    p.add_argument("--ledger", default=os.environ.get("LEDGER_GUARD_LEDGER", os.path.expanduser("~/.harness/approvals/ledger.jsonl")))
    p.add_argument("--state", default=os.environ.get("LEDGER_GUARD_STATE", os.path.expanduser("~/.harness/ledger-guard/state.json")))
    try: a = p.parse_args(argv)
    except SystemExit: return 0
    try: check(a.ledger, a.state)
    except Exception as e: print(f"ledger-guard WARN: guard error {type(e).__name__}", file=sys.stderr)
    return 0

if __name__ == "__main__":
    sys.exit(main())
