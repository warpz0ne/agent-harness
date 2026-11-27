"""Privacy-review gate for pull requests.

A pull request passes only when, for its exact head commit, an independent agent has recorded an
approving privacy verdict in a pull-request comment:

    Privacy-reviewed-by-agent: <agent-id> @ <full 40-character head sha>
    Privacy-verdict: APPROVE

and the pull-request description names the agent that built the change:

    Builder-agent: <agent-id>

Rules (fail closed):
- text is normalised first (NFKC, format characters such as zero-width spaces dropped, only \n, \r\n
  and \r as line breaks); list, heading and table markers and emphasis around a line are ignored;
- the description must hold exactly one `Builder-agent:` line with a single id of [a-z0-9._-];
- an APPROVE counts only from rendered text: fenced code blocks (CommonMark rules), quoted lines (also
  inside list items), 4-space indented code and anything after a `<!--` (anywhere in a line) up to the
  next `-->` never approve;
- blocking is read from the whole normalised text, hidden parts included: a comment concerns the head
  if it has any field (name and value separated by a colon, `=`, an em dash, an en dash or a hyphen
  with spaces around it, anywhere in a line) whose
  normalised name ends in `reviewedbyagent` or `verdict` (so `Privacy reviewed by agent`,
  `Review-verdict` and the like all count) and it names the head by the full sha or a hex prefix of 7 or more characters; every such
  comment that is not a clean APPROVE blocks, for every agent it names or as an unidentified comment
  (delete it to clear it);
- other sign-offs whose field names do not start with `privacy` (for example a code review's
  `Reviewed-by-agent:` / `Review-verdict: APPROVE`) are ignored while every such verdict is exactly
  `APPROVE`; any other value blocks, and they never count as a privacy approval;
- a clean APPROVE has exactly one `Privacy-reviewed-by-agent: <id> @ <full head sha>` line and exactly
  one `Privacy-verdict: APPROVE` line (case-insensitive, emphasis allowed), nothing else of either kind;
- a comment that has been edited counts as blocking: post a new comment instead of editing one;
- per reviewing agent (ids normalised and case-folded), the latest comment by creation time wins;
- only Conversation-tab comments are read (not pull-request reviews or inline review comments);
- an APPROVE from the builder agent never counts as an approval;
- a blocking verdict from any agent blocks, the builder included;
- the gate passes only if at least one non-builder agent's latest verdict is APPROVE and no agent's
  latest verdict for this head is anything else.

The parser works line by line with plain string operations (no backtracking patterns), so its time
is linear in the size of the comments.

Two entry points:
- `evaluate(body, comments, head_sha)` is pure and is what the tests exercise;
- `main()` reads the pull request and its comments from the GitHub REST API (the platform that hosts
  the repository; nothing is sent elsewhere) and sets the commit status `privacy-review` on the head.
  It needs GITHUB_TOKEN, GITHUB_REPOSITORY and either PR_NUMBER or a pull_request(_target) /
  issue_comment event payload at GITHUB_EVENT_PATH. When the event carries the head sha (pull request
  events) it sets `pending` before any other call; any error after the head is known sets `failure`.
  A comment event does not carry the head sha: if fetching the pull request fails after three tries,
  the run exits non-zero without touching the status, so the last status set stays until the next run.

The tool holds no names and no personal values (framework rule 10).

GitHub author allowlist: if `.github/privacy-reviewers.txt` on the default branch lists GitHub logins
(one per line), a clean APPROVE counts only from a comment whose author login is listed, so a builder
posting under a made-up reviewer id cannot approve. Give reviewers their own GitHub identity (a bot
account or an App) and list only that. With no file or no logins the reviewer id in the text is trusted,
and the success status says so. Even with the allowlist, anyone with write access can set a commit
status directly; the gate guards against mistakes, not against someone who already holds write access.
"""
import json, os, string, sys, time, unicodedata, urllib.request

STATUS_CONTEXT = "privacy-review"
HEX = set(string.hexdigits.lower())
ID_CHARS = set(string.ascii_lowercase + string.digits + "._-")
EMPHASIS = "*_`~ \t"
MIN_PREFIX = 7


