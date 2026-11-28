#!/usr/bin/env python3
"""Move this repository's upstream pin to a release tag. Run through update.sh; see its header for usage.

All or nothing: every file the update writes or deletes goes through a journal (original bytes and mode kept, git
ignored files included), every path is checked to stay inside the repository (no '..', no symbolic-link ancestors)
before anything changes, and on any failure the journal is rolled back, the new branch deleted and the original
branch checked out again. Exit codes: 0 updated (or already at the tag), 1 failed (nothing changed), 2 refused
before any change, 3 updated with conflicts written inline (only with --allow-conflicts; CI fails until resolved).
"""
import argparse, json, os, stat, subprocess, sys, tempfile
sys.dont_write_bytecode = True                   # never leave __pycache__ in the consumer's tree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstream as up

BOT = ["-c", "user.name=upstream-update", "-c", "user.email=upstream-update@users.noreply.github.com"]


NOFOLLOW = up.NOFOLLOW
DIRFLAGS = up.DIRFLAGS


class Txn:
    """Journal of file changes inside repo, so a failed update restores every byte it touched.

    Every read, write, delete and restore walks the path one directory at a time from the repository root with
    O_NOFOLLOW (openat-style, dir_fd), so a symbolic link anywhere on the path, even one that appears after the
    plan's safe_path check, makes the operation fail instead of reaching outside the repository. Only regular files
    are journaled, read or written: a FIFO, device or socket at a path is refused, never opened for blocking I/O."""

    def __init__(self, repo):
        self.repo, self.saved, self.created, self.dirs = os.path.abspath(repo), {}, [], []

    def _parent_fd(self, rel, mkdirs=False):
        """(fd of rel's parent directory, leaf name), reached without following any link; caller closes fd."""
        return up.open_parent(self.repo, rel, mkdirs=mkdirs, made=self.dirs)

    def _put(self, rel, data, mode):
        up.write_regular(self.repo, rel, data, mode, mkdirs=True, made=self.dirs)

    def _remember(self, rel):
        full = up.safe_path(self.repo, rel)
        if rel not in self.saved and rel not in self.created:
            try:
                got = up.read_regular(self.repo, rel, missing_ok=True)
            except up.UpstreamError as e:
                if "a directory" in str(e):
                    raise up.UpstreamError(f"{rel}: a local directory sits where upstream has a file")
                raise
            if got is None:
                self.created.append(rel)
            else:
                self.saved[rel] = got
        return full

    def write(self, rel, data, mode=None):
        self._remember(rel)
        self._put(rel, data, mode)

    def remove(self, rel):
        self._remember(rel)
        fd, leaf = self._parent_fd(rel)
        try:
            os.unlink(leaf, dir_fd=fd)                      # unlinks a link itself, never its target
        except FileNotFoundError:
            return
        finally:
            os.close(fd)
        parts = rel.split("/")                              # empty folders left behind, deepest first, by descriptor
        for k in range(len(parts) - 1, 0, -1):
            if not up.rmdir_if_empty(self.repo, "/".join(parts[:k])):
                break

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
                try:                                        # anything but a regular file planted meanwhile (a link,
                    try:                                    # FIFO, socket) is removed, never written through
                        st = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        st = None
                    if st is not None and not stat.S_ISREG(st.st_mode) and not stat.S_ISDIR(st.st_mode):
                        os.unlink(leaf, dir_fd=fd)
                finally:
                    os.close(fd)
                self._put(rel, data, mode)
            except (OSError, up.UpstreamError) as e:
                log(f"warning: could not restore {rel} ({type(e).__name__}); git restores tracked files next")
        for d in sorted(self.dirs, key=lambda r: r.count("/"), reverse=True):   # folders it created, deepest first
            up.rmdir_if_empty(self.repo, d)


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


