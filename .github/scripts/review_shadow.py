#!/usr/bin/env python3
"""Side-by-side shadow review for a review-model trial.

After the blocking independent review, the same job runs the CANDIDATE pair (reviewer REVIEW_SHADOW_OPENAI_MODEL,
default gpt-6.2-sol; tester REVIEW_SHADOW_GEMINI_MODEL, default gemini-4-carbon) as a full review of the same PR, and
appends one JSON line to REVIEW_SHADOW_OUT with, for both pairs, the verdict, finding counts by severity, tokens and
estimated cost. Labels and numbers only: no diff, finding or reply text is written.

The shadow NEVER blocks: it posts nothing to the PR, never changes the verdict, always exits 0, and stops by itself
after REVIEW_SHADOW_UNTIL (YYYY-MM-DD, inclusive, ET). There is no default end date: with REVIEW_SHADOW_UNTIL empty
or unparsable the shadow is off and runs nothing. The current pair's numbers are read from the signed
state line of the blocking review's own comment (HMAC-checked), so the blocking script is not changed by the trial.
No vendor fallback here: a limit or error is recorded as an error for that role. Stdlib only; keys never printed.
"""
import datetime, importlib.util, json, os, re, sys, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEVERITIES = ("blocker", "major", "minor")
SEV_LINE = re.compile(r"^[\W\d.]*\**(blocker|major|minor)\b", re.I)
POSITIVE = {"reviewer": "VERDICT: APPROVE", "tester": "VERDICT: PASS"}


