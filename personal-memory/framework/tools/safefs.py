"""Reads and writes for derived outputs that stay inside a base directory and never follow a symbolic link (stdlib).

Every path is walked one component at a time from a descriptor held on the base, with O_NOFOLLOW and O_DIRECTORY
(openat-style), so a folder swapped for a link between a check and a write is refused by the kernel, not by a path
check. The base itself (the repository root) is the trust anchor: it must be a real directory, and what lies above it
is the owner's own filesystem.

parts(rel)                        the components of a plain relative path; absolute, '..', '.', empty or '\\' refused
open_dir(base, rel, create)       a descriptor on base/rel; every component a real directory (created mode 700)
write_at(dir_fd, name, data)      write through an O_EXCL|O_NOFOLLOW temporary file in that directory, then
                                  os.replace it relative to the same descriptor: a link at name is replaced, never
                                  written through
read_at(dir_fd, name)             the bytes of a regular file opened with O_NOFOLLOW, or None when it is absent
atomic_write(base, rel, data)     open_dir + write_at; returns the path written (for messages only)
Used for the search index and the stale report. UnsafePath is raised for every refusal.
"""
import errno, os, secrets, stat

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
CLOEXEC = getattr(os, "O_CLOEXEC", 0)
DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW | CLOEXEC


class UnsafePath(Exception):
    pass


def supported():
    return bool(NOFOLLOW) and all(f in os.supports_dir_fd for f in (os.open, os.rename, os.mkdir, os.unlink))


def parts(rel):
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or "\\" in rel or "\0" in rel:
        raise UnsafePath(f"not a plain relative path: {rel!r}")
    p = rel.split("/")
    if any(x in ("", ".", "..") for x in p):
        raise UnsafePath(f"not a plain relative path: {rel!r}")
    return p


def _open_sub(fd, name, create, shown):
    try:
        return os.open(name, DIR_FLAGS, dir_fd=fd)
    except FileNotFoundError:
        if not create:
            raise UnsafePath(f"{shown} does not exist")
        try:
            os.mkdir(name, 0o700, dir_fd=fd)
        except FileExistsError:
            pass
        return _open_sub(fd, name, False, shown)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.EMLINK):
            raise UnsafePath(f"{shown} is a symbolic link; refusing to follow it")
        if e.errno == errno.ENOTDIR:
            raise UnsafePath(f"{shown} is not a directory")
        raise


def open_base(base):
    if not supported():
        raise UnsafePath("this platform has no O_NOFOLLOW / dir_fd support; refusing to write")
    try:
        return os.open(os.path.abspath(base), DIR_FLAGS)
    except OSError:
        raise UnsafePath("base is not a real directory")


def open_dir(base, rel, create=True):
    """A descriptor on base/rel (the caller closes it). rel '' or '.' is the base itself."""
    fd = open_base(base)
    try:
        shown = []
        for x in ([] if rel in ("", ".") else parts(rel)):
            shown.append(x)
            nfd = _open_sub(fd, x, create, "/".join(shown))
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_at(dir_fd, name):
    parts(name)
    try:
        fd = os.open(name, os.O_RDONLY | NOFOLLOW | CLOEXEC | getattr(os, "O_NONBLOCK", 0), dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.EMLINK):
            raise UnsafePath(f"{name} is a symbolic link; refusing to read it")
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise UnsafePath(f"{name} is not a regular file")
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                return b"".join(chunks)
            chunks.append(b)
    finally:
        os.close(fd)


def tmp_name(name):
    return f".{name}.{secrets.token_hex(8)}.tmp"


def write_at(dir_fd, name, data):
    parts(name)
    data = data if isinstance(data, bytes) else data.encode("utf-8")
    tmp = tmp_name(name)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW | CLOEXEC, 0o600, dir_fd=dir_fd)
    try:
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def atomic_write(base, rel, data):
    d, name = os.path.split(rel)
    parts(name)
    fd = open_dir(base, d)
    try:
        write_at(fd, name, data)
    finally:
        os.close(fd)
    return os.path.join(os.path.abspath(base), rel)