def plan(repo, pin, new_files, tag, allow_conflicts, log):
    """Decide every change before making any. new_files: {rel: (bytes, mode)}. Local files are read with
    up.read_regular (no link followed; a link, directory or other non-regular file at a pinned path is refused).
    Returns (writes {rel: (bytes, mode)}, removes [rel], kept exceptions, conflicts, expect {rel: bytes}): expect
    holds, for every upstream-owned path, the exact bytes it must have once the writes are done (the release bytes,
    a kept exception's local bytes, or the inline conflict text), which stage_pinned verifies in the index."""
    old_paths = set(pin["paths"]) if pin else set()
    exc = {e["path"]: e for e in pin["exceptions"]} if pin else {}
    for rel in sorted(old_paths | set(new_files) | set(exc)):
        up.safe_path(repo, rel)                                     # all paths checked before any change
    now, writes, removes, kept, conflicts, expect = up.now_utc(), {}, [], [], [], {}
    for rel in sorted(old_paths - set(new_files)):
        if rel in exc:
            log(f"note: {rel} left upstream; its exception is dropped")
        if up.lexists_nofollow(repo, rel, strict=True):         # a link on the path stops the update
            removes.append(rel)
    for rel in sorted(new_files):
        data, mode = new_files[rel]
        try:
            got = up.read_regular(repo, rel, missing_ok=True)
        except up.UpstreamError as e:
            if "a directory" in str(e):
                raise up.UpstreamError(f"{rel}: a local directory sits where upstream has a file")
            raise
        cur, cur_mode = got if got is not None else (None, None)
        expect[rel] = data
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
                expect[rel] = cur
            else:
                conflicts.append(f"{rel}: differs from both upstream {tag} and the sha256 its exception covers")
                kept.append(e)
                txt = _conflict_text(cur or b"", data, tag)
                if allow_conflicts and txt is not None:
                    writes[rel] = (txt, None)
                expect[rel] = writes[rel][0] if rel in writes else cur
            continue
        if rel not in old_paths and cur is not None and cur != data:
            conflicts.append(f"{rel}: a local file differs from the new upstream file at the same path")
            txt = _conflict_text(cur, data, tag)
            if allow_conflicts and txt is not None:
                writes[rel] = (txt, None)
            expect[rel] = writes[rel][0] if rel in writes else cur
            continue
        if cur != data or (mode is not None and cur_mode != mode):
            writes[rel] = (data, mode)
    return writes, removes, kept, conflicts, expect


def vendor_files(manifest, kind, tree):
    files, src = up.kind_files(manifest, kind)
    out = {}
    for rel, sha in files.items():
        data, mode = up.read_regular(os.path.join(tree, src), rel)
        if up.sha256_bytes(data) != sha:
            raise up.UpstreamError(f"{rel}: release content does not match its manifest digest")
        out[rel] = (data, mode)
    return out


def copier_files(repo, slug, answers, snapshot, tag, workdir):
    """The answers file is read once (no link followed) and that one reading is checked, rendered and written back."""
    up.safe_path(repo, answers)
    got = up.read_regular(repo, answers, missing_ok=True)
    if got is None:
        raise up.UpstreamError(f"{answers} is missing: seed it first with "
                               f"python3 -m copier copy --vcs-ref <tag> -a {answers} <source> .")
    data = up.parse_answers(got[0], answers)
    src = data.get("_src_path")
    if not up.src_matches(src, slug):
        raise up.UpstreamError(f"{answers}: _src_path {src!r} is not the pinned upstream {slug}")
    render, paths = up.copier_render(snapshot, tag, data, answers, workdir)
    out = {rel: up.read_regular(render, rel) for rel in paths}
    answers_bytes = up.answers_for_repo(render, answers, src)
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
            writes, removes, kept, conflicts, expect = plan(repo, pin, new_files, a.tag, a.allow_conflicts, log)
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
            pin_bytes = (json.dumps(new, indent=2) + "\n").encode("utf-8")
            txn.write(up.PIN_NAME, pin_bytes)
            txn.write(up.PIN_MANIFEST_COPY, mbytes)
            hfd = open_hook(repo)
            if hfd is not None:
                rc = run_hook(hfd, repo, dict(os.environ, UPSTREAM_TAG=a.tag))
                if rc:
                    raise up.UpstreamError(f"tools/upstream/post-update failed ({rc})")
            up.git(repo, "add", "-A")
            want = {rel: expect[rel] for rel in new["paths"]}
            want.update({up.PIN_NAME: pin_bytes, up.PIN_MANIFEST_COPY: mbytes, **extra})
            stage_pinned(repo, want)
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


HOOK = "tools/upstream/post-update"


def open_hook(repo):
    """An O_RDONLY descriptor of the consumer's post-update hook, or None when there is none. The path is walked with
    O_NOFOLLOW and the opened file must be a regular file (fstat): a link at the hook or on its path, or any other kind
    of file, is refused. The caller runs the hook through this descriptor (run_hook), never by its path again."""
    try:
        fd, leaf = up.open_parent(os.path.abspath(repo), HOOK)
    except FileNotFoundError:
        return None
    except OSError:
        raise up.UpstreamError(f"{HOOK}: a folder on its path is a symbolic link or not a directory; refusing it")
    try:
        try:
            hfd = os.open(leaf, os.O_RDONLY | up.NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0),
                          dir_fd=fd)
        except FileNotFoundError:
            return None
        except OSError as e:
            st = None
            try:
                st = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
            except OSError:
                pass
            what = up._kind(st) if st is not None else type(e).__name__
            raise up.UpstreamError(f"{HOOK}: is {what}, not a regular file; refusing to run it")
    finally:
        os.close(fd)
    st = os.fstat(hfd)
    if not stat.S_ISREG(st.st_mode):
        os.close(hfd)
        raise up.UpstreamError(f"{HOOK}: is {up._kind(st)}, not a regular file; refusing to run it")
    return hfd


