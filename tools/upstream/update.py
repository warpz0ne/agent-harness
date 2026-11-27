#!/usr/bin/env python3
"""Move this repository's upstream pin to a release tag. Run through update.sh; see its header for usage.

All or nothing: every file the update writes or deletes goes through a journal (original bytes and mode kept, git
ignored files included), every path is checked to stay inside the repository (no '..', no symbolic-link ancestors)
before anything changes, and on any failure the journal is rolled back, the new branch deleted and the original
branch checked out again. Exit codes: 0 updated (or already at the tag), 1 failed (nothing changed), 2 refused
before any change, 3 updated with conflicts written inline (only with --allow-conflicts; CI fails until resolved).
"""
import argparse, json, os, subprocess, sys, tempfile
sys.dont_write_bytecode = True                   # never leave __pycache__ in the consumer's tree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream as up

BOT = ["-c", "user.name=upstream-update", "-c", "user.email=upstream-update@users.noreply.github.com"]


NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
DIRFLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW


class Txn:
    """Journal of file changes inside repo, so a failed update restores every byte it touched.

    Every write, delete and restore walks the path one directory at a time from the repository root with
    O_NOFOLLOW (openat-style, dir_fd), so a symbolic link anywhere on the path, even one that appears after the
    plan's safe_path check, makes the operation fail instead of reaching outside the repository."""

    def __init__(self, repo):
        self.repo, self.saved, self.created, self.dirs = os.path.abspath(repo), {}, [], []

    def _parent_fd(self, rel, mkdirs=False):
        """(fd of rel's parent directory, leaf name), reached without following any link; caller closes fd."""
        parts = up.check_rel(rel)
        fd, cur = os.open(self.repo, DIRFLAGS), self.repo
        try:
            for p in parts[:-1]:
                cur = os.path.join(cur, p)
                try:
                    nfd = os.open(p, DIRFLAGS, dir_fd=fd)
                except FileNotFoundError:
                    if not mkdirs:
                        raise
                    os.mkdir(p, 0o777, dir_fd=fd)
                    self.dirs.append(cur)
                    nfd = os.open(p, DIRFLAGS, dir_fd=fd)
                os.close(fd)
                fd = nfd
        except BaseException:
            os.close(fd)
            raise
        return fd, parts[-1]

    def _put(self, rel, data, mode):
        fd, leaf = self._parent_fd(rel, mkdirs=True)
        try:
            f = os.open(leaf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | NOFOLLOW, 0o666, dir_fd=fd)
        finally:
            os.close(fd)
        with os.fdopen(f, "wb") as fh:
            fh.write(data)
            if mode is not None:
                os.fchmod(fh.fileno(), mode)

    def _remember(self, rel):
        full = up.safe_path(self.repo, rel)
        if rel not in self.saved and rel not in self.created:
            if os.path.lexists(full):
                if os.path.isdir(full):
                    raise up.UpstreamError(f"{rel}: a local directory sits where upstream has a file")
                fd, leaf = self._parent_fd(rel)
                try:
                    f = os.open(leaf, os.O_RDONLY | NOFOLLOW, dir_fd=fd)
                finally:
                    os.close(fd)
                with os.fdopen(f, "rb") as fh:
                    self.saved[rel] = (fh.read(), os.fstat(fh.fileno()).st_mode & 0o777)
            else:
                self.created.append(rel)
        return full

    def write(self, rel, data, mode=None):
        self._remember(rel)
        self._put(rel, data, mode)

    def remove(self, rel):
        full = self._remember(rel)
        if os.path.lexists(full):
            fd, leaf = self._parent_fd(rel)
            try:
                os.unlink(leaf, dir_fd=fd)                  # unlinks a link itself, never its target
            finally:
                os.close(fd)
            d = os.path.dirname(full)
            while d != self.repo and os.path.isdir(d) and not os.path.islink(d) and not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)

    def rollback(self, log=lambda s: None):
        for rel in self.created:
            try:
                fd, leaf = self._parent_fd(rel)
            except OSError:
                continue
            try:
                os.unlink(leaf, dir_fd=fd)
            except (FileNotFoundError, IsADirectoryError, PermissionError):
                pass
            finally:
                os.close(fd)
        for rel, (data, mode) in self.saved.items():
            try:
                fd, leaf = self._parent_fd(rel, mkdirs=True)
                try:                                        # a link planted meanwhile is removed, not written through
                    if os.path.islink(os.path.join(self.repo, rel)):
                        os.unlink(leaf, dir_fd=fd)
                finally:
                    os.close(fd)
                self._put(rel, data, mode)
            except OSError as e:
                log(f"warning: could not restore {rel} ({type(e).__name__}); git restores tracked files next")
        for d in sorted(self.dirs, key=len, reverse=True):
            if os.path.isdir(d) and not os.path.islink(d) and not os.listdir(d):
                os.rmdir(d)


