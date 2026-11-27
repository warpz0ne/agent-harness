#!/usr/bin/env python3
"""Fail when code or config names a retired or deprecated Claude model ID.

model_guard.py [PATH ...]: scan (default "."), exit 1 on a match, printing only path:line: model-id.
model_guard.py --check-source: compare the list with Anthropic's public page, exit 2 if stale.
model_guard.py --config FILE: read local skips from FILE (see below); exit 2 if it is missing or malformed.
Standard library only; no API key.

Symbolic links (files or folders) are never followed or read. A named path with a '..' segment is refused, and every
folder on a named path, from / (absolute) or the current folder (relative) down, must be a real folder: on systems
where /tmp is itself a link, name the real folder. Folders are walked and files read through no-follow descriptors.
Local skips (folders or files never read, for example private folders or local secret stores): none by default.
  MODEL_GUARD_SKIP_DIRS, MODEL_GUARD_SKIP_FILES   comma-separated; paths relative to the current folder
  config file {"skip_dirs": [...], "skip_files": [...]}: --config FILE, else $MODEL_GUARD_CONFIG, else
    ./.model-guard.json when it exists; paths relative to the config file's folder. The config file is read through
    a no-follow descriptor like every other file: a symbolic link at it or on its path (or '..') exits 2.
An entry without "/" is a name and matches that folder or file name anywhere; an entry with "/" is a path and
matches that one folder or file. Env and config entries add up.
"""
import argparse
import errno
import json
import os
import re
import stat
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST = HERE / "retired-claude-models.txt"
SOURCE = "https://platform.claude.com/docs/en/about-claude/model-deprecations.md"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages"}
CONFIG_NAME = ".model-guard.json"


def _entries(raw):
    return {n.strip() for n in raw.split(",") if n.strip()}


# Local skips from the environment (none by default; see the module docstring).
SKIP_FILES = _entries(os.environ.get("MODEL_GUARD_SKIP_FILES", ""))
SKIP_DIR_NAMES = _entries(os.environ.get("MODEL_GUARD_SKIP_DIRS", ""))
ALLOW = "model-guard: allow"
MAX_BYTES = 2_000_000


def load(path=LIST):
    entries = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            status, model, date, repl = line.split()
            if status not in ("retired", "deprecated"):
                raise ValueError(f"bad status in list: {status}")
            entries.append((status, model, date, repl))
    return entries


def pattern(model):
    # A whole ID: not preceded by a letter, digit or '-'. It may carry a date suffix (-YYYYMMDD) and a
    # cloud version tag (-v1:0); after that, no more ID text (letters, digits, or '.'/'-' + a letter or
    # digit). So an ID ending -4-1 never matches one ending -4-10, and a trailing full stop is fine.
    return re.compile(r"(?<![A-Za-z0-9-])" + re.escape(model)
                      + r"(?:-\d{8})?(?:-v\d+(?::\d+)?)?(?![A-Za-z0-9]|[.-][A-Za-z0-9])")


def scan_text(text, entries):
    rules = [(pattern(m), s, m, d, r) for s, m, d, r in entries]
    for n, line in enumerate(text.splitlines(), 1):
        if ALLOW in line:
            continue
        for rx, status, model, date, repl in rules:
            if rx.search(line):
                yield n, status, model, date, repl
                break


class ConfigError(Exception):
    """The skip config is missing or malformed; the message never repeats its values."""


def load_config(path):
    """(skip_dirs, skip_files) entries from a JSON config file, read through a no-follow descriptor: a symbolic link
    at the file or on any folder on its path, or a '..' segment, is refused."""
    try:
        fd = open_named(path)
    except Refused:
        raise ConfigError("refused (a symbolic link or a '..' segment on its path)")
    except FileNotFoundError:
        raise ConfigError("not found")
    except OSError as e:
        raise ConfigError(f"not readable ({type(e).__name__})")
    try:
        raw = _read(fd)
    except OSError as e:
        raise ConfigError(f"not readable ({type(e).__name__})")
    finally:
        os.close(fd)
    if raw is None:
        raise ConfigError("not a regular file of at most 2 MB")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ConfigError(f"not readable as JSON ({type(e).__name__})")
    if not isinstance(data, dict) or set(data) - {"skip_dirs", "skip_files"}:
        raise ConfigError("must be an object with only skip_dirs and skip_files")
    out = []
    for key in ("skip_dirs", "skip_files"):
        v = data.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
            raise ConfigError(f"{key} must be a list of non-empty strings")
        out.append({x.strip() for x in v})
    return out[0], out[1]