def run_hook(hfd, repo, env):
    """Run the hook from its open descriptor (/dev/fd/N, inherited by the child), so the file that was checked is the
    file that runs, whatever happens to the path meanwhile; a script's interpreter reads the same descriptor. The hook
    runs at the repository root with UPSTREAM_HOOK set to its path there."""
    os.set_blocking(hfd, True)
    try:
        return subprocess.run([f"/dev/fd/{hfd}"], cwd=repo, pass_fds=(hfd,),
                              env=dict(env, UPSTREAM_HOOK=HOOK)).returncode
    finally:
        os.close(hfd)


def stage_pinned(repo, expected):
    """Stage every upstream-owned file even when the consumer's .gitignore matches it (git add -f, literal paths) and
    prove the commit pins exactly the verified bytes. expected: {rel: bytes} for every pinned path, the pin, its
    manifest copy and (Copier) the answers file.

    Before staging, each path (and every folder on it) is checked without following links: it must be a regular file
    holding exactly the expected bytes (a symbolic link, directory, FIFO or other file is refused, so a post-update
    hook cannot swap a pinned file for a link). After staging, `git ls-files -s` must show one stage-0 entry per path
    with mode 100644 or 100755 (never 120000 symlink or 160000 gitlink) whose blob id equals
    `git hash-object --no-filters` of the expected bytes, and the file on disk must still hold those bytes."""
    if not isinstance(expected, dict):
        raise TypeError("stage_pinned needs {path: expected bytes}")
    rels = sorted(expected)
    missing, bad = [], []
    for rel in rels:
        got = up.read_regular(repo, rel, missing_ok=True)       # UpstreamError for a link or non-regular file
        if got is None:
            missing.append(rel)
        elif got[0] != expected[rel]:
            bad.append(rel)
    if missing:
        raise up.UpstreamError("pinned file missing after the update: " + ", ".join(missing[:5]))
    if bad:
        raise up.UpstreamError("pinned file does not hold the verified bytes after the update: " + ", ".join(bad[:5]))
    for i in range(0, len(rels), 200):                              # keep each command line short
        up.run(["git", "-C", repo, "--literal-pathspecs", "add", "-f", "--", *rels[i:i + 200]])
    entries = {}
    for i in range(0, len(rels), 200):
        out = up.git(repo, "--literal-pathspecs", "ls-files", "-s", "-z", "--", *rels[i:i + 200])
        for rec in out.split("\0"):
            if not rec:
                continue
            meta, path = rec.split("\t", 1)
            mode, blob, stage_no = meta.split()
            entries.setdefault(path, []).append((mode, blob, stage_no))
    untracked = [r for r in rels if r not in entries]
    if untracked:
        raise up.UpstreamError("pinned file not tracked after staging: " + ", ".join(untracked[:5]))
    for rel in rels:
        ents = entries[rel]
        if len(ents) != 1 or ents[0][2] != "0":
            raise up.UpstreamError(f"{rel}: the index holds a conflicted or duplicate entry after staging")
        mode, blob, _ = ents[0]
        if mode not in ("100644", "100755"):
            raise up.UpstreamError(f"{rel}: staged as mode {mode}, not a regular file (100644/100755); refusing to pin it")
        want = up.run(["git", "-C", repo, "hash-object", "--no-filters", "--stdin"],
                      input=expected[rel]).stdout.decode().strip()
        if blob != want:
            raise up.UpstreamError(f"{rel}: the staged blob is not the verified bytes (a .gitattributes filter or a "
                                   "change during staging); refusing to pin it")
        got = up.read_regular(repo, rel, missing_ok=True)
        if got is None or got[0] != expected[rel]:
            raise up.UpstreamError(f"{rel}: changed on disk while it was staged; refusing to pin it")


def _is_sha(s):
    return len(s) == 40 and all(c in "0123456789abcdef" for c in s)


if __name__ == "__main__":
    sys.exit(main())