def toplevel():
    return up.git(os.getcwd(), "rev-parse", "--show-toplevel").strip()


def highest_stable(tags):
    best = None
    for t in tags:
        m = up.STABLE_TAG.match(t)
        if m:
            key = tuple(int(x) for x in m.groups())
            if best is None or key > best[0]:
                best = (key, t)
    return best[1] if best else None


def remote_tags(url):
    out = up.run(["git", "ls-remote", "--tags", "--refs", url, "refs/tags/v*"]).stdout.decode()
    return [line.split("refs/tags/", 1)[1] for line in out.splitlines() if "refs/tags/" in line]


def _conflict_text(local, upstream_data, tag):
    try:
        a, b = local.decode("utf-8"), upstream_data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    nl = lambda s: s if s.endswith("\n") or not s else s + "\n"
    return (f"<<<<<<< local (overlay)\n{nl(a)}=======\n{nl(b)}>>>>>>> upstream {tag}\n").encode("utf-8")


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def plan(repo, pin, new_files, tag, allow_conflicts, log):
    """Decide every change before making any. new_files: {rel: (bytes, mode)}.
    Returns (writes {rel: (bytes, mode)}, removes [rel], kept exceptions, conflicts)."""
    old_paths = set(pin["paths"]) if pin else set()
    exc = {e["path"]: e for e in pin["exceptions"]} if pin else {}
    for rel in sorted(old_paths | set(new_files) | set(exc)):
        up.safe_path(repo, rel)                                     # all paths checked before any change
    now, writes, removes, kept, conflicts = up.now_utc(), {}, [], [], []
    for rel in sorted(old_paths - set(new_files)):
        if rel in exc:
            log(f"note: {rel} left upstream; its exception is dropped")
        if os.path.lexists(os.path.join(repo, rel)):
            removes.append(rel)
    for rel in sorted(new_files):
        data, mode = new_files[rel]
        dst = os.path.join(repo, rel)
        if os.path.isdir(dst):
            raise up.UpstreamError(f"{rel}: a local directory sits where upstream has a file")
        cur = _read(dst) if os.path.isfile(dst) else None
        if rel in exc:
            e = exc[rel]
            if cur == data:
                log(f"note: {rel}: the local fix is upstream now; exception dropped")
            elif up.parse_utc(e["expires"]) <= now:
                log(f"warning: {rel}: exception expired {e['expires']}; replaced by upstream")
                writes[rel] = (data, mode)
            elif cur is not None and up.sha256_bytes(cur) == e["sha256"]:
                log(f"note: {rel}: kept the local fix under its exception (expires {e['expires']})")
                kept.append(e)
            else:
                conflicts.append(f"{rel}: differs from both upstream {tag} and the sha256 its exception covers")
                kept.append(e)
                txt = _conflict_text(cur or b"", data, tag)
                if allow_conflicts and txt is not None:
                    writes[rel] = (txt, None)
            continue
        if rel not in old_paths and cur is not None and cur != data:
            conflicts.append(f"{rel}: a local file differs from the new upstream file at the same path")
            txt = _conflict_text(cur, data, tag)
            if allow_conflicts and txt is not None:
                writes[rel] = (txt, None)
            continue
        if cur != data or (mode is not None and (os.stat(dst).st_mode & 0o777) != mode):
            writes[rel] = (data, mode)
    return writes, removes, kept, conflicts


def vendor_files(manifest, kind, tree):
    files, src = up.kind_files(manifest, kind)
    out = {}
    for rel, sha in files.items():
        p = up.safe_path(os.path.join(tree, src), rel)
        data = _read(p)
        if up.sha256_bytes(data) != sha:
            raise up.UpstreamError(f"{rel}: release content does not match its manifest digest")
        out[rel] = (data, os.stat(p).st_mode & 0o777)
    return out


def copier_files(repo, slug, answers, snapshot, tag, workdir):
    ap = up.safe_path(repo, answers)
    if not os.path.isfile(ap):
        raise up.UpstreamError(f"{answers} is missing: seed it first with "
                               f"python3 -m copier copy --vcs-ref <tag> -a {answers} <source> .")
    src = up.read_answers(ap).get("_src_path")
    if not up.src_matches(src, slug):
        raise up.UpstreamError(f"{answers}: _src_path {src!r} is not the pinned upstream {slug}")
    render, paths = up.copier_render(snapshot, tag, ap, answers, workdir)
    out = {}
    for rel in paths:
        p = os.path.join(render, rel)
        out[rel] = (_read(p), os.stat(p).st_mode & 0o777)
    answers_bytes = up.answers_for_repo(os.path.join(render, answers), ap)
    return out, answers_bytes