def _normalise(text):
    """NFKC, drop format characters (zero-width, BOM, bidi), and treat only \n, \r\n and \r as line breaks."""
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _lines(text, keep_indented):
    """Rendered-text lines, used for approvals only (blocking reads the full text). Dropped, failing closed:
    fenced code blocks (CommonMark: at most 3 leading spaces; a backtick fence's info string holds no
    backtick), quotes (also inside list items), 4-space indented code unless keep_indented, and everything
    from any `<!--` (even mid-line or inside code) up to the next `-->`."""
    out, fence, html = [], None, False
    for raw in _normalise(text).split("\n"):
        expanded = raw.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        line = expanded.strip()
        if html:
            if "-->" in line:
                html = False
                rest = line.split("-->", 1)[1].strip()
                if rest and "<!--" not in rest:
                    out.append(rest)
                elif "<!--" in rest:
                    html = "-->" not in rest.split("<!--", 1)[1]
            continue
        if fence:
            if indent <= 3 and line.startswith(fence[0] * fence[1]) and not line.strip(fence[0]):
                fence = None
            continue
        if indent <= 3:
            for ch in "`~":
                n = len(line) - len(line.lstrip(ch))
                if n >= 3 and not (ch == "`" and "`" in line[n:]):
                    fence = (ch, n)
            if fence:
                continue
        if "<!--" in line:
            before, after = line.split("<!--", 1)
            html = "-->" not in after
            line = before.strip()
            if not line:
                continue
        bare = line.lstrip("-+* \t")
        num = len(bare) - len(bare.lstrip(string.digits))
        if num and bare[num:num + 1] in (".", ")"):
            bare = bare[num + 1:].lstrip()
        if line.startswith(">") or bare.startswith(">"):
            continue
        if indent >= 4 and not keep_indented:
            continue
        out.append(line)
    return out


def _strip_markers(line):
    """Drop list, heading and table markers and emphasis around a line."""
    line = line.strip().lstrip("#-+*| \t>").rstrip("| \t")
    num = len(line) - len(line.lstrip(string.digits))
    if num and line[num:num + 1] in (".", ")"):
        line = line[num + 1:].strip()
    return line.strip(EMPHASIS)


def _key(name):
    return "".join(ch for ch in name.casefold() if ch.isalnum())


LOOSE_SEPARATORS = (":", "=", "\u2014", "\u2013")


def _field(line, loose=False):
    """Return (normalised field name, value) for `name: value` lines, else (None, None). With loose, `=`,
    an em dash or an en dash also separate the name from the value (used only for blocking)."""
    line = _strip_markers(line)
    seps = LOOSE_SEPARATORS if loose else (":",)
    cut = min((i for i in (line.find(s) for s in seps) if i >= 0), default=-1)
    if cut < 0 or cut > 60:
        return None, None
    head, value = line[:cut], line[cut + 1:]
    return _key(head.strip(EMPHASIS)), value.strip().strip(EMPHASIS).strip()


def _loose_field(line):
    """Find a review or verdict field anywhere in a line, for blocking only. Every separator position is
    tried (`:`, `=`, an em dash, an en dash, or a hyphen with spaces on both sides), with no length limit:
    the normalised name before each one is built incrementally, so the scan stays linear in the line.
    Returns the first cut whose name ends in `reviewedbyagent` or `verdict`, else (None, None)."""
    line = _strip_markers(line)
    key = []
    for i, ch in enumerate(line):
        spaced_hyphen = ch == "-" and 0 < i < len(line) - 1 and line[i - 1] == " " and line[i + 1] == " "
        if ch in LOOSE_SEPARATORS or spaced_hyphen:
            tail = "".join(key[-15:])
            if tail.endswith("reviewedbyagent") or tail.endswith("verdict"):
                return "".join(key), line[i + 1:].strip().strip(EMPHASIS).strip()
        for c in ch.casefold():
            if c.isalnum():
                key.append(c)
    return None, None


def _agent_id(text):
    """Canonical agent id, or None if it is not a single token of [a-z0-9._-]."""
    a = _normalise(text).casefold().strip().strip(EMPHASIS).strip()
    return a if a and set(a) <= ID_CHARS else None


