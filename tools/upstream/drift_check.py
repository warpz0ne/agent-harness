#!/usr/bin/env python3
"""Drift check: upstream-owned files in this repository equal the pinned personal-agent-harness release.

  python3 tools/upstream/drift_check.py [--repo DIR] [--verify-remote]

Fails (exit 1, one line per problem) when:
  - .upstream.json is missing or malformed, or .upstream-manifest.json does not hash to its manifest_sha256;
  - vendored kinds: an upstream-owned file is missing or not byte-equal to the manifest SHA-256, or the pinned
    paths differ from the manifest's file list;
  - kind copier: `python3 -m copier recopy --vcs-ref <pin>` from a verified snapshot of the pinned commit, laid
    over a temporary copy, changes any upstream-owned path (git diff --exit-code); the answers file's _commit is
    not the pinned tag or its _src_path is not the pinned upstream (needs network);
  - any tracked .rej/.orig file, or conflict markers in an upstream-owned file;
  - an exception has expired (UTC), its file is missing, or the file differs from the sha256 it covers.
Paths listed in the pin's optional "overlay" are the consumer's own and are never checked.
--verify-remote also fetches the tag and checks it still resolves to the pinned commit and manifest digest.
Copy this file with upstream.py into tools/upstream/ of your repo (overlay); the reusable workflow
.github/workflows/upstream-drift.yml in personal-agent-harness runs it.
"""
import argparse, os, sys, tempfile
sys.dont_write_bytecode = True                   # never leave __pycache__ in the consumer's tree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream as up


def check_vendor(repo, pin, manifest, active):
    errs = []
    files, _ = up.kind_files(manifest, pin["kind"])
    overlay = up.overlay_of(pin)
    files = {k: v for k, v in files.items() if k not in overlay}      # overlay paths are the consumer's
    if sorted(files) != sorted(pin["paths"]):
        errs.append(f"{up.PIN_NAME}: paths differ from the {pin['tag']} manifest (run update.sh again)")
    for rel, sha in sorted(files.items()):
        if rel in active:
            continue
        try:
            up.safe_path(repo, rel)
            got = up.read_regular(repo, rel, missing_ok=True)       # a link or non-regular file is an error
        except up.UpstreamError as e:
            errs.append(str(e))
            continue
        if got is None:
            errs.append(f"{rel}: upstream-owned file is missing")
        elif up.sha256_bytes(got[0]) != sha:
            errs.append(f"{rel}: differs from upstream {pin['tag']} and has no exception")
    return errs