def main(argv=None):
    ap = argparse.ArgumentParser(prog="update.sh")
    ap.add_argument("tag", nargs="?")
    ap.add_argument("--init", metavar="KIND", help="first adoption (no .upstream.json yet): " +
                    ", ".join(sorted(up.KINDS)) + " or copier")
    ap.add_argument("--repo", default=None, help=f"upstream owner/name (default {up.DEFAULT_REPO}, or the pin's)")
    ap.add_argument("--answers-file", default=None, help=f"Copier answers file (default {up.DEFAULT_ANSWERS})")
    ap.add_argument("--expect-commit", help="refuse unless the tag resolves to this commit")
    ap.add_argument("--allow-conflicts", action="store_true",
                    help="write conflicts inline, commit, exit 3 (the upgrade workflow labels the PR)")
    ap.add_argument("--latest", action="store_true", help="print the highest stable vX.Y.Z tag upstream and exit")
    ap.add_argument("--overlay", action="append", default=[], metavar="PATH",
                    help="mark a release path as yours (never written, removed or drift-checked); repeatable, kept in the pin")
    a = ap.parse_args(argv)
    log = lambda s: print(s, file=sys.stderr)
    try:
        repo = toplevel()
        pin = up.load_pin(repo)
        slug = a.repo or (pin["repo"] if pin else up.DEFAULT_REPO)
        url = up.repo_url(slug)
        if a.latest:
            t = highest_stable(remote_tags(url))
            if not t:
                log("no stable tag upstream")
                return 1
            print(t)
            return 0
        if not a.tag or not up.STABLE_TAG.match(a.tag):
            log("usage: update.sh vX.Y.Z [--init KIND] (stable tags only, never a branch)")
            return 2
        if pin and a.init:
            log(f"{up.PIN_NAME} exists; --init is only for the first adoption")
            return 2
        if not pin and not a.init:
            log(f"no {up.PIN_NAME}: for the first adoption pass --init KIND")
            return 2
        kind = pin["kind"] if pin else a.init
        if kind not in up.KINDS and kind != "copier":
            log(f"unknown kind {kind!r}")
            return 2
        mechanism = "copier" if kind == "copier" else "vendor"
        answers = a.answers_file or (pin.get("answers_file") if pin else None) or up.DEFAULT_ANSWERS
        if pin and pin["tag"] == a.tag:
            log(f"already at {a.tag}; nothing to do")
            return 0
        if up.git(repo, "status", "--porcelain", "--untracked-files=all").strip():
            log("the working tree is not clean: commit or stash first (the update stages everything or nothing)")
            return 2
        branch = f"upstream/{a.tag}"
        if up.git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).strip():
            log(f"branch {branch} exists already")
            return 2
        orig = up.git(repo, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).strip() \
            or up.git(repo, "rev-parse", "HEAD").strip()
    except up.UpstreamError as e:
        log(f"refused: {e}")
        return 2

    with tempfile.TemporaryDirectory() as tmp:
        try:                                                        # everything decided before anything changes
            commit, tree, mbytes = up.fetch_release(url, a.tag, tmp)
            if a.expect_commit and commit != a.expect_commit:
                raise up.UpstreamError(f"{a.tag} resolves to {commit}, expected {a.expect_commit} (moved tag?)")
            manifest = up.verify_release(tree, mbytes, a.tag)
            extra = {}
            if mechanism == "vendor":
                new_files = vendor_files(manifest, kind, tree)
            else:
                new_files, answers_bytes = copier_files(repo, slug, answers, os.path.join(tmp, "git"), a.tag, tmp)
                extra[answers] = answers_bytes
            overlay = sorted(up.overlay_of(pin) | set(a.overlay))
            for rel in overlay:
                up.check_rel(rel)
                if rel in (up.PIN_NAME, up.PIN_MANIFEST_COPY, answers):
                    raise up.UpstreamError(f"{rel} cannot be overlay")
                log(f"note: {rel}: overlay, left as it is" if rel in new_files
                    else f"note: {rel}: overlay, and {a.tag} no longer ships it (you may drop it from overlay)")
            new_files = {k: v for k, v in new_files.items() if k not in overlay}
            if pin and set(overlay) & set(pin["paths"]):        # newly marked overlay: no longer upstream-owned
                pin = dict(pin, paths=[p for p in pin["paths"] if p not in overlay],
                           exceptions=[e for e in pin["exceptions"] if e["path"] not in overlay])
            writes, removes, kept, conflicts = plan(repo, pin, new_files, a.tag, a.allow_conflicts, log)
            if mechanism == "copier":
                conflicts += [c for c in up.conflict_hits(repo, []) if c not in conflicts]   # stray .rej files
            if conflicts and not a.allow_conflicts:
                raise up.Conflict("conflicts (nothing was changed):\n  " + "\n  ".join(conflicts))
        except up.Conflict as e:
            log(f"failed, nothing changed: {e}")
            return 1
        except (up.UpstreamError, OSError) as e:
            log(f"refused: {e}")
            return 2
        up.git(repo, "switch", "-q", "-c", branch)
        txn = Txn(repo)
        try:
            for rel in removes:
                txn.remove(rel)
            for rel, (data, mode) in writes.items():
                txn.write(rel, data, mode)
            for rel, data in extra.items():
                txn.write(rel, data)
            new = {"repo": slug, "tag": a.tag, "commit": commit, "manifest_sha256": up.sha256_bytes(mbytes),
                   "kind": kind, "mechanism": mechanism, "paths": sorted(new_files), "exceptions": kept}
            if mechanism == "copier":
                new["answers_file"] = answers
            if overlay:
                new["overlay"] = overlay
            up.validate_pin(new)
            txn.write(up.PIN_NAME, (json.dumps(new, indent=2) + "\n").encode("utf-8"))
            txn.write(up.PIN_MANIFEST_COPY, mbytes)
            hook = os.path.join(repo, "tools", "upstream", "post-update")
            if os.path.isfile(hook):
                r = subprocess.run([hook], cwd=repo, env=dict(os.environ, UPSTREAM_TAG=a.tag))
                if r.returncode:
                    raise up.UpstreamError(f"tools/upstream/post-update failed ({r.returncode})")
            up.git(repo, "add", "-A")
            stage_pinned(repo, [*new["paths"], up.PIN_NAME, up.PIN_MANIFEST_COPY, *extra])
            has_id = up.git(repo, "config", "user.email", check=False).strip()
            title = f"upgrade to {a.tag}" if pin else f"adopt upstream {a.tag}"
            body = f"{title}\n\nUpstream: {slug}@{commit}\nManifest sha256: {new['manifest_sha256']}\n"
            if conflicts:
                body += "\nConflicts written inline (resolve by hand):\n" + "\n".join("- " + c for c in conflicts) + "\n"
            up.run(["git", "-C", repo] + ([] if has_id else BOT) + ["commit", "-q", "--allow-empty", "-m", body])
        except (up.UpstreamError, OSError) as e:
            txn.rollback(log)
            up.git(repo, "reset", "-q", "--hard", check=False)
            up.git(repo, "clean", "-qfd", check=False)              # the tree was clean: only our files are untracked
            up.git(repo, "switch", "-q", *(["--detach", orig] if _is_sha(orig) else [orig]), check=False)
            up.git(repo, "branch", "-q", "-D", branch, check=False)
            log(f"failed, nothing changed: {e}")
            return 1
    for c in conflicts:
        log(f"conflict: {c}")
    print(f"{branch}: {'upgraded' if pin else 'adopted'} to {a.tag} ({commit})")
    return 3 if conflicts else 0