def load_ir(openai_model=None, gemini_model=None, openai_prices=None, gemini_prices=None, name="ir"):
    """A fresh copy of independent_review.py with the given models (and price overrides; None = model list price).
    The module reads its settings at import, so the environment is set around the import and restored after."""
    keys = {"REVIEW_OPENAI_MODEL": openai_model, "REVIEW_GEMINI_MODEL": gemini_model,
            "REVIEW_OPENAI_PRICES": openai_prices, "REVIEW_GEMINI_PRICES": gemini_prices}
    saved = {k: os.environ.get(k) for k in keys}
    try:
        shadow = bool(openai_model or gemini_model)
        for k, v in keys.items():
            if v:
                os.environ[k] = v
            elif shadow and k.endswith("_PRICES"):
                os.environ.pop(k, None)          # a shadow load never inherits the blocking models' price override
        spec = importlib.util.spec_from_file_location(name, HERE / "independent_review.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def counts(texts):
    """Finding lines by severity over a role's replies (labels only)."""
    c = dict.fromkeys(SEVERITIES, 0)
    for t in texts:
        for line in t.splitlines():
            m = SEV_LINE.match(line.strip())
            if m:
                c[m.group(1).lower()] += 1
    return c


def top_severity(c):
    return next((s for s in SEVERITIES if c.get(s)), "none")


def role_summary(ir, role, texts):
    """verdict: positive|negative|error|malformed; blocked mirrors the gate (ir.role_passed: a blocker/major finding,
    an error, a malformed verdict, or a negative verdict that is not minors-only under the gate's block-on rule)."""
    if not texts or any(t.startswith("ERROR") for t in texts):
        v = "error"
    elif any(ir.verdict(role, t) is None for t in texts):
        v = "malformed"
    elif all(ir.verdict(role, t).upper() == POSITIVE[role] for t in texts):
        v = "positive"
    else:
        v = "negative"
    c = counts(texts)
    blocked = not ir.role_passed(role, texts)
    return {"verdict": v, "blocked": blocked, "counts": c, "severity": top_severity(c)}


def contexts(ir, repo, pr, head_sha, files, entries, unreadable):
    """Full-review model inputs, one per part, built the way the blocking review builds a full review."""
    by_name = {n: part for n, part, _ in entries}
    n_data = sum(1 for e in entries if e[2])
    groups = ir.chunk_files([(n, by_name[n]) for n, _, _ in entries], ir.CHUNK)
    flist = ir.file_list(files, entries, unreadable, [n for n, _, _ in entries], "full")
    head = (f"Repository: {repo}\nPR #{pr.get('number', 0)}: {pr.get('title', '')}\nHead: {head_sha}\n\n"
            f"Description:\n{(pr.get('body') or '')[:4000]}\n\n"
            f"Files: {len(files)} changed. {len(entries) - n_data} are sent as full diffs (every line, split into parts "
            f"when large); {n_data} are summarized in one line each as pinned-generated, lockfile, binary or media data "
            f"(only the files tagged 'summarized' below); {len(unreadable)} unreadable. The tag after each file in the "
            "list says how it was handled")
    return [f"{head}\n\nAll changed files in this PR:\n{flist}\n\nPart {i + 1} of {len(groups)}.\nDIFF (this part):\n{text}"
            for i, (text, _) in enumerate(groups)]


def run_pair(ir, ctxs, docs=False):
    """Reviewer on OpenAI, tester on Gemini, every part, no fallback. Returns ({role: summary+usage}, {role: texts})."""
    ir.reset_usage()
    ir.EFFORT.update(openai=ir.DOCS_OAI_EFFORT if docs else ir.OAI_EFFORT,
                     gemini=ir.DOCS_GEM_THINKING if docs else ir.GEM_THINKING)
    vendor = {"reviewer": "openai", "tester": "gemini"}
    texts, out = {r: [] for r in ir.ROLES}, {}
    for role in ir.ROLES:
        v = vendor[role]
        for ctx in ctxs:
            try:
                texts[role].append((ir.openai if v == "openai" else ir.gemini)(ir.ROLE[role], ctx).strip())
            except ir.VendorLimit as e:
                texts[role].append(f"ERROR: limit {e.kind}")
                break
            except ir.Incomplete:
                texts[role].append("ERROR: incomplete reply")
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                texts[role].append(f"ERROR: {type(e).__name__}")
        u = dict(ir.USAGE[v])
        s = role_summary(ir, role, texts[role])
        s.update(model=ir.MODELS[v], tokens_in=u["in"], tokens_cached=u["cached"], tokens_out=u["out"],
                 calls=u["calls"], usd=round(ir.usage_usd(v, u), 4),
                 error=next((t[7:40] for t in texts[role] if t.startswith("ERROR")), None))
        out[role] = s
    return out, texts


def pair_record(roles, status="ok"):
    if status != "ok":
        return {"status": status}
    err = any(r["verdict"] == "error" for r in roles.values())
    return {"status": "error" if err else "ok", "blocked": any(r["blocked"] for r in roles.values()),
            "usd": round(sum(r["usd"] for r in roles.values()), 4), "roles": roles}


def current_from_comments(ir, comments, login, key, repo, pr_no, head_sha):
    """The blocking review's result for `head_sha`, from the signed state line of the bot's marker comment.
    status: ok, missing (no valid signed record), stale (record is for another head) or error (vendor error)."""
    best = None
    for c in ir.own_comments(comments, login):
        line = (c.get("body") or "").split("\n")[1:2]
        if not line or not line[0].startswith(ir.STATE_TAG) or not line[0].endswith(" -->") or key is None:
            continue
        try:
            raw, mac = line[0][len(ir.STATE_TAG):-4].split(" ")
            if not ir.hmac.compare_digest(mac, ir.hmac.new(key, raw.encode(), ir.hashlib.sha256).hexdigest()):
                continue
            st = json.loads(ir.base64.b64decode(raw, validate=True).decode())
        except (ValueError, TypeError):
            continue
        if isinstance(st, dict) and st.get("repo") == repo and st.get("pr") == pr_no and \
                (best is None or st.get("seq", 0) > best.get("seq", 0)):
            best = st
    if best is None:
        return {"status": "missing"}
    if best.get("head") != head_sha:
        return {"status": "stale"}
    roles = {}
    for role in ir.ROLES:
        text = (best.get("findings") or {}).get(role, "")
        u = (best.get("usage") or {}).get(role) or {}
        vs = list((u.get("vendors") or {}).keys())
        c = counts([text])
        roles[role] = {"verdict": "error" if "ERROR:" in text else ("positive" if role_ok(ir, role, text) else "negative"),
                       "counts": c, "severity": top_severity(c), "model": "+".join(ir.MODELS.get(v, v) for v in vs) or "none",
                       "tokens_in": u.get("in", 0), "tokens_cached": u.get("cached", 0), "tokens_out": u.get("out", 0),
                       "calls": u.get("calls", 0), "usd": u.get("usd", 0.0)}
        roles[role]["blocked"] = roles[role]["verdict"] == "negative" or bool(c["blocker"] or c["major"])
    rec = pair_record(roles)
    rec["blocked"] = best.get("verdict") == "FAIL"        # the gate's own result (an override counts as blocked)
    rec["mode"] = "full" if best.get("chain", 0) == 0 else "incremental"
    return rec


def role_ok(ir, role, text):
    """True when every verdict line in a role's (joined) findings text is positive."""
    lines = [l.strip().strip("*").strip().upper() for l in text.splitlines() if l.strip().strip("*").strip().upper().startswith("VERDICT:")]
    return bool(lines) and all(l == POSITIVE[role] for l in lines)


def shadow_active(today=None, until=None):
    """True while today (ET) is on or before the end date. No end date, or an unparsable one: off."""
    until = until or os.environ.get("REVIEW_SHADOW_UNTIL") or ""
    try:
        end = datetime.date.fromisoformat(until)
    except ValueError:
        return False
    if today is None:
        try:
            from zoneinfo import ZoneInfo
            today = datetime.datetime.now(ZoneInfo("America/New_York")).date()
        except Exception:                                   # no tz database: UTC is close enough for an end date
            today = datetime.datetime.now(datetime.timezone.utc).date()
    return today <= end


def main():
    if not shadow_active():
        print("review-shadow: off or trial window ended (REVIEW_SHADOW_UNTIL); nothing run")
        return 0
    cur = load_ir(name="ir_current")                        # the blocking models, as the environment sets them
    cand = load_ir(os.environ.get("REVIEW_SHADOW_OPENAI_MODEL") or "gpt-6.2-sol",
                   os.environ.get("REVIEW_SHADOW_GEMINI_MODEL") or "gemini-4-carbon",
                   os.environ.get("REVIEW_SHADOW_OPENAI_PRICES") or None,
                   os.environ.get("REVIEW_SHADOW_GEMINI_PRICES") or None, name="ir_candidate")
    if not (cur.REPO and cur.PR and cur.GH):
        print("review-shadow: GITHUB_REPOSITORY, PR_NUMBER and GITHUB_TOKEN are required; nothing run")
        return 0
    builder = cur.builder_vendor(os.environ.get("REVIEW_BUILDER_VENDOR"))
    pr = cur.gh(f"/repos/{cur.REPO}/pulls/{cur.PR}")
    head_sha = pr["head"]["sha"]
    files, comments = [], []
    for path, acc in ((f"/repos/{cur.REPO}/pulls/{cur.PR}/files", files), (f"/repos/{cur.REPO}/issues/{cur.PR}/comments", comments)):
        page = 1
        while True:
            batch = cur.gh(f"{path}?per_page=100&page={page}")
            acc += batch
            if len(batch) < 100:
                break
            page += 1
    entries, unreadable = cand.collect_entries(files, pr, cand.gh, cur.REPO)
    docs = cand.docs_only(files)
    ctxs = contexts(cand, cur.REPO, pr, head_sha, files, entries, unreadable)
    max_parts = cand._int(os.environ.get("REVIEW_SHADOW_MAX_CHUNKS"), 3, 1, 16)
    if builder in ("openai", "gemini"):
        candidate = pair_record({}, "skipped: builder vendor")
    elif not (cand.OAI and cand.GEM):
        candidate = pair_record({}, "skipped: no key")
    elif len(ctxs) > max_parts:
        candidate = pair_record({}, f"skipped: {len(ctxs)} parts over REVIEW_SHADOW_MAX_CHUNKS")
    else:
        candidate = pair_record(run_pair(cand, ctxs, docs)[0])
        candidate["models"] = {"reviewer": cand.OAI_MODEL, "tester": cand.GEM_MODEL}
    current = current_from_comments(cur, comments, cur.BOT_LOGIN, cur.state_key(), cur.REPO, cur.PR, head_sha)
    current["models"] = {"reviewer": cur.OAI_MODEL, "tester": cur.GEM_MODEL}
    rec = {"v": 1, "kind": "review-shadow", "repo": cur.REPO, "pr": cur.PR, "head": head_sha,
           "run_id": os.environ.get("GITHUB_RUN_ID", ""), "event": os.environ.get("EVENT_ACTION", ""),
           "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "docs_only": docs, "files": len(files), "parts": len(ctxs), "unreadable": len(unreadable),
           "current": current, "candidate": candidate}
    out = os.environ.get("REVIEW_SHADOW_OUT") or "review-shadow.jsonl"
    with open(out, "a") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
    say = lambda p: p["status"] if p["status"] != "ok" else ("blocked" if p["blocked"] else "pass") + f" ~${p['usd']:.2f}"
    print(f"review-shadow (never blocks): current {say(current)}; candidate {say(candidate)}; record {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                  # the shadow never fails the job; the type only, never a message or body
        print(f"review-shadow: stopped ({type(e).__name__}); the blocking review is unaffected")
        sys.exit(0)