def config_path(arg=None):
    """The config file to read: --config, else $MODEL_GUARD_CONFIG, else ./.model-guard.json if it exists."""
    if arg:
        return Path(arg)
    if os.environ.get("MODEL_GUARD_CONFIG"):
        return Path(os.environ["MODEL_GUARD_CONFIG"])
    return Path(CONFIG_NAME) if os.path.lexists(CONFIG_NAME) else None  # a link there is refused by load_config, not skipped


def split(entries, base):
    """Names (no "/") match anywhere; paths (with "/") are resolved against base and match one folder or file."""
    names, paths = set(), set()
    for e in entries:
        if "/" in e or os.sep in e:
            paths.add((Path(base) / e).resolve())
        else:
            names.add(e)
    return names, paths


def local_skips(config=None):
    """(dir names, file names, resolved paths) to skip, from the environment plus the config file."""
    dir_names, dir_paths = split(SKIP_DIR_NAMES, ".")
    file_names, file_paths = split(SKIP_FILES, ".")
    path = config_path(config)
    if path is not None:
        cdirs, cfiles = load_config(path)
        base = Path(os.path.abspath(path)).parent  # load_config refused any link on the path, so no resolve() is needed
        n, p = split(cdirs, base); dir_names |= n; dir_paths |= p
        n, p = split(cfiles, base); file_names |= n; file_paths |= p
    return dir_names, file_names, dir_paths | file_paths


NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
FILE_FLAGS = os.O_RDONLY | NOFOLLOW | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)


class Refused(Exception):
    """A named path that is not read: a '..' segment, or a symbolic link on the way or at the end."""


def _ident(st):
    return (st.st_dev, st.st_ino)


def open_named(p, root="/"):
    """A no-follow descriptor on the named path p (the caller closes it). '..' is refused outright; every folder on
    the way, from the filesystem root (absolute p) or the current folder (relative p) down, including the top-level
    one, is opened with O_NOFOLLOW | O_DIRECTORY relative to the one before it, so a link anywhere is refused by the
    kernel. root is only for tests."""
    s = os.fspath(p)
    segs = s.replace(os.sep, "/").split("/")
    if ".." in segs:
        raise Refused(f"refused path with a '..' segment {s}")
    segs = [x for x in segs if x not in ("", ".")]
    fd = os.open(root if os.path.isabs(s) else ".", DIR_FLAGS)
    try:
        for i, name in enumerate(segs):
            last = i == len(segs) - 1
            try:
                nfd = os.open(name, FILE_FLAGS if last else DIR_FLAGS, dir_fd=fd)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.EMLINK, errno.ENOTDIR):
                    raise Refused(f"skipped symbolic link {s}")
                raise
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read(fd):
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
        return None
    chunks = []
    while True:
        b = os.read(fd, 1 << 20)
        if not b:
            return b"".join(chunks)
        chunks.append(b)


def _skip_ids(skip):
    out = set()
    for s in skip:
        try:
            out.add(_ident(os.stat(s)))
        except OSError:
            pass
    return out