def stage_pinned(repo, rels):
    """Stage every upstream-owned file even when the consumer's .gitignore matches it (git add -f, literal paths),
    then verify each one is in the index with exactly the bytes on disk, so the commit can never pin a file that is
    ignored, untracked or missing (a missing file fails the update)."""
    rels = sorted(set(rels))
    for i in range(0, len(rels), 200):                              # keep each command line short
        missing = [r for r in rels[i:i + 200] if not os.path.isfile(os.path.join(repo, r))]
        if missing:
            raise up.UpstreamError("pinned file missing after the update: " + ", ".join(missing[:5]))
        up.run(["git", "-C", repo, "--literal-pathspecs", "add", "-f", "--", *rels[i:i + 200]])
    tracked = set(up.git(repo, "ls-files", "-z").split("\0"))
    untracked = [r for r in rels if r not in tracked]
    if untracked:
        raise up.UpstreamError("pinned file not tracked after staging: " + ", ".join(untracked[:5]))
    for i in range(0, len(rels), 200):
        if up.run(["git", "-C", repo, "--literal-pathspecs", "diff", "--quiet", "--", *rels[i:i + 200]],
                  check=False).returncode:
            raise up.UpstreamError("a pinned file differs from what was staged")


def _is_sha(s):
    return len(s) == 40 and all(c in "0123456789abcdef" for c in s)


if __name__ == "__main__":
    sys.exit(main())