def builder_of(body):
    found = [v for k, v in (_field(l) for l in _lines(body, keep_indented=False)) if k == "builderagent"]
    if len(found) != 1:
        return None
    return _agent_id(found[0])


def _names_head(text, head_sha):
    """True if the full head sha, or a hex run of MIN_PREFIX+ characters that is a prefix of it, appears."""
    low, run = text.lower(), []
    for ch in low + " ":
        if ch in HEX:
            run.append(ch); continue
        if len(run) >= MIN_PREFIX and head_sha.startswith("".join(run)[:40]):
            return True
        run = []
    return False


def _comment_verdicts(comment, head_sha):
    """Return [(agent, is_clean_approve)] for this comment on head_sha, or [] if it does not concern it.

    A comment concerns the head if it has a review or verdict field (any field name ending in
    'reviewedbyagent' or 'verdict' after normalisation) and names the head (full sha or a 7+ prefix).
    Only an exactly formed comment approves; anything else that concerns the head blocks."""
    body = comment.get("body", "")
    strict = [_field(l) for l in _lines(body, keep_indented=False)]
    # Blocking is decided on the full normalised text, hidden parts included (fences, quotes, HTML
    # comments): a blocking verdict cannot be hidden by wrapping it.
    full = _normalise(body)
    loose = [_loose_field(l) for l in full.split("\n")]
    all_reviews = [(k, v) for k, v in loose if k and k.endswith("reviewedbyagent")]
    all_verdicts = [(k, v) for k, v in loose if k and k.endswith("verdict")]
    if not (all_reviews or all_verdicts):
        return []
    if not _names_head(full, head_sha):
        return []
    # Other sign-offs (for example a code review's `Reviewed-by-agent:` / `Review-verdict: APPROVE`) are
    # ignored only while every one of their verdicts is exactly APPROVE; any other value blocks.
    reviews = [v for k, v in all_reviews if k.startswith("privacy")]
    verdicts = [v for k, v in all_verdicts if k.startswith("privacy")]
    other_verdicts = [v for k, v in all_verdicts if not k.startswith("privacy")]
    other_block = any(v.strip().upper() != "APPROVE" for v in other_verdicts)
    if not (reviews or verdicts) and not other_block:
        return []
    if not (reviews or verdicts):
        other = [v for k, v in all_reviews if not k.startswith("privacy")]
        agent = _agent_id(other[0].partition("@")[0]) if other else None
        return [(agent or f"unidentified-comment-{comment.get('id')}", False)]
    s_reviews = [v for k, v in strict if k == "privacyreviewedbyagent"]
    s_verdicts = [v for k, v in strict if k == "privacyverdict"]
    agent, clean = None, False
    if (len(reviews) == 1 and len(s_reviews) == 1 and len(verdicts) == 1 and len(s_verdicts) == 1
            and not other_block):
        name, at, rest = s_reviews[0].partition("@")
        agent = _agent_id(name)
        edited = (comment.get("updated_at") or "") != (comment.get("created_at") or "")
        clean = bool(agent and at and rest.strip().lower() == head_sha
                     and s_verdicts[0].upper() == "APPROVE" and not edited)
    if clean:
        return [(agent, True)]
    # A blocking comment blocks for every agent it names, so one agent's later APPROVE cannot clear
    # another agent's block written in the same comment.
    named = {_agent_id(v.partition("@")[0]) for v in reviews + ([v for k, v in all_reviews] if other_block else [])}
    named.discard(None)
    return [(a, False) for a in sorted(named)] or [(f"unidentified-comment-{comment.get('id')}", False)]


def parse_verdict(text):
    """Field values seen in one comment (for diagnostics): (reviewed-by values, verdict values)."""
    loose = [_loose_field(l) for l in _normalise(text).split("\n")]
    return ([v for k, v in loose if k and k.endswith("reviewedbyagent")],
            [v for k, v in loose if k and k.endswith("verdict")])