def _walk(paths, skip, dir_names=None, file_names=None):
    """(path, bytes or None) for every file to scan. Symbolic links (files or folders) are never followed or read,
    not even when named on the command line; every read goes through a descriptor opened with O_NOFOLLOW."""
    dir_names = SKIP_DIR_NAMES if dir_names is None else dir_names
    file_names = SKIP_FILES if file_names is None else file_names
    skip_ids = _skip_ids(skip)
    for p in paths:
        p = Path(p)
        try:
            fd = open_named(p)
        except Refused as e:
            print(f"model-guard: {e}", file=sys.stderr)
            continue
        except OSError:
            continue
        try:
            st = os.fstat(fd)
            if _ident(st) in skip_ids:
                continue
            if stat.S_ISREG(st.st_mode):
                yield p, _read(fd)
                continue
            if not stat.S_ISDIR(st.st_mode):
                continue
            for root, dirs, names, rfd in os.fwalk(".", dir_fd=fd):   # descriptor-based; never follows links
                keep = []
                for d in sorted(dirs):
                    if d in SKIP_DIRS or d in dir_names:
                        continue
                    try:
                        dst = os.stat(d, dir_fd=rfd, follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(dst.st_mode) and _ident(dst) not in skip_ids:
                        keep.append(d)
                dirs[:] = keep
                base = p if root == "." else p / root[2:]
                for name in sorted(names):
                    if name in file_names:
                        continue
                    try:
                        ffd = os.open(name, FILE_FLAGS, dir_fd=rfd)
                    except OSError:                                   # a link (ELOOP) or unreadable: not read
                        continue
                    try:
                        fst = os.fstat(ffd)
                        if stat.S_ISREG(fst.st_mode) and _ident(fst) not in skip_ids:
                            yield base / name, _read(ffd)
                    finally:
                        os.close(ffd)
        finally:
            os.close(fd)


def files(paths, skip, dir_names=None, file_names=None):
    for f, _data in _walk(paths, skip, dir_names, file_names):
        yield f


def scan(paths, entries, skip=(), dir_names=None, file_names=None):
    hits = []
    for f, data in _walk(paths, skip, dir_names, file_names):
        if data is None:
            continue
        if b"\0" in data[:4096]:
            continue
        for n, status, model, date, repl in scan_text(data.decode("utf-8", "replace"), entries):
            hits.append((str(f), n, status, model, date, repl))
    return hits


def page_ids(md):
    """IDs the page marks Retired or Deprecated, and IDs it marks Active."""
    bad, active = set(), set()
    for line in md.splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0].startswith("claude-"):
            (active if cells[1] == "Active" else bad).add(cells[0])
        elif len(cells) == 3 and cells[1].startswith("claude-"):
            bad.add(cells[1])
    return bad, active


def check_source(entries, md):
    bad, active = page_ids(md)
    rules = [pattern(m) for _, m, _, _ in entries]
    missing = sorted(m for m in bad if not any(rx.search(m) for rx in rules))
    wrong = sorted(m for m in active if any(rx.search(m) for rx in rules))
    return bad, missing, wrong


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", default=["."])
    ap.add_argument("--list", default=str(LIST))
    ap.add_argument("--check-source", action="store_true")
    ap.add_argument("--config", help="JSON file with skip_dirs and skip_files (default: ./.model-guard.json)")
    a = ap.parse_args(argv)
    entries = load(a.list)
    if a.check_source:
        req = urllib.request.Request(SOURCE, headers={"User-Agent": "model-guard/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                md = r.read().decode("utf-8", "replace")
        except OSError as e:
            print(f"model-guard: could not fetch {SOURCE}: {e}")
            return 2
        bad, missing, wrong = check_source(entries, md)
        if not bad:
            print("model-guard: could not read the page's tables; check it by hand")
            return 2
        for m in missing:
            print(f"model-guard: the page lists {m} as retired or deprecated; add it to the list")
        for m in wrong:
            print(f"model-guard: the page lists {m} as Active; remove it from the list")
        if missing or wrong:
            return 2
        print(f"model-guard: list matches the page ({len(bad)} retired or deprecated IDs)")
        return 0
    try:
        dir_names, file_names, skip_paths = local_skips(a.config)
    except ConfigError as e:
        print(f"model-guard: skip config {e}")
        return 2
    hits = scan(a.paths, entries, skip=[a.list, HERE / "tests", *skip_paths], dir_names=dir_names,
                file_names=file_names)
    for f, n, _status, model, _date, _repl in hits:
        print(f"{f}:{n}: {model}")
    if hits:
        return 1
    print("model-guard: no retired or deprecated Claude model IDs found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