def check_copier(repo, pin, active):
    """Render the pinned release from a verified snapshot (tag -> pinned commit, manifest digest) with this repo's
    answers, lay it over a temporary copy of the repo and `git diff --exit-code` the upstream-owned paths."""
    errs = []
    answers = pin.get("answers_file") or up.DEFAULT_ANSWERS
    up.safe_path(repo, answers)
    got = up.read_regular(repo, answers, missing_ok=True)          # read once, no link followed
    if got is None:
        return [f"{answers}: missing"]
    data = up.parse_answers(got[0], answers)
    if data.get("_commit") != pin["tag"]:
        errs.append(f"{answers}: _commit is {data.get('_commit')!r}, pin is {pin['tag']}")
    if not up.src_matches(data.get("_src_path"), pin["repo"]):
        return errs + [f"{answers}: _src_path {data.get('_src_path')!r} is not the pinned upstream {pin['repo']}"]
    with tempfile.TemporaryDirectory() as t:
        commit, _, mbytes = up.fetch_release(up.repo_url(pin["repo"]), pin["tag"], t)
        if commit != pin["commit"] or up.sha256_bytes(mbytes) != pin["manifest_sha256"]:
            return errs + [f"{pin['tag']} no longer resolves to the pinned commit and manifest (moved tag)"]
        try:
            render, rendered = up.copier_render(os.path.join(t, "git"), pin["tag"], data, answers, t)
        except up.UpstreamError as e:
            return errs + [f"copier recopy failed: {e}"]
        overlay = up.overlay_of(pin)
        rendered = [p for p in rendered if p not in overlay]                # overlay paths are the consumer's
        if sorted(rendered) != sorted(pin["paths"]):
            errs.append(f"{up.PIN_NAME}: paths differ from what {pin['tag']} renders (run update.sh again)")
        dst = os.path.join(t, "copy")
        os.makedirs(dst)
        owned = set(pin["paths"]) | {answers}
        for rel in up.tracked_files(repo):
            try:                                                    # never follows a link; reads what it checked
                got = up.read_regular(repo, rel, missing_ok=True)
            except up.UpstreamError as e:
                if rel in owned:                                    # an upstream-owned path must be a regular file
                    errs.append(str(e))
                continue                                            # the repo's own links etc. are not compared
            if got is None:
                continue
            up.write_regular(dst, rel, got[0], got[1], mkdirs=True)
        up.run(["git", "init", "-q", dst])
        up.run(["git", "-C", dst, "add", "-A"])
        up.run(["git", "-C", dst, "-c", "user.name=drift", "-c", "user.email=drift@example.com",
                "commit", "-q", "--allow-empty", "-m", "snapshot"])
        paths = sorted(p for p in set(pin["paths"]) | set(rendered) if p not in active)
        for rel in rendered:
            if rel in active:
                continue
            d = os.path.join(dst, rel)
            if os.path.isdir(d):
                errs.append(f"{rel}: a directory sits where upstream renders a file")
                continue
            data, mode = up.read_regular(render, rel)
            up.write_regular(dst, rel, data, mode, mkdirs=True)
        if not paths:
            return errs
        up.run(["git", "-C", dst, "add", "-A"])
        r = up.run(["git", "-C", dst, "diff", "--cached", "--exit-code", "--name-status", "HEAD", "--", *paths],
                   check=False)
        if r.returncode:
            for line in r.stdout.decode(errors="replace").splitlines():
                errs.append(f"{line.split(chr(9), 1)[-1]}: differs from a fresh render of {pin['tag']} ({line[:1]})")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--verify-remote", action="store_true")
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    errs = []
    try:
        pin = up.load_pin(repo)
        if pin is None:
            print(f"drift_check: no {up.PIN_NAME}; this repository does not pin an upstream release")
            return 1
        got = up.read_regular(repo, up.PIN_MANIFEST_COPY, missing_ok=True)   # a link or non-regular file is an error
        if got is None:
            errs.append(f"{up.PIN_MANIFEST_COPY}: missing")
            manifest = None
        else:
            mbytes = got[0]
            if up.sha256_bytes(mbytes) != pin["manifest_sha256"]:
                errs.append(f"{up.PIN_MANIFEST_COPY}: does not match manifest_sha256 in {up.PIN_NAME}")
                manifest = None
            else:
                manifest = up.load_json_bytes(mbytes, up.PIN_MANIFEST_COPY)
        exc_errs, active = up.exception_status(pin, repo)
        errs += exc_errs
        if pin["mechanism"] == "vendor":
            if manifest is not None:
                errs += check_vendor(repo, pin, manifest, active)
        else:
            errs += check_copier(repo, pin, active)
        errs += up.conflict_hits(repo, pin["paths"] + [up.PIN_NAME])
        if a.verify_remote:
            with tempfile.TemporaryDirectory() as t:
                commit, _, mbytes = up.fetch_release(up.repo_url(pin["repo"]), pin["tag"], t)
                if commit != pin["commit"]:
                    errs.append(f"{pin['tag']} now resolves to {commit}, pinned {pin['commit']} (moved tag)")
                if up.sha256_bytes(mbytes) != pin["manifest_sha256"]:
                    errs.append(f"{pin['tag']}: remote manifest digest differs from the pin")
    except up.UpstreamError as e:
        errs.append(str(e))
    for e in errs:
        print(f"drift: {e}")
    if errs:
        print(f"drift_check: FAIL ({len(errs)} problem(s))")
        return 1
    print(f"drift_check: OK, pinned {pin['tag']} ({pin['commit'][:12]}), {len(pin['paths'])} upstream-owned files, "
          f"{len(active)} active exception(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