def evaluate(body, comments, head_sha, reviewer_logins=None):
    """Return (passed: bool, reason: str). `comments` are dicts with body, created_at, updated_at, id and,
    from the GitHub API, user.login. With a non-empty `reviewer_logins`, a clean APPROVE counts only from a
    comment whose GitHub author login (case-insensitive) is in that set; a blocking verdict still counts
    from anyone."""
    allowed = {l.casefold() for l in (reviewer_logins or ()) if l}
    head_sha = (head_sha or "").lower()
    if len(head_sha) != 40 or not set(head_sha) <= HEX:
        return False, "no valid head sha"
    builder = builder_of(body)
    if builder is None:
        return False, "the description needs exactly one 'Builder-agent:' line with a single [a-z0-9._-] id"
    latest = {}
    for c in comments:
        key = (c.get("created_at") or "", c.get("id") or 0)
        login = ((c.get("user") or {}).get("login") or "").casefold()
        for agent, ok in _comment_verdicts(c, head_sha):
            if ok and allowed and login not in allowed:
                continue  # an approval from an author outside the reviewer allowlist does not count
            if agent not in latest or key > latest[agent][0]:
                latest[agent] = (key, ok)
    blocking = sorted(a for a, (k, ok) in latest.items() if not ok)
    if blocking:
        return False, "latest verdict is not a clean APPROVE from: " + ", ".join(blocking)
    approvers = sorted(a for a in latest if a != builder)
    if not approvers:
        return False, f"no APPROVE from an agent other than the builder for {head_sha[:12]}"
    note = "" if allowed else " (reviewer login not checked: no allowlist)"
    return True, "APPROVE for " + head_sha[:12] + " from: " + ", ".join(approvers) + note


REVIEWERS_FILE = os.path.join(".github", "privacy-reviewers.txt")


def load_reviewer_logins(root="."):
    """GitHub logins allowed to approve, one per line ('#' starts a comment), from the default branch's
    checkout. Missing file or no logins means no allowlist: the reviewer id in the comment is trusted."""
    try:
        with open(os.path.join(root, REVIEWERS_FILE), encoding="utf-8") as f:
            lines = [l.split("#", 1)[0].strip() for l in f]
    except OSError:
        return set()
    return {l for l in lines if l}


def _api(url, token, data=None, tries=3):
    for attempt in range(tries):
        req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(),
                                     method="GET" if data is None else "POST")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode() or "null"), r.headers.get("Link", "")
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(2 * (attempt + 1))


def _all_comments(api, repo, number, token):
    out, url = [], f"{api}/repos/{repo}/issues/{number}/comments?per_page=100"
    while url:
        page, link = _api(url, token)
        out += page
        nxt = [p.split(";")[0].strip()[1:-1] for p in link.split(",") if 'rel="next"' in p]
        url = nxt[0] if nxt else None
    return out


def main():
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    number, head = os.environ.get("PR_NUMBER"), None
    if not number and os.environ.get("GITHUB_EVENT_PATH"):
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            ev = json.load(f)
        pr = ev.get("pull_request") or {}
        issue = ev.get("issue") or {}
        if pr:
            number, head = pr.get("number"), (pr.get("head") or {}).get("sha")
        elif "pull_request" in issue:
            number = issue.get("number")
    if not number:
        print("not a pull request event; nothing to check")
        return 0
    if not (token and repo):
        print("pull request event without a token or repository: failing closed")
        return 1

    def status(sha, state, text):
        _api(f"{api}/repos/{repo}/statuses/{sha}", token,
             {"state": state, "context": STATUS_CONTEXT, "description": text[:139]})

    if head:
        status(head, "pending", "evaluating the privacy verdict")
    try:
        pr, _ = _api(f"{api}/repos/{repo}/pulls/{number}", token)
        current = pr["head"]["sha"]
        if current != head:
            head = current
            status(head, "pending", "evaluating the privacy verdict")
        passed, reason = evaluate(pr.get("body") or "", _all_comments(api, repo, number, token), head,
                                  load_reviewer_logins())
    except Exception as e:  # fail closed on any error
        if not head:
            print(f"gate error before the head was known: {type(e).__name__}")
            return 1
        passed, reason = False, f"gate error: {type(e).__name__}"
    status(head, "success" if passed else "failure", reason)
    print(("PASS: " if passed else "FAIL: ") + reason)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
